"""Time-limited QR / invite-link student self-onboarding router.

Supports both zero-prep classroom demos and rapid cohort onboarding:
  - Staff creates, inspects, extends, and revokes batch-scoped invite links.
  - Students scan the QR (/join/{token}), enter Full Name + Password + Confirm Password,
    and are atomically registered, assigned a collision-free sequential roll number,
    claimed, and issued a 14-day session JWT.

Concurrency invariant:
  POST /api/auth/invite/{token}/register NEVER holds a DB connection across bcrypt hashing.
  Phase 1 performs a short read-only check, Phase 2 hashes under the shared bcrypt semaphore,
  and Phase 3 runs a <5 ms atomic write transaction (capacity check + roll allocation +
  SAVEPOINT-protected User/Student inserts + notification backfill + session creation).
"""

import asyncio
import json
import logging
import re
import secrets
import uuid
import weakref
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.chat.guardrails import SlidingWindowRateLimiter
from backend.app.config import settings
from backend.app.db.base import get_iso_now
from backend.app.db.models import (
    AuditLog,
    Batch,
    BatchInviteLink,
    Branch,
    Exam,
    ExamBatch,
    Institute,
    Student,
    SubmissionWindow,
    User,
)
from backend.app.db.session import get_db, get_session
from backend.app.routers.auth import LoginResponse
from backend.app.routers.tenancy import (
    _verify_batch_access,
    allocate_next_roll_numbers,
    generate_unique_student_id_num,
)
from backend.app.services.auth import (
    create_access_token,
    hash_password,
    require_branch_manager,
    verify_password,
)
from backend.app.services.authorization import parse_iso_utc
from backend.app.services.notification_service import send_notification
from backend.app.services.portal_cache import PortalStateEpochManager
from backend.app.services.session_service import create_user_session, extract_client_ip

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Batch Invite Onboarding"])

MIN_EXPIRY_MINUTES = 5
MAX_EXPIRY_MINUTES = 1440  # Hard 24-hour cap so links never linger open indefinitely.
DEFAULT_EXPIRY_MINUTES = 30
MAX_USES_CAP = 500
IDEMPOTENCY_REPLAY_WINDOW_SECONDS = 180
MIN_PASSWORD_LENGTH = 8

# Shared-NAT classroom Wi-Fi safe limits:
# - Tight cap on invalid/guessed tokens to stop enumeration bots.
# - Generous burst cap on valid-token registrations so 40-80 students behind one IP succeed.
_invalid_token_limiter = SlidingWindowRateLimiter(window_seconds=300)
_register_burst_limiter = SlidingWindowRateLimiter(window_seconds=300)
MAX_INVALID_PROBES_PER_5M = 20
MAX_VALID_REG_PER_5M = 150

# Per-event-loop bcrypt semaphore (3 concurrent slots on 2 vCPUs).
# Bound lazily per running loop so tests or loop restarts never deadlock across loops.
_bcrypt_semaphores: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = (
    weakref.WeakKeyDictionary()
)


def _get_bcrypt_semaphore() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    sem = _bcrypt_semaphores.get(loop)
    if sem is None:
        sem = asyncio.Semaphore(3)
        _bcrypt_semaphores[loop] = sem
    return sem


class CreateBatchInviteRequest(BaseModel):
    expires_in_minutes: int = Field(DEFAULT_EXPIRY_MINUTES, ge=MIN_EXPIRY_MINUTES, le=MAX_EXPIRY_MINUTES)
    max_uses: Optional[int] = Field(None, ge=1, le=MAX_USES_CAP)
    label: Optional[str] = Field(None, max_length=100)
    replace_existing: bool = True


class UpdateBatchInviteRequest(BaseModel):
    extend_minutes: Optional[int] = Field(None, ge=MIN_EXPIRY_MINUTES, le=MAX_EXPIRY_MINUTES)
    max_uses: Optional[int] = Field(None, ge=1, le=MAX_USES_CAP)
    clear_max_uses: bool = False


class InviteRegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=120)
    password: str = Field(..., min_length=1, max_length=128)
    confirm_password: str = Field(..., min_length=1, max_length=128)
    idempotency_key: Optional[str] = Field(None, max_length=128)


class _IdempotentReplayNeeded(Exception):
    """Signals Phase 3 detected a committed registration for the same idempotency key."""


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_full_name(raw: str) -> str:
    cleaned = re.sub(r"\s+", " ", (raw or "").strip())
    if len(cleaned) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please enter your full name (at least 2 characters).",
        )
    if len(cleaned) > 100:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Full name must be 100 characters or fewer.",
        )
    return cleaned


def _normalize_idempotency_key(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    if len(cleaned) < 8 or len(cleaned) > 128 or not re.match(r"^[A-Za-z0-9._:-]+$", cleaned):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid registration idempotency key.",
        )
    return cleaned


def _build_join_url(token: str) -> str:
    base_url = (settings.FRONTEND_URL or "https://www.papergradeai.in").rstrip("/")
    return f"{base_url}/join/{token}"


def _parse_allowed_batch_ids(raw_bids: Optional[str]) -> Set[str]:
    if not raw_bids:
        return set()
    s = str(raw_bids).strip()
    if not s:
        return set()
    try:
        parsed = json.loads(s)
        if isinstance(parsed, list):
            return {str(b).strip().strip("'\"") for b in parsed if str(b).strip()}
    except Exception:
        pass
    cleaned = s.strip("{}[]()").replace("'", "").replace('"', "")
    return {b.strip() for b in cleaned.split(",") if b.strip()}


def _is_exam_visible_to_batch(exam: Exam, batch_id: str, exam_batch_ids: Set[str]) -> bool:
    scope = (exam.batch_scope or "ALL").upper()
    if scope in ("ALL", ""):
        return True
    allowed = _parse_allowed_batch_ids(exam.batch_ids)
    if not allowed:
        allowed = exam_batch_ids
    return batch_id in allowed


def _format_invite_dict(
    invite: BatchInviteLink,
    *,
    institute_name: str = "",
    branch_name: str = "",
    batch_name: str = "",
    now_dt: Optional[datetime] = None,
) -> Dict[str, Any]:
    ref_now = now_dt or _now_utc()
    exp_dt = parse_iso_utc(invite.expires_at)
    is_expired = exp_dt is None or ref_now >= exp_dt
    is_full = invite.max_uses is not None and invite.use_count >= invite.max_uses
    is_active = (invite.is_revoked == 0) and (not is_expired) and (not is_full)
    remaining_slots = (
        max(0, invite.max_uses - invite.use_count)
        if invite.max_uses is not None
        else None
    )
    return {
        "id": invite.id,
        "token": invite.token,
        "join_url": _build_join_url(invite.token),
        "institute_id": invite.institute_id,
        "institute_name": institute_name,
        "branch_id": invite.branch_id,
        "branch_name": branch_name,
        "batch_id": invite.batch_id,
        "batch_name": batch_name,
        "label": invite.label,
        "expires_at": invite.expires_at,
        "max_uses": invite.max_uses,
        "use_count": invite.use_count,
        "remaining_slots": remaining_slots,
        "is_revoked": bool(invite.is_revoked),
        "is_expired": is_expired,
        "is_full": is_full,
        "is_active": is_active,
        "revoked_at": invite.revoked_at,
        "created_at": invite.created_at,
        "updated_at": invite.updated_at,
    }


def _load_batch_context(db: Session, batch_id: str) -> Tuple[Batch, Branch, Institute]:
    batch = db.scalar(select(Batch).where(Batch.id == batch_id))
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found.")
    if not batch.branch_id:
        raise HTTPException(status_code=400, detail="Batch is not linked to a branch.")
    branch = db.scalar(select(Branch).where(Branch.id == batch.branch_id))
    if not branch:
        raise HTTPException(status_code=404, detail="Branch not found.")
    inst = db.scalar(select(Institute).where(Institute.id == branch.institute_id))
    if not inst or (getattr(inst, "is_deleted", 0) == 1):
        raise HTTPException(status_code=404, detail="Institute not found or deleted.")
    return batch, branch, inst


def _seed_branch_roll_sequence(db: Session, branch_id: str, inst_code: str, branch_code: str) -> None:
    """Pre-seed last_roll_sequence once under lock so classroom bursts start on the fast path."""
    branch = db.scalar(select(Branch).where(Branch.id == branch_id).with_for_update())
    if not branch or (branch.last_roll_sequence or 0) > 0:
        return
    prefix = f"{inst_code.strip().upper()}-{branch_code.strip().upper()}-"
    existing_rolls = db.scalars(
        select(Student.roll_number).where(Student.roll_number.like(f"{prefix}%"))
    ).all()
    current_seq = 0
    for r in existing_rolls:
        try:
            num = int(str(r).split("-")[-1])
            if num > current_seq:
                current_seq = num
        except ValueError:
            continue
    if current_seq > 0:
        branch.last_roll_sequence = current_seq
        db.flush()


def _advance_branch_sequence_past_existing(
    db: Session, branch_id: str, inst_code: str, branch_code: str
) -> None:
    """Advance last_roll_sequence above any pre-existing legacy roll numbers after a collision."""
    branch = db.scalar(select(Branch).where(Branch.id == branch_id).with_for_update())
    if not branch:
        return
    prefix = f"{inst_code.strip().upper()}-{branch_code.strip().upper()}-"
    existing_rolls = db.scalars(
        select(Student.roll_number).where(Student.roll_number.like(f"{prefix}%"))
    ).all()
    max_seq = branch.last_roll_sequence or 0
    for r in existing_rolls:
        try:
            num = int(str(r).split("-")[-1])
            if num > max_seq:
                max_seq = num
        except ValueError:
            continue
    if max_seq > (branch.last_roll_sequence or 0):
        branch.last_roll_sequence = max_seq
        db.flush()


def _build_student_login_response(
    *,
    db: Session,
    user: User,
    student: Student,
    institute_id: str,
    institute_name: str,
    branch_id: str,
    branch_name: str,
    batch_id: str,
    batch_name: str,
    request: Request,
    auth_method: str = "QR_ONBOARDING",
) -> LoginResponse:
    sess_row = create_user_session(
        db=db,
        user=user,
        auth_method=auth_method,
        request=request,
    )
    db.commit()

    token_payload = {
        "sub": user.id,
        "role": "STUDENT",
        "email": user.email,
        "full_name": student.full_name,
        "institute_id": institute_id,
        "branch_id": branch_id,
        "student_id": student.id,
        "roll_number": student.roll_number,
        "has_changed_password": 1,
        "token_version": getattr(user, "token_version", 1) or 1,
        "sid": sess_row.id,
    }
    token = create_access_token(token_payload)
    return LoginResponse(
        access_token=token,
        user={
            "id": user.id,
            "role": "STUDENT",
            "email": user.email,
            "full_name": student.full_name,
            "institute_id": institute_id,
            "institute_name": institute_name,
            "branch_id": branch_id,
            "branch_name": branch_name,
            "batch_id": batch_id,
            "batch_name": batch_name,
            "student_id": student.id,
            "roll_number": student.roll_number,
        },
    )


def _check_invalid_probe_limit(client_ip: str) -> None:
    allowed, retry_after = _invalid_token_limiter.check_and_record(
        client_ip, max_requests=MAX_INVALID_PROBES_PER_5M
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many invalid invitation attempts. Please wait {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )


def _raise_for_inactive_invite(reason: str) -> None:
    if reason == "REVOKED":
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This invitation link has been closed by the instructor.",
        )
    if reason == "EXPIRED":
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This invitation link has expired. Please ask your instructor for a fresh QR code.",
        )
    if reason == "CAPACITY_REACHED":
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This invitation link has reached its maximum student limit.",
        )
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Invitation link is invalid or no longer available.",
    )


# ---------------------------------------------------------------------------
# Staff Management Endpoints (require_branch_manager + branch scoping)
# ---------------------------------------------------------------------------

@router.post("/api/tenancy/batches/{batch_id}/invites")
def create_batch_invite(
    batch_id: str,
    req: CreateBatchInviteRequest,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db),
):
    batch, branch, inst = _load_batch_context(db, batch_id)
    if not _verify_batch_access(db, current_user, batch):
        raise HTTPException(status_code=403, detail="Forbidden: batch belongs to another branch/institute.")
    from backend.app.services.institute_settings_service import get_institute_settings

    if not get_institute_settings(inst.id, db=db).qr_onboarding_enabled:
        raise HTTPException(
            status_code=403,
            detail="QR student onboarding is disabled for this institute.",
        )

    now_dt = _now_utc()
    now_iso = now_dt.isoformat()
    expires_iso = (now_dt + timedelta(minutes=req.expires_in_minutes)).isoformat()
    caller_id = current_user.get("sub")

    if req.replace_existing:
        db.execute(
            update(BatchInviteLink)
            .where(BatchInviteLink.batch_id == batch_id, BatchInviteLink.is_revoked == 0)
            .values(
                is_revoked=1,
                revoked_at=now_iso,
                revoked_by=caller_id,
                updated_at=now_iso,
            )
        )

    _seed_branch_roll_sequence(db, branch.id, inst.code or "INST", branch.code or "BR")

    clean_label = re.sub(r"\s+", " ", req.label.strip()) if req.label and req.label.strip() else None
    invite = BatchInviteLink(
        id=f"inv_{uuid.uuid4().hex[:12]}",
        token=secrets.token_urlsafe(24),
        institute_id=inst.id,
        branch_id=branch.id,
        batch_id=batch.id,
        created_by=caller_id,
        label=clean_label,
        expires_at=expires_iso,
        max_uses=req.max_uses,
        use_count=0,
        is_revoked=0,
        created_at=now_iso,
        updated_at=now_iso,
    )
    db.add(invite)
    db.add(
        AuditLog(
            id=f"aud_{uuid.uuid4().hex[:12]}",
            user_id=caller_id,
            action="CREATE_BATCH_INVITE",
            resource_type="BATCH_INVITE",
            resource_id=invite.id,
            details_json=json.dumps(
                {
                    "batch_id": batch.id,
                    "branch_id": branch.id,
                    "institute_id": inst.id,
                    "expires_in_minutes": req.expires_in_minutes,
                    "expires_at": expires_iso,
                    "max_uses": req.max_uses,
                    "label": clean_label,
                    "replace_existing": req.replace_existing,
                }
            ),
            created_at=now_iso,
        )
    )
    db.commit()
    db.refresh(invite)

    return _format_invite_dict(
        invite,
        institute_name=inst.name,
        branch_name=branch.name,
        batch_name=batch.name,
        now_dt=now_dt,
    )


@router.get("/api/tenancy/batches/{batch_id}/invites/active")
def get_active_batch_invite(
    batch_id: str,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db),
):
    batch, branch, inst = _load_batch_context(db, batch_id)
    if not _verify_batch_access(db, current_user, batch):
        raise HTTPException(status_code=403, detail="Forbidden: batch belongs to another branch/institute.")

    now_dt = _now_utc()
    candidates = db.scalars(
        select(BatchInviteLink)
        .where(
            BatchInviteLink.batch_id == batch_id,
            BatchInviteLink.is_revoked == 0,
        )
        .order_by(BatchInviteLink.created_at.desc())
        .limit(5)
    ).all()

    active_invite = None
    for cand in candidates:
        exp_dt = parse_iso_utc(cand.expires_at)
        if exp_dt is not None and now_dt < exp_dt:
            active_invite = cand
            break

    if not active_invite:
        return {"invite": None, "recent_students": []}

    recent_rows = db.scalars(
        select(Student)
        .where(Student.invite_link_id == active_invite.id)
        .order_by(Student.created_at.desc())
        .limit(15)
    ).all()

    return {
        "invite": _format_invite_dict(
            active_invite,
            institute_name=inst.name,
            branch_name=branch.name,
            batch_name=batch.name,
            now_dt=now_dt,
        ),
        "recent_students": [
            {
                "id": st.id,
                "full_name": st.full_name,
                "roll_number": st.roll_number,
                "created_at": st.created_at,
            }
            for st in recent_rows
        ],
    }


@router.patch("/api/tenancy/batches/{batch_id}/invites/{invite_id}")
def update_batch_invite(
    batch_id: str,
    invite_id: str,
    req: UpdateBatchInviteRequest,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db),
):
    batch, branch, inst = _load_batch_context(db, batch_id)
    if not _verify_batch_access(db, current_user, batch):
        raise HTTPException(status_code=403, detail="Forbidden: batch belongs to another branch/institute.")
    from backend.app.services.institute_settings_service import get_institute_settings

    if not get_institute_settings(inst.id, db=db).qr_onboarding_enabled:
        raise HTTPException(
            status_code=403,
            detail="QR student onboarding is disabled for this institute.",
        )

    invite = db.scalar(
        select(BatchInviteLink).where(
            BatchInviteLink.id == invite_id,
            BatchInviteLink.batch_id == batch_id,
        )
    )
    if not invite:
        raise HTTPException(status_code=404, detail="Invitation link not found.")
    if invite.is_revoked == 1:
        raise HTTPException(
            status_code=409,
            detail="This invitation link has been revoked and cannot be extended. Generate a new QR code instead.",
        )

    now_dt = _now_utc()
    now_iso = now_dt.isoformat()

    if req.extend_minutes is not None:
        current_exp = parse_iso_utc(invite.expires_at)
        base_dt = max(now_dt, current_exp) if current_exp else now_dt
        hard_cap = now_dt + timedelta(minutes=MAX_EXPIRY_MINUTES)
        new_exp = min(base_dt + timedelta(minutes=req.extend_minutes), hard_cap)
        invite.expires_at = new_exp.isoformat()

    if req.clear_max_uses:
        invite.max_uses = None
    elif req.max_uses is not None:
        if req.max_uses < invite.use_count:
            raise HTTPException(
                status_code=400,
                detail=f"Student limit ({req.max_uses}) cannot be lower than students already joined ({invite.use_count}).",
            )
        invite.max_uses = req.max_uses

    invite.updated_at = now_iso
    db.add(
        AuditLog(
            id=f"aud_{uuid.uuid4().hex[:12]}",
            user_id=current_user.get("sub"),
            action="UPDATE_BATCH_INVITE",
            resource_type="BATCH_INVITE",
            resource_id=invite.id,
            details_json=json.dumps(
                {
                    "batch_id": batch.id,
                    "extend_minutes": req.extend_minutes,
                    "expires_at": invite.expires_at,
                    "max_uses": invite.max_uses,
                    "clear_max_uses": req.clear_max_uses,
                }
            ),
            created_at=now_iso,
        )
    )
    db.commit()
    db.refresh(invite)

    return _format_invite_dict(
        invite,
        institute_name=inst.name,
        branch_name=branch.name,
        batch_name=batch.name,
        now_dt=now_dt,
    )


@router.post("/api/tenancy/batches/{batch_id}/invites/{invite_id}/revoke")
def revoke_batch_invite(
    batch_id: str,
    invite_id: str,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db),
):
    batch, branch, inst = _load_batch_context(db, batch_id)
    if not _verify_batch_access(db, current_user, batch):
        raise HTTPException(status_code=403, detail="Forbidden: batch belongs to another branch/institute.")

    invite = db.scalar(
        select(BatchInviteLink).where(
            BatchInviteLink.id == invite_id,
            BatchInviteLink.batch_id == batch_id,
        )
    )
    if not invite:
        raise HTTPException(status_code=404, detail="Invitation link not found.")

    now_dt = _now_utc()
    now_iso = now_dt.isoformat()
    if invite.is_revoked == 0:
        invite.is_revoked = 1
        invite.revoked_at = now_iso
        invite.revoked_by = current_user.get("sub")
        invite.updated_at = now_iso
        db.add(
            AuditLog(
                id=f"aud_{uuid.uuid4().hex[:12]}",
                user_id=current_user.get("sub"),
                action="REVOKE_BATCH_INVITE",
                resource_type="BATCH_INVITE",
                resource_id=invite.id,
                details_json=json.dumps({"batch_id": batch.id, "use_count": invite.use_count}),
                created_at=now_iso,
            )
        )
        db.commit()
        db.refresh(invite)

    return _format_invite_dict(
        invite,
        institute_name=inst.name,
        branch_name=branch.name,
        batch_name=batch.name,
        now_dt=now_dt,
    )


# ---------------------------------------------------------------------------
# Public Student Onboarding Endpoints (no auth required)
# ---------------------------------------------------------------------------

def _lookup_invite_bundle(db: Session, token: str):
    return db.execute(
        select(BatchInviteLink, Batch, Branch, Institute)
        .join(Batch, BatchInviteLink.batch_id == Batch.id)
        .join(Branch, BatchInviteLink.branch_id == Branch.id)
        .join(Institute, BatchInviteLink.institute_id == Institute.id)
        .where(BatchInviteLink.token == token)
        .limit(1)
    ).first()


@router.get("/api/auth/invite/{token}")
def get_public_invite_preview(token: str, request: Request):
    clean_token = (token or "").strip()
    client_ip = extract_client_ip(request) or "unknown"
    if len(clean_token) < 8 or len(clean_token) > 128:
        _check_invalid_probe_limit(client_ip)
        return {"valid": False, "reason": "NOT_FOUND"}

    now_dt = _now_utc()
    with get_session() as db:
        bundle = _lookup_invite_bundle(db, clean_token)
        if not bundle:
            _check_invalid_probe_limit(client_ip)
            return {"valid": False, "reason": "NOT_FOUND"}

        invite, batch, branch, inst = bundle
        if getattr(inst, "is_deleted", 0) == 1:
            _check_invalid_probe_limit(client_ip)
            return {"valid": False, "reason": "NOT_FOUND"}

        meta = {
            "institute_name": inst.name,
            "branch_name": branch.name,
            "batch_name": batch.name,
        }
        from backend.app.services.institute_settings_service import get_institute_settings

        if not get_institute_settings(inst.id, db=db).qr_onboarding_enabled:
            return {"valid": False, "reason": "REVOKED", **meta}
        if invite.is_revoked == 1:
            return {"valid": False, "reason": "REVOKED", **meta}

        exp_dt = parse_iso_utc(invite.expires_at)
        if exp_dt is None or now_dt >= exp_dt:
            return {"valid": False, "reason": "EXPIRED", **meta}

        if invite.max_uses is not None and invite.use_count >= invite.max_uses:
            return {"valid": False, "reason": "CAPACITY_REACHED", **meta}

        remaining_slots = (
            max(0, invite.max_uses - invite.use_count)
            if invite.max_uses is not None
            else None
        )
        return {
            "valid": True,
            **meta,
            "batch_id": batch.id,
            "expires_at": invite.expires_at,
            "remaining_slots": remaining_slots,
        }


def _phase1_precheck(token: str, idempotency_key: Optional[str]) -> Dict[str, Any]:
    now_dt = _now_utc()
    with get_session() as db:
        bundle = _lookup_invite_bundle(db, token)
        if not bundle:
            return {"status": "NOT_FOUND"}
        invite, batch, branch, inst = bundle
        if getattr(inst, "is_deleted", 0) == 1:
            return {"status": "NOT_FOUND"}

        if idempotency_key:
            existing_student = db.scalar(
                select(Student).where(Student.registration_idempotency_key == idempotency_key)
            )
            if existing_student and existing_student.invite_link_id == invite.id and existing_student.user_id:
                existing_user = db.scalar(select(User).where(User.id == existing_student.user_id))
                if existing_user and existing_user.password_hash:
                    return {
                        "status": "REPLAY",
                        "user_id": existing_user.id,
                        "password_hash": existing_user.password_hash,
                        "student_id": existing_student.id,
                        "student_created_at": existing_student.created_at,
                        "institute_id": inst.id,
                        "institute_name": inst.name,
                        "branch_id": branch.id,
                        "branch_name": branch.name,
                        "batch_id": batch.id,
                        "batch_name": batch.name,
                    }
            elif existing_student:
                return {"status": "IDEMPOTENCY_CONFLICT"}

        from backend.app.services.institute_settings_service import get_institute_settings

        if not get_institute_settings(inst.id, db=db).qr_onboarding_enabled:
            return {"status": "REVOKED"}
        if invite.is_revoked == 1:
            return {"status": "REVOKED"}
        exp_dt = parse_iso_utc(invite.expires_at)
        if exp_dt is None or now_dt >= exp_dt:
            return {"status": "EXPIRED"}
        if invite.max_uses is not None and invite.use_count >= invite.max_uses:
            return {"status": "CAPACITY_REACHED"}

        return {
            "status": "OK",
            "invite_id": invite.id,
            "institute_id": inst.id,
            "institute_name": inst.name,
            "institute_code": inst.code or "INST",
            "branch_id": branch.id,
            "branch_name": branch.name,
            "branch_code": branch.code or "BR",
            "batch_id": batch.id,
            "batch_name": batch.name,
            "batch_exam_id": batch.exam_id,
        }


def _issue_replay_session(
    user_id: str,
    student_id: str,
    meta: Dict[str, Any],
    request: Request,
) -> LoginResponse:
    with get_session() as db:
        user = db.scalar(select(User).where(User.id == user_id))
        student = db.scalar(select(Student).where(Student.id == student_id))
        if not user or not student:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This registration was already processed. Please sign in with your roll number.",
            )
        return _build_student_login_response(
            db=db,
            user=user,
            student=student,
            institute_id=meta["institute_id"],
            institute_name=meta["institute_name"],
            branch_id=meta["branch_id"],
            branch_name=meta["branch_name"],
            batch_id=meta["batch_id"],
            batch_name=meta["batch_name"],
            request=request,
            auth_method="QR_ONBOARDING_REPLAY",
        )


def _phase3_atomic_register(
    *,
    ctx: Dict[str, Any],
    clean_name: str,
    hashed_password: str,
    idempotency_key: Optional[str],
    request: Request,
) -> LoginResponse:
    now_dt = _now_utc()
    now_iso = now_dt.isoformat()
    invite_id = ctx["invite_id"]
    institute_id = ctx["institute_id"]
    institute_name = ctx["institute_name"]
    inst_code = ctx["institute_code"]
    branch_id = ctx["branch_id"]
    branch_name = ctx["branch_name"]
    branch_code = ctx["branch_code"]
    batch_id = ctx["batch_id"]
    batch_name = ctx["batch_name"]
    batch_exam_id = ctx["batch_exam_id"]

    with get_session() as db:
        # Double-check idempotency key before consuming an invite slot or roll number.
        if idempotency_key:
            existing = db.scalar(
                select(Student.id).where(Student.registration_idempotency_key == idempotency_key)
            )
            if existing:
                raise _IdempotentReplayNeeded()

        # Atomically check validity + capacity and increment use_count inside this transaction.
        claimed_slot = db.execute(
            update(BatchInviteLink)
            .where(
                BatchInviteLink.id == invite_id,
                BatchInviteLink.is_revoked == 0,
                BatchInviteLink.expires_at > now_iso,
                or_(
                    BatchInviteLink.max_uses.is_(None),
                    BatchInviteLink.use_count < BatchInviteLink.max_uses,
                ),
            )
            .values(
                use_count=BatchInviteLink.use_count + 1,
                updated_at=now_iso,
            )
            .returning(BatchInviteLink.id, BatchInviteLink.use_count)
        ).first()

        if claimed_slot is None:
            inv_row = db.scalar(select(BatchInviteLink).where(BatchInviteLink.id == invite_id))
            db.rollback()
            if not inv_row:
                _raise_for_inactive_invite("NOT_FOUND")
            if inv_row.is_revoked == 1:
                _raise_for_inactive_invite("REVOKED")
            exp_dt = parse_iso_utc(inv_row.expires_at)
            if exp_dt is None or now_dt >= exp_dt:
                _raise_for_inactive_invite("EXPIRED")
            _raise_for_inactive_invite("CAPACITY_REACHED")

        # Insert User + Student inside a SAVEPOINT retry loop so rare student_id_num
        # collisions or manually inserted legacy roll numbers recover cleanly.
        created_user: Optional[User] = None
        created_student: Optional[Student] = None
        last_err: Optional[Exception] = None

        for attempt in range(4):
            new_user_id = f"usr_{uuid.uuid4().hex[:12]}"
            new_student_id = f"stu_{uuid.uuid4().hex[:12]}"
            try:
                with db.begin_nested():
                    allocated = allocate_next_roll_numbers(db, branch_id, count=1)
                    clean_roll = allocated[0]
                    student_id_num = generate_unique_student_id_num(db)
                    student_email = f"student_{student_id_num}@papergrade.local"
                    if db.scalar(select(User.id).where(func.lower(User.email) == student_email)):
                        student_email = f"student_{student_id_num}_{uuid.uuid4().hex[:4]}@papergrade.local"

                    user = User(
                        id=new_user_id,
                        institute_id=institute_id,
                        branch_id=branch_id,
                        email=student_email,
                        role="STUDENT",
                        password_hash=hashed_password,
                        full_name=clean_name,
                        is_active=1,
                        has_changed_password=1,
                        token_version=1,
                        created_at=now_iso,
                        last_login_at=now_iso,
                    )
                    db.add(user)
                    db.flush()

                    student = Student(
                        id=new_student_id,
                        batch_id=batch_id,
                        user_id=new_user_id,
                        student_id_num=student_id_num,
                        roll_number=clean_roll,
                        full_name=clean_name,
                        email=None,
                        phone=None,
                        parent_phone=None,
                        account_claimed=1,
                        claimed_at=now_iso,
                        invite_link_id=invite_id,
                        registration_idempotency_key=idempotency_key,
                        created_at=now_iso,
                    )
                    db.add(student)
                    db.flush()

                created_user = user
                created_student = student
                break
            except IntegrityError as exc:
                last_err = exc
                err_msg = str(exc.orig if getattr(exc, "orig", None) else exc).lower()
                if "registration_idempotency_key" in err_msg or "idempotency" in err_msg:
                    db.rollback()
                    raise _IdempotentReplayNeeded()
                if "roll_number" in err_msg or "idx_students_roll_unique" in err_msg:
                    _advance_branch_sequence_past_existing(db, branch_id, inst_code, branch_code)
                logger.warning(
                    "Retrying QR student registration after integrity collision (attempt %s/4): %s",
                    attempt + 1,
                    err_msg[:200],
                )
                continue

        if created_user is None or created_student is None:
            db.rollback()
            logger.error("Failed to create QR student after 4 retries: %s", last_err)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Could not complete registration due to a temporary conflict. Please tap Register again.",
            )

        # Backfill WINDOW_OPENED notifications strictly for open exams visible to this batch.
        window_rows = db.execute(
            select(SubmissionWindow, Exam)
            .join(Exam, SubmissionWindow.exam_id == Exam.id)
            .where(
                SubmissionWindow.status.in_(("OPEN", "GRACE")),
                SubmissionWindow.grace_deadline_at > now_iso,
                or_(
                    Exam.branch_id == branch_id,
                    SubmissionWindow.branch_id == branch_id,
                    Exam.id == batch_exam_id if batch_exam_id else False,
                ),
            )
        ).all()

        scoped_exam_ids = [
            ex.id
            for _win, ex in window_rows
            if (ex.batch_scope or "ALL").upper() not in ("ALL", "")
            and not _parse_allowed_batch_ids(ex.batch_ids)
        ]
        exam_batches_map: Dict[str, Set[str]] = {}
        if scoped_exam_ids:
            for eid, bid in db.execute(
                select(ExamBatch.exam_id, ExamBatch.batch_id).where(
                    ExamBatch.exam_id.in_(scoped_exam_ids)
                )
            ).all():
                if bid:
                    exam_batches_map.setdefault(eid, set()).add(bid)

        notified_exams: Set[str] = set()
        for _win, ex in window_rows:
            if ex.id in notified_exams:
                continue
            if ex.institute_id and ex.institute_id != institute_id:
                continue
            if not _is_exam_visible_to_batch(ex, batch_id, exam_batches_map.get(ex.id, set())):
                continue
            notified_exams.add(ex.id)
            send_notification(
                cursor=db,
                user_id=created_user.id,
                notif_type="WINDOW_OPENED",
                title="Submission Window Open",
                message=f"The submission window for '{ex.title}' is currently open! Upload your answer sheet before the deadline.",
                link_url="/student/portal",
            )

        response = _build_student_login_response(
            db=db,
            user=created_user,
            student=created_student,
            institute_id=institute_id,
            institute_name=institute_name,
            branch_id=branch_id,
            branch_name=branch_name,
            batch_id=batch_id,
            batch_name=batch_name,
            request=request,
            auth_method="QR_ONBOARDING",
        )

    PortalStateEpochManager.bump_branch(branch_id)
    return response


async def _handle_idempotent_replay(
    *,
    token: str,
    idempotency_key: str,
    password: str,
    request: Request,
    precheck_meta: Optional[Dict[str, Any]] = None,
) -> LoginResponse:
    meta = precheck_meta
    if not meta or meta.get("status") != "REPLAY":
        meta = await asyncio.to_thread(_phase1_precheck, token, idempotency_key)
    if meta.get("status") != "REPLAY":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This registration was already completed. Please sign in with your roll number and password.",
        )

    created_dt = parse_iso_utc(meta.get("student_created_at"))
    if created_dt is None or (_now_utc() - created_dt).total_seconds() > IDEMPOTENCY_REPLAY_WINDOW_SECONDS:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This registration was already completed. Please sign in with your roll number and password.",
        )

    async with _get_bcrypt_semaphore():
        valid = await asyncio.to_thread(verify_password, password, meta["password_hash"])
    if not valid:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This registration key was already used with different credentials.",
        )

    return await asyncio.to_thread(
        _issue_replay_session,
        meta["user_id"],
        meta["student_id"],
        meta,
        request,
    )


@router.post("/api/auth/invite/{token}/register", response_model=LoginResponse)
async def register_via_batch_invite(
    token: str,
    req: InviteRegisterRequest,
    request: Request,
):
    """Register + claim a student account via a time-limited batch invitation token."""
    clean_token = (token or "").strip()
    client_ip = extract_client_ip(request) or "unknown"

    if len(clean_token) < 8 or len(clean_token) > 128:
        _check_invalid_probe_limit(client_ip)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invitation link is invalid or no longer available.",
        )

    clean_name = _normalize_full_name(req.full_name)
    if len(req.password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
        )
    if req.password != req.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Passwords do not match.",
        )
    clean_idemp_key = _normalize_idempotency_key(req.idempotency_key)

    allowed, retry_after = _register_burst_limiter.check_and_record(
        client_ip, max_requests=MAX_VALID_REG_PER_5M
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many registration attempts from this network. Please retry in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )

    # Phase 1: Fast read-only pre-check (closes DB session immediately before bcrypt).
    precheck = await asyncio.to_thread(_phase1_precheck, clean_token, clean_idemp_key)
    st = precheck["status"]
    if st == "NOT_FOUND":
        _check_invalid_probe_limit(client_ip)
        _raise_for_inactive_invite("NOT_FOUND")
    if st == "IDEMPOTENCY_CONFLICT":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This registration key was already used for a different invitation.",
        )
    if st == "REPLAY":
        return await _handle_idempotent_replay(
            token=clean_token,
            idempotency_key=clean_idemp_key or "",
            password=req.password,
            request=request,
            precheck_meta=precheck,
        )
    if st != "OK":
        _raise_for_inactive_invite(st)

    # Phase 2: Lock-free bcrypt hashing (ZERO DB connections or row locks held).
    async with _get_bcrypt_semaphore():
        hashed_password = await asyncio.to_thread(hash_password, req.password)

    # Phase 3: Short atomic write transaction (<5 ms).
    try:
        return await asyncio.to_thread(
            _phase3_atomic_register,
            ctx=precheck,
            clean_name=clean_name,
            hashed_password=hashed_password,
            idempotency_key=clean_idemp_key,
            request=request,
        )
    except _IdempotentReplayNeeded:
        return await _handle_idempotent_replay(
            token=clean_token,
            idempotency_key=clean_idemp_key or "",
            password=req.password,
            request=request,
        )
