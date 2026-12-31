"""Institute Settings API (`/api/institute-settings/*`)."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.app.db.session import get_db
from backend.app.services.auth import get_current_user
from backend.app.services.institute_settings_service import (
    build_effective_capabilities,
    get_institute_settings,
    get_institute_settings_response,
    reset_institute_settings,
    resolve_institute_id_for_user,
    update_institute_settings,
)

router = APIRouter(prefix="/api/institute-settings", tags=["Institute Settings"])


class InstituteSettingsPatchRequest(BaseModel):
    settings: Dict[str, Any]


class InstituteSettingsResetRequest(BaseModel):
    keys: Optional[List[str]] = None


def _assert_settings_manager(current_user: Dict[str, Any], institute_id: str) -> None:
    role = current_user.get("role")
    if role == "ROOT_ADMIN":
        return
    if role == "INSTITUTE_DIRECTOR" and current_user.get("institute_id") == institute_id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only Root Admin or this institute's Director can manage institute settings.",
    )


@router.get("/effective")
def get_my_effective_settings(
    institute_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    role = current_user.get("role")
    if role == "ROOT_ADMIN" and institute_id:
        target_inst_id = institute_id
    else:
        target_inst_id = resolve_institute_id_for_user(db, current_user)

    cfg = get_institute_settings(target_inst_id, db=db)
    return {
        "institute_id": target_inst_id,
        "settings": build_effective_capabilities(cfg, target_inst_id),
    }


@router.get("/{institute_id}")
def read_institute_settings(
    institute_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _assert_settings_manager(current_user, institute_id)
    return get_institute_settings_response(db, institute_id)


@router.patch("/{institute_id}")
def patch_institute_settings(
    institute_id: str,
    req: InstituteSettingsPatchRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _assert_settings_manager(current_user, institute_id)
    return update_institute_settings(db, institute_id, req.settings, current_user)


@router.post("/{institute_id}/reset")
def reset_institute_settings_route(
    institute_id: str,
    req: InstituteSettingsResetRequest = InstituteSettingsResetRequest(),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _assert_settings_manager(current_user, institute_id)
    return reset_institute_settings(db, institute_id, req.keys, current_user)
