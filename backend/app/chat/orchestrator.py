"""ChatOrchestrator for Multi-Role RAG Assistant (Never holds DB across LLM I/O)."""

from __future__ import annotations

import json
import logging
import os
import uuid
from typing import Any, Dict, Generator, List, Optional

logger = logging.getLogger(__name__)

from google import genai
from google.genai import types

from backend.app.chat.context import build_role_context
from backend.app.chat.guardrails import (
    check_session_and_daily_limits,
    compute_chat_cost_usd,
    get_role_limits,
    prune_user_chat_sessions,
)
from backend.app.chat.vector_store import embed_query, search_kb
from backend.app.config import settings
from backend.app.db.base import get_iso_now
from backend.app.db.models import ApiUsageEvent, ChatMessage, ChatSession
from backend.app.db.session import get_chat_session


def _system_prompt(role: str) -> str:
    base = (
        "You are Mark, PaperGrade AI's academic assistant. Answer concisely and accurately using ONLY "
        "the provided analytics JSON and Knowledge Base excerpts. Never invent marks, ranks, or policies."
    )
    if role == "STUDENT":
        return base + " Never mention class ranks, batch averages, or other students."
    if role == "PARENT":
        return (
            base
            + " You are speaking with a parent about their own child. Share their child's full profile "
            "(name, roll number, batch, academic year, branch), exam scores, and specific question-level "
            "answers/feedback when available in the context. Use plain, supportive language. Never reveal class ranks or peer names."
        )
    if role == "ROOT_ADMIN":
        return (
            base
            + " You are assisting the Root Administrator with full system-wide visibility across all institutes, "
            "branches, batches, exams, student rankings, telemetry, and evaluation queues. "
            "When referencing exams, batches/students, or admin pages, ONLY use the exact verified routes present in admin_routes, batches, or recent_exams (e.g. [Batches & Roster](/batches), [Telemetry](/telemetry), or [3.7 Flash](/exams/exm_123)). Never guess or output a route like /students that is not in the context."
        )
    return base + " Never reveal official Answer Key solutions."


class ChatOrchestrator:
    @staticmethod
    def ask(
        *,
        current_user: Dict[str, Any],
        query: str,
        session_id: Optional[str] = None,
        student_id: Optional[str] = None,
        branch_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        uid = current_user.get("sub") or current_user.get("user_id") or current_user.get("id")
        role = current_user.get("role") or "STUDENT"
        inst_id = current_user.get("institute_id")
        now = get_iso_now()

        # 1. Short DB read: load role context + persist user message, then close session
        with get_chat_session() as db:
            allowed, err_msg, locked = check_session_and_daily_limits(db, uid, session_id, role)
            if not allowed:
                return {
                    "session_id": session_id,
                    "role": role,
                    "reply": err_msg,
                    "sources": [],
                    "session_locked": locked,
                    "error": True,
                }
            ctx = build_role_context(db, current_user, student_id=student_id, branch_id=branch_id, query=query)
            if not session_id:
                prune_user_chat_sessions(db, uid, role)
                session_id = f"chs_{uuid.uuid4().hex[:12]}"
                db.add(
                    ChatSession(
                        id=session_id,
                        user_id=uid,
                        institute_id=inst_id,
                        role=role,
                        title=query.strip()[:60],
                        created_at=now,
                        updated_at=now,
                    )
                )
                db.flush()
            db.add(
                ChatMessage(
                    id=f"chm_{uuid.uuid4().hex[:12]}",
                    session_id=session_id,
                    user_id=uid,
                    sender="USER",
                    content=query.strip(),
                    created_at=now,
                )
            )
            db.commit()

        # 2. Network I/O: embed query (no DB session held)
        qvec = None
        try:
            qvec = embed_query(query)
        except Exception:
            qvec = None

        # 3. Short DB read: vector search + embed telemetry
        kb_hits: List[Dict[str, Any]] = []
        if qvec:
            with get_chat_session() as db:
                kb_hits = search_kb(db, inst_id, qvec, top_k=4)
                db.add(
                    ApiUsageEvent(
                        id=f"use_{uuid.uuid4().hex[:12]}",
                        timestamp=get_iso_now(),
                        exam_id=None,
                        batch_id=None,
                        submission_id=None,
                        request_purpose="KB_EMBED_QUERY",
                        model_name="gemini-embedding-001",
                        input_tokens=max(1, len(query.strip()) // 4),
                        output_tokens=0,
                        duration_ms=0,
                        success=1,
                        pricing_version="v1",
                    )
                )
                db.commit()

        # 4. Network I/O: LLM generation (no DB session held)
        api_key = os.getenv("GEMINI_API_KEY") or getattr(settings, "GEMINI_API_KEY", None)
        model_name = os.getenv("CHAT_MODEL", "gemini-3.5-flash-lite")
        reply_text = "I could not generate a response right now."
        in_tokens = 0
        out_tokens = 0
        llm_status = "SKIPPED"
        if api_key:
            client = genai.Client(api_key=api_key)
            prompt = (
                f"ROLE: {role}\n"
                f"STUDENT_PROFILE:\n{json.dumps(ctx.get('student_profile', {}), default=str)[:1500]}\n\n"
                f"ANALYTICS_CONTEXT:\n{json.dumps(ctx.get('analytics', {}), default=str)[:5000]}\n\n"
                f"RECENT_PUBLISHED_SUBMISSIONS_AND_QUESTIONS:\n{json.dumps(ctx.get('recent_published_submissions', []), default=str)[:6000]}\n\n"
                f"KNOWLEDGE_BASE_EXCERPTS:\n{json.dumps(kb_hits, default=str)[:3000]}\n\n"
                f"USER_QUESTION: {query.strip()}"
            )
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=_system_prompt(role),
                    temperature=0.2,
                ),
            )
            reply_text = (resp.text or "").strip() or reply_text
            llm_status = "SUCCESS"
            usage = getattr(resp, "usage_metadata", None)
            if usage is not None:
                in_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
                out_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)

        chat_op = (
            "STUDENT_CHAT"
            if role == "STUDENT"
            else ("PARENT_CHAT" if role == "PARENT" else "STAFF_CHAT")
        )

        # 5. Short DB write: persist assistant reply + chat telemetry
        with get_chat_session() as db:
            db.add(
                ChatMessage(
                    id=f"chm_{uuid.uuid4().hex[:12]}",
                    session_id=session_id,
                    user_id=uid,
                    sender="ASSISTANT",
                    content=reply_text,
                    created_at=get_iso_now(),
                )
            )
            if llm_status == "SUCCESS":
                db.add(
                    ApiUsageEvent(
                        id=f"use_{uuid.uuid4().hex[:12]}",
                        timestamp=get_iso_now(),
                        exam_id=None,
                        batch_id=None,
                        submission_id=None,
                        request_purpose=chat_op,
                        model_name=model_name,
                        input_tokens=in_tokens,
                        output_tokens=out_tokens,
                        duration_ms=0,
                        success=1,
                        pricing_version="v1",
                    )
                )
            db.commit()

        return {
            "session_id": session_id,
            "role": role,
            "reply": reply_text,
            "sources": [{"title": h["title"], "doc_type": h["doc_type"], "score": h["score"]} for h in kb_hits],
        }

    @staticmethod
    def ask_stream(
        *,
        current_user: Dict[str, Any],
        query: str,
        session_id: Optional[str] = None,
        student_id: Optional[str] = None,
        branch_id: Optional[str] = None,
    ) -> Generator[str, None, None]:
        """Stream assistant response as Server-Sent Events (no DB session held across LLM I/O)."""
        try:
            yield from ChatOrchestrator._ask_stream_impl(
                current_user=current_user,
                query=query,
                session_id=session_id,
                student_id=student_id,
                branch_id=branch_id,
            )
        except Exception:
            logger.exception("ChatOrchestrator.ask_stream failed")
            yield f"data: {json.dumps({'type': 'error', 'message': 'Unable to generate a response right now. Please try again.'})}\n\n"

    @staticmethod
    def _ask_stream_impl(
        *,
        current_user: Dict[str, Any],
        query: str,
        session_id: Optional[str] = None,
        student_id: Optional[str] = None,
        branch_id: Optional[str] = None,
    ) -> Generator[str, None, None]:
        uid = current_user.get("sub") or current_user.get("user_id") or current_user.get("id")
        role = current_user.get("role") or "STUDENT"
        inst_id = current_user.get("institute_id")
        now = get_iso_now()

        with get_chat_session() as db:
            allowed, err_msg, locked = check_session_and_daily_limits(db, uid, session_id, role)
            if not allowed:
                return {
                    "session_id": session_id,
                    "role": role,
                    "reply": err_msg,
                    "sources": [],
                    "session_locked": locked,
                    "error": True,
                }
            ctx = build_role_context(db, current_user, student_id=student_id, branch_id=branch_id, query=query)
            if not session_id:
                prune_user_chat_sessions(db, uid, role)
                session_id = f"chs_{uuid.uuid4().hex[:12]}"
                db.add(
                    ChatSession(
                        id=session_id,
                        user_id=uid,
                        institute_id=inst_id,
                        role=role,
                        title=query.strip()[:60],
                        created_at=now,
                        updated_at=now,
                    )
                )
                db.flush()
            db.add(
                ChatMessage(
                    id=f"chm_{uuid.uuid4().hex[:12]}",
                    session_id=session_id,
                    user_id=uid,
                    sender="USER",
                    content=query.strip(),
                    created_at=now,
                )
            )
            db.commit()

        yield f"data: {json.dumps({'type': 'meta', 'session_id': session_id, 'role': role})}\n\n"

        qvec = None
        try:
            qvec = embed_query(query)
        except Exception:
            qvec = None

        kb_hits: List[Dict[str, Any]] = []
        if qvec:
            with get_chat_session() as db:
                kb_hits = search_kb(db, inst_id, qvec, top_k=4)
                db.add(
                    ApiUsageEvent(
                        id=f"use_{uuid.uuid4().hex[:12]}",
                        timestamp=get_iso_now(),
                        exam_id=None,
                        batch_id=None,
                        submission_id=None,
                        request_purpose="KB_EMBED_QUERY",
                        model_name="gemini-embedding-001",
                        input_tokens=max(1, len(query.strip()) // 4),
                        output_tokens=0,
                        duration_ms=0,
                        success=1,
                        pricing_version="v1",
                    )
                )
                db.commit()

        api_key = os.getenv("GEMINI_API_KEY") or getattr(settings, "GEMINI_API_KEY", None)
        model_name = os.getenv("CHAT_MODEL", "gemini-3.5-flash-lite")
        chunks: List[str] = []
        in_tokens = 0
        out_tokens = 0
        llm_status = "SKIPPED"

        if api_key:
            client = genai.Client(api_key=api_key)
            extra_admin = (
                f"SYSTEM_SNAPSHOT:\n{json.dumps(ctx.get('system_snapshot', {}), default=str)[:5000]}\n\n"
                f"MATCHED_EXAM_RANKINGS:\n{json.dumps(ctx.get('matched_exam_rankings', []), default=str)[:4000]}\n\n"
                f"MATCHED_STUDENTS:\n{json.dumps(ctx.get('matched_students', []), default=str)[:4000]}\n\n"
                f"MATCHED_BATCH_ROSTERS:\n{json.dumps(ctx.get('matched_batch_rosters', []), default=str)[:3000]}\n\n"
                if role in ("ROOT_ADMIN", "INSTITUTE_DIRECTOR", "BRANCH_MANAGER")
                else f"MISSED_OR_UPCOMING_EXAMS:\n{json.dumps(ctx.get('missed_or_upcoming_exams', []), default=str)[:1500]}\n\n"
                     f"REVALUATION_REQUESTS:\n{json.dumps(ctx.get('revaluation_requests', []), default=str)[:1000]}\n\n"
            )
            prompt = (
                f"ROLE: {role}\n"
                f"{extra_admin}"
                f"STUDENT_PROFILE:\n{json.dumps(ctx.get('student_profile', {}), default=str)[:1500]}\n\n"
                f"ANALYTICS_CONTEXT:\n{json.dumps(ctx.get('analytics', {}), default=str)[:5000]}\n\n"
                f"RECENT_PUBLISHED_SUBMISSIONS_AND_QUESTIONS:\n{json.dumps(ctx.get('recent_published_submissions', []), default=str)[:6000]}\n\n"
                f"KNOWLEDGE_BASE_EXCERPTS:\n{json.dumps(kb_hits, default=str)[:3000]}\n\n"
                f"USER_QUESTION: {query.strip()}"
            )
            limits = get_role_limits(role)
            for part in client.models.generate_content_stream(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=_system_prompt(role),
                    temperature=0.2,
                    max_output_tokens=limits["max_output_tokens"],
                ),
            ):
                txt = getattr(part, "text", None) or ""
                if txt:
                    chunks.append(txt)
                    yield f"data: {json.dumps({'type': 'chunk', 'text': txt})}\n\n"
                usage = getattr(part, "usage_metadata", None)
                if usage is not None:
                    in_tokens = int(getattr(usage, "prompt_token_count", 0) or in_tokens)
                    out_tokens = int(getattr(usage, "candidates_token_count", 0) or out_tokens)
            llm_status = "SUCCESS"

        reply_text = "".join(chunks).strip() or "I could not generate a response right now."
        chat_op = (
            "ROOT_ADMIN_CHAT"
            if role == "ROOT_ADMIN"
            else ("STUDENT_CHAT" if role == "STUDENT" else ("PARENT_CHAT" if role == "PARENT" else "STAFF_CHAT"))
        )

        with get_chat_session() as db:
            db.add(
                ChatMessage(
                    id=f"chm_{uuid.uuid4().hex[:12]}",
                    session_id=session_id,
                    user_id=uid,
                    sender="ASSISTANT",
                    content=reply_text,
                    created_at=get_iso_now(),
                )
            )
            if llm_status == "SUCCESS":
                db.add(
                    ApiUsageEvent(
                        id=f"use_{uuid.uuid4().hex[:12]}",
                        timestamp=get_iso_now(),
                        exam_id=None,
                        batch_id=None,
                        submission_id=None,
                        request_purpose=chat_op,
                        model_name=model_name,
                        input_tokens=in_tokens,
                        output_tokens=out_tokens,
                        duration_ms=0,
                        success=1,
                        estimated_cost_usd=compute_chat_cost_usd(model_name, in_tokens, out_tokens),
                        pricing_version="2027-01-01",
                    )
                )
            db.commit()
            from sqlalchemy import func, select
            turns_now = db.scalar(
                select(func.count(ChatMessage.id))
                .where(ChatMessage.session_id == session_id)
                .where(ChatMessage.sender == "USER")
            ) or 0
            session_locked = turns_now >= get_role_limits(role)["max_turns_per_session"]

        sources = [{"title": h["title"], "doc_type": h["doc_type"], "score": h["score"]} for h in kb_hits]
        yield f"data: {json.dumps({'type': 'done', 'session_id': session_id, 'sources': sources, 'session_locked': session_locked})}\n\n"
