"""Root-admin Notification Campaign API.

Campaigns are the only sanctioned way to send a non-transactional broadcast.
Every endpoint is root-admin only: drafting and approval live with the same role
in v1, which keeps a single accountable owner for anything that fans out.

Delivery itself is asynchronous. ``/schedule`` and ``/send-now`` only freeze the
audience and hand the campaign to ``campaign_worker``.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.db.base import get_iso_now
from backend.app.db.models import (
    CampaignRecipient,
    NotificationCampaign,
    User,
)
from backend.app.db.session import get_db
from backend.app.services.auth import require_root_admin
from backend.app.services.banner_service import invalidate_banner_cache
from backend.app.services.campaign_service import (
    campaign_funnel,
    freeze_audience,
    is_quiet_hours,
    list_active_banner_campaigns_summary,
    next_quiet_end,
    next_sendable_instant,
    normalize_spec,
    resolve_audience,
)
from backend.app.services.notification_service import send_notification
from backend.app.worker.campaign_worker import campaign_worker

router = APIRouter(prefix="/api/campaigns", tags=["Notification Campaigns"])

CATEGORIES = {
    "PRODUCT_UPDATE",
    "EXAM_REMINDER",
    "RESULT_PUBLISHED",
    "MAINTENANCE",
    "ONBOARDING",
    "ANNOUNCEMENT",
}
SURFACES = {"STANDARD", "BANNER", "BOTH"}
DISMISS_POLICIES = {"PERMANENT", "PER_SESSION"}
ACTION_TYPES = {"LINK", "EDIT_PARENT_PHONE"}
EDITABLE_STATUSES = {"DRAFT"}
CANCELLABLE_STATUSES = {"DRAFT", "SCHEDULED", "PAUSED", "SENDING"}


class CampaignPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    category: str = Field(..., min_length=1, max_length=40)
    title: str = Field("", max_length=80)
    body: str = Field("", max_length=240)
    image_url: Optional[str] = Field(None, max_length=500)
    link_url: Optional[str] = Field(None, max_length=500)
    audience: Dict[str, Any] = Field(default_factory=dict)
    schedule_at: Optional[str] = None
    surface: str = Field("STANDARD", max_length=20)
    dismiss_policy: str = Field("PERMANENT", max_length=20)
    action_type: str = Field("LINK", max_length=30)
    banner_priority: int = Field(40, ge=0, le=100)
    banner_ends_at: Optional[str] = None


class CampaignUpdatePayload(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    category: Optional[str] = Field(None, max_length=40)
    title: Optional[str] = Field(None, max_length=80)
    body: Optional[str] = Field(None, max_length=240)
    image_url: Optional[str] = Field(None, max_length=500)
    link_url: Optional[str] = Field(None, max_length=500)
    audience: Optional[Dict[str, Any]] = None
    schedule_at: Optional[str] = None
    surface: Optional[str] = Field(None, max_length=20)
    dismiss_policy: Optional[str] = Field(None, max_length=20)
    action_type: Optional[str] = Field(None, max_length=30)
    banner_priority: Optional[int] = Field(None, ge=0, le=100)
    banner_ends_at: Optional[str] = None


class AudiencePreviewPayload(BaseModel):
    audience: Optional[Dict[str, Any]] = None


# ---- Serialization ----------------------------------------------------------

def _campaign_dict(c: NotificationCampaign) -> Dict[str, Any]:
    try:
        audience = json.loads(c.audience_json or "{}")
    except (TypeError, ValueError):
        audience = {}
    return {
        "id": c.id,
        "name": c.name,
        "category": c.category,
        "tier": c.tier,
        "surface": getattr(c, "surface", None) or "STANDARD",
        "dismiss_policy": getattr(c, "dismiss_policy", None) or "PERMANENT",
        "action_type": getattr(c, "action_type", None) or "LINK",
        "banner_priority": getattr(c, "banner_priority", None) or 40,
        "banner_ends_at": getattr(c, "banner_ends_at", None),
        "status": c.status,
        "title": c.title,
        "body": c.body,
        "image_url": c.image_url,
        "link_url": c.link_url,
        "audience": audience,
        "audience_count": c.audience_count,
        "schedule_at": c.schedule_at,
        "timezone": c.timezone,
        "sent_count": c.sent_count or 0,
        "skipped_count": c.skipped_count or 0,
        "failed_count": c.failed_count or 0,
        "created_by": c.created_by,
        "approved_by": c.approved_by,
        "approved_at": c.approved_at,
        "started_at": c.started_at,
        "completed_at": c.completed_at,
        "created_at": c.created_at,
        "updated_at": c.updated_at,
    }


def _validate_content(category: str, title: str, body: str, link_url: Optional[str]) -> None:
    if category not in CATEGORIES:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown category '{category}'. Allowed: {', '.join(sorted(CATEGORIES))}.",
        )
    if not title.strip():
        raise HTTPException(status_code=400, detail="A push/in-app title is required.")
    if not body.strip():
        raise HTTPException(status_code=400, detail="A notification body is required.")
    if link_url:
        if not link_url.startswith("/") or link_url.startswith("//"):
            raise HTTPException(
                status_code=400,
                detail="Deep links must be internal paths starting with '/'.",
            )


def _get_campaign(db: Session, campaign_id: str) -> NotificationCampaign:
    campaign = db.scalar(select(NotificationCampaign).where(NotificationCampaign.id == campaign_id))
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return campaign


# ---- CRUD -------------------------------------------------------------------

@router.get("")
def list_campaigns(
    status_filter: Optional[str] = Query(None, alias="status"),
    limit: int = Query(100, ge=1, le=200),
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    stmt = select(NotificationCampaign).order_by(NotificationCampaign.created_at.desc()).limit(limit)
    if status_filter:
        stmt = stmt.where(NotificationCampaign.status == status_filter)

    campaigns = db.scalars(stmt).all()
    counts = dict(
        db.execute(
            select(NotificationCampaign.status, func.count(NotificationCampaign.id)).group_by(
                NotificationCampaign.status
            )
        ).all()
    )
    return {
        "campaigns": [_campaign_dict(c) for c in campaigns],
        "counts": counts,
        "quiet_hours": is_quiet_hours(),
        "next_sendable": next_quiet_end() if is_quiet_hours() else None,
    }


@router.get("/live-student-banners")
def get_live_student_banners(
    branch_id: Optional[str] = Query(None),
    source: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    limit: int = Query(25, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    return list_active_banner_campaigns_summary(
        db,
        branch_id=branch_id,
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_campaign(
    payload: CampaignPayload,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    if payload.category not in CATEGORIES:
        raise HTTPException(status_code=400, detail="Unknown campaign category.")
    surface = (payload.surface or "STANDARD").upper()
    if surface not in SURFACES:
        raise HTTPException(status_code=400, detail="Unknown campaign surface.")
    dismiss_policy = (payload.dismiss_policy or "PERMANENT").upper()
    if dismiss_policy not in DISMISS_POLICIES:
        raise HTTPException(status_code=400, detail="Unknown dismiss policy.")
    action_type = (payload.action_type or "LINK").upper()
    if action_type not in ACTION_TYPES:
        raise HTTPException(status_code=400, detail="Unknown action type.")

    now = get_iso_now()
    campaign = NotificationCampaign(
        id=f"cmp_{uuid.uuid4().hex[:12]}",
        institute_id=current_user.get("institute_id"),
        branch_id=None,
        name=payload.name.strip(),
        category=payload.category,
        tier="BROADCAST",
        channels_json=json.dumps(["banner"] if surface == "BANNER" else ["inapp", "push"]),
        surface=surface,
        dismiss_policy=dismiss_policy,
        action_type=action_type,
        banner_priority=payload.banner_priority,
        banner_ends_at=(payload.banner_ends_at or "").strip() or None,
        title=payload.title.strip(),
        body=payload.body.strip(),
        image_url=(payload.image_url or "").strip() or None,
        link_url=(payload.link_url or "").strip() or None,
        audience_json=json.dumps(normalize_spec(payload.audience)),
        status="DRAFT",
        timezone="Asia/Kolkata",
        created_by=current_user.get("sub"),
        created_at=now,
        updated_at=now,
    )
    db.add(campaign)
    db.commit()
    return _campaign_dict(campaign)


@router.get("/{campaign_id}")
def get_campaign(
    campaign_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    campaign = _get_campaign(db, campaign_id)
    return {**_campaign_dict(campaign), "stats": campaign_funnel(db, campaign_id)}


@router.patch("/{campaign_id}")
def update_campaign(
    campaign_id: str,
    payload: CampaignUpdatePayload,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    campaign = _get_campaign(db, campaign_id)
    if campaign.status not in EDITABLE_STATUSES:
        raise HTTPException(status_code=409, detail="Only DRAFT campaigns can be edited.")

    if payload.name is not None:
        campaign.name = payload.name.strip()
    if payload.category is not None:
        if payload.category not in CATEGORIES:
            raise HTTPException(status_code=400, detail="Unknown campaign category.")
        campaign.category = payload.category
    if payload.title is not None:
        campaign.title = payload.title.strip()
    if payload.body is not None:
        campaign.body = payload.body.strip()
    if payload.image_url is not None:
        campaign.image_url = payload.image_url.strip() or None
    if payload.link_url is not None:
        campaign.link_url = payload.link_url.strip() or None
    if payload.surface is not None:
        surface = payload.surface.upper()
        if surface not in SURFACES:
            raise HTTPException(status_code=400, detail="Unknown campaign surface.")
        campaign.surface = surface
        campaign.channels_json = json.dumps(
            ["banner"] if surface == "BANNER" else ["inapp", "push"]
        )
    if payload.dismiss_policy is not None:
        dp = payload.dismiss_policy.upper()
        if dp not in DISMISS_POLICIES:
            raise HTTPException(status_code=400, detail="Unknown dismiss policy.")
        campaign.dismiss_policy = dp
    if payload.action_type is not None:
        at = payload.action_type.upper()
        if at not in ACTION_TYPES:
            raise HTTPException(status_code=400, detail="Unknown action type.")
        campaign.action_type = at
    if payload.banner_priority is not None:
        campaign.banner_priority = payload.banner_priority
    if payload.banner_ends_at is not None:
        campaign.banner_ends_at = payload.banner_ends_at.strip() or None
    if payload.audience is not None:
        campaign.audience_json = json.dumps(normalize_spec(payload.audience))
        campaign.audience_count = None
    if payload.schedule_at is not None:
        campaign.schedule_at = next_sendable_instant(payload.schedule_at)

    campaign.updated_at = get_iso_now()
    db.commit()
    return _campaign_dict(campaign)


@router.delete("/{campaign_id}")
def delete_campaign(
    campaign_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    campaign = _get_campaign(db, campaign_id)
    if campaign.status not in ("DRAFT", "CANCELLED"):
        raise HTTPException(status_code=409, detail="Only draft or cancelled campaigns can be deleted.")
    surface = (getattr(campaign, "surface", None) or "STANDARD").upper()
    db.delete(campaign)
    db.commit()
    if surface in ("BANNER", "BOTH"):
        invalidate_banner_cache()
    return {"status": "deleted", "id": campaign_id}


# ---- Audience --------------------------------------------------------------

@router.post("/{campaign_id}/preview-audience")
def preview_audience(
    campaign_id: str,
    payload: AudiencePreviewPayload,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    campaign = _get_campaign(db, campaign_id)
    spec = payload.audience if payload.audience is not None else json.loads(campaign.audience_json or "{}")
    resolved = resolve_audience(db, spec, campaign.institute_id)
    return {
        "count": resolved["count"],
        "with_push": resolved["with_push"],
        "in_app_only": resolved["in_app_only"],
        "by_role": resolved["by_role"],
        "sample": resolved["sample"],
        "spec": resolved["spec"],
    }


@router.post("/{campaign_id}/test-send")
def test_send(
    campaign_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    """Send a single copy to the requesting admin, through the real channels."""
    campaign = _get_campaign(db, campaign_id)
    _validate_content(campaign.category, campaign.title, campaign.body, campaign.link_url)
    user_id = current_user.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid authentication token.")
    notif_id = send_notification(
        db,
        user_id,
        f"CAMPAIGN_TEST_{campaign.category}",
        f"[Test] {campaign.title}",
        campaign.body,
        campaign.link_url,
        image=campaign.image_url,
    )
    db.commit()
    return {"status": "sent", "notification_id": notif_id}


# ---- Lifecycle -------------------------------------------------------------

def _freeze_and_schedule(
    db: Session,
    campaign: NotificationCampaign,
    requested_at: Optional[str],
    approver_id: Optional[str],
) -> NotificationCampaign:
    _validate_content(campaign.category, campaign.title, campaign.body, campaign.link_url)

    audience = json.loads(campaign.audience_json or "{}")
    resolved = resolve_audience(db, audience, campaign.institute_id)
    if resolved["count"] == 0:
        raise HTTPException(status_code=400, detail="The audience is empty. Adjust the segment and preview again.")

    surface = (getattr(campaign, "surface", None) or "STANDARD").upper()
    dismiss_policy = (getattr(campaign, "dismiss_policy", None) or "PERMANENT").upper()
    if surface in ("BANNER", "BOTH") and dismiss_policy == "PER_SESSION" and not (campaign.banner_ends_at or "").strip():
        raise HTTPException(
            status_code=400,
            detail="Per-session banners require an expiry date so they cannot run indefinitely.",
        )
    if requested_at:
        schedule_at = requested_at if surface != "STANDARD" else next_sendable_instant(requested_at)
    else:
        schedule_at = (
            get_iso_now() if surface != "STANDARD" else next_sendable_instant(get_iso_now())
        )

    freeze_audience(db, campaign, audience)
    now = get_iso_now()
    campaign.status = "SCHEDULED"
    campaign.schedule_at = schedule_at
    campaign.approved_by = approver_id
    campaign.approved_at = now
    campaign.updated_at = now
    campaign.locked_by = None
    campaign.locked_until = None
    db.commit()
    if surface in ("BANNER", "BOTH"):
        invalidate_banner_cache()
    campaign_worker.wake_up()
    return campaign


@router.post("/{campaign_id}/schedule")
def schedule_campaign(
    campaign_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    campaign = _get_campaign(db, campaign_id)
    if campaign.status not in ("DRAFT", "SCHEDULED"):
        raise HTTPException(status_code=409, detail="Only draft or scheduled campaigns can be scheduled.")
    _freeze_and_schedule(db, campaign, campaign.schedule_at, current_user.get("sub"))
    return _campaign_dict(campaign)


@router.post("/{campaign_id}/send-now")
def send_now(
    campaign_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    campaign = _get_campaign(db, campaign_id)
    if campaign.status not in ("DRAFT", "SCHEDULED"):
        raise HTTPException(status_code=409, detail="Only draft or scheduled campaigns can be sent.")
    _freeze_and_schedule(db, campaign, get_iso_now(), current_user.get("sub"))
    return _campaign_dict(campaign)


@router.post("/{campaign_id}/pause")
def pause_campaign(
    campaign_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    campaign = _get_campaign(db, campaign_id)
    if campaign.status not in ("SENDING", "SCHEDULED"):
        raise HTTPException(status_code=409, detail="Only sending or scheduled campaigns can be paused.")
    campaign.status = "PAUSED"
    campaign.locked_until = None
    campaign.updated_at = get_iso_now()
    db.commit()
    if (getattr(campaign, "surface", None) or "STANDARD").upper() in ("BANNER", "BOTH"):
        invalidate_banner_cache()
    return _campaign_dict(campaign)


@router.post("/{campaign_id}/resume")
def resume_campaign(
    campaign_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    campaign = _get_campaign(db, campaign_id)
    if campaign.status != "PAUSED":
        raise HTTPException(status_code=409, detail="Only paused campaigns can be resumed.")
    surface = (getattr(campaign, "surface", None) or "STANDARD").upper()
    campaign.status = "SCHEDULED"
    campaign.schedule_at = (
        get_iso_now() if surface != "STANDARD" else next_sendable_instant(get_iso_now())
    )
    campaign.updated_at = get_iso_now()
    db.commit()
    campaign_worker.wake_up()
    return _campaign_dict(campaign)


@router.post("/{campaign_id}/cancel")
def cancel_campaign(
    campaign_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    campaign = _get_campaign(db, campaign_id)
    surface = (getattr(campaign, "surface", None) or "STANDARD").upper()
    allow_early_end = campaign.status == "SENT" and surface in ("BANNER", "BOTH")
    if campaign.status not in CANCELLABLE_STATUSES and not allow_early_end:
        raise HTTPException(status_code=409, detail="This campaign can no longer be cancelled.")
    now = get_iso_now()
    if allow_early_end:
        campaign.banner_ends_at = now
    campaign.status = "CANCELLED"
    campaign.locked_until = None
    campaign.updated_at = now
    db.commit()
    if surface in ("BANNER", "BOTH"):
        invalidate_banner_cache()
    return _campaign_dict(campaign)


# ---- Ledger + reporting ----------------------------------------------------

@router.get("/{campaign_id}/recipients")
def list_recipients(
    campaign_id: str,
    status_filter: Optional[str] = Query(None, alias="status"),
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    _get_campaign(db, campaign_id)
    stmt = select(CampaignRecipient).where(CampaignRecipient.campaign_id == campaign_id)
    if status_filter:
        stmt = stmt.where(CampaignRecipient.status == status_filter)
    total = db.scalar(select(func.count(CampaignRecipient.id)).where(CampaignRecipient.campaign_id == campaign_id)) or 0
    rows = db.scalars(
        stmt.order_by(CampaignRecipient.id.asc()).offset(offset).limit(limit)
    ).all()

    user_ids = [r.user_id for r in rows]
    users = {
        u.id: u for u in db.scalars(select(User).where(User.id.in_(user_ids))).all()
    } if user_ids else {}

    return {
        "total": total,
        "recipients": [
            {
                "user_id": r.user_id,
                "name": (users[r.user_id].full_name if r.user_id in users else None) or r.user_id,
                "email": users[r.user_id].email if r.user_id in users else None,
                "role": users[r.user_id].role if r.user_id in users else None,
                "status": r.status,
                "push_status": r.push_status,
                "skip_reason": r.skip_reason,
                "sent_at": r.sent_at,
                "notification_id": r.notification_id,
                "banner_seen_at": r.banner_seen_at,
                "banner_clicked_at": r.banner_clicked_at,
                "banner_completed_at": r.banner_completed_at,
                "banner_dismissed_at": r.banner_dismissed_at,
                "last_dismissed_at": r.last_dismissed_at,
                "dismiss_count": int(r.dismiss_count or 0),
            }
            for r in rows
        ],
    }


@router.get("/{campaign_id}/stats")
def get_stats(
    campaign_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    _get_campaign(db, campaign_id)
    return campaign_funnel(db, campaign_id)
