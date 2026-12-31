"""Parent portal authentication (zero-OTP, phone + child roll number).

Kept as its own router module mounted under /api/auth so the main auth router
stays focused on staff/student credentials.
"""

import uuid
from datetime import timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.db.base import get_iso_now
from backend.app.db.models import Batch, Branch, ParentStudent, Student, User
from backend.app.db.session import get_db
from backend.app.services.auth import (
    BoundedTTLCache,
    create_access_token,
    decode_access_token,
)
from backend.app.services.session_service import create_user_session
from backend.app.utils.phone import normalize_phone_number

router = APIRouter(prefix="/api/auth", tags=["Parent Portal Auth"])

_parent_lookup_rate_cache = BoundedTTLCache(maxsize=4096, ttl=900.0)
_PARENT_LOOKUP_MAX_ATTEMPTS = 5
_PARENT_CONFIRM_TOKEN_MINUTES = 5


class ParentLookupRequest(BaseModel):
    roll_number: str
    phone_number: str


class ParentConfirmRequest(BaseModel):
    confirm_token: str


def _parent_no_match() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="No student found matching this Roll Number and Mobile Number. Please check with your branch.",
    )


def _resolve_branch_institute(db: Session, batch_id: Optional[str]):
    if not batch_id:
        return None, None
    batch = db.scalar(select(Batch).where(Batch.id == batch_id))
    if not batch:
        return None, None
    branch = db.scalar(select(Branch).where(Branch.id == batch.branch_id)) if batch.branch_id else None
    return (branch.id if branch else batch.branch_id), (branch.institute_id if branch else None)


def _student_card(db: Session, student: Student) -> Dict[str, Any]:
    batch = db.scalar(select(Batch).where(Batch.id == student.batch_id)) if student.batch_id else None
    branch = db.scalar(select(Branch).where(Branch.id == batch.branch_id)) if batch and batch.branch_id else None
    student_user = (
        db.scalar(select(User).where(User.id == student.user_id)) if student.user_id else None
    )
    return {
        "student_id": student.id,
        "full_name": student.full_name,
        "roll_number": student.roll_number,
        "batch_id": student.batch_id,
        "batch_name": batch.name if batch else None,
        "branch_id": branch.id if branch else (batch.branch_id if batch else None),
        "branch_name": branch.name if branch else None,
        "avatar_url": student_user.google_picture if student_user else None,
    }


@router.post("/parent-lookup")
def parent_lookup(req: ParentLookupRequest, request: Request, db: Session = Depends(get_db)):
    """Resolve a student by roll number + registered guardian mobile.

    Returns a short-lived signed confirmation token plus the matched child (and
    any siblings sharing the same mobile number) for the parent to verify.
    """
    clean_roll = (req.roll_number or "").strip().upper()
    phone = normalize_phone_number(req.phone_number)
    client_ip = (
        request.headers.get("cf-connecting-ip", "").strip()
        or request.headers.get("x-real-ip", "").strip()
        or (request.client.host if request and request.client else "unknown")
    ) if request else "unknown"

    if not clean_roll or not phone:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Please enter your child's roll number and a valid 10-digit mobile number.",
        )

    rl_key = f"parent:{client_ip}:{clean_roll}"
    if (_parent_lookup_rate_cache.get(rl_key) or 0) >= _PARENT_LOOKUP_MAX_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts. Please wait 15 minutes before trying again.",
        )

    student = db.scalar(select(Student).where(func.upper(Student.roll_number) == clean_roll).limit(1))
    _, institute_id = _resolve_branch_institute(db, student.batch_id) if student else (None, None)
    if institute_id:
        from backend.app.services.institute_settings_service import get_institute_settings

        if not get_institute_settings(institute_id, db=db).parent_portal_enabled:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="The Parent Portal is currently disabled for your institute.",
            )
    matched = bool(student and (student.parent_phone or "") == phone and institute_id)

    if not matched:
        _parent_lookup_rate_cache.set(rl_key, (_parent_lookup_rate_cache.get(rl_key) or 0) + 1)
        raise _parent_no_match()

    # Siblings: same guardian mobile inside the same institute.
    siblings = db.scalars(select(Student).where(Student.parent_phone == phone)).all()
    linked_ids: List[str] = []
    linked_cards: List[Dict[str, Any]] = []
    for candidate in siblings:
        _, cand_inst = _resolve_branch_institute(db, candidate.batch_id)
        if cand_inst == institute_id and candidate.id not in linked_ids:
            linked_ids.append(candidate.id)
            linked_cards.append(_student_card(db, candidate))

    if student.id not in linked_ids:
        linked_ids.insert(0, student.id)
        linked_cards.insert(0, _student_card(db, student))

    confirm_token = create_access_token(
        {
            "purpose": "parent_confirm",
            "institute_id": institute_id,
            "phone_number": phone,
            "primary_student_id": student.id,
            "student_ids": linked_ids,
        },
        expires_delta=timedelta(minutes=_PARENT_CONFIRM_TOKEN_MINUTES),
    )

    return {
        "confirm_token": confirm_token,
        "primary_student": _student_card(db, student),
        "linked_students": linked_cards,
    }


@router.post("/parent-confirm")
def parent_confirm(req: ParentConfirmRequest, request: Request, db: Session = Depends(get_db)):
    """Confirm the matched child and mint a 90-day read-only PARENT session."""
    payload = decode_access_token(req.confirm_token)
    if payload.get("purpose") != "parent_confirm":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid parent confirmation token.")

    institute_id = payload.get("institute_id")
    phone = normalize_phone_number(payload.get("phone_number")) if payload.get("phone_number") else None
    claimed_ids = payload.get("student_ids") or []
    primary_id = payload.get("primary_student_id")

    if not institute_id or not phone or not claimed_ids:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid parent confirmation token.")

    from backend.app.services.institute_settings_service import get_institute_settings

    if not get_institute_settings(institute_id, db=db).parent_portal_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The Parent Portal is currently disabled for your institute.",
        )

    # Re-verify server-side: never trust the token's student list blindly.
    students = db.scalars(
        select(Student).where(Student.id.in_(claimed_ids), Student.parent_phone == phone)
    ).all()
    verified: List[Student] = []
    for st in students:
        _, st_inst = _resolve_branch_institute(db, st.batch_id)
        if st_inst == institute_id:
            verified.append(st)

    primary = next((s for s in verified if s.id == primary_id), verified[0] if verified else None)
    if not primary:
        raise _parent_no_match()

    # Upsert the parent user keyed by (institute, phone).
    parent_user = db.scalar(
        select(User)
        .where(
            User.role == "PARENT",
            User.institute_id == institute_id,
            User.phone_number == phone,
        )
        .limit(1)
    )
    now = get_iso_now()
    if not parent_user:
        parent_user = User(
            id=f"usr_{uuid.uuid4().hex[:12]}",
            institute_id=institute_id,
            branch_id=None,
            email=None,
            role="PARENT",
            password_hash=None,
            phone_number=phone,
            full_name=f"Parent of {primary.full_name}",
            is_active=1,
            has_changed_password=1,
            token_version=1,
            created_at=now,
        )
        db.add(parent_user)
        db.flush()
    else:
        parent_user.is_active = 1
        parent_user.phone_number = phone

    existing_links = db.scalars(
        select(ParentStudent).where(ParentStudent.parent_user_id == parent_user.id)
    ).all()
    link_by_student = {link.student_id: link for link in existing_links}
    for st in verified:
        link = link_by_student.get(st.id)
        if link:
            link.is_active = 1
            link.institute_id = institute_id
        else:
            db.add(
                ParentStudent(
                    id=f"ps_{uuid.uuid4().hex[:12]}",
                    parent_user_id=parent_user.id,
                    student_id=st.id,
                    institute_id=institute_id,
                    is_active=1,
                    created_at=now,
                )
            )
    # A stale phone number must lose access to children it no longer covers.
    verified_ids = {st.id for st in verified}
    for link in existing_links:
        if link.student_id not in verified_ids:
            link.is_active = 0

    sess_row = create_user_session(
        db=db,
        user=parent_user,
        auth_method="PARENT_LINK",
        request=request,
        expires_minutes=settings.PARENT_ACCESS_TOKEN_EXPIRE_MINUTES,
    )
    db.commit()

    token_payload = {
        "sub": parent_user.id,
        "role": "PARENT",
        "email": parent_user.email,
        "full_name": parent_user.full_name,
        "institute_id": parent_user.institute_id,
        "branch_id": parent_user.branch_id,
        "phone_number": phone,
        "has_changed_password": 1,
        "token_version": getattr(parent_user, "token_version", 1) or 1,
        "sid": sess_row.id,
    }
    token = create_access_token(
        token_payload,
        expires_delta=timedelta(minutes=settings.PARENT_ACCESS_TOKEN_EXPIRE_MINUTES),
    )

    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": parent_user.id,
            "role": "PARENT",
            "email": parent_user.email,
            "full_name": parent_user.full_name,
            "institute_id": parent_user.institute_id,
            "branch_id": None,
            "phone_number": phone,
            "linked_student_ids": sorted(verified_ids),
        },
    }
