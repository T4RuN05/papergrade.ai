"""Multi-Role RAG Assistant Router (Feature-flagged via CHAT_ENABLED=0 by default)."""

import os
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import asc, desc, select

from backend.app.chat.guardrails import (
    ModeController,
    chat_circuit_breaker,
    chat_rate_limiter,
    validate_chat_input,
)
from backend.app.chat.orchestrator import ChatOrchestrator
from backend.app.db.models import ChatMessage, ChatSession
from backend.app.db.session import get_chat_session
from backend.app.services.auth import get_current_user

router = APIRouter(prefix="/api/chat", tags=["Chat RAG"])


class ChatAskRequest(BaseModel):
    query: str
    session_id: Optional[str] = None
    student_id: Optional[str] = None
    branch_id: Optional[str] = None


@router.get("/status")
def get_chat_status(current_user: Dict[str, Any] = Depends(get_current_user)):
    enabled = os.getenv("CHAT_ENABLED", "1") == "1"
    mode, rss_mb, grading_active = ModeController.get_mode()
    return {
        "chat_enabled": enabled,
        "role": current_user.get("role"),
        "mode": mode,
        "rss_mb": rss_mb,
        "grading_active": grading_active,
    }


@router.get("/sessions")
def list_chat_sessions(current_user: Dict[str, Any] = Depends(get_current_user)):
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
        return {
            "session_id": session_id,
            "messages": [
                {"id": r.id, "sender": r.sender, "text": r.content, "created_at": r.created_at}
                for r in rows
            ],
        }


@router.post("/stream")
def stream_assistant(
    req: ChatAskRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if os.getenv("CHAT_ENABLED", "1") != "1":
        raise HTTPException(
            status_code=503,
            detail="Multi-Role RAG Assistant is staged behind CHAT_ENABLED=0.",
        )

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

    return StreamingResponse(
        ChatOrchestrator.ask_stream(
            current_user=current_user,
            query=clean_query,
            session_id=req.session_id,
            student_id=req.student_id,
            branch_id=req.branch_id,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/ask")
def ask_assistant(
    req: ChatAskRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if os.getenv("CHAT_ENABLED", "1") != "1":
        raise HTTPException(
            status_code=503,
            detail="Multi-Role RAG Assistant is staged behind CHAT_ENABLED=0.",
        )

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

    return ChatOrchestrator.ask(
        current_user=current_user,
        query=req.query,
        session_id=req.session_id,
        student_id=req.student_id,
        branch_id=req.branch_id,
    )
