"""App-open banner API.

The banner queue is a read-only projection over state checks, campaign
recipients and allowlisted notifications. Dismissal persists only for
campaign/notification banners; state banners reappear on the next app launch
because they describe an outstanding action.
"""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.app.db.session import get_db
from backend.app.services.auth import get_current_user
from backend.app.services.banner_service import dismiss_banner, list_banners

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
