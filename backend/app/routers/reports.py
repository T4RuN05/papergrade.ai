import os
import re
import uuid
import json
import hashlib
import logging
import asyncio
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field
from fastapi import APIRouter, HTTPException, Depends, UploadFile, File, Form, Query, status, BackgroundTasks
from fastapi.responses import FileResponse, Response, RedirectResponse
from sqlalchemy.orm import Session
from sqlalchemy import select, func, case

from backend.app.config import settings
from backend.app.db.session import get_db, get_session
from backend.app.db.base import get_iso_now
from backend.app.db.models import (
    TechnicalReport,
    TechnicalReportContext,
    ChatSession,
    ChatMessage,
    User,
    Student,
    Branch,
)
from backend.app.services.auth import get_current_user, require_root_admin
from backend.app.services.notification_service import notify_root_admins, send_notification
from backend.app.services.storage import get_storage_service
from backend.app.services.email_service import (
    send_admin_issue_email,
    send_issue_resolved_email,
    is_valid_real_email,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Technical Reports"])

# Maximum file constraints
MAX_SCREENSHOT_COUNT = 3
MAX_FILE_SIZE_BYTES = 500 * 1024  # 500 KB per image
ALLOWED_MIME_TYPES = {"image/png", "image/jpeg", "image/jpg", "image/webp"}

# AI answer reports
AI_REPORT_CATEGORY = "AI_ASSISTANT_ANSWER"
AI_REPORT_ORIGIN = "AI_ASSISTANT"
AI_REPORT_REASONS = {
    "WRONG_FACT": "Wrong fact, mark, or number",
    "MISSING_CONTEXT": "Missed the paper / student / context",
    "WRONG_LANGUAGE": "Wrong language or script",
    "UNSAFE": "Unsafe, overpromised, or policy-breaking",
    "BROKEN_LINK_CARD": "Broken link or card",
    "OTHER": "Something else",
}
CHAT_CAPABLE_ROLES = {"STUDENT", "PARENT", "BRANCH_MANAGER", "INSTITUTE_DIRECTOR"}
MAX_AI_REPORTS_PER_DAY = 5
MAX_SESSION_TURNS = 50
MAX_SNAPSHOT_CHARS = 20_000
PREVIEW_CHARS = 280


def _preview(text: Optional[str], limit: int = PREVIEW_CHARS) -> str:
    clean = (text or "").strip()
    return clean if len(clean) <= limit else clean[: limit - 1].rstrip() + "…"


def _artifact_summary(message: ChatMessage) -> List[Dict[str, str]]:
    if not message.artifacts_json:
        return []
    try:
        parsed = json.loads(message.artifacts_json)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    summary: List[Dict[str, str]] = []
    for item in parsed[:6]:
        if isinstance(item, dict):
            summary.append(
                {
                    "type": str(item.get("type") or ""),
                    "title": str(item.get("title") or ""),
                }
            )
    return summary


def _load_session_turns(
    db: Session, session_id: str, user_id: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Pair each USER message with the following ASSISTANT message."""
    stmt = select(ChatMessage).where(ChatMessage.session_id == session_id)
    if user_id:
        stmt = stmt.where(ChatMessage.user_id == user_id)
    messages = db.scalars(
        stmt.order_by(ChatMessage.created_at, ChatMessage.id)
    ).all()
    turns: List[Dict[str, Any]] = []
    pending_user: Optional[ChatMessage] = None
    for message in messages:
        if message.sender == "USER":
            pending_user = message
        elif message.sender == "ASSISTANT" and pending_user is not None:
            turns.append(
                {
                    "index": len(turns) + 1,
                    "user": pending_user,
                    "assistant": message,
                }
            )
            pending_user = None
    return turns


def _turn_public(turn: Dict[str, Any]) -> Dict[str, Any]:
    user = turn["user"]
    assistant = turn["assistant"]
    return {
        "turn_ref": assistant.id,
        "index": turn["index"],
        "query": _preview(user.content, 400),
        "answer_excerpt": _preview(assistant.content),
        "created_at": assistant.created_at,
        "artifact_types": [a["type"] for a in _artifact_summary(assistant) if a["type"]],
    }


def _turn_snapshot(session: ChatSession, turn: Dict[str, Any]) -> Dict[str, Any]:
    user = turn["user"]
    assistant = turn["assistant"]
    return {
        "version": 1,
        "reference_type": "TURN",
        "captured_at": get_iso_now(),
        "session": {
            "id": session.id,
            "title": session.title,
            "role": session.role,
            "created_at": session.created_at,
            "updated_at": session.updated_at,
        },
        "turn": {
            "index": turn["index"],
            "user_message_id": user.id,
            "assistant_message_id": assistant.id,
            "query": user.content,
            "answer": assistant.content,
            "query_at": user.created_at,
            "answer_at": assistant.created_at,
            "artifacts": _artifact_summary(assistant),
        },
    }


def _session_snapshot(session: ChatSession, turns: List[Dict[str, Any]]) -> Dict[str, Any]:
    included = turns[-MAX_SESSION_TURNS:]
    entries: List[Dict[str, Any]] = []
    used_chars = 0
    truncated = len(included) < len(turns)
    for turn in included:
        user = turn["user"]
        assistant = turn["assistant"]
        size = len(user.content or "") + len(assistant.content or "")
        if entries and used_chars + size > MAX_SNAPSHOT_CHARS:
            truncated = True
            break
        used_chars += size
        entries.append(
            {
                "index": turn["index"],
                "user_message_id": user.id,
                "assistant_message_id": assistant.id,
                "query": user.content,
                "answer": assistant.content,
                "query_at": user.created_at,
                "answer_at": assistant.created_at,
                "artifacts": _artifact_summary(assistant),
            }
        )
    return {
        "version": 1,
        "reference_type": "SESSION",
        "captured_at": get_iso_now(),
        "session": {
            "id": session.id,
            "title": session.title,
            "role": session.role,
            "created_at": session.created_at,
            "updated_at": session.updated_at,
        },
        "turns": entries,
        "turn_count": len(turns),
        "truncated": truncated,
    }


def _snapshot_preview(snapshot_json: str) -> Dict[str, Any]:
    try:
        data = json.loads(snapshot_json)
    except (TypeError, ValueError):
        return {}
    reference_type = data.get("reference_type")
    if reference_type == "TURN":
        turn = data.get("turn") or {}
        return {
            "reference_type": "TURN",
            "query": _preview(turn.get("query"), 400),
            "answer_excerpt": _preview(turn.get("answer")),
            "captured_at": data.get("captured_at"),
        }
    turns = data.get("turns") or []
    first = turns[0] if turns else {}
    return {
        "reference_type": "SESSION",
        "query": _preview(first.get("query"), 400),
        "answer_excerpt": _preview(first.get("answer")),
        "captured_at": data.get("captured_at"),
        "turn_count": data.get("turn_count") or len(turns),
        "truncated": bool(data.get("truncated")),
    }


def _context_preview(row: Optional[TechnicalReportContext]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    preview = _snapshot_preview(row.snapshot_json)
    if not preview:
        return None
    preview["reason"] = None
    return preview


def _snapshot_transcript(snapshot_json: str) -> Dict[str, Any]:
    try:
        data = json.loads(snapshot_json)
    except (TypeError, ValueError):
        return {"messages": [], "truncated": False}
    if data.get("reference_type") == "TURN":
        turn = data.get("turn") or {}
        messages = [
            {"sender": "USER", "content": turn.get("query") or "", "created_at": turn.get("query_at")},
            {"sender": "ASSISTANT", "content": turn.get("answer") or "", "created_at": turn.get("answer_at")},
        ]
        return {"messages": messages, "truncated": False}
    messages = []
    for turn in data.get("turns") or []:
        messages.append(
            {"sender": "USER", "content": turn.get("query") or "", "created_at": turn.get("query_at")}
        )
        messages.append(
            {"sender": "ASSISTANT", "content": turn.get("answer") or "", "created_at": turn.get("answer_at")}
        )
    return {"messages": messages, "truncated": bool(data.get("truncated"))}


def _default_ai_subject(snapshot: Dict[str, Any]) -> str:
    if snapshot.get("reference_type") == "TURN":
        query = (snapshot.get("turn") or {}).get("query") or ""
    else:
        turns = snapshot.get("turns") or []
        query = (turns[0].get("query") if turns else "") or ""
    return ("AI answer: " + _preview(query, 90)).strip()[:120]


def _ai_dedupe_key(user_id: str, assistant_message_id: str) -> str:
    return hashlib.sha256(f"{user_id}:{assistant_message_id}".encode("utf-8")).hexdigest()


def _role_label(role: Optional[str]) -> str:
    return {
        "STUDENT": "Student",
        "PARENT": "Parent",
        "BRANCH_MANAGER": "Branch Mgr",
        "INSTITUTE_DIRECTOR": "Institute Director",
        "ROOT_ADMIN": "Root Admin",
        "TEACHER": "Teacher",
    }.get((role or "").upper(), role or "User")



class ReportUpdatePayload(BaseModel):
    status: str = Field(..., description="OPEN, IN_PROGRESS, or RESOLVED")
    admin_notes: Optional[str] = None


@router.post("", status_code=status.HTTP_201_CREATED)
async def submit_technical_report(
    subject: str = Form(""),
    category: str = Form(...),
    description: str = Form(""),
    subcategory: Optional[str] = Form(None),
    reference_type: Optional[str] = Form(None),
    session_ref: Optional[str] = Form(None),
    turn_ref: Optional[str] = Form(None),
    screenshots: List[UploadFile] = File([]),
    background_tasks: BackgroundTasks = None,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Submit a technical issue report with up to 3 screenshots (max 500KB each) and max 1000 characters description.
    Zero-Hold invariant: all file reads and remote storage uploads complete before opening a DB session.
    Dispatches automated email notification to admin inbox via Brevo and creates in-app notification.

    AI-assistant reports additionally carry ``reference_type`` (TURN|SESSION), a ``session_ref``
    and (for TURN) a ``turn_ref``. The question/answer evidence is rebuilt from the database
    server-side; client-supplied text is never trusted.
    """
    user_id = current_user.get("sub") or current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid authentication token")

    clean_cat = category.strip() or "OTHER"
    is_ai = clean_cat == AI_REPORT_CATEGORY
    origin = AI_REPORT_ORIGIN if is_ai else "GENERAL"

    clean_desc = description.strip()
    if len(clean_desc) > 1000:
        raise HTTPException(status_code=400, detail=f"Description exceeds 1000 characters limit ({len(clean_desc)} chars provided).")

    clean_subj = subject.strip()
    if len(clean_subj) > 120:
        clean_subj = clean_subj[:120]

    clean_subcategory = (subcategory or "").strip().upper() or None
    clean_ref_type = (reference_type or "").strip().upper() or None
    clean_session_ref = (session_ref or "").strip() or None
    clean_turn_ref = (turn_ref or "").strip() or None

    if is_ai:
        if clean_subcategory not in AI_REPORT_REASONS:
            raise HTTPException(status_code=400, detail="A valid reason (subcategory) is required for AI answer reports.")
        if clean_ref_type not in {"TURN", "SESSION"}:
            raise HTTPException(status_code=400, detail="reference_type must be TURN or SESSION.")
        if not clean_session_ref:
            raise HTTPException(status_code=400, detail="A conversation reference is required.")
        if clean_ref_type == "TURN" and not clean_turn_ref:
            raise HTTPException(status_code=400, detail="An answer reference is required for turn reports.")
        if not clean_desc and clean_subcategory == "OTHER":
            raise HTTPException(status_code=400, detail="Description is required when the reason is 'Something else'.")
    else:
        if not clean_desc:
            raise HTTPException(status_code=400, detail="Description is required.")
        if not clean_subj:
            raise HTTPException(status_code=400, detail="Subject is required.")
        clean_subcategory = None
        clean_ref_type = None
        clean_session_ref = None
        clean_turn_ref = None

    valid_files = [f for f in screenshots if f.filename and f.filename.strip()]
    if len(valid_files) > MAX_SCREENSHOT_COUNT:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum of {MAX_SCREENSHOT_COUNT} screenshots allowed. You uploaded {len(valid_files)}."
        )

    saved_filenames = []
    report_id = f"rep_{uuid.uuid4().hex[:12]}"

    for idx, upload in enumerate(valid_files):
        content_type = (upload.content_type or "").lower()
        if content_type not in ALLOWED_MIME_TYPES:
            raise HTTPException(
                status_code=400,
                detail=f"File '{upload.filename}' is not an accepted image type. Accepted: PNG, JPEG, WebP."
            )

        content = await upload.read()
        if len(content) > MAX_FILE_SIZE_BYTES:
            raise HTTPException(
                status_code=400,
                detail=f"File '{upload.filename}' ({len(content) // 1024} KB) exceeds the 500 KB size limit."
            )

        ext = "png"
        if "jpeg" in content_type or "jpg" in content_type:
            ext = "jpg"
        elif "webp" in content_type:
            ext = "webp"

        safe_filename = f"{report_id}_img_{idx + 1}_{uuid.uuid4().hex[:6]}.{ext}"
        storage_key = f"reports/{report_id}/{safe_filename}"

        try:
            storage = get_storage_service()
            await asyncio.to_thread(storage.upload_file, content, storage_key, content_type=content_type)
        except Exception as st_err:
            logger.warning("Failed uploading screenshot to storage service: %s", st_err)

        target_path = settings.REPORTS_DIR / safe_filename
        try:
            with open(target_path, "wb") as f:
                f.write(content)
        except Exception:
            pass

        saved_filenames.append(safe_filename)

    screenshots_json = json.dumps(saved_filenames)
    now = get_iso_now()

    context_row: Optional[TechnicalReportContext] = None
    snapshot: Optional[Dict[str, Any]] = None
    institute_id: Optional[str] = None

    with get_session() as db:
        user = db.scalar(select(User).where(User.id == user_id))
        if not user:
            raise HTTPException(status_code=404, detail="User account not found.")

        user_role = user.role
        user_name = user.full_name
        user_email = user.email
        branch_id = user.branch_id
        institute_id = getattr(user, "institute_id", None)
        user_roll = None

        if user_role == "STUDENT":
            st = db.scalar(select(Student).where(Student.user_id == user_id).limit(1))
            if st:
                user_roll = st.roll_number

        dedupe_key = None
        if is_ai:
            if user_role not in CHAT_CAPABLE_ROLES:
                raise HTTPException(status_code=403, detail="Your role cannot report an AI assistant answer.")

            # Per-user daily rate limit for AI reports.
            from datetime import datetime, timedelta, timezone
            cutoff = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
            recent = db.scalar(
                select(func.count(TechnicalReport.id))
                .where(TechnicalReport.user_id == user_id)
                .where(TechnicalReport.origin == AI_REPORT_ORIGIN)
                .where(TechnicalReport.created_at >= cutoff)
            ) or 0
            if recent >= MAX_AI_REPORTS_PER_DAY:
                raise HTTPException(status_code=429, detail="You have reached the daily limit for AI answer reports. Please try again tomorrow.")

            session = db.scalar(select(ChatSession).where(ChatSession.id == clean_session_ref))
            if not session or session.user_id != user_id:
                # Do not reveal whether someone else's session exists.
                raise HTTPException(status_code=404, detail="Conversation no longer available. Please pick it again.")

            turns = _load_session_turns(db, session.id)
            if not turns:
                raise HTTPException(status_code=409, detail="Conversation no longer available. Please pick it again.")

            if clean_ref_type == "TURN":
                target = next((t for t in turns if t["assistant"].id == clean_turn_ref), None)
                if target is None:
                    raise HTTPException(status_code=409, detail="That answer is no longer available. Please pick it again.")
                snapshot = _turn_snapshot(session, target)
                dedupe_key = _ai_dedupe_key(user_id, target["assistant"].id)
            else:
                snapshot = _session_snapshot(session, turns)
                dedupe_key = _ai_dedupe_key(user_id, f"session:{session.id}")

            if dedupe_key:
                existing = db.scalar(
                    select(TechnicalReport).where(TechnicalReport.dedupe_key == dedupe_key)
                )
                if existing:
                    raise HTTPException(
                        status_code=409,
                        detail={"message": "This answer has already been reported.", "report_id": existing.id},
                    )

            if not clean_subj:
                clean_subj = _default_ai_subject(snapshot)

        new_report = TechnicalReport(
            id=report_id,
            user_id=user_id,
            user_role=user_role,
            user_name=user_name,
            user_email=user_email,
            user_roll=user_roll,
            branch_id=branch_id,
            institute_id=institute_id,
            category=clean_cat,
            subcategory=clean_subcategory,
            origin=origin,
            dedupe_key=dedupe_key,
            subject=clean_subj,
            description=clean_desc,
            screenshots_json=screenshots_json,
            status='OPEN',
            created_at=now,
            updated_at=now,
        )
        db.add(new_report)

        if is_ai and snapshot is not None:
            turn = snapshot.get("turn") or {}
            context_row = TechnicalReportContext(
                report_id=report_id,
                reference_type=clean_ref_type,
                chat_session_id=clean_session_ref,
                user_message_id=turn.get("user_message_id"),
                assistant_message_id=turn.get("assistant_message_id"),
                turn_index=turn.get("index"),
                snapshot_json=json.dumps(snapshot, ensure_ascii=False),
                created_at=now,
            )
            db.add(context_row)

        role_label = _role_label(user_role)
        ident = f" ({user_roll})" if user_roll else ""
        notif_msg = f"[{role_label}] {user_name}{ident} reported an issue: {clean_subj}"
        notify_root_admins(
            db,
            notif_type="REPORT_RECEIVED",
            title="New Technical Issue Reported",
            message=notif_msg,
            link_url="/admin/reports",
            exclude_user_id=user_id,
        )

        branch_name = None
        if branch_id:
            br_row = db.scalar(select(Branch).where(Branch.id == branch_id))
            if br_row:
                branch_name = br_row.name

        db.commit()

    # Generate presigned/direct URLs for screenshots to include in admin email
    screenshot_urls: List[str] = []
    storage = get_storage_service()
    for sf in saved_filenames:
        try:
            url = storage.get_direct_url(f"reports/{report_id}/{sf}", download=False)
            if url:
                screenshot_urls.append(url)
        except Exception:
            pass

    # Dispatch email to support@papergradeai.in (forwarded to admin Gmail)
    background_tasks.add_task(
        send_admin_issue_email,
        report_id=report_id,
        reporter_name=user_name,
        reporter_role=user_role,
        reporter_email=user_email or "Not Provided",
        reporter_roll=user_roll,
        branch_name=branch_name,
        category=clean_cat,
        subject=clean_subj,
        description=clean_desc,
        screenshot_urls=screenshot_urls,
    )

    return {
        "success": True,
        "report_id": report_id,
        "message": "Technical report submitted successfully. System administrators have been notified via email and portal alert."
    }


@router.get("/my")
def get_my_reports(
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Fetch reports filed by the currently authenticated user."""
    user_id = current_user.get("sub") or current_user.get("id")

    rows = db.execute(
        select(TechnicalReport, Branch, TechnicalReportContext)
        .outerjoin(Branch, TechnicalReport.branch_id == Branch.id)
        .outerjoin(TechnicalReportContext, TechnicalReportContext.report_id == TechnicalReport.id)
        .where(TechnicalReport.user_id == user_id)
        .order_by(TechnicalReport.created_at.desc())
    ).all()

    reports = []
    for r, b, ctx in rows:
        d = {
            "id": r.id,
            "user_id": r.user_id,
            "user_role": r.user_role,
            "user_name": r.user_name,
            "user_email": r.user_email,
            "user_roll": r.user_roll,
            "branch_id": r.branch_id,
            "branch_name": b.name if b else None,
            "category": r.category,
            "subcategory": r.subcategory,
            "origin": r.origin or "GENERAL",
            "subject": r.subject,
            "description": r.description,
            "status": r.status,
            "admin_notes": r.admin_notes,
            "resolved_by": r.resolved_by,
            "resolved_at": r.resolved_at,
            "created_at": r.created_at,
            "updated_at": r.updated_at,
        }
        evidence = _context_preview(ctx)
        if evidence:
            evidence["reason"] = r.subcategory
            d["evidence_preview"] = evidence
        try:
            d["screenshots"] = json.loads(r.screenshots_json or "[]")
        except Exception:
            d["screenshots"] = []
        reports.append(d)

    return {"reports": reports}


@router.get("/chat-options/sessions")
def list_reportable_sessions(
    q: Optional[str] = None,
    limit: int = 20,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Own Mark conversations available to attach as report evidence (caller-scoped)."""
    user_id = current_user.get("sub") or current_user.get("id")
    role = current_user.get("role")
    if not user_id or role not in CHAT_CAPABLE_ROLES:
        raise HTTPException(status_code=403, detail="Your role cannot report AI assistant answers.")

    limit = max(1, min(limit, 50))
    stmt = select(ChatSession).where(ChatSession.user_id == user_id)
    if q and q.strip():
        stmt = stmt.where(ChatSession.title.ilike(f"%{q.strip()}%"))
    sessions = db.scalars(stmt.order_by(ChatSession.updated_at.desc()).limit(limit)).all()

    out: List[Dict[str, Any]] = []
    for session in sessions:
        turns = _load_session_turns(db, session.id)
        if not turns:
            continue
        last = turns[-1]
        out.append(
            {
                "session_ref": session.id,
                "title": session.title or _preview(last["user"].content, 60),
                "updated_at": session.updated_at,
                "turn_count": len(turns),
                "last_query_preview": _preview(last["user"].content, 160),
                "last_answer_preview": _preview(last["assistant"].content, 160),
            }
        )
    return {"sessions": out}


@router.get("/chat-options/sessions/{session_ref}/turns")
def list_reportable_turns(
    session_ref: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Turns inside one of the caller's own conversations."""
    user_id = current_user.get("sub") or current_user.get("id")
    role = current_user.get("role")
    if not user_id or role not in CHAT_CAPABLE_ROLES:
        raise HTTPException(status_code=403, detail="Your role cannot report AI assistant answers.")

    session = db.scalar(select(ChatSession).where(ChatSession.id == session_ref))
    if not session or session.user_id != user_id:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    turns = _load_session_turns(db, session.id)
    return {
        "session": {
            "session_ref": session.id,
            "title": session.title,
            "updated_at": session.updated_at,
            "turn_count": len(turns),
        },
        "turns": [_turn_public(t) for t in turns],
    }


@router.get("")
def list_reports(
    status: Optional[str] = None,
    role: Optional[str] = None,
    branch_id: Optional[str] = None,
    origin: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db)
):
    """
    List all technical reports for Root Admins with optional filtering.
    Includes count statistics.
    """
    count_rows = db.execute(
        select(TechnicalReport.status, func.count(TechnicalReport.id))
        .group_by(TechnicalReport.status)
    ).all()
    counts_map = {st: cnt for st, cnt in count_rows}

    total_count = sum(counts_map.values())
    open_count = counts_map.get("OPEN", 0)
    in_progress_count = counts_map.get("IN_PROGRESS", 0)
    resolved_count = counts_map.get("RESOLVED", 0)

    stmt = (
        select(TechnicalReport, Branch, User, TechnicalReportContext)
        .outerjoin(Branch, TechnicalReport.branch_id == Branch.id)
        .outerjoin(User, TechnicalReport.resolved_by == User.id)
        .outerjoin(TechnicalReportContext, TechnicalReportContext.report_id == TechnicalReport.id)
    )

    if status and status.upper() != "ALL":
        stmt = stmt.where(TechnicalReport.status == status.upper())
    if role and role.upper() != "ALL":
        stmt = stmt.where(TechnicalReport.user_role == role.upper())
    if branch_id and branch_id.upper() != "ALL":
        stmt = stmt.where(TechnicalReport.branch_id == branch_id)
    if origin and origin.upper() != "ALL":
        stmt = stmt.where(TechnicalReport.origin == origin.upper())
    if category and category.upper() != "ALL":
        stmt = stmt.where(TechnicalReport.category == category)

    status_priority = case(
        (TechnicalReport.status == 'OPEN', 1),
        (TechnicalReport.status == 'IN_PROGRESS', 2),
        else_=3
    )
    stmt = stmt.order_by(status_priority, TechnicalReport.created_at.desc()).limit(limit).offset(offset)

    rows = db.execute(stmt).all()

    reports = []
    for r, b, u_res, ctx in rows:
        d = {
            "id": r.id,
            "user_id": r.user_id,
            "user_role": r.user_role,
            "user_name": r.user_name,
            "user_email": r.user_email,
            "user_roll": r.user_roll,
            "branch_id": r.branch_id,
            "branch_name": b.name if b else None,
            "resolved_by_name": u_res.full_name if u_res else None,
            "category": r.category,
            "subcategory": r.subcategory,
            "origin": r.origin or "GENERAL",
            "subject": r.subject,
            "description": r.description,
            "status": r.status,
            "admin_notes": r.admin_notes,
            "resolved_by": r.resolved_by,
            "resolved_at": r.resolved_at,
            "created_at": r.created_at,
            "updated_at": r.updated_at,
        }
        evidence = _context_preview(ctx)
        if evidence:
            evidence["reason"] = r.subcategory
            d["evidence_preview"] = evidence
            d["evidence_transcript"] = _snapshot_transcript(ctx.snapshot_json)
        try:
            d["screenshots"] = json.loads(r.screenshots_json or "[]")
        except Exception:
            d["screenshots"] = []
        reports.append(d)

    return {
        "stats": {
            "total": total_count,
            "open": open_count,
            "in_progress": in_progress_count,
            "resolved": resolved_count,
        },
        "reports": reports
    }


@router.get("/{report_id}/images/{filename}")
def get_report_image(
    report_id: str,
    filename: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Serve a screenshot securely from persistent storage or local reports cache (Zero-Hold)."""
    safe_filename = os.path.basename(filename)

    with get_session() as db:
        rep = db.scalar(select(TechnicalReport).where(TechnicalReport.id == report_id))
        if not rep:
            raise HTTPException(status_code=404, detail="Report not found.")
        if current_user.get("role") != "ROOT_ADMIN" and rep.user_id != current_user.get("sub"):
            raise HTTPException(status_code=403, detail="Forbidden: You cannot access screenshots from another user's report.")
        allowed_files = set()
        if rep.screenshots_json:
            try:
                allowed_files = {os.path.basename(str(f)) for f in json.loads(rep.screenshots_json)}
            except Exception:
                pass
        if allowed_files and safe_filename not in allowed_files:
            raise HTTPException(status_code=404, detail="Screenshot image not found on report.")

    media_type = "image/png"
    if safe_filename.endswith(".jpg") or safe_filename.endswith(".jpeg"):
        media_type = "image/jpeg"
    elif safe_filename.endswith(".webp"):
        media_type = "image/webp"

    storage_key = f"reports/{report_id}/{safe_filename}"
    storage = get_storage_service()

    try:
        if storage.file_exists(storage_key):
            if hasattr(storage, "generate_presigned_download_url"):
                cdn_url = storage.generate_presigned_download_url(storage_key)
                if cdn_url and cdn_url.startswith("http"):
                    return RedirectResponse(cdn_url, status_code=307)

            file_bytes = storage.download_file(storage_key)
            return Response(
                content=file_bytes,
                media_type=media_type,
                headers={"Cache-Control": "private, max-age=86400, immutable"}
            )
    except Exception as e:
        logger.debug("Storage download notice for %s: %s", storage_key, e)

    file_path = settings.REPORTS_DIR / safe_filename
    if file_path.exists() and file_path.is_file():
        return FileResponse(file_path, media_type=media_type, headers={"Cache-Control": "private, max-age=86400, immutable"})

    raise HTTPException(status_code=404, detail="Screenshot image not found.")


@router.patch("/{report_id}")
def update_report_status(
    report_id: str,
    payload: ReportUpdatePayload,
    background_tasks: BackgroundTasks = None,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db)
):
    """
    Root Admin update report status (e.g. mark IN_PROGRESS or RESOLVED).
    If marked RESOLVED, dispatches in-app notification & Web Push to the reporter.
    """
    new_status = payload.status.upper()
    if new_status not in {"OPEN", "IN_PROGRESS", "RESOLVED"}:
        raise HTTPException(status_code=400, detail="Invalid status. Must be OPEN, IN_PROGRESS, or RESOLVED.")

    admin_notes = (payload.admin_notes or "").strip()
    now = get_iso_now()
    admin_id = current_user.get("sub") or current_user.get("id")

    report = db.scalar(select(TechnicalReport).where(TechnicalReport.id == report_id))
    if not report:
        raise HTTPException(status_code=404, detail="Report not found.")

    resolved_at = now if new_status == "RESOLVED" else None
    resolved_by = admin_id if new_status == "RESOLVED" else None

    report.status = new_status
    report.admin_notes = admin_notes
    report.resolved_by = resolved_by
    report.resolved_at = resolved_at
    report.updated_at = now

    if new_status == "RESOLVED":
        reporter_id = report.user_id
        link_target = "/student/portal" if report.user_role == "STUDENT" else "/overview"
        note_snip = f": {admin_notes}" if admin_notes else " - please refresh your portal."
        notif_msg = f"Your report '{report.subject[:45]}' has been marked resolved{note_snip}"

        if reporter_id and reporter_id != admin_id:
            send_notification(
                db,
                user_id=reporter_id,
                notif_type="REPORT_RESOLVED",
                title="Technical Issue Resolved",
                message=notif_msg,
                link_url=link_target
            )

    db.commit()

    # Fetch updated details
    row = db.execute(
        select(TechnicalReport, Branch, User)
        .outerjoin(Branch, TechnicalReport.branch_id == Branch.id)
        .outerjoin(User, TechnicalReport.resolved_by == User.id)
        .where(TechnicalReport.id == report_id)
    ).first()

    r, b, u_res = row
    from backend.app.services.institute_settings_service import get_institute_settings

    emails_enabled = get_institute_settings(
        b.institute_id if b else None, db=db
    ).transactional_emails_enabled
    if new_status == "RESOLVED" and emails_enabled and is_valid_real_email(r.user_email):
        if background_tasks is not None:
            background_tasks.add_task(
                send_issue_resolved_email,
                to_email=r.user_email,
                reporter_name=r.user_name,
                reporter_role=r.user_role,
                report_id=r.id,
                category=r.category,
                subject=r.subject,
                admin_notes=r.admin_notes,
                resolved_by_name=u_res.full_name if u_res else None,
            )
        else:
            send_issue_resolved_email(
                to_email=r.user_email,
                reporter_name=r.user_name,
                reporter_role=r.user_role,
                report_id=r.id,
                category=r.category,
                subject=r.subject,
                admin_notes=r.admin_notes,
                resolved_by_name=u_res.full_name if u_res else None,
            )

    res_dict = {
        "id": r.id,
        "user_id": r.user_id,
        "user_role": r.user_role,
        "user_name": r.user_name,
        "user_email": r.user_email,
        "user_roll": r.user_roll,
        "branch_id": r.branch_id,
        "branch_name": b.name if b else None,
        "resolved_by_name": u_res.full_name if u_res else None,
        "category": r.category,
        "subcategory": r.subcategory,
        "origin": r.origin or "GENERAL",
        "subject": r.subject,
        "description": r.description,
        "status": r.status,
        "admin_notes": r.admin_notes,
        "resolved_by": r.resolved_by,
        "resolved_at": r.resolved_at,
        "created_at": r.created_at,
        "updated_at": r.updated_at,
    }
    try:
        res_dict["screenshots"] = json.loads(r.screenshots_json or "[]")
    except Exception:
        res_dict["screenshots"] = []

    return {
        "success": True,
        "report": res_dict,
        "message": f"Report updated to {new_status}."
    }
