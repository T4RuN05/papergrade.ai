"""App-open banner resolver.

One ordered banner list per student, assembled from three sources:

1. ``STATE``        - computed live (parent number linked but not onboarded).
2. ``CAMPAIGN``     - campaign rows whose ``surface`` is BANNER or BOTH.
3. ``NOTIFICATION`` - allowlisted unread notifications, surfaced as banners so
                      important account/exam updates are not missed.

Banners are intentionally separate from the notification inbox: they must
survive notification pruning, and they must only appear once per app launch.
Dismissal is persisted for campaign/notification banners and is client-side
only for state banners (so a required action returns on the next open).
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.base import get_iso_now
from backend.app.db.models import (
    CampaignRecipient,
    Notification,
    NotificationCampaign,
    ParentStudent,
    Student,
)

# Notification types worth interrupting an app-open for.
BANNER_NOTIFICATION_TYPES: Dict[str, int] = {
    "REVALUATION_DECIDED": 60,
    "REVALUATION_WINDOW_OPEN": 60,
    "EXAM_PUBLISHED": 55,
    "RESULT_PUBLISHED": 55,
    "WINDOW_OPEN": 55,
    "WINDOW_CLOSING": 65,
    "PASSWORD_RESET_APPROVED": 70,
    "ACCOUNT_APPROVED": 70,
}

NOTIFICATION_BANNER_MAX_AGE_DAYS = 7
CAMPAIGN_STATUSES = ("SENDING", "SENT")
STATE_PARENT_PRIORITY = 80
STATE_PARENT_MISSING_PRIORITY = 75

PARENT_MANUAL_PATH = "/help/parent/parent-sign-in-and-linking"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _iso(value: datetime) -> str:
    return value.isoformat()


def _banner(
    banner_id: str,
    source: str,
    kind: str,
    priority: int,
    title: str,
    message: str,
    *,
    phone: Optional[str] = None,
    link_url: Optional[str] = None,
    image_url: Optional[str] = None,
    actions: Optional[List[Dict[str, Any]]] = None,
    dismissible: bool = True,
    created_at: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "id": banner_id,
        "source": source,
        "kind": kind,
        "priority": int(priority),
        "title": title,
        "message": message,
        "phone": phone,
        "link_url": link_url,
        "image_url": image_url,
        "actions": actions or [],
        "dismissible": bool(dismissible),
        "created_at": created_at or get_iso_now(),
    }


def _parent_phone_actions() -> List[Dict[str, Any]]:
    return [
        {"id": "guide", "label": "Guide parent", "kind": "link", "url": PARENT_MANUAL_PATH},
        {"id": "edit", "label": "Edit number", "kind": "edit_parent_phone"},
        {"id": "dismiss", "label": "Not now", "kind": "dismiss"},
    ]


def resolve_state_banners(db: Session, user_id: str) -> List[Dict[str, Any]]:
    student = db.scalar(
        select(Student)
        .where(Student.user_id == user_id)
        .order_by(Student.claimed_at.desc())
        .limit(1)
    )
    if not student:
        return []

    active_link = db.scalar(
        select(ParentStudent)
        .where(
            ParentStudent.student_id == student.id,
            ParentStudent.is_active == 1,
        )
        .limit(1)
    )
    if active_link:
        return []

    phone = (student.parent_phone or "").strip() or None
    if phone:
        return []

    return [
        _banner(
            banner_id=f"state:parent_phone_missing:{student.id}",
            source="STATE",
            kind="PARENT_PHONE_MISSING",
            priority=STATE_PARENT_MISSING_PRIORITY,
            title="Add your parent's number",
            message=(
                "No parent mobile is on file yet. Add it so your parent can sign "
                "in to the read-only Parent Portal."
            ),
            actions=_parent_phone_actions(),
        )
    ]


def _campaign_banner(row: CampaignRecipient, campaign: NotificationCampaign) -> Dict[str, Any]:
    actions: List[Dict[str, Any]] = []
    if campaign.link_url:
        actions.append(
            {"id": "open", "label": "View", "kind": "link", "url": campaign.link_url}
        )
    actions.append({"id": "dismiss", "label": "Dismiss", "kind": "dismiss"})

    return _banner(
        banner_id=f"campaign:{campaign.id}",
        source="CAMPAIGN",
        kind="CAMPAIGN",
        priority=getattr(campaign, "banner_priority", None) or 40,
        title=campaign.title or campaign.name,
        message=campaign.body,
        link_url=campaign.link_url,
        image_url=campaign.image_url,
        actions=actions,
        created_at=campaign.started_at or campaign.created_at,
    )


def resolve_campaign_banners(db: Session, user_id: str) -> List[Dict[str, Any]]:
    rows = db.execute(
        select(CampaignRecipient, NotificationCampaign)
        .join(
            NotificationCampaign,
            NotificationCampaign.id == CampaignRecipient.campaign_id,
        )
        .where(
            CampaignRecipient.user_id == user_id,
            CampaignRecipient.status != "SKIPPED",
            CampaignRecipient.banner_dismissed_at.is_(None),
            NotificationCampaign.surface.in_(("BANNER", "BOTH")),
            NotificationCampaign.status.in_(CAMPAIGN_STATUSES),
        )
        .order_by(NotificationCampaign.created_at.desc())
        .limit(10)
    ).all()

    now = _now()
    banners: List[Dict[str, Any]] = []
    for recipient, campaign in rows:
        ends_at = _parse_dt(campaign.banner_ends_at)
        if ends_at and ends_at <= now:
            continue
        banners.append(_campaign_banner(recipient, campaign))
    return banners


def resolve_notification_banners(db: Session, user_id: str) -> List[Dict[str, Any]]:
    cutoff = _iso(_now() - timedelta(days=NOTIFICATION_BANNER_MAX_AGE_DAYS))
    notifs = db.scalars(
        select(Notification)
        .where(
            Notification.user_id == user_id,
            Notification.is_read == 0,
            Notification.campaign_id.is_(None),
            Notification.type.in_(tuple(BANNER_NOTIFICATION_TYPES.keys())),
            Notification.created_at >= cutoff,
        )
        .order_by(Notification.created_at.desc())
        .limit(5)
    ).all()

    banners: List[Dict[str, Any]] = []
    for notif in notifs:
        actions: List[Dict[str, Any]] = []
        if notif.link_url:
            actions.append(
                {"id": "open", "label": "View", "kind": "link", "url": notif.link_url}
            )
        actions.append({"id": "dismiss", "label": "Dismiss", "kind": "dismiss"})
        banners.append(
            _banner(
                banner_id=f"notification:{notif.id}",
                source="NOTIFICATION",
                kind=notif.type,
                priority=BANNER_NOTIFICATION_TYPES.get(notif.type, 50),
                title=notif.title,
                message=notif.message,
                link_url=notif.link_url,
                actions=actions,
                created_at=notif.created_at,
            )
        )
    return banners


def list_banners(db: Session, user_id: str, limit: int = 5) -> List[Dict[str, Any]]:
    """Return the merged, ordered banner queue for one user."""
    merged = (
        resolve_state_banners(db, user_id)
        + resolve_campaign_banners(db, user_id)
        + resolve_notification_banners(db, user_id)
    )

    seen_ids: set = set()
    seen_links: set = set()
    unique: List[Dict[str, Any]] = []
    for banner in merged:
        if banner["id"] in seen_ids:
            continue
        link = banner.get("link_url")
        if link and link in seen_links:
            continue
        seen_ids.add(banner["id"])
        if link:
            seen_links.add(link)
        unique.append(banner)

    unique.sort(
        key=lambda b: (b["priority"], b.get("created_at") or ""),
        reverse=True,
    )
    return unique[:limit]


def dismiss_banner(db: Session, user_id: str, banner_id: str) -> Dict[str, Any]:
    """Persist dismissal for campaign/notification banners.

    State banners are intentionally a no-op: their dismissal is scoped to the
    current app launch so a required action comes back on the next open.
    """
    now = get_iso_now()
    if banner_id.startswith("campaign:"):
        campaign_id = banner_id.split(":", 1)[1]
        recipient = db.scalar(
            select(CampaignRecipient).where(
                CampaignRecipient.campaign_id == campaign_id,
                CampaignRecipient.user_id == user_id,
            )
        )
        if recipient:
            recipient.banner_dismissed_at = now
            db.commit()
            return {"status": "dismissed", "id": banner_id}

    if banner_id.startswith("notification:"):
        notif_id = banner_id.split(":", 1)[1]
        notif = db.scalar(
            select(Notification).where(
                Notification.id == notif_id,
                Notification.user_id == user_id,
            )
        )
        if notif:
            notif.is_read = 1
            db.commit()
            try:
                from backend.app.services.notification_service import (
                    invalidate_notification_cache,
                )

                invalidate_notification_cache(user_id)
            except Exception:  # pragma: no cover - cache invalidation is best-effort
                pass
            return {"status": "dismissed", "id": banner_id}

    if banner_id.startswith("state:parent_phone_missing:"):
        recipient = db.scalar(
            select(CampaignRecipient).where(
                CampaignRecipient.campaign_id == "cmp_parent_phone_missing",
                CampaignRecipient.user_id == user_id,
                CampaignRecipient.banner_dismissed_at.is_(None),
            )
        )
        if recipient:
            recipient.banner_dismissed_at = now
            db.commit()
        return {"status": "ignored", "id": banner_id}

    return {"status": "ignored", "id": banner_id}


def list_live_student_banners_audit(
    db: Session,
    *,
    branch_id: Optional[str] = None,
    source: Optional[str] = None,
    status_filter: Optional[str] = None,
    limit: int = 300,
    offset: int = 0,
) -> Dict[str, Any]:
    """Root-admin audit view of auto-surfaced (non-campaign) student banners across all branches."""
    from backend.app.db.models import Batch, Branch, Institute

    stu_stmt = (
        select(Student, Batch, Branch, Institute)
        .join(Batch, Batch.id == Student.batch_id)
        .join(Branch, Branch.id == Batch.branch_id)
        .join(Institute, Institute.id == Branch.institute_id)
        .where(Student.user_id.is_not(None))
    )
    if branch_id:
        stu_stmt = stu_stmt.where(Branch.id == branch_id)
    stu_rows = db.execute(stu_stmt).all()

    stu_ids = [s.id for s, _, _, _ in stu_rows]
    linked_stu_ids = set(
        db.scalars(
            select(ParentStudent.student_id).where(
                ParentStudent.student_id.in_(stu_ids),
                ParentStudent.is_active == 1,
            )
        ).all()
    ) if stu_ids else set()

    stu_by_uid: Dict[str, Any] = {}
    branch_summary: Dict[str, Dict[str, Any]] = {}
    all_items: List[Dict[str, Any]] = []

    def _ensure_branch(br: Branch, inst: Institute) -> Dict[str, Any]:
        if br.id not in branch_summary:
            branch_summary[br.id] = {
                "branch_id": br.id,
                "branch_name": br.name,
                "institute_id": inst.id,
                "institute_name": inst.name,
                "state_active": 0,
                "notification_active": 0,
                "notification_dismissed": 0,
                "total_active": 0,
            }
        return branch_summary[br.id]

    for st, ba, br, inst in stu_rows:
        stu_by_uid[st.user_id] = (st, ba, br, inst)
        b_stat = _ensure_branch(br, inst)
        phone = (st.parent_phone or "").strip() or None
        parent_linked = st.id in linked_stu_ids
        if not parent_linked and not phone:
            b_stat["state_active"] += 1
            b_stat["total_active"] += 1
            all_items.append(
                {
                    "banner_id": f"state:parent_phone_missing:{st.id}",
                    "source": "STATE",
                    "kind": "PARENT_PHONE_MISSING",
                    "priority": STATE_PARENT_MISSING_PRIORITY,
                    "title": "Add your parent's number",
                    "message": "No parent mobile is on file yet. Add it so your parent can sign in to the read-only Parent Portal.",
                    "student_id": st.id,
                    "student_name": st.full_name,
                    "roll_number": st.roll_number,
                    "user_id": st.user_id,
                    "institute_id": inst.id,
                    "institute_name": inst.name,
                    "branch_id": br.id,
                    "branch_name": br.name,
                    "batch_id": ba.id,
                    "batch_name": ba.name,
                    "parent_phone": None,
                    "parent_linked": False,
                    "dismissed": False,
                    "dismiss_scope": "CLIENT_24H",
                    "dismissible": True,
                    "link_url": PARENT_MANUAL_PATH,
                    "created_at": st.claimed_at or st.created_at,
                }
            )

    cutoff = _iso(_now() - timedelta(days=NOTIFICATION_BANNER_MAX_AGE_DAYS))
    if stu_by_uid:
        notif_rows = db.scalars(
            select(Notification)
            .where(
                Notification.user_id.in_(list(stu_by_uid.keys())),
                Notification.campaign_id.is_(None),
                Notification.type.in_(tuple(BANNER_NOTIFICATION_TYPES.keys())),
                Notification.created_at >= cutoff,
            )
            .order_by(Notification.created_at.desc())
        ).all()

        for notif in notif_rows:
            st, ba, br, inst = stu_by_uid[notif.user_id]
            b_stat = _ensure_branch(br, inst)
            is_dismissed = bool(notif.is_read == 1)
            if is_dismissed:
                b_stat["notification_dismissed"] += 1
            else:
                b_stat["notification_active"] += 1
                b_stat["total_active"] += 1
            all_items.append(
                {
                    "banner_id": f"notification:{notif.id}",
                    "source": "NOTIFICATION",
                    "kind": notif.type,
                    "priority": BANNER_NOTIFICATION_TYPES.get(notif.type, 50),
                    "title": notif.title,
                    "message": notif.message,
                    "student_id": st.id,
                    "student_name": st.full_name,
                    "roll_number": st.roll_number,
                    "user_id": st.user_id,
                    "institute_id": inst.id,
                    "institute_name": inst.name,
                    "branch_id": br.id,
                    "branch_name": br.name,
                    "batch_id": ba.id,
                    "batch_name": ba.name,
                    "parent_phone": (st.parent_phone or "").strip() or None,
                    "parent_linked": st.id in linked_stu_ids,
                    "dismissed": is_dismissed,
                    "dismiss_scope": "PERSISTED_DB",
                    "dismissible": True,
                    "link_url": notif.link_url,
                    "created_at": notif.created_at,
                }
            )

    filtered = all_items
    if source and source.upper() in ("STATE", "NOTIFICATION"):
        filtered = [x for x in filtered if x["source"] == source.upper()]
    if status_filter and status_filter.upper() == "ACTIVE":
        filtered = [x for x in filtered if not x["dismissed"]]
    elif status_filter and status_filter.upper() == "DISMISSED":
        filtered = [x for x in filtered if x["dismissed"]]

    filtered.sort(key=lambda x: (not x["dismissed"], x["priority"], x.get("created_at") or ""), reverse=True)
    by_branch = sorted(branch_summary.values(), key=lambda b: (b["institute_name"], b["branch_name"]))

    safe_offset = max(0, int(offset or 0))
    safe_limit = max(1, int(limit or 25))
    return {
        "total": len(filtered),
        "active_count": sum(1 for x in filtered if not x["dismissed"]),
        "dismissed_count": sum(1 for x in filtered if x["dismissed"]),
        "limit": safe_limit,
        "offset": safe_offset,
        "by_branch": by_branch,
        "banners": filtered[safe_offset : safe_offset + safe_limit],
    }


def parse_actions(banner: Dict[str, Any]) -> str:
    """Serialize actions for debugging/telemetry (kept intentionally tiny)."""
    return json.dumps(banner.get("actions") or [], separators=(",", ":"))
