"""Notification campaign engine.

Owns audience resolution, the per-recipient fan-out ledger, broadcast guardrails
(frequency caps, quiet hours, duplicate suppression), and chunked delivery.

Delivery model: the campaign worker claims a SCHEDULED campaign, then repeatedly
calls ``send_campaign_chunk`` until no PENDING recipients remain. Every recipient
gets exactly one ledger row, so "did this user get it?" is always answerable.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.db.base import get_iso_now
from backend.app.db.models import (
    Batch,
    Branch,
    CampaignRecipient,
    Exam,
    ExamBatch,
    Notification,
    NotificationCampaign,
    ParentStudent,
    PushSubscription,
    Student,
    User,
)
from backend.app.services.notification_service import dispatch_webpush_for_campaign

logger = logging.getLogger(__name__)

# ---- Guardrail defaults -----------------------------------------------------

QUIET_HOURS_START = (21, 30)  # 9:30 pm IST
QUIET_HOURS_END = (7, 30)     # 7:30 am IST
CAP_48H = 1                   # max 1 broadcast per user per 48h
CAP_7D = 3                    # max 3 broadcasts per user per 7 days
DEDUPE_HOURS = 24             # same category suppressed within 24h
RECENT_ACTIVE_SECONDS = 300   # active <5 min ago -> in-app only, no push

IST = timezone(timedelta(hours=5, minutes=30))

ROLE_VALUES = {"STUDENT", "TEACHER", "EVALUATOR", "BRANCH_MANAGER", "INSTITUTE_DIRECTOR", "ROOT_ADMIN"}
STAFF_ROLES = {"TEACHER", "EVALUATOR", "BRANCH_MANAGER", "INSTITUTE_DIRECTOR", "ROOT_ADMIN"}
AUDIENCE_CONDITIONS = {"ALL", "MISSING_PARENT_PHONE", "PARENT_NOT_LINKED"}

DELIVERED_STATUSES = ("INAPP_WRITTEN", "PUSH_SENT")


# ---- Time helpers -----------------------------------------------------------

def parse_dt(value: Optional[str]) -> Optional[datetime]:
    """Parse an ISO-8601 string into an aware UTC datetime. Never raises."""
    if not value:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        # Naive timestamps from <input type="datetime-local"> are local IST wall time.
        dt = dt.replace(tzinfo=IST)
    return dt.astimezone(timezone.utc)


def to_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def ist_now(now_utc: Optional[datetime] = None) -> datetime:
    return (now_utc or datetime.now(timezone.utc)).astimezone(IST)


def is_quiet_hours(now_utc: Optional[datetime] = None) -> bool:
    local = ist_now(now_utc)
    minutes = local.hour * 60 + local.minute
    start = QUIET_HOURS_START[0] * 60 + QUIET_HOURS_START[1]
    end = QUIET_HOURS_END[0] * 60 + QUIET_HOURS_END[1]
    # Window crosses midnight: quiet when now >= 21:30 OR now < 07:30.
    return minutes >= start or minutes < end


def next_quiet_end(now_utc: Optional[datetime] = None) -> str:
    """Return the next 07:30 IST instant (today if still before it, else tomorrow)."""
    local = ist_now(now_utc)
    end_today = local.replace(
        hour=QUIET_HOURS_END[0], minute=QUIET_HOURS_END[1], second=0, microsecond=0
    )
    target = end_today if local < end_today else end_today + timedelta(days=1)
    return to_iso(target)


# ---- Audience specification -------------------------------------------------

def normalize_spec(raw: Any) -> Dict[str, Any]:
    spec = raw if isinstance(raw, dict) else {}
    roles = [str(r).upper() for r in (spec.get("roles") or ["STUDENT"]) if str(r).upper() in ROLE_VALUES]
    condition = str(spec.get("condition") or "ALL").upper()
    if condition not in AUDIENCE_CONDITIONS:
        condition = "ALL"
    return {
        "roles": roles or ["STUDENT"],
        "branch_ids": [str(x) for x in (spec.get("branch_ids") or []) if str(x).strip()],
        "batch_ids": [str(x) for x in (spec.get("batch_ids") or []) if str(x).strip()],
        "exam_ids": [str(x) for x in (spec.get("exam_ids") or []) if str(x).strip()],
        "condition": condition,
    }


def _batch_ids_for_exams(db: Session, exam_ids: List[str]) -> List[str]:
    if not exam_ids:
        return []
    batch_ids = set(db.scalars(select(ExamBatch.batch_id).where(ExamBatch.exam_id.in_(exam_ids))).all())
    for exam in db.scalars(select(Exam).where(Exam.id.in_(exam_ids))).all():
        if not exam.batch_ids:
            continue
        try:
            parsed = json.loads(exam.batch_ids)
            if isinstance(parsed, list):
                batch_ids.update(str(b) for b in parsed if b)
        except (TypeError, ValueError):
            continue
    return [b for b in batch_ids if b]


def resolve_audience(
    db: Session, spec: Any, institute_id: Optional[str] = None
) -> Dict[str, Any]:
    """Resolve a segment spec to a concrete, typed list of users.

    Returns counts plus a small sample so the composer can show real names before
    a human approves the send.
    """
    spec = normalize_spec(spec)
    roles = spec["roles"]
    branch_ids = spec["branch_ids"]
    batch_ids = spec["batch_ids"]
    condition = spec["condition"]
    exam_batch_ids = _batch_ids_for_exams(db, spec["exam_ids"])

    if exam_batch_ids:
        batch_ids = list(set(batch_ids) & set(exam_batch_ids)) if batch_ids else exam_batch_ids

    rows: List[Dict[str, Any]] = []

    if "STUDENT" in roles:
        stmt = (
            select(
                Student.id,
                Student.user_id,
                Student.full_name,
                Student.roll_number,
                Student.parent_phone,
                Batch.branch_id,
                Branch.institute_id,
                User.role,
            )
            .join(User, User.id == Student.user_id)
            .join(Batch, Batch.id == Student.batch_id)
            .join(Branch, Branch.id == Batch.branch_id)
            .where(User.is_active == 1, User.role == "STUDENT", Student.user_id.isnot(None))
        )
        if institute_id:
            stmt = stmt.where(Branch.institute_id == institute_id)
        if branch_ids:
            stmt = stmt.where(Batch.branch_id.in_(branch_ids))
        if batch_ids:
            stmt = stmt.where(Student.batch_id.in_(batch_ids))
        student_rows = db.execute(stmt).all()

        linked_stu_ids = set()
        inst_cfg_cache: Dict[str, Any] = {}
        if condition != "ALL" and student_rows:
            from backend.app.services.institute_settings_service import get_institute_settings

            stu_ids = [r[0] for r in student_rows]
            for i in range(0, len(stu_ids), 1000):
                chunk = stu_ids[i : i + 1000]
                if chunk:
                    linked_stu_ids.update(
                        db.scalars(
                            select(ParentStudent.student_id).where(
                                ParentStudent.student_id.in_(chunk),
                                ParentStudent.is_active == 1,
                            )
                        ).all()
                    )
            for _sid, _uid, _fn, _rn, _ph, _bid, br_inst_id, _role in student_rows:
                key = br_inst_id or ""
                if key not in inst_cfg_cache:
                    inst_cfg_cache[key] = get_institute_settings(br_inst_id, db=db)

        for stu_id, user_id, full_name, roll, parent_phone, branch_id, br_inst_id, role in student_rows:
            if condition != "ALL":
                cfg = inst_cfg_cache.get(br_inst_id or "")
                phone_clean = (parent_phone or "").strip()
                is_linked = stu_id in linked_stu_ids
                if condition == "MISSING_PARENT_PHONE":
                    if is_linked or phone_clean:
                        continue
                    if cfg and (not cfg.parent_portal_enabled or not cfg.student_can_edit_parent_phone):
                        continue
                elif condition == "PARENT_NOT_LINKED":
                    if is_linked or not phone_clean:
                        continue
                    if cfg and not cfg.parent_portal_enabled:
                        continue
            rows.append(
                {
                    "user_id": str(user_id),
                    "name": full_name or roll or str(user_id),
                    "role": role or "STUDENT",
                    "branch_id": branch_id,
                }
            )

    staff_roles = [r for r in roles if r in STAFF_ROLES]
    if staff_roles:
        stmt = select(User.id, User.full_name, User.email, User.branch_id, User.role).where(
            User.role.in_(staff_roles), User.is_active == 1
        )
        if institute_id:
            stmt = stmt.where(User.institute_id == institute_id)
        if branch_ids:
            stmt = stmt.where(User.branch_id.in_(branch_ids))
        for user_id, full_name, email, branch_id, role in db.execute(stmt).all():
            rows.append(
                {
                    "user_id": str(user_id),
                    "name": full_name or email or str(user_id),
                    "role": role,
                    "branch_id": branch_id,
                }
            )

    # De-duplicate by user id, preserving order.
    seen = set()
    unique_rows = []
    for row in rows:
        if row["user_id"] in seen:
            continue
        seen.add(row["user_id"])
        unique_rows.append(row)

    user_ids = [r["user_id"] for r in unique_rows]
    subscribed = _users_with_push(db, user_ids)

    with_push = sum(1 for uid in user_ids if uid in subscribed)
    return {
        "user_ids": user_ids,
        "count": len(user_ids),
        "with_push": with_push,
        "in_app_only": len(user_ids) - with_push,
        "by_role": _count_by(unique_rows, "role"),
        "sample": unique_rows[:20],
        "spec": spec,
    }


def _count_by(rows: List[Dict[str, Any]], key: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for row in rows:
        out[str(row.get(key))] = out.get(str(row.get(key)), 0) + 1
    return out


def _users_with_push(db: Session, user_ids: List[str]) -> set:
    """Return user ids that have at least one device subscription (chunked IN)."""
    found = set()
    for i in range(0, len(user_ids), 1000):
        chunk = user_ids[i : i + 1000]
        if not chunk:
            continue
        found.update(db.scalars(select(PushSubscription.user_id).where(PushSubscription.user_id.in_(chunk))).all())
    return found


# ---- Freeze + fan-out -------------------------------------------------------

def freeze_audience(db: Session, campaign: NotificationCampaign, spec: Optional[Any] = None) -> int:
    """Snapshot the audience into campaign_recipients. Idempotent per campaign."""
    resolved = resolve_audience(db, spec if spec is not None else json.loads(campaign.audience_json or "{}"), campaign.institute_id)
    user_ids = resolved["user_ids"]

    db.query(CampaignRecipient).filter(CampaignRecipient.campaign_id == campaign.id).delete()
    now = get_iso_now()
    for i in range(0, len(user_ids), 500):
        db.add_all(
            [
                CampaignRecipient(
                    id=f"cr_{uuid.uuid4().hex[:12]}",
                    campaign_id=campaign.id,
                    user_id=uid,
                    status="PENDING",
                    created_at=now,
                )
                for uid in user_ids[i : i + 500]
            ]
        )
    campaign.audience_count = len(user_ids)
    campaign.audience_json = json.dumps(resolved["spec"])
    return len(user_ids)


def _recent_delivery_history(
    db: Session, user_ids: List[str], category: str
) -> Dict[str, Dict[str, int]]:
    """Per-user broadcast counts inside the cap windows + same-category dedupe."""
    if not user_ids:
        return {}
    now = datetime.now(timezone.utc)
    cutoff_7d = to_iso(now - timedelta(days=7))
    cutoff_48h = to_iso(now - timedelta(hours=48))
    cutoff_24h = to_iso(now - timedelta(hours=DEDUPE_HOURS))

    stmt = (
        select(
            CampaignRecipient.user_id,
            CampaignRecipient.sent_at,
            NotificationCampaign.category,
        )
        .join(NotificationCampaign, NotificationCampaign.id == CampaignRecipient.campaign_id)
        .where(
            CampaignRecipient.user_id.in_(user_ids),
            CampaignRecipient.status.in_(DELIVERED_STATUSES),
            CampaignRecipient.sent_at >= cutoff_7d,
            NotificationCampaign.tier == "BROADCAST",
        )
    )

    history: Dict[str, Dict[str, int]] = {}
    for user_id, sent_at, cat in db.execute(stmt).all():
        entry = history.setdefault(user_id, {"count_7d": 0, "count_48h": 0, "same_category_24h": 0})
        entry["count_7d"] += 1
        if sent_at and sent_at >= cutoff_48h:
            entry["count_48h"] += 1
        if sent_at and sent_at >= cutoff_24h and cat == category:
            entry["same_category_24h"] += 1
    return history


def send_campaign_chunk(db: Session, campaign: NotificationCampaign, limit: int = 100) -> Dict[str, int]:
    """Deliver one chunk of PENDING recipients.

    Returns counters and the remaining PENDING count. Safe to call repeatedly;
    terminal state is decided by the worker when nothing is left.
    """
    recipients = db.scalars(
        select(CampaignRecipient)
        .where(CampaignRecipient.campaign_id == campaign.id, CampaignRecipient.status == "PENDING")
        .order_by(CampaignRecipient.id.asc())
        .limit(limit)
    ).all()

    result = {"processed": 0, "delivered": 0, "pushed": 0, "skipped": 0, "failed": 0, "remaining": 0}
    if not recipients:
        result["remaining"] = 0
        return result

    user_ids = [r.user_id for r in recipients]
    users = {
        u.id: u
        for u in db.scalars(select(User).where(User.id.in_(user_ids))).all()
    }
    surface = (getattr(campaign, "surface", None) or "STANDARD").upper()
    banner_only = surface == "BANNER"
    subscribed = set() if banner_only else _users_with_push(db, user_ids)
    history = {} if banner_only else _recent_delivery_history(db, user_ids, campaign.category)

    now_dt = datetime.now(timezone.utc)
    now_iso = to_iso(now_dt)
    skip_queued: List[CampaignRecipient] = []
    eligible: List[CampaignRecipient] = []
    push_targets: List[CampaignRecipient] = []

    for recipient in recipients:
        user = users.get(recipient.user_id)
        if user is None or getattr(user, "is_active", 1) != 1:
            recipient.status = "SKIPPED"
            recipient.skip_reason = "USER_INACTIVE"
            skip_queued.append(recipient)
            continue

        hist = history.get(recipient.user_id)
        if not banner_only and hist and hist["same_category_24h"] > 0:
            recipient.status = "SKIPPED"
            recipient.skip_reason = "DUPLICATE"
            skip_queued.append(recipient)
            continue
        if not banner_only and hist and (hist["count_48h"] >= CAP_48H or hist["count_7d"] >= CAP_7D):
            recipient.status = "SKIPPED"
            recipient.skip_reason = "CAP_EXCEEDED"
            skip_queued.append(recipient)
            continue

        if banner_only:
            # Passive surface: no push, no frequency caps, no notification row.
            recipient.push_status = "BANNER_ONLY"
            eligible.append(recipient)
            continue

        has_push = recipient.user_id in subscribed
        recently_active = False
        last_login = parse_dt(getattr(user, "last_login_at", None))
        if last_login and (now_dt - last_login).total_seconds() < RECENT_ACTIVE_SECONDS:
            recently_active = True

        if not has_push:
            recipient.push_status = "NO_SUBSCRIPTION"
        elif recently_active:
            recipient.push_status = "RECENTLY_ACTIVE"
        else:
            recipient.push_status = "QUEUED"
            push_targets.append(recipient)

        eligible.append(recipient)

    # Write the in-app projection for everyone who passed the caps/dedupe.
    if not settings.VAPID_PRIVATE_KEY:
        for recipient in push_targets:
            recipient.push_status = "PUSH_DISABLED"
        push_targets = []

    notification_rows = []
    for recipient in eligible:
        if banner_only:
            recipient.status = "BANNER_READY"
            recipient.sent_at = now_iso
            recipient.attempts += 1
            continue
        notification_id = f"notif_{uuid.uuid4().hex[:12]}"
        recipient.notification_id = notification_id
        recipient.status = "INAPP_WRITTEN"
        recipient.sent_at = now_iso
        recipient.attempts += 1
        notification_rows.append(
            Notification(
                id=notification_id,
                user_id=recipient.user_id,
                type=f"CAMPAIGN_{campaign.category}",
                title=campaign.title,
                message=campaign.body,
                link_url=campaign.link_url,
                is_read=0,
                campaign_id=campaign.id,
                category=campaign.category,
                created_at=now_iso,
            )
        )
    if notification_rows:
        db.add_all(notification_rows)
        db.flush()

    # Deliver push only to the subset that is subscribed and not currently active.
    push_stats = {"sent": 0, "failed": 0, "expired": 0, "no_subscription": 0, "per_user": {}}
    if push_targets:
        try:
            push_stats = dispatch_webpush_for_campaign(
                [r.user_id for r in push_targets],
                campaign.title,
                campaign.body,
                campaign.link_url,
                campaign.image_url,
            )
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Campaign push dispatch failed for %s: %s", campaign.id, exc)

    # Apply the real per-user outcome. In-app was already written for every
    # eligible recipient, so push success/failure only refines the status - it
    # never downgrades a delivered in-app row to SKIPPED/FAILED.
    per_user = push_stats.get("per_user") or {}
    for recipient in push_targets:
        outcome = per_user.get(recipient.user_id)
        if outcome == "sent":
            recipient.status = "PUSH_SENT"
            recipient.push_status = "SENT"
        elif outcome == "expired":
            recipient.status = "INAPP_WRITTEN"
            recipient.push_status = "EXPIRED"
        elif outcome == "failed":
            recipient.status = "INAPP_WRITTEN"
            recipient.push_status = "FAILED"
        else:
            recipient.status = "INAPP_WRITTEN"
            recipient.push_status = "NO_SUBSCRIPTION"

    result["processed"] = len(recipients)
    result["delivered"] = len(eligible)
    result["pushed"] = sum(1 for r in push_targets if r.push_status == "SENT")
    result["skipped"] = len(skip_queued)
    result["failed"] = sum(1 for r in push_targets if r.push_status == "FAILED")

    campaign.sent_count = (campaign.sent_count or 0) + len(eligible)
    campaign.skipped_count = (campaign.skipped_count or 0) + len(skip_queued)
    campaign.failed_count = (campaign.failed_count or 0) + result["failed"]

    db.flush()
    result["remaining"] = db.scalar(
        select(func.count(CampaignRecipient.id)).where(
            CampaignRecipient.campaign_id == campaign.id,
            CampaignRecipient.status == "PENDING",
        )
    ) or 0
    return result


# ---- Reporting --------------------------------------------------------------

def campaign_funnel(db: Session, campaign_id: str) -> Dict[str, Any]:
    rows = db.execute(
        select(CampaignRecipient.status, func.count(CampaignRecipient.id))
        .where(CampaignRecipient.campaign_id == campaign_id)
        .group_by(CampaignRecipient.status)
    ).all()
    by_status = {status: count for status, count in rows}

    skip_rows = db.execute(
        select(CampaignRecipient.skip_reason, func.count(CampaignRecipient.id))
        .where(
            CampaignRecipient.campaign_id == campaign_id,
            CampaignRecipient.skip_reason.isnot(None),
        )
        .group_by(CampaignRecipient.skip_reason)
    ).all()

    read_count = db.scalar(
        select(func.count(Notification.id)).where(
            Notification.campaign_id == campaign_id,
            Notification.is_read == 1,
        )
    ) or 0
    total_notifications = db.scalar(
        select(func.count(Notification.id)).where(Notification.campaign_id == campaign_id)
    ) or 0

    # Banner surface: real DB-backed funnel for BANNER and BOTH campaigns.
    surface = db.scalar(
        select(NotificationCampaign.surface).where(NotificationCampaign.id == campaign_id)
    )
    banner_delivered = 0
    banner_seen = 0
    banner_clicked = 0
    banner_dismissed = 0
    banner_snoozed = 0
    banner_completed = 0
    total_dismiss_events = 0
    if (surface or "STANDARD").upper() in ("BANNER", "BOTH"):
        banner_delivered = db.scalar(
            select(func.count(CampaignRecipient.id)).where(
                CampaignRecipient.campaign_id == campaign_id,
                CampaignRecipient.status.in_(("BANNER_READY", "INAPP_WRITTEN", "PUSH_SENT")),
            )
        ) or 0
        banner_seen = db.scalar(
            select(func.count(CampaignRecipient.id)).where(
                CampaignRecipient.campaign_id == campaign_id,
                CampaignRecipient.banner_seen_at.isnot(None),
            )
        ) or 0
        banner_clicked = db.scalar(
            select(func.count(CampaignRecipient.id)).where(
                CampaignRecipient.campaign_id == campaign_id,
                CampaignRecipient.banner_clicked_at.isnot(None),
            )
        ) or 0
        banner_dismissed = db.scalar(
            select(func.count(CampaignRecipient.id)).where(
                CampaignRecipient.campaign_id == campaign_id,
                CampaignRecipient.banner_dismissed_at.isnot(None),
            )
        ) or 0
        banner_snoozed = db.scalar(
            select(func.count(CampaignRecipient.id)).where(
                CampaignRecipient.campaign_id == campaign_id,
                CampaignRecipient.dismiss_count > 0,
                CampaignRecipient.banner_dismissed_at.is_(None),
                CampaignRecipient.banner_completed_at.is_(None),
            )
        ) or 0
        banner_completed = db.scalar(
            select(func.count(CampaignRecipient.id)).where(
                CampaignRecipient.campaign_id == campaign_id,
                CampaignRecipient.banner_completed_at.isnot(None),
            )
        ) or 0
        total_dismiss_events = db.scalar(
            select(func.coalesce(func.sum(CampaignRecipient.dismiss_count), 0)).where(
                CampaignRecipient.campaign_id == campaign_id,
            )
        ) or 0

    return {
        "by_status": by_status,
        "skip_reasons": {reason: count for reason, count in skip_rows},
        "inbox_rows": total_notifications,
        "read": read_count,
        "read_rate": round(read_count / total_notifications, 3) if total_notifications else 0,
        "banner_delivered": int(banner_delivered),
        "banner_seen": int(banner_seen),
        "banner_clicked": int(banner_clicked),
        "banner_dismissed": int(banner_dismissed),
        "banner_snoozed": int(banner_snoozed),
        "banner_completed": int(banner_completed),
        "total_dismiss_events": int(total_dismiss_events),
    }


def list_active_banner_campaigns_summary(
    db: Session,
    *,
    branch_id: Optional[str] = None,
    status_filter: Optional[str] = None,
    limit: int = 25,
    offset: int = 0,
) -> Dict[str, Any]:
    """Return real DB-backed metrics for active BANNER/BOTH campaigns by branch & recipient."""
    from backend.app.db.models import Institute

    now = datetime.now(timezone.utc)
    campaigns = db.scalars(
        select(NotificationCampaign)
        .where(
            NotificationCampaign.surface.in_(("BANNER", "BOTH")),
            NotificationCampaign.status.in_(("SENDING", "SENT")),
        )
        .order_by(NotificationCampaign.created_at.desc())
    ).all()

    active_campaigns: Dict[str, NotificationCampaign] = {}
    for c in campaigns:
        ends_at = parse_dt(c.banner_ends_at)
        if ends_at and ends_at <= now:
            continue
        active_campaigns[c.id] = c

    if not active_campaigns:
        return {
            "total": 0,
            "active_campaigns": 0,
            "targeted_count": 0,
            "seen_count": 0,
            "snoozed_count": 0,
            "dismissed_count": 0,
            "completed_count": 0,
            "pending_count": 0,
            "limit": max(1, int(limit or 25)),
            "offset": max(0, int(offset or 0)),
            "by_branch": [],
            "banners": [],
        }

    stmt = (
        select(CampaignRecipient, Student, Batch, Branch, Institute)
        .join(Student, Student.user_id == CampaignRecipient.user_id)
        .join(Batch, Batch.id == Student.batch_id)
        .join(Branch, Branch.id == Batch.branch_id)
        .join(Institute, Institute.id == Branch.institute_id)
        .where(
            CampaignRecipient.campaign_id.in_(list(active_campaigns.keys())),
            CampaignRecipient.status.in_(("BANNER_READY", "INAPP_WRITTEN", "PUSH_SENT")),
        )
    )
    if branch_id:
        stmt = stmt.where(Branch.id == branch_id)
    rows = db.execute(stmt).all()

    branch_summary: Dict[str, Dict[str, Any]] = {}
    all_items: List[Dict[str, Any]] = []
    totals = {
        "targeted": 0,
        "seen": 0,
        "snoozed": 0,
        "dismissed": 0,
        "completed": 0,
        "pending": 0,
    }

    for rec, st, ba, br, inst in rows:
        cmp = active_campaigns[rec.campaign_id]
        policy = (getattr(cmp, "dismiss_policy", None) or "PERMANENT").upper()
        action_type = (getattr(cmp, "action_type", None) or "LINK").upper()
        is_completed = rec.banner_completed_at is not None
        is_dismissed = rec.banner_dismissed_at is not None
        is_snoozed = (rec.dismiss_count or 0) > 0 and not is_dismissed and not is_completed
        is_seen = rec.banner_seen_at is not None

        if is_completed:
            row_state = "COMPLETED"
        elif is_dismissed:
            row_state = "DISMISSED"
        elif is_snoozed:
            row_state = "SNOOZED"
        elif is_seen:
            row_state = "SEEN"
        else:
            row_state = "PENDING"

        b = branch_summary.setdefault(
            br.id,
            {
                "branch_id": br.id,
                "branch_name": br.name,
                "institute_id": inst.id,
                "institute_name": inst.name,
                "targeted": 0,
                "seen": 0,
                "snoozed": 0,
                "dismissed": 0,
                "completed": 0,
                "pending": 0,
            },
        )
        b["targeted"] += 1
        totals["targeted"] += 1
        if is_seen:
            b["seen"] += 1
            totals["seen"] += 1
        if is_completed:
            b["completed"] += 1
            totals["completed"] += 1
        elif is_dismissed:
            b["dismissed"] += 1
            totals["dismissed"] += 1
        elif is_snoozed:
            b["snoozed"] += 1
            totals["snoozed"] += 1
        else:
            b["pending"] += 1
            totals["pending"] += 1

        all_items.append(
            {
                "banner_id": f"campaign:{cmp.id}",
                "campaign_id": cmp.id,
                "campaign_name": cmp.name,
                "dismiss_policy": policy,
                "action_type": action_type,
                "banner_ends_at": cmp.banner_ends_at,
                "priority": int(cmp.banner_priority or 40),
                "title": cmp.title or cmp.name,
                "message": cmp.body,
                "link_url": cmp.link_url,
                "student_id": st.id,
                "student_name": st.full_name,
                "roll_number": st.roll_number,
                "user_id": rec.user_id,
                "institute_id": inst.id,
                "institute_name": inst.name,
                "branch_id": br.id,
                "branch_name": br.name,
                "batch_id": ba.id,
                "batch_name": ba.name,
                "status": row_state,
                "seen_at": rec.banner_seen_at,
                "clicked_at": rec.banner_clicked_at,
                "completed_at": rec.banner_completed_at,
                "last_dismissed_at": rec.last_dismissed_at,
                "dismiss_count": int(rec.dismiss_count or 0),
                "dismissed": is_dismissed,
                "created_at": rec.sent_at or rec.created_at,
            }
        )

    sf = (status_filter or "").upper()
    if sf in ("PENDING", "SEEN", "SNOOZED", "DISMISSED", "COMPLETED"):
        filtered = [x for x in all_items if x["status"] == sf]
    else:
        filtered = all_items

    state_rank = {"PENDING": 5, "SEEN": 4, "SNOOZED": 3, "DISMISSED": 2, "COMPLETED": 1}
    filtered.sort(
        key=lambda x: (state_rank.get(x["status"], 0), x["priority"], x.get("created_at") or ""),
        reverse=True,
    )
    by_branch = sorted(branch_summary.values(), key=lambda b: (b["institute_name"], b["branch_name"]))

    safe_offset = max(0, int(offset or 0))
    safe_limit = max(1, int(limit or 25))
    return {
        "total": len(filtered),
        "active_campaigns": len(active_campaigns),
        "targeted_count": totals["targeted"],
        "seen_count": totals["seen"],
        "snoozed_count": totals["snoozed"],
        "dismissed_count": totals["dismissed"],
        "completed_count": totals["completed"],
        "pending_count": totals["pending"],
        "limit": safe_limit,
        "offset": safe_offset,
        "by_branch": by_branch,
        "banners": filtered[safe_offset : safe_offset + safe_limit],
    }


def next_sendable_instant(schedule_at: Optional[str]) -> str:
    """Clamp a requested send time out of quiet hours."""
    requested = parse_dt(schedule_at) or datetime.now(timezone.utc)
    if is_quiet_hours(requested):
        return next_quiet_end(requested)
    return to_iso(requested)
