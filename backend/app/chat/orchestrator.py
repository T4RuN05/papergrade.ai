"""ChatOrchestrator for Multi-Role RAG Assistant (Never holds DB across LLM I/O)."""

from __future__ import annotations

import json
import os
import uuid
from typing import Any, Dict, List, Optional

from google import genai
from google.genai import types

from backend.app.chat.context import build_role_context
from backend.app.chat.vector_store import embed_query, search_kb
from backend.app.config import settings
from backend.app.db.base import get_iso_now
from backend.app.db.models import ApiUsageEvent, ChatMessage, ChatSession
from backend.app.db.session import get_chat_session


def _system_prompt(role: str) -> str:
    base = (
        "You are PaperGrade AI's academic assistant. Answer concisely and accurately using ONLY "
        "the provided analytics JSON and Knowledge Base excerpts. Never invent marks, ranks, or policies."
    )
    if role == "STUDENT":
        return base + " Never mention class ranks, batch averages, or other students."
    if role == "PARENT":
        return base + " Use plain, supportive language for parents. Never reveal class ranks or peer names."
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
            ctx = build_role_context(db, current_user, student_id=student_id, branch_id=branch_id)
            if not session_id:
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
                        id=f"aue_{uuid.uuid4().hex[:12]}",
                        institute_id=inst_id,
                        branch_id=branch_id,
                        exam_id=None,
                        batch_id=None,
                        submission_id=None,
                        operation="KB_EMBED_QUERY",
                        model_name="gemini-embedding-001",
                        status="SUCCESS",
                        input_tokens=max(1, len(query.strip()) // 4),
                        output_tokens=0,
                        created_at=get_iso_now(),
                    )
                )
                db.commit()

        # 4. Network I/O: LLM generation (no DB session held)
        api_key = os.getenv("GEMINI_API_KEY") or getattr(settings, "GEMINI_API_KEY", None)
        model_name = os.getenv("CHAT_MODEL", "gemini-2.5-flash-lite")
        reply_text = "I could not generate a response right now."
        in_tokens = 0
        out_tokens = 0
        llm_status = "SKIPPED"
        if api_key:
            client = genai.Client(api_key=api_key)
            prompt = (
                f"ROLE: {role}\n"
                f"ANALYTICS_CONTEXT:\n{json.dumps(ctx.get('analytics', {}), default=str)[:6000]}\n\n"
                f"KNOWLEDGE_BASE_EXCERPTS:\n{json.dumps(kb_hits, default=str)[:4000]}\n\n"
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
                        id=f"aue_{uuid.uuid4().hex[:12]}",
                        institute_id=inst_id,
                        branch_id=branch_id,
                        exam_id=None,
                        batch_id=None,
                        submission_id=None,
                        operation=chat_op,
                        model_name=model_name,
                        status=llm_status,
                        input_tokens=in_tokens,
                        output_tokens=out_tokens,
                        created_at=get_iso_now(),
                    )
                )
            db.commit()

        return {
            "session_id": session_id,
            "role": role,
            "reply": reply_text,
            "sources": [{"title": h["title"], "doc_type": h["doc_type"], "score": h["score"]} for h in kb_hits],
        }
