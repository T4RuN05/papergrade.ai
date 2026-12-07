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

from backend.app.chat.artifacts import build_artifacts, narrative_hint
from backend.app.chat.context import build_role_context
from backend.app.chat.key_pool import get_ordered_chat_keys, mark_key_unhealthy
from backend.app.chat.guardrails import (
    check_pre_llm_refusal,
    check_session_and_daily_limits,
    compute_chat_cost_usd,
    get_role_limits,
    prune_user_chat_sessions,
)
from backend.app.chat.vector_store import embed_query, search_kb
from backend.app.db.base import get_iso_now
from backend.app.db.models import ApiUsageEvent, ChatMessage, ChatSession
from backend.app.db.session import get_chat_session


def _system_prompt(role: str) -> str:
    base = (
        "You are Mark, PaperGrade AI's academic assistant. Answer concisely and accurately using ONLY "
        "the provided context JSON, prior conversation turns, and Knowledge Base excerpts. Never invent marks, ranks, policies, or routes. "
        "Treat evaluated criterion verdicts (PASS | PARTIAL | FAIL), awarded marks, and criterion_evidence quotes as the authoritative grading record — NEVER re-grade an answer or tell anyone the grading engine was wrong. "
        "If a student or parent claims handwriting was misread or disagrees with a quoted line (especially if low_confidence_reading is true), calmly direct them to inspect the checked paper and file a 7-day human revaluation request without predicting or promising any mark change. "
        "Never claim per-question time spent, never claim daily classroom attendance (phrase missed tests strictly as 'Missed <exam>' or 'Did not submit'), and never reveal official Answer Key solutions or personal fee/refund advice."
    )
    if role == "STUDENT":
        return (
            base
            + " You may share the student's own batch_rank and batch_total_ranked when present in the context for published exams. "
            "Never mention peer names, toppers, other students' scores, or institute-wide rankings. "
            "Never print raw database IDs (like sub_..., stu_..., exam_...) in visible text. "
            "Whenever referencing a paper or portal page, ALWAYS format it as a clickable markdown link using the exact literal path from portal_routes, recent_published_submissions[*].route, pending_submissions[*].route, or revaluation_requests[*].route "
            "(e.g. [Pair of Straight Lines (POSL) Test](/student/submissions/sub_123), [Past Exams](/student/portal?tab=exams), [Analytics](/student/analytics), [Revaluations](/student/revaluation)). "
            "NEVER output template placeholders like {past_exams} or {analytics}, and NEVER write plain backtick paths like `/student/revaluation`."
        )
    if role == "PARENT":
        return (
            base
            + " You are speaking with a parent about their own child. Share their child's profile, exam scores, batch_rank (within their batch when present), anonymized batch_average_pct (when present), live windows, deadlines, and question-level rubric rationales. "
            "Use plain, supportive language and avoid technical grading jargon. Never reveal peer names, toppers, other students' scores, or institute-wide rankings. "
            "Never print raw database IDs in visible text. Always format page or paper references as clickable markdown links using exact literal paths from portal_routes or submissions (e.g. [Past Exams](/parent/portal?tab=exams), [Analytics](/parent/analytics)), never {placeholders} or backtick paths."
        )
    return base + " Never reveal official Answer Key solutions."


def _load_prior_turns(db, session_id: Optional[str], limit: int = 8) -> List[Dict[str, str]]:
    """Fetch recent conversation turns for multi-turn memory before inserting the current query.

    Token hygiene: only ``content`` is projected. ``artifacts_json`` is never read or
    serialized into the prompt, so card payloads cost zero history tokens.
    """
    if not session_id:
        return []
    from sqlalchemy import desc, select
    rows = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(desc(ChatMessage.created_at))
        .limit(limit)
    ).all()
    return [
        {"role": "model" if r.sender == "ASSISTANT" else "user", "text": (r.content or "")[:1200]}
        for r in reversed(rows)
        if r.content
    ]


def _build_prompt_payload(
    role: str,
    ctx: Dict[str, Any],
    kb_hits: List[Dict[str, Any]],
    query: str,
    artifacts: Optional[List[Dict[str, Any]]] = None,
) -> str:
    # Defense in depth: artifact_pii is server-side hydration data (names, roll
    # numbers) and must never be serialized into the LLM prompt.
    ctx = {k: v for k, v in ctx.items() if k != "artifact_pii"}
    extra_block = (
        f"SYSTEM_SNAPSHOT:\n{json.dumps(ctx.get('system_snapshot', {}), default=str)[:5000]}\n\n"
        f"MATCHED_EXAM_RANKINGS:\n{json.dumps(ctx.get('matched_exam_rankings', []), default=str)[:4000]}\n\n"
        f"MATCHED_STUDENTS:\n{json.dumps(ctx.get('matched_students', []), default=str)[:4000]}\n\n"
        f"MATCHED_BATCH_ROSTERS:\n{json.dumps(ctx.get('matched_batch_rosters', []), default=str)[:3000]}\n\n"
        if role in ("ROOT_ADMIN", "INSTITUTE_DIRECTOR", "BRANCH_MANAGER")
        else (
            f"PORTAL_ROUTES:\n{json.dumps(ctx.get('portal_routes', {}), default=str)[:800]}\n\n"
            f"LIVE_WINDOWS:\n{json.dumps(ctx.get('live_windows', []), default=str)[:1200]}\n\n"
            f"PENDING_SUBMISSIONS:\n{json.dumps(ctx.get('pending_submissions', []), default=str)[:1200]}\n\n"
            f"MISSED_OR_UPCOMING_EXAMS:\n{json.dumps(ctx.get('missed_or_upcoming_exams', []), default=str)[:1500]}\n\n"
            f"REVALUATION_REQUESTS:\n{json.dumps(ctx.get('revaluation_requests', []), default=str)[:1500]}\n\n"
            f"DRIVE_BACKUP_SUMMARY:\n{json.dumps(ctx.get('drive_backup_summary', {}), default=str)[:400]}\n\n"
        )
    )
    return (
        f"ROLE: {role}\n"
        f"{extra_block}"
        f"STUDENT_PROFILE:\n{json.dumps(ctx.get('student_profile', {}), default=str)[:1500]}\n\n"
        f"ANALYTICS_CONTEXT:\n{json.dumps(ctx.get('analytics', {}), default=str)[:5000]}\n\n"
        f"RECENT_PUBLISHED_SUBMISSIONS_AND_QUESTIONS:\n{json.dumps(ctx.get('recent_published_submissions', []), default=str)[:12000]}\n\n"
        f"KNOWLEDGE_BASE_EXCERPTS:\n{json.dumps(kb_hits, default=str)[:3000]}\n\n"
        f"USER_QUESTION: {query.strip()}"
        + (f"\n\n{narrative_hint(artifacts)}" if artifacts else "")
    )


def _build_gemini_contents(prior_turns: List[Dict[str, str]], prompt: str) -> List[types.Content]:
    contents: List[types.Content] = [
        types.Content(role=t["role"], parts=[types.Part.from_text(text=t["text"])])
        for t in prior_turns
    ]
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=prompt)]))
    return contents


def _generation_config(role: str, model_name: str, max_output_tokens: Optional[int] = None):
    """Static system prompt first (cache-friendly) + Gemini 3.x LOW thinking."""
    kwargs: Dict[str, Any] = {
        "system_instruction": _system_prompt(role),
        "temperature": 0.2,
    }
    if max_output_tokens:
        kwargs["max_output_tokens"] = max_output_tokens
    # Only Gemini 3.x/4.x accept thinking_level. Never send it to gemini-2.x or
    # OpenAI-compatible models (Qwen etc.) routed through the same client.
    if (model_name or "").strip().lower().startswith(("gemini-3", "gemini-4")):
        # LOW, never MINIMAL: stateless multi-turn history has no thought signatures,
        # and thinking tokens are billed inside max_output_tokens.
        try:
            kwargs["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
        except TypeError:  # older google-genai without thinking_level
            logger.warning("google-genai lacks thinking_level; falling back to default thinking")
    return types.GenerateContentConfig(**kwargs)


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

        # 0. Pre-LLM zero-cost refusal guardrails (R-01, R-03, R-07)
        pre_refusal = check_pre_llm_refusal(query, role)
        if pre_refusal is not None:
            ref_code, ref_msg = pre_refusal
            with get_chat_session() as db:
                if not session_id:
                    prune_user_chat_sessions(db, uid, role)
                    session_id = f"chs_{uuid.uuid4().hex[:12]}"
                    db.add(ChatSession(id=session_id, user_id=uid, institute_id=inst_id, role=role, title=query.strip()[:60], created_at=now, updated_at=now))
                    db.flush()
                db.add(ChatMessage(id=f"chm_{uuid.uuid4().hex[:12]}", session_id=session_id, user_id=uid, sender="USER", content=query.strip(), created_at=now))
                db.add(ChatMessage(id=f"chm_{uuid.uuid4().hex[:12]}", session_id=session_id, user_id=uid, sender="ASSISTANT", content=ref_msg, created_at=get_iso_now()))
                db.commit()
            return {"session_id": session_id, "role": role, "reply": ref_msg, "sources": [], "refusal_code": ref_code}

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
            prior_turns = _load_prior_turns(db, session_id)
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

        # 1b. Deterministic cards from verified SQL/snapshots (0 LLM tokens).
        artifacts = build_artifacts(role, query, ctx)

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
        keys = get_ordered_chat_keys()
        model_name = os.getenv("CHAT_MODEL", "gemini-3.5-flash-lite")
        reply_text = "I could not generate a response right now."
        in_tokens = 0
        out_tokens = 0
        llm_status = "SKIPPED"
        if keys:
            prompt = _build_prompt_payload(role, ctx, kb_hits, query, artifacts)
            contents = _build_gemini_contents(prior_turns, prompt)
            config = _generation_config(role, model_name)
            for api_key in keys:
                try:
                    client = genai.Client(api_key=api_key)
                    resp = client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=config,
                    )
                    reply_text = (resp.text or "").strip() or reply_text
                    llm_status = "SUCCESS"
                    usage = getattr(resp, "usage_metadata", None)
                    if usage is not None:
                        in_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
                        out_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
                    break
                except Exception as exc:
                    mark_key_unhealthy(api_key)
                    logger.warning("Mark LLM call failed for key ...%s (%s); trying next key", api_key[-4:], exc)
            else:
                # DEGRADED fallback: verified SQL artifacts still return normally.
                logger.error("All Mark chat API keys failed; serving SQL artifacts only")
                llm_status = "FALLBACK"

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
                    artifacts_json=json.dumps(artifacts) if artifacts else None,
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
            "artifacts": artifacts,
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

        # 0. Pre-LLM zero-cost refusal guardrails (R-01, R-03, R-07)
        pre_refusal = check_pre_llm_refusal(query, role)
        if pre_refusal is not None:
            _ref_code, ref_msg = pre_refusal
            with get_chat_session() as db:
                if not session_id:
                    prune_user_chat_sessions(db, uid, role)
                    session_id = f"chs_{uuid.uuid4().hex[:12]}"
                    db.add(ChatSession(id=session_id, user_id=uid, institute_id=inst_id, role=role, title=query.strip()[:60], created_at=now, updated_at=now))
                    db.flush()
                db.add(ChatMessage(id=f"chm_{uuid.uuid4().hex[:12]}", session_id=session_id, user_id=uid, sender="USER", content=query.strip(), created_at=now))
                db.add(ChatMessage(id=f"chm_{uuid.uuid4().hex[:12]}", session_id=session_id, user_id=uid, sender="ASSISTANT", content=ref_msg, created_at=get_iso_now()))
                db.commit()
            yield f"data: {json.dumps({'type': 'meta', 'session_id': session_id, 'role': role})}\n\n"
            yield f"data: {json.dumps({'type': 'chunk', 'text': ref_msg})}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'session_id': session_id, 'sources': [], 'session_locked': False})}\n\n"
            return

        with get_chat_session() as db:
            allowed, err_msg, locked = check_session_and_daily_limits(db, uid, session_id, role)
            if not allowed:
                yield f"data: {json.dumps({'type': 'error', 'message': err_msg, 'session_locked': locked})}\n\n"
                return
            prior_turns = _load_prior_turns(db, session_id)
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

        # Cards are hydrated from verified SQL and emitted before any LLM token.
        artifacts = build_artifacts(role, query, ctx)
        if artifacts:
            yield (
                "event: artifact\n"
                f"data: {json.dumps({'type': 'artifact', 'artifacts': artifacts})}\n\n"
            )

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

        keys = get_ordered_chat_keys()
        model_name = os.getenv("CHAT_MODEL", "gemini-3.5-flash-lite")
        chunks: List[str] = []
        in_tokens = 0
        out_tokens = 0
        llm_status = "SKIPPED"

        if keys:
            limits = get_role_limits(role)
            prompt = _build_prompt_payload(role, ctx, kb_hits, query, artifacts)
            contents = _build_gemini_contents(prior_turns, prompt)
            config = _generation_config(role, model_name, limits["max_output_tokens"])
            for api_key in keys:
                try:
                    client = genai.Client(api_key=api_key)
                    for part in client.models.generate_content_stream(
                        model=model_name,
                        contents=contents,
                        config=config,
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
                    break
                except Exception as exc:
                    mark_key_unhealthy(api_key)
                    logger.warning("Mark LLM stream failed for key ...%s (%s)", api_key[-4:], exc)
                    if chunks:
                        # Already streamed partial text to client; keep SQL artifacts and stop.
                        llm_status = "FALLBACK"
                        break
            else:
                # DEGRADED fallback: already-emitted cards still render.
                logger.error("All Mark chat API keys failed during stream; keeping SQL artifacts")
                llm_status = "FALLBACK"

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
                    artifacts_json=json.dumps(artifacts) if artifacts else None,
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
