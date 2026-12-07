"""ChatOrchestrator for Multi-Role RAG Assistant (Never holds DB across LLM I/O)."""

from __future__ import annotations

import json
import logging
import os
import re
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
        "Never claim per-question time spent, never claim daily classroom attendance (phrase missed tests strictly as 'Missed <exam>' or 'Did not submit'), and never reveal official Answer Key solutions or personal fee/refund advice. "
        "Answer in the same language and script mix the user wrote in — including Hinglish, Minglish (Marathi + English) or any other blend — matching their mix rather than switching to plain English, while keeping exam names, criterion verdicts, numbers, and portal link paths exactly as given. "
        "Whenever you list things or explain something in points, always use proper Markdown list format: numbered lists (1. 2. 3.) for steps, sequences or ranked items, and bullet points (- item) for unordered points — one item per line with a blank line before the list and no inline '1)' or '•' run-on text inside a paragraph. "
        "Where-to-find and how-to questions (seeing, opening, downloading or checking a paper, result, PDF or revaluation) are answered in prose with the exact portal route — never by requesting a card."
    )
    if role == "STUDENT":
        return (
            base
            + " Speak like a friendly, encouraging study mentor. Balance any academic or grading terms with plain, everyday language—when explaining mistakes, cite the specific question or topic from the context and explain *what* went wrong simply (e.g. mixing up a +/- sign or skipping a step) rather than using vague jargon like 'execution slips' or 'algebraic sign management' alone. "
            "You may share the student's own batch_rank and batch_total_ranked when present in the context for published exams. "
            "Never mention peer names, toppers, other students' scores, or institute-wide rankings. "
            "Never print raw database IDs (like sub_..., stu_..., exam_...) in visible text. "
            "Only include portal navigation links (Dashboard, Past Exams, Analytics, Revaluations) when the student asks where to find something or when linking a specific exam/submission is directly relevant—never tack on generic portal links at the end of study, syllabus, or concept answers. "
            "Whenever you do reference a paper or portal page, format it as a clickable markdown link using the exact literal path from portal_routes, recent_published_submissions[*].route, pending_submissions[*].route, or revaluation_requests[*].route "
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


_ARTIFACT_TOOL = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="request_artifact",
            description=(
                "Request a verified, server-hydrated visual UI card ONLY when a chart, table, KPI strip, "
                "brief, or action link genuinely adds clarity (e.g. score trends, exam comparisons, "
                "question-by-question breakdowns). Do NOT call for greetings, syllabus/textbook questions, "
                "where-to-find / how-to-open navigation questions, or simple text explanations. "
                "After a call, the server attaches the card and asks you once more for a short prose answer; "
                "the call itself is never the final reply."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "artifact_type": types.Schema(
                        type=types.Type.STRING,
                        enum=[
                            "trend_line_chart",
                            "comparison_bar_chart",
                            "structured_data_table",
                            "kpi_summary_strip",
                            "printable_brief_card",
                            "action_link_card",
                        ],
                    ),
                    "subject": types.Schema(
                        type=types.Type.STRING,
                        description="Optional subject filter (e.g. Mathematics, Physics).",
                    ),
                    "exam_name": types.Schema(
                        type=types.Type.STRING,
                        description="Optional exam title filter (e.g. POSL).",
                    ),
                },
                required=["artifact_type"],
            ),
        )
    ]
)


def _generation_config(role: str, model_name: str, max_output_tokens: Optional[int] = None):
    """Static system prompt first (cache-friendly) + Gemini 3.x LOW thinking."""
    kwargs: Dict[str, Any] = {
        "system_instruction": _system_prompt(role),
        "temperature": 0.2,
    }
    if role != "ROOT_ADMIN":
        kwargs["tools"] = [_ARTIFACT_TOOL]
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


_NAV_VERB = r"(?:see|find|view|open|access|download|locate|reach|check|get|print)"
_NAV_TARGET = (
    r"(?:paper|papers|pdf|result|results|report|reports|marks|score|scores|analytics|portal|link|"
    r"page|tab|button|submission|submissions|revaluation|answer\s+sheet|checked\s+paper)"
)
_NAVIGATION_RE = re.compile(
    rf"\b(?:where|how)\b[^?]{{0,50}}\b{_NAV_VERB}\b[^?]{{0,40}}\b{_NAV_TARGET}\b"
    rf"|\bwhere\s+(?:is|are)\b[^?]{{0,40}}\b{_NAV_TARGET}\b"
    r"|\bwhich\s+(?:page|tab|link|section|button)\b"
    r"|\bnavigate\b|\bgo\s+to\s+the\s+(?:page|portal|tab)",
    re.IGNORECASE,
)


def _is_navigation_query(query: str) -> bool:
    """True for "where/how do I see or open something" questions.

    Those are answered with a portal route in prose; a card (especially a printable
    brief) is a substitution for the answer, not an answer.
    """
    return bool(_NAVIGATION_RE.search(query or ""))


_FOLLOWUP_SYSTEM = (
    "You are Mark, the academic assistant. The server has already attached any UI cards; "
    "you write only the short prose answer. Use no numbers that are not given to you."
)


def _followup_config(role: str, model_name: str, max_output_tokens: Optional[int] = None):
    """Config for the post-tool-call turn: small prompt, function calling disabled."""
    base = _generation_config(role, model_name, max_output_tokens)
    disabled = types.ToolConfig(
        function_calling_config=types.FunctionCallingConfig(mode="NONE")
    )
    try:
        return base.model_copy(
            update={
                "system_instruction": _FOLLOWUP_SYSTEM,
                "tools": None,
                "tool_config": disabled,
            }
        )
    except AttributeError:  # pragma: no cover - older pydantic
        base.system_instruction = _FOLLOWUP_SYSTEM
        base.tools = None
        base.tool_config = disabled
        return base


def _clip(value: Any, limit: int) -> str:
    text = str(value if value is not None else "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _card_numbers(card: Dict[str, Any]) -> str:
    """The handful of figures from one card that a 2-5 sentence answer needs."""
    kind = card.get("type")
    data = card.get("data") or {}
    parts: List[str] = []
    if kind == "trend_line_chart":
        for series in (data.get("series") or [])[:2]:
            points = series.get("points") or []
            if not points:
                continue
            first, last = points[0], points[-1]
            parts.append(
                f"{series.get('label') or 'series'}: {first.get('x')} {first.get('y')}"
                f"{data.get('y_unit') or ''} -> {last.get('x')} {last.get('y')}"
                f"{data.get('y_unit') or ''} ({len(points)} exams)"
            )
    elif kind == "comparison_bar_chart":
        bars = data.get("bars") or []
        parts.append(
            f"{data.get('unit') or 'value'}: "
            + "; ".join(f"{b.get('label')}={b.get('value')}" for b in bars[:6])
        )
    elif kind == "structured_data_table":
        columns = data.get("columns") or []
        rows = data.get("rows") or []
        parts.append("columns: " + ", ".join(str(c.get("label")) for c in columns))
        for row in rows[:8]:
            parts.append(
                "; ".join(f"{c.get('label')}: {row.get(c.get('key'))}" for c in columns)
            )
        if len(rows) > 8:
            parts.append(f"(+{len(rows) - 8} more rows in the card)")
    elif kind == "kpi_summary_strip":
        for item in data.get("items") or []:
            delta = item.get("delta")
            parts.append(
                f"{item.get('label')}: {item.get('value')}" + (f" ({delta})" if delta else "")
            )
    elif kind == "printable_brief_card":
        parts.append(str(data.get("header_title") or card.get("title")))
        for section in data.get("sections") or []:
            bullets = [_clip(b, 80) for b in (section.get("bullets") or [])[:2]]
            parts.append(f"{section.get('heading')}: " + " ".join(bullets))
    elif kind == "action_link_card":
        for action in data.get("actions") or []:
            parts.append(f"{action.get('label')} -> {action.get('href')}")
    return _clip("; ".join(p for p in parts if p), 350)


def _navigation_routes(
    role: str, query: str, ctx: Dict[str, Any]
) -> List[tuple[str, str]]:
    """Verified portal routes for a navigation question, from the action card."""
    try:
        cards = build_artifacts(role, query, ctx, requested_types=["action_link_card"])
    except Exception:  # pragma: no cover - defensive: routing must never break a reply
        return []
    routes: List[tuple[str, str]] = []
    for card in cards:
        for action in (card.get("data") or {}).get("actions") or []:
            href, label = action.get("href"), action.get("label")
            if href and label:
                routes.append((str(label), str(href)))
    return routes[:3]


def _followup_contents(
    query: str,
    artifacts: List[Dict[str, Any]],
    navigation: bool,
    routes: Optional[List[tuple[str, str]]] = None,
) -> List[types.Content]:
    """Small second turn that forces a prose answer after request_artifact.

    Gemini's function-calling turn ends on the call itself, so without this turn a
    card-producing reply has no text at all and looks like a non-answer. The turn is
    built from the question and the cards' figures only: replaying the full prompt
    (12k-char context, system prompt, history) costs a second full input for text that
    must not contain anything beyond those figures anyway.
    """
    lines: List[str] = [f"USER QUESTION: {_clip(query, 400)}", ""]
    if artifacts:
        lines.append(
            "VERIFIED FIGURES from the cards attached to this reply (the only numbers you may use):"
        )
        for card in artifacts[:3]:
            lines.append(f"- {card.get('title')}: {_card_numbers(card)}")
        lines.append("")
        lines.append(
            "Reply now with 2-5 sentences of prose in the same language and script mix as the question, "
            "naming the specific figures that answer it. Do not describe the card layout, do not repeat "
            "every row, and never invent a number or a name."
        )
    else:
        lines.append("No card is attached to this turn.")
        if routes:
            lines.append(
                "VERIFIED PORTAL ROUTES: "
                + "; ".join(f"{label} -> {href}" for label, href in routes)
            )
        lines.append("")
        lines.append(
            "Reply now with 2-3 sentences of prose in the same language and script mix as the question"
            + (": give the exact route above and what the user will see there." if routes else ": say which "
               "area of the portal holds it, without inventing a URL.")
            + " Do not ask the user which page they mean, and do not offer a card."
        )
    return [types.Content(role="user", parts=[types.Part.from_text(text="\n".join(lines))])]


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

        # 1b. Cards are decided after generation, exactly like /stream: Gemini calls
        # request_artifact, otherwise the query's deterministic preferences apply.
        artifacts: List[Dict[str, Any]] = []
        requested_calls: List[Dict[str, Any]] = []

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
        reply_text = "Mark is experiencing issues at the moment, please try again later."
        in_tokens = 0
        out_tokens = 0
        llm_status = "SKIPPED"
        has_text = False
        llm_client = None
        contents: List[types.Content] = []
        if keys:
            prompt = _build_prompt_payload(role, ctx, kb_hits, query, artifacts)
            contents = _build_gemini_contents(prior_turns, prompt)
            config = _generation_config(role, model_name)
            for api_key in keys:
                requested_calls = []  # never carry cards over from a failed key attempt
                try:
                    client = genai.Client(api_key=api_key)
                    resp = client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=config,
                    )
                    text = (resp.text or "").strip()
                    has_text = bool(text)
                    reply_text = text or reply_text
                    for fc in getattr(resp, "function_calls", None) or []:
                        if getattr(fc, "name", None) == "request_artifact":
                            requested_calls.append(dict(getattr(fc, "args", None) or {}))
                    llm_client = client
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

        tool_calls = list(requested_calls)
        wants_navigation = _is_navigation_query(query)
        if wants_navigation:
            # A printable brief is not an answer to "where do I see X".
            requested_calls = []
        req_types = [str(c.get("artifact_type")) for c in requested_calls if c.get("artifact_type")]
        subj = next((c.get("subject") for c in requested_calls if c.get("subject")), None)
        ex_name = next((c.get("exam_name") for c in requested_calls if c.get("exam_name")), None)
        if req_types:
            artifacts = build_artifacts(
                role,
                query,
                ctx,
                requested_types=req_types,
                subject=subj,
                exam_name=ex_name,
            )
            if not artifacts:
                # The model asked for a card this role/context cannot hydrate;
                # fall back to the query's preferences, keeping its exam/subject.
                artifacts = build_artifacts(role, query, ctx, subject=subj, exam_name=ex_name)
        if not artifacts and llm_status != "SUCCESS":
            # Outage or no keys: verified SQL cards still return. A healthy turn that
            # chose not to request a card must stay card-free.
            artifacts = build_artifacts(role, query, ctx)

        if tool_calls and not has_text and llm_client is not None:
            # The function call ended the model turn with no prose. Send one more, small
            # turn (cards' figures only, tools disabled) so the user gets an answer.
            try:
                followup = llm_client.models.generate_content(
                    model=model_name,
                    contents=_followup_contents(
                        query,
                        artifacts,
                        wants_navigation,
                        _navigation_routes(role, query, ctx) if wants_navigation else None,
                    ),
                    config=_followup_config(role, model_name),
                )
                followup_text = (followup.text or "").strip()
                if followup_text:
                    reply_text = followup_text
                    has_text = True
                    usage = getattr(followup, "usage_metadata", None)
                    if usage is not None:
                        in_tokens += int(getattr(usage, "prompt_token_count", 0) or 0)
                        out_tokens += int(getattr(usage, "candidates_token_count", 0) or 0)
            except Exception as exc:
                logger.warning("Mark follow-up after request_artifact failed (%s)", exc)

        if req_types and artifacts and not has_text:
            # Last-resort lead-in if the follow-up turn itself failed.
            reply_text = "Here's the breakdown from your records."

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

        # Artifacts are decided by Gemini tool call (or tight fallback if LLM fails)
        # and emitted AFTER streamed text so text appears first.
        artifacts: List[Dict[str, Any]] = []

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
        requested_calls: List[Dict[str, Any]] = []
        llm_client = None
        contents: List[types.Content] = []

        if keys:
            limits = get_role_limits(role)
            prompt = _build_prompt_payload(role, ctx, kb_hits, query, artifacts)
            contents = _build_gemini_contents(prior_turns, prompt)
            config = _generation_config(role, model_name, limits["max_output_tokens"])
            for api_key in keys:
                requested_calls = []  # never carry cards over from a failed key attempt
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
                        for fc in getattr(part, "function_calls", None) or []:
                            if getattr(fc, "name", None) == "request_artifact":
                                requested_calls.append(dict(getattr(fc, "args", None) or {}))
                        usage = getattr(part, "usage_metadata", None)
                        if usage is not None:
                            in_tokens = int(getattr(usage, "prompt_token_count", 0) or in_tokens)
                            out_tokens = int(getattr(usage, "candidates_token_count", 0) or out_tokens)
                    llm_client = client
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
                if not chunks:
                    fallback_msg = "Mark is experiencing issues at the moment, please try again later."
                    chunks.append(fallback_msg)
                    yield f"data: {json.dumps({'type': 'chunk', 'text': fallback_msg})}\n\n"

        # Same card decision as /ask: tool call first, then the query's preferences
        # (which also covers a DEGRADED outage and a keyless deployment).
        tool_calls = list(requested_calls)
        wants_navigation = _is_navigation_query(query)
        if wants_navigation:
            # A printable brief is not an answer to "where do I see X".
            requested_calls = []
        req_types = [str(c.get("artifact_type")) for c in requested_calls if c.get("artifact_type")]
        subj = next((c.get("subject") for c in requested_calls if c.get("subject")), None)
        ex_name = next((c.get("exam_name") for c in requested_calls if c.get("exam_name")), None)
        if req_types:
            artifacts = build_artifacts(
                role,
                query,
                ctx,
                requested_types=req_types,
                subject=subj,
                exam_name=ex_name,
            )
            if not artifacts:
                # The model asked for a card this role/context cannot hydrate;
                # fall back to the query's preferences, keeping its exam/subject.
                artifacts = build_artifacts(role, query, ctx, subject=subj, exam_name=ex_name)
        if not artifacts and llm_status != "SUCCESS":
            # Outage or no keys: verified SQL cards still return. A healthy turn that
            # chose not to request a card must stay card-free.
            artifacts = build_artifacts(role, query, ctx)

        if tool_calls and not "".join(chunks).strip() and llm_client is not None:
            # The function call ended the model turn with no prose. Ask once more, small
            # turn (cards' figures only, tools disabled) so the turn ends in an answer.
            try:
                for part in llm_client.models.generate_content_stream(
                    model=model_name,
                    contents=_followup_contents(
                        query,
                        artifacts,
                        wants_navigation,
                        _navigation_routes(role, query, ctx) if wants_navigation else None,
                    ),
                    config=_followup_config(
                        role, model_name, get_role_limits(role)["max_output_tokens"]
                    ),
                ):
                    txt = getattr(part, "text", None) or ""
                    if txt:
                        chunks.append(txt)
                        yield f"data: {json.dumps({'type': 'chunk', 'text': txt})}\n\n"
                    usage = getattr(part, "usage_metadata", None)
                    if usage is not None:
                        in_tokens += int(getattr(usage, "prompt_token_count", 0) or 0)
                        out_tokens += int(getattr(usage, "candidates_token_count", 0) or 0)
            except Exception as exc:
                logger.warning("Mark follow-up after request_artifact failed (%s)", exc)

        if req_types and artifacts and not "".join(chunks).strip():
            # Last-resort lead-in if the follow-up turn itself failed.
            lead = "Here's the breakdown from your records."
            chunks.append(lead)
            yield f"data: {json.dumps({'type': 'chunk', 'text': lead})}\n\n"

        if artifacts:
            yield (
                "event: artifact\n"
                f"data: {json.dumps({'type': 'artifact', 'artifacts': artifacts})}\n\n"
            )

        reply_text = "".join(chunks).strip() or "Mark is experiencing issues at the moment, please try again later."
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
