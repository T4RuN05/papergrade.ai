"""Campaign-driven app-open banner resolver & telemetry service.

Single Source of Truth architecture:
- Transactional notifications stay strictly in Bell Inbox + WebPush (never promoted here).
- Every app-open banner comes from a real `NotificationCampaign` + `CampaignRecipient` row.
- Supports two dismissal policies:
  * `PERMANENT`   - clicking Dismiss sets `banner_dismissed_at`; never returns.
  * `PER_SESSION` - clicking "Not now" / swiping increments `dismiss_count` and sets
                    `last_dismissed_at` in DB while leaving `banner_dismissed_at` NULL;
                    client snoozes in `sessionStorage` so refreshes stay quiet and a new
                    app open reminds again until `banner_ends_at` or `banner_completed_at`.
"""

from __future__ import annotations

import copy
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend.app.db.base import get_iso_now
from backend.app.db.models import (
    Batch,
    CampaignRecipient,
    NotificationCampaign,
    ParentStudent,
    Student,
)
from backend.app.services.auth import BoundedTTLCache
from backend.app.services.campaign_service import parse_dt as parse_campaign_dt

CAMPAIGN_STATUSES = ("SENDING", "SENT")
PARENT_MANUAL_PATH = "/help/parent/parent-sign-in-and-linking"

_BANNER_CACHE = BoundedTTLCache(maxsize=1024, ttl=120.0)


def invalidate_banner_cache(user_id: Optional[str] = None) -> None:
    if user_id:
        _BANNER_CACHE.invalidate(user_id)
    else:
        _BANNER_CACHE.clear()


def _banner(
    banner_id: str,
    kind: str,
    priority: int,
    title: str,
    message: str,
    *,
    dismiss_policy: str = "PERMANENT",
    action_type: str = "LINK",
    banner_ends_at: Optional[str] = None,
    phone: Optional[str] = None,
    link_url: Optional[str] = None,
    image_url: Optional[str] = None,
    actions: Optional[List[Dict[str, Any]]] = None,
    dismissible: bool = True,
    created_at: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "id": banner_id,
        "source": "CAMPAIGN",
        "kind": kind,
        "dismiss_policy": dismiss_policy,
        "action_type": action_type,
        "banner_ends_at": banner_ends_at,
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


def _parent_phone_actions(guide_url: Optional[str], dismiss_policy: str) -> List[Dict[str, Any]]:
    return [
        {"id": "guide", "label": "Guide parent", "kind": "link", "url": guide_url or PARENT_MANUAL_PATH},
        {"id": "edit", "label": "Edit number", "kind": "edit_parent_phone"},
        {
            "id": "dismiss",
            "label": "Not now" if dismiss_policy == "PER_SESSION" else "Dismiss",
            "kind": "dismiss",
        },
    ]


def _student_needs_parent_phone(db: Session, user_id: str) -> Optional[bool]:
    """Return True if student still needs a parent phone and institute allows editing it."""
    student = db.scalar(
        select(Student)
        .where(Student.user_id == user_id)
        .order_by(Student.claimed_at.desc())
        .limit(1)
    )
    if not student:
        return False

    from backend.app.services.institute_settings_service import (
        get_institute_settings,
        resolve_institute_id_for_branch,
    )

    st_branch = (
        db.scalar(select(Batch.branch_id).where(Batch.id == student.batch_id))
        if student.batch_id
        else None
    )
    inst_id = resolve_institute_id_for_branch(db, st_branch)
    cfg = get_institute_settings(inst_id, db=db)
    if not cfg.parent_portal_enabled or not cfg.student_can_edit_parent_phone:
        return False

    active_link = db.scalar(
        select(ParentStudent.student_id)
        .where(
            ParentStudent.student_id == student.id,
            ParentStudent.is_active == 1,
        )
        .limit(1)
    )
    if active_link:
        return False

    return not bool((student.parent_phone or "").strip())


def resolve_campaign_banners(db: Session, user_id: str) -> List[Dict[str, Any]]:
    rows = db.execute(
        select(CampaignRecipient, NotificationCampaign)
        .join(
            NotificationCampaign,
            NotificationCampaign.id == CampaignRecipient.campaign_id,
        )
        .where(
            CampaignRecipient.user_id == user_id,
            CampaignRecipient.status.in_(("BANNER_READY", "INAPP_WRITTEN", "PUSH_SENT")),
            CampaignRecipient.banner_completed_at.is_(None),
            NotificationCampaign.surface.in_(("BANNER", "BOTH")),
            NotificationCampaign.status.in_(CAMPAIGN_STATUSES),
        )
        .order_by(NotificationCampaign.created_at.desc())
        .limit(20)
    ).all()

    now = datetime.now(timezone.utc)
    checked_parent_phone: Optional[bool] = None
    banners: List[Dict[str, Any]] = []

    for recipient, campaign in rows:
        ends_at = parse_campaign_dt(campaign.banner_ends_at)
        if ends_at and ends_at <= now:
            continue

        policy = (getattr(campaign, "dismiss_policy", None) or "PERMANENT").upper()
        if policy == "PERMANENT" and recipient.banner_dismissed_at is not None:
            continue

        action_type = (getattr(campaign, "action_type", None) or "LINK").upper()
        if action_type == "EDIT_PARENT_PHONE":
            if checked_parent_phone is None:
                checked_parent_phone = _student_needs_parent_phone(db, user_id)
            if not checked_parent_phone:
                continue
            actions = _parent_phone_actions(campaign.link_url, policy)
            kind = "PARENT_PHONE_MISSING"
        else:
            actions = []
            if campaign.link_url:
                actions.append(
                    {"id": "open", "label": "View", "kind": "link", "url": campaign.link_url}
                )
            actions.append(
                {
                    "id": "dismiss",
                    "label": "Not now" if policy == "PER_SESSION" else "Dismiss",
                    "kind": "dismiss",
                }
            )
            kind = "CAMPAIGN"

        banners.append(
            _banner(
                banner_id=f"campaign:{campaign.id}",
                kind=kind,
                priority=getattr(campaign, "banner_priority", None) or 40,
                title=campaign.title or campaign.name,
                message=campaign.body,
                dismiss_policy=policy,
                action_type=action_type,
                banner_ends_at=campaign.banner_ends_at,
                link_url=campaign.link_url,
                image_url=campaign.image_url,
                actions=actions,
                created_at=campaign.started_at or campaign.created_at,
            )
        )
    return banners


def list_banners(db: Session, user_id: str, limit: int = 5) -> List[Dict[str, Any]]:
    """Return the ordered campaign banner queue for one user (2-min VPS RAM cache)."""
    cached = _BANNER_CACHE.get(user_id)
    if cached is not None:
        return copy.deepcopy(cached[:limit])

    merged = resolve_campaign_banners(db, user_id)
    seen_ids: set = set()
    unique: List[Dict[str, Any]] = []
    for banner in merged:
        if banner["id"] in seen_ids:
            continue
        seen_ids.add(banner["id"])
        unique.append(banner)

    unique.sort(
        key=lambda b: (b["priority"], b.get("created_at") or ""),
        reverse=True,
    )
    _BANNER_CACHE.set(user_id, copy.deepcopy(unique))
    return unique[:limit]


def record_banner_seen(db: Session, user_id: str, banner_id: str) -> Dict[str, Any]:
    """Atomically record the first impression timestamp for a campaign banner."""
    if not banner_id.startswith("campaign:"):
        return {"status": "ignored", "id": banner_id}
    campaign_id = banner_id.split(":", 1)[1]
    now = get_iso_now()
    res = db.execute(
        update(CampaignRecipient)
        .where(
            CampaignRecipient.campaign_id == campaign_id,
            CampaignRecipient.user_id == user_id,
        )
        .values(
            banner_seen_at=func.coalesce(CampaignRecipient.banner_seen_at, now),
        )
    )
    db.commit()
    return {"status": "recorded" if res.rowcount else "ignored", "id": banner_id}


def record_banner_click(db: Session, user_id: str, banner_id: str) -> Dict[str, Any]:
    """Atomically record the first CTA click timestamp for a campaign banner."""
    if not banner_id.startswith("campaign:"):
        return {"status": "ignored", "id": banner_id}
    campaign_id = banner_id.split(":", 1)[1]
    now = get_iso_now()
    res = db.execute(
        update(CampaignRecipient)
        .where(
            CampaignRecipient.campaign_id == campaign_id,
            CampaignRecipient.user_id == user_id,
        )
        .values(
            banner_clicked_at=func.coalesce(CampaignRecipient.banner_clicked_at, now),
            banner_seen_at=func.coalesce(CampaignRecipient.banner_seen_at, now),
        )
    )
    db.commit()
    return {"status": "recorded" if res.rowcount else "ignored", "id": banner_id}


def dismiss_banner(db: Session, user_id: str, banner_id: str) -> Dict[str, Any]:
    """Atomically persist dismissal/snooze according to the campaign's `dismiss_policy`."""
    if not banner_id.startswith("campaign:"):
        invalidate_banner_cache(user_id)
        return {"status": "ignored", "id": banner_id}

    campaign_id = banner_id.split(":", 1)[1]
    policy = db.scalar(
        select(NotificationCampaign.dismiss_policy).where(
            NotificationCampaign.id == campaign_id
        )
    )
    if not policy:
        return {"status": "ignored", "id": banner_id}

    now = get_iso_now()
    eff_policy = str(policy).upper()
    if eff_policy == "PER_SESSION":
        db.execute(
            update(CampaignRecipient)
            .where(
                CampaignRecipient.campaign_id == campaign_id,
                CampaignRecipient.user_id == user_id,
            )
            .values(
                dismiss_count=func.coalesce(CampaignRecipient.dismiss_count, 0) + 1,
                last_dismissed_at=now,
                banner_seen_at=func.coalesce(CampaignRecipient.banner_seen_at, now),
            )
        )
        mode = "session"
    else:
        db.execute(
            update(CampaignRecipient)
            .where(
                CampaignRecipient.campaign_id == campaign_id,
                CampaignRecipient.user_id == user_id,
            )
            .values(
                banner_dismissed_at=func.coalesce(CampaignRecipient.banner_dismissed_at, now),
                last_dismissed_at=now,
                dismiss_count=func.coalesce(CampaignRecipient.dismiss_count, 0) + 1,
                banner_seen_at=func.coalesce(CampaignRecipient.banner_seen_at, now),
            )
        )
        mode = "permanent"

    db.commit()
    invalidate_banner_cache(user_id)
    return {"status": "dismissed", "mode": mode, "id": banner_id}


def mark_parent_phone_banners_completed(db: Session, user_id: str) -> int:
    """Stamp `banner_completed_at` on active EDIT_PARENT_PHONE campaign rows for this user."""
    campaign_ids = list(
        db.scalars(
            select(NotificationCampaign.id).where(
                NotificationCampaign.action_type == "EDIT_PARENT_PHONE",
                NotificationCampaign.surface.in_(("BANNER", "BOTH")),
                NotificationCampaign.status.in_(CAMPAIGN_STATUSES),
            )
        ).all()
    )
    if not campaign_ids:
        invalidate_banner_cache(user_id)
        return 0

    now = get_iso_now()
    res = db.execute(
        update(CampaignRecipient)
        .where(
            CampaignRecipient.campaign_id.in_(campaign_ids),
            CampaignRecipient.user_id == user_id,
            CampaignRecipient.banner_completed_at.is_(None),
        )
        .values(
            banner_completed_at=now,
            banner_seen_at=func.coalesce(CampaignRecipient.banner_seen_at, now),
        )
    )
    invalidate_banner_cache(user_id)
    return int(res.rowcount or 0)
