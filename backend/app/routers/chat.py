"""Multi-Role RAG Assistant Router (Feature-flagged via CHAT_ENABLED=0 by default)."""

import json
import os
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import asc, desc, select
from starlette.concurrency import run_in_threadpool

from backend.app.chat.guardrails import (
    ModeController,
    SlidingWindowRateLimiter,
    chat_circuit_breaker,
    chat_rate_limiter,
    validate_chat_input,
)
from backend.app.chat.orchestrator import ChatOrchestrator
from backend.app.chat.transcribe import (
    ALLOWED_LANGUAGES,
    MAX_AUDIO_BYTES,
    MAX_DURATION_SECONDS,
    MIN_AUDIO_BYTES,
    TranscriptionUnavailable,
    UnsupportedAudioType,
    normalize_mime_type,
    transcribe_audio,
)
from backend.app.db.base import get_iso_now
from backend.app.db.models import ApiUsageEvent, ChatMessage, ChatSession
from backend.app.db.session import get_chat_session
from backend.app.services.auth import get_current_user

router = APIRouter(prefix="/api/chat", tags=["Chat RAG"])

VOICE_ROLES = ("STUDENT", "PARENT", "BRANCH_MANAGER", "INSTITUTE_DIRECTOR", "ROOT_ADMIN")
VOICE_DEGRADED_MESSAGE = (
    "Voice transcription is paused while exam grading is running. "
    "Please type your message or use your phone keyboard's mic."
)
_voice_rate_limiter = SlidingWindowRateLimiter(window_seconds=300)


class ChatAskRequest(BaseModel):
    query: str
    session_id: Optional[str] = None
    student_id: Optional[str] = None
    branch_id: Optional[str] = None


def _get_exam_lock(current_user: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not current_user or current_user.get("role") != "STUDENT":
        return None
    from backend.app.services.exam_lock_service import get_student_active_exam_lock

    with get_chat_session() as db:
        return get_student_active_exam_lock(db, current_user)


def _assert_not_exam_locked(current_user: Dict[str, Any]) -> None:
    lock_info = _get_exam_lock(current_user)
    if lock_info:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "EXAM_WINDOW_LOCKED",
                "message": lock_info["message"],
                "exam_id": lock_info.get("exam_id"),
                "exam_title": lock_info.get("exam_title"),
                "unlocks_at": lock_info.get("unlocks_at"),
            },
        )


def _is_mark_ai_enabled_for_user(current_user: Dict[str, Any]) -> bool:
    if os.getenv("CHAT_ENABLED", "1") != "1":
        return False
    if current_user and current_user.get("role") == "ROOT_ADMIN":
        return True
    from backend.app.services.institute_settings_service import (
        get_institute_settings,
        resolve_institute_id_for_user,
    )

    with get_chat_session() as db:
        inst_id = resolve_institute_id_for_user(db, current_user)
        inst_cfg = get_institute_settings(inst_id, db=db)
        if current_user.get("role") == "PARENT" and not inst_cfg.parent_portal_enabled:
            return False
        return bool(inst_cfg.mark_ai_enabled)


def _assert_mark_ai_enabled(current_user: Dict[str, Any]) -> None:
    if os.getenv("CHAT_ENABLED", "1") != "1":
        raise HTTPException(
            status_code=503,
            detail="Multi-Role RAG Assistant is staged behind CHAT_ENABLED=0.",
        )
    if not _is_mark_ai_enabled_for_user(current_user):
        raise HTTPException(
            status_code=403,
            detail="Mark AI is currently disabled for your institute.",
        )


@router.get("/status")
def get_chat_status(current_user: Dict[str, Any] = Depends(get_current_user)):
    global_enabled = os.getenv("CHAT_ENABLED", "1") == "1"
    inst_enabled = _is_mark_ai_enabled_for_user(current_user) if global_enabled else False
    mode, rss_mb, grading_active = ModeController.get_mode()
    lock_info = _get_exam_lock(current_user) if inst_enabled else None
    return {
        "chat_enabled": inst_enabled and not bool(lock_info),
        "role": current_user.get("role"),
        "mode": mode,
        "rss_mb": rss_mb,
        "grading_active": grading_active,
        "disabled_reason": (
            "INSTITUTE_DISABLED" if (global_enabled and not inst_enabled) else None
        ),
        "locked_reason": lock_info.get("reason") if lock_info else None,
        "locked_exam_title": lock_info.get("exam_title") if lock_info else None,
        "unlocks_at": lock_info.get("unlocks_at") if lock_info else None,
        "lock_message": lock_info.get("message") if lock_info else None,
    }


@router.get("/suggestions")
def get_chat_suggestions(
    route: Optional[str] = Query(None),
    exclude: Optional[str] = Query(None),
    seed: int = Query(0, ge=0),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if not _is_mark_ai_enabled_for_user(current_user) or _get_exam_lock(current_user):
        return {"chips": [], "pool_size": 0}
    from backend.app.chat.suggestions import get_suggested_chips

    exclude_ids = [x.strip() for x in (exclude or "").split(",") if x.strip()]
    with get_chat_session() as db:
        return get_suggested_chips(
            db,
            current_user=current_user,
            route=route,
            exclude_ids=exclude_ids,
            seed=seed,
            count=4,
        )


@router.get("/telemetry")
def get_chat_telemetry(current_user: Dict[str, Any] = Depends(get_current_user)):
    role = current_user.get("role")
    if role not in ("ROOT_ADMIN", "INSTITUTE_DIRECTOR"):
        raise HTTPException(status_code=403, detail="Admin access required.")
    from sqlalchemy import func
    from backend.app.db.models import ApiUsageEvent

    chat_purposes = ("KB_EMBED_QUERY", "KB_EMBED_INGEST", "STUDENT_CHAT", "PARENT_CHAT", "STAFF_CHAT", "ROOT_ADMIN_CHAT")
    usd_to_inr = 85.0
    with get_chat_session() as db:
        rows = db.execute(
            select(
                ApiUsageEvent.request_purpose,
                func.count(ApiUsageEvent.id),
                func.coalesce(func.sum(ApiUsageEvent.input_tokens), 0),
                func.coalesce(func.sum(ApiUsageEvent.output_tokens), 0),
                func.coalesce(func.sum(ApiUsageEvent.estimated_cost_usd), 0.0),
            )
            .where(ApiUsageEvent.request_purpose.in_(chat_purposes))
            .group_by(ApiUsageEvent.request_purpose)
        ).all()
        breakdown = [
            {
                "purpose": p,
                "calls": int(c),
                "input_tokens": int(it),
                "output_tokens": int(ot),
                "cost_usd": round(float(usd), 6),
                "cost_inr": round(float(usd) * usd_to_inr, 4),
            }
            for p, c, it, ot, usd in rows
        ]
        total_usd = round(sum(r["cost_usd"] for r in breakdown), 6)
        return {
            "pricing_version": "2027-01-01",
            "usd_to_inr": usd_to_inr,
            "total_cost_usd": total_usd,
            "total_cost_inr": round(total_usd * usd_to_inr, 4),
            "breakdown": breakdown,
        }


@router.get("/sessions")
def list_chat_sessions(current_user: Dict[str, Any] = Depends(get_current_user)):
    _assert_mark_ai_enabled(current_user)
    uid = current_user.get("sub") or current_user.get("user_id") or current_user.get("id")
    with get_chat_session() as db:
        rows = db.scalars(
            select(ChatSession)
            .where(ChatSession.user_id == uid)
            .order_by(desc(ChatSession.updated_at))
            .limit(20)
        ).all()
        return {
            "sessions": [
                {"id": r.id, "title": r.title, "role": r.role, "updated_at": r.updated_at}
                for r in rows
            ]
        }


@router.get("/sessions/{session_id}/messages")
def list_session_messages(
    session_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    _assert_mark_ai_enabled(current_user)
    uid = current_user.get("sub") or current_user.get("user_id") or current_user.get("id")
    with get_chat_session() as db:
        sess = db.scalar(
            select(ChatSession)
            .where(ChatSession.id == session_id)
            .where(ChatSession.user_id == uid)
        )
        if not sess:
            raise HTTPException(status_code=404, detail="Chat session not found")
        rows = db.scalars(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(asc(ChatMessage.created_at))
            .limit(100)
        ).all()
        def _json_list(raw: Optional[str]):
            if not raw:
                return []
            try:
                parsed = json.loads(raw)
            except (TypeError, ValueError):
                return []
            return parsed if isinstance(parsed, list) else []

        return {
            "session_id": session_id,
            "messages": [
                {
                    "id": r.id,
                    "sender": r.sender,
                    "text": r.content,
                    "artifacts": _json_list(r.artifacts_json),
                    "sources": _json_list(getattr(r, "sources_json", None)),
                    "created_at": r.created_at,
                }
                for r in rows
            ],
        }


_SSE_CONCURRENCY_SEM = __import__("threading").Semaphore(12)


@router.post("/stream")
def stream_assistant(
    req: ChatAskRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    _assert_mark_ai_enabled(current_user)

    _assert_not_exam_locked(current_user)

    mode, _rss_mb, grading_active = ModeController.get_mode()
    if mode == "DEGRADED":
        reason = "batch grading is active" if grading_active else "server memory is high"
        raise HTTPException(
            status_code=503,
            detail=f"Assistant temporarily paused ({reason}). Please try again shortly.",
        )

    uid = str(current_user.get("sub") or current_user.get("user_id") or current_user.get("id") or "anon")
    max_rpm = 5 if mode == "LIMITED" else 12
    allowed, retry_after = chat_rate_limiter.check_and_record(uid, max_requests=max_rpm)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded. Please wait {retry_after}s before asking again.",
            headers={"Retry-After": str(retry_after)},
        )

    if not chat_circuit_breaker.allow():
        raise HTTPException(status_code=503, detail="Assistant temporarily recovering. Please retry in 30s.")

    try:
        clean_query = validate_chat_input(req.query)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if not _SSE_CONCURRENCY_SEM.acquire(blocking=False):
        raise HTTPException(
            status_code=503,
            detail="Assistant is currently serving too many concurrent streams. Please retry shortly.",
        )

    def _guarded_stream():
        try:
            yield from ChatOrchestrator.ask_stream(
                current_user=current_user,
                query=clean_query,
                session_id=req.session_id,
                student_id=req.student_id,
                branch_id=req.branch_id,
            )
        finally:
            _SSE_CONCURRENCY_SEM.release()

    return StreamingResponse(
        _guarded_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/ask")
def ask_assistant(
    req: ChatAskRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    _assert_mark_ai_enabled(current_user)

    _assert_not_exam_locked(current_user)

    mode, _rss_mb, grading_active = ModeController.get_mode()
    if mode == "DEGRADED":
        reason = "batch grading is active" if grading_active else "server memory is high"
        raise HTTPException(
            status_code=503,
            detail=f"Assistant temporarily paused ({reason}). Please try again shortly.",
        )

    uid = str(current_user.get("sub") or current_user.get("user_id") or current_user.get("id") or "anon")
    max_rpm = 5 if mode == "LIMITED" else 12
    allowed, retry_after = chat_rate_limiter.check_and_record(uid, max_requests=max_rpm)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded. Please wait {retry_after}s before asking again.",
            headers={"Retry-After": str(retry_after)},
        )

    if not chat_circuit_breaker.allow():
        raise HTTPException(status_code=503, detail="Assistant temporarily recovering. Please retry in 30s.")

    try:
        clean_query = validate_chat_input(req.query)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return ChatOrchestrator.ask(
        current_user=current_user,
        query=clean_query,
        session_id=req.session_id,
        student_id=req.student_id,
        branch_id=req.branch_id,
    )


@router.post("/transcribe")
async def transcribe_voice(
    audio: UploadFile = File(...),
    lang: str = Form("auto"),
    duration_sec: Optional[float] = Form(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Transcribe a short voice clip in memory (no disk, no retention, no transcript logs)."""
    _assert_mark_ai_enabled(current_user)

    _assert_not_exam_locked(current_user)

    if current_user.get("role") not in VOICE_ROLES:
        raise HTTPException(
            status_code=403,
            detail="Voice transcription is scoped to student, parent, and academic staff roles.",
        )

    if lang not in ALLOWED_LANGUAGES:
        raise HTTPException(status_code=400, detail="Unsupported language. Use en-IN, hi-IN, mr-IN, or auto.")

    if duration_sec is not None and duration_sec > MAX_DURATION_SECONDS:
        raise HTTPException(status_code=400, detail="Voice clip exceeds 25 second limit.")

    mode, _rss_mb, grading_active = ModeController.get_mode()
    if mode == "DEGRADED":
        raise HTTPException(status_code=503, detail=VOICE_DEGRADED_MESSAGE)

    uid = str(current_user.get("sub") or current_user.get("user_id") or current_user.get("id") or "anon")
    allowed, retry_after = _voice_rate_limiter.check_and_record(uid, max_requests=10)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Too many voice notes. Please wait {retry_after}s and try again.",
            headers={"Retry-After": str(retry_after)},
        )

    try:
        mime_type = normalize_mime_type(audio.content_type)
    except UnsupportedAudioType as exc:
        raise HTTPException(status_code=415, detail=str(exc))

    # Bounded chunked read: abort the moment the clip crosses the in-memory cap.
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await audio.read(32 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_AUDIO_BYTES:
            raise HTTPException(status_code=413, detail="Audio exceeds the 500 KB limit.")
        chunks.append(chunk)
    audio_bytes = b"".join(chunks)

    if len(audio_bytes) < MIN_AUDIO_BYTES:
        raise HTTPException(status_code=400, detail="Recording too short or empty.")

    # No DB session is held across the provider call.
    try:
        result = await run_in_threadpool(transcribe_audio, audio_bytes, mime_type, lang)
    except UnsupportedAudioType as exc:
        raise HTTPException(status_code=415, detail=str(exc))
    except TranscriptionUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    # Short post-call session for telemetry only (no audio, no transcript).
    try:
        with get_chat_session() as db:
            db.add(
                ApiUsageEvent(
                    id=f"use_{uuid.uuid4().hex[:12]}",
                    timestamp=get_iso_now(),
                    exam_id=None,
                    batch_id=None,
                    submission_id=None,
                    request_purpose="chat_transcribe",
                    model_name=result.get("model") or "unknown",
                    input_tokens=int(result.get("input_tokens") or 0),
                    output_tokens=int(result.get("output_tokens") or 0),
                    duration_ms=int(float(duration_sec or 0) * 1000),
                    success=1,
                    pricing_version="v1",
                )
            )
            db.commit()
    except Exception:
        # Telemetry must never break a successful transcription.
        pass

    return {
        "text": result.get("text") or "",
        "lang": lang,
        "duration_sec": round(float(duration_sec), 1) if duration_sec is not None else 0.0,
    }
