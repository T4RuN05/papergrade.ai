"""Campaign-driven app-open banner API.

Serves active BANNER/BOTH campaign cards for the authenticated user and records
atomic server-side telemetry for impressions (`seen`), CTA clicks (`click`),
and dismissals/snoozes (`dismiss`).
"""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.app.db.session import get_db
from backend.app.services.auth import get_current_user
from backend.app.services.banner_service import (
    dismiss_banner,
    list_banners,
    record_banner_click,
    record_banner_seen,
)

router = APIRouter(prefix="/api/banners", tags=["App Banners"])


@router.get("")
def get_banners(
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_id = current_user.get("sub") or current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return {"banners": list_banners(db, user_id)}


@router.post("/{banner_id}/seen")
def mark_seen(
    banner_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_id = current_user.get("sub") or current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return record_banner_seen(db, user_id, banner_id)


@router.post("/{banner_id}/click")
def mark_click(
    banner_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_id = current_user.get("sub") or current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return record_banner_click(db, user_id, banner_id)


@router.post("/{banner_id}/dismiss")
def dismiss(
    banner_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_id = current_user.get("sub") or current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return dismiss_banner(db, user_id, banner_id)
