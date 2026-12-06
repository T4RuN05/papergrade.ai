"""Multi-Role RAG Assistant Router (Feature-flagged via CHAT_ENABLED=0 by default)."""

import os
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import desc, select

from backend.app.chat.orchestrator import ChatOrchestrator
from backend.app.db.models import ChatSession
from backend.app.db.session import get_session
from backend.app.services.auth import get_current_user

router = APIRouter(prefix="/api/chat", tags=["Chat RAG"])


class ChatAskRequest(BaseModel):
    query: str
    session_id: Optional[str] = None
    student_id: Optional[str] = None
    branch_id: Optional[str] = None


@router.get("/status")
def get_chat_status(current_user: Dict[str, Any] = Depends(get_current_user)):
    enabled = os.getenv("CHAT_ENABLED", "0") == "1"
    return {
        "chat_enabled": enabled,
        "role": current_user.get("role"),
    }


@router.get("/sessions")
def list_chat_sessions(current_user: Dict[str, Any] = Depends(get_current_user)):
    uid = current_user.get("sub") or current_user.get("user_id") or current_user.get("id")
    with get_session() as db:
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


@router.post("/ask")
def ask_assistant(
    req: ChatAskRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if os.getenv("CHAT_ENABLED", "0") != "1":
        raise HTTPException(
            status_code=503,
            detail="Multi-Role RAG Assistant is staged behind CHAT_ENABLED=0.",
        )
    return ChatOrchestrator.ask(
        current_user=current_user,
        query=req.query,
        session_id=req.session_id,
        student_id=req.student_id,
        branch_id=req.branch_id,
    )
