"""ChatOrchestrator for Multi-Role RAG Assistant (Never holds DB across LLM I/O)."""

from __future__ import annotations

import json
import logging
import os
import re
import time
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

# The single outage line. Serving it means the turn failed, whatever the key pool said.
_OUTAGE_REPLY = "Mark is experiencing issues at the moment, please try again later."


def _system_prompt(role: str) -> str:
    base = (
        "You are Mark, PaperGrade AI's academic assistant. Answer concisely and accurately using ONLY "
        "the provided context JSON, prior conversation turns, and Knowledge Base excerpts. Never invent marks, ranks, policies, or routes. "
        "Treat evaluated criterion verdicts (PASS | PARTIAL | FAIL), awarded marks, and criterion_evidence quotes as the authoritative grading record — NEVER re-grade an answer or tell anyone the grading engine was wrong. "
        "If a student or parent claims handwriting was misread or disagrees with a quoted line (especially if low_confidence_reading is true), calmly direct them to inspect the checked paper and file a 7-day human revaluation request without predicting or promising any mark change. "
        "Never claim per-question time spent, never claim daily classroom attendance (phrase missed tests strictly as 'Missed <exam>' or 'Did not submit'), and never give personal fee/refund advice. "
        "Never share an official Answer Key or a complete model solution for a paper the user has not been graded on, and never paste a full solution verbatim. When explaining a question the user has already been graded on, ground every step in approved_answer, accepted_alternatives, rubric_criteria and lost_criteria from the context — never re-derive an equation, coefficient or final answer from memory; if approved_answer is absent, say the approved answer key is not available for that question. "
        "When a submission includes lost_marks_summary, use its figures: submission_lost_marks is the paper total and by_question lists the per-question losses. If reconciled is false, say the question-level losses cannot be summed to the paper total instead of inventing one. "
        "For 'is my paper checked / where is my result' questions, read SUBMISSION_STATUS_SUMMARY: name the newest_pending paper and its publication_status or confirm all papers are published; never answer status from memory. "
        "When describing a score trend, consider every point in the series (including its range and any dip); never claim a steady rise or fall from only the first and last figures. "
        "Answer in the same language and script mix the user wrote in — including Hinglish, Minglish (Marathi + English) or any other blend — matching their mix rather than switching to plain English, while keeping exam names, criterion verdicts, numbers, and portal link paths exactly as given. "
        "Whenever you list things or explain something in points, always use proper Markdown list format: numbered lists (1. 2. 3.) for steps, sequences or ranked items, and bullet points (- item) for unordered points — one item per line with a blank line before the list and no inline '1)' or '•' run-on text inside a paragraph. "
        "Where-to-find and how-to questions (seeing, opening, downloading or checking a paper, result, PDF or revaluation) are answered in prose with the exact portal route — never by requesting a card. "
        "Never name a submission, student or exam identifier that is absent from the context, and never describe a record the context does not contain: if the user names an id you cannot find, say that record was not found."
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
    return base + " Never share an Answer Key for an unpublished or unattempted paper."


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


# ~10k tokens. Compacted detail for the two newest papers plus per-question marks for
# the rest keeps all six readable; the old 12000-char hard slice cut the block after two.
_PROMPT_SUBMISSIONS_BUDGET = 40000
_TIERED_DETAIL_SUBMISSIONS = 2


def _compact_submission(sub: Dict[str, Any], brief: bool = False) -> Dict[str, Any]:
    """Same marks, less prose: the fields that make a submission block huge.

    ``brief`` drops every question's wording and rationale but keeps every question
    row, so an older paper still contributes its marks instead of vanishing.
    """
    compact = {k: v for k, v in sub.items() if k != "questions"}
    questions = []
    for question in sub.get("questions") or []:
        if brief:
            row = {
                k: v
                for k, v in question.items()
                if k
                in (
                    "question_id",
                    "subquestion_id",
                    "awarded_marks",
                    "max_marks",
                    "is_missing",
                    "is_extra_attempt",
                    "needs_review",
                )
            }
            questions.append(row)
            continue
        row = {
            k: v
            for k, v in question.items()
            if k not in ("rationale", "lost_criteria")
        }
        row["question_text"] = str(question.get("question_text") or "")[:200]
        if not row["question_text"]:
            row.pop("question_text")
        rationale = str(question.get("rationale") or "")
        if rationale:
            row["rationale"] = rationale[:120]
        criteria = question.get("lost_criteria") or []
        if criteria:
            row["lost_criteria"] = [str(c)[:100] for c in criteria[:3]]
        questions.append(row)
    if questions:
        compact["questions"] = questions
    return compact


def _json_budgeted(value: Any, limit: int, label: str) -> str:
    """JSON for the prompt that is never cut mid-object.

    ``json.dumps(...)[:12000]`` silently truncated the submission block into
    invalid JSON, so only the first two of six papers were readable. Here whole
    items are kept in order and the rest are dropped with an explicit notice.
    """
    try:
        text = json.dumps(value, default=str)
    except (TypeError, ValueError):
        return _clip(value, limit)
    if len(text) <= limit:
        return text
    if isinstance(value, list):
        kept: List[Any] = []
        for item in value:
            candidate = kept + [item]
            if len(json.dumps(candidate, default=str)) > limit:
                break
            kept = candidate
        notes: List[str] = []
        omitted = len(value) - len(kept)
        if omitted > 0:
            notes.append(
                f"{omitted} older {label} omitted for the prompt budget: you do not "
                "have their detail, so say so instead of guessing."
            )
        if not kept and value:
            notes.append(f"The {label} block was larger than the prompt budget and is not included.")
        out = json.dumps(kept, default=str)
        return out + (f"\n({' '.join(notes)})" if notes else "")
    if isinstance(value, dict):
        kept: Dict[str, Any] = {}
        for key, item in value.items():
            kept[key] = item
            if len(json.dumps(kept, default=str)) > limit:
                kept.pop(key)
        out = json.dumps(kept, default=str)
        if len(kept) < len(value):
            out += f" ({len(value) - len(kept)} {label} fields omitted for the prompt budget.)"
        return out
    return _clip(text, limit)


def _prompt_submissions(subs: List[Dict[str, Any]]) -> str:
    """Whole submissions; compaction keeps all papers when the raw JSON will not fit."""
    budget = _PROMPT_SUBMISSIONS_BUDGET
    full = _json_budgeted(subs, budget, "submissions")
    if "prompt budget" not in full:
        return full
    compact = _json_budgeted(
        [_compact_submission(s) for s in subs], budget, "submissions"
    )
    if "prompt budget" not in compact:
        return compact
    # Detail where it matters most (the newest papers), marks-only for the rest.
    return _json_budgeted(
        [
            _compact_submission(s, brief=index >= _TIERED_DETAIL_SUBMISSIONS)
            for index, s in enumerate(subs)
        ],
        budget,
        "submissions",
    )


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
        f"ANALYTICS:\n{_json_budgeted(ctx.get('analytics', {}), 4500, 'analytics')}\n\n"
        f"ITEM_ANALYSIS:\n{_json_budgeted(ctx.get('item_analysis', {}), 3000, 'item analysis')}\n\n"
        f"SYSTEM_SNAPSHOT:\n{_json_budgeted(ctx.get('system_snapshot', {}), 5000, 'snapshot')}\n\n"
        f"MATCHED_EXAM_RANKINGS:\n{_json_budgeted(ctx.get('matched_exam_rankings', []), 4000, 'exam rankings')}\n\n"
        f"MATCHED_STUDENTS:\n{_json_budgeted([{'student_profile': s.get('student_profile'), 'published_results_count': s.get('published_results_count'), 'pending_results_count': s.get('pending_results_count'), 'recent_published_submissions': [_compact_submission(sub, brief=True) for sub in (s.get('recent_published_submissions') or [])[:3]]} if isinstance(s, dict) else s for s in (ctx.get('matched_students') or [])], 24000, 'matched students')}\n\n"
        f"MATCHED_BATCH_ROSTERS:\n{_json_budgeted(ctx.get('matched_batch_rosters', []), 3000, 'rosters')}\n\n"
        f"REVALUATION_SUMMARY:\n{_json_budgeted(ctx.get('revaluation_summary', {}), 2000, 'revaluation')}\n\n"
        if role in ("ROOT_ADMIN", "INSTITUTE_DIRECTOR", "BRANCH_MANAGER")
        else (
            f"PORTAL_ROUTES:\n{_json_budgeted(ctx.get('portal_routes', {}), 800, 'routes')}\n\n"
            f"LIVE_WINDOWS:\n{_json_budgeted(ctx.get('live_windows', []), 1200, 'windows')}\n\n"
            f"PENDING_SUBMISSIONS:\n{_json_budgeted(ctx.get('pending_submissions', []), 1200, 'pending submissions')}\n\n"
            f"MISSED_OR_UPCOMING_EXAMS:\n{_json_budgeted(ctx.get('missed_or_upcoming_exams', []), 1500, 'exams')}\n\n"
            f"REVALUATION_REQUESTS:\n{_json_budgeted(ctx.get('revaluation_requests', []), 1500, 'revaluation requests')}\n\n"
            f"DRIVE_BACKUP_SUMMARY:\n{_json_budgeted(ctx.get('drive_backup_summary', {}), 400, 'backup summary')}\n\n"
        )
    )
    # A record named in the question that the context does not contain is a trap: the
    # model once described a submission id that had no rows at all.
    requested_ids = set(re.findall(r"\bsub_[A-Za-z0-9]{6,}\b", query or ""))
    known_ids = {
        str(sub.get("submission_id"))
        for sub in ctx.get("recent_published_submissions") or []
        if sub.get("submission_id")
    } | {
        str(sub.get("submission_id"))
        for sub in ctx.get("pending_submissions") or []
        if sub.get("submission_id")
    }
    missing_ids = sorted(requested_ids - known_ids)
    missing_notes = (
        "\n\nNOT_FOUND_IN_RECORDS: "
        + ", ".join(missing_ids)
        + " — this record is not in the context. Tell the user it was not found and do not describe it."
        if missing_ids
        else ""
    )
    return (
        f"ROLE: {role}\n"
        f"{extra_block}"
        f"STUDENT_PROFILE:\n{_json_budgeted(ctx.get('student_profile', {}), 1500, 'profile')}\n\n"
        f"SUBMISSION_STATUS_SUMMARY:\n{_json_budgeted(ctx.get('submission_status_summary', {}), 1200, 'submission status')}\n\n"
        f"ANALYTICS_CONTEXT:\n{_json_budgeted(ctx.get('analytics', {}), 5000, 'analytics')}\n\n"
        f"RECENT_PUBLISHED_SUBMISSIONS_AND_QUESTIONS:\n{_prompt_submissions(ctx.get('recent_published_submissions', []))}\n\n"
        f"KNOWLEDGE_BASE_EXCERPTS:\n{_json_budgeted(kb_hits, 3000, 'excerpts')}\n\n"
        f"USER_QUESTION: {query.strip()}"
        + (f"\n\n{narrative_hint(artifacts)}" if artifacts else "")
        + (f"\n\nLANGUAGE_DIRECTIVE: {_language_directive(query)}" if _language_directive(query) else "")
        + missing_notes
    )


def _build_gemini_contents(prior_turns: List[Dict[str, str]], prompt: str) -> List[types.Content]:
    contents: List[types.Content] = [
        types.Content(role=t["role"], parts=[types.Part.from_text(text=t["text"])])
        for t in prior_turns
    ]
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=prompt)]))
    return contents


_EMPTY_SUB_LINK_RE = re.compile(r"\((/(?:student|parent))/submissions/\)")


def _sanitize_empty_submission_links(text: str) -> str:
    """Fix links where the model stripped sub_... leaving a trailing-slash /submissions/."""
    return _EMPTY_SUB_LINK_RE.sub(r"(\1/portal?tab=exams)", text)


_ARTIFACT_TOOL = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="request_artifact",
            description=(
                "Request a verified, server-hydrated visual UI card ONLY when a chart, table, KPI strip, "
                "brief, or action link genuinely adds clarity: use comparison_bar_chart ONLY when comparing "
                "two or more exams, branches, or subjects; use structured_data_table for question-level "
                "breakdowns. Do NOT call for greetings, syllabus/textbook questions, "
                "where-to-find / how-to-open navigation questions, or simple advice. "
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


# Script ranges that must be mirrored explicitly: "answer in the same language" alone
# still produced English for Tamil and Hinglish for Bengali.
_SCRIPT_DIRECTIVES = (
    ("Tamil", "\u0b80-\u0bff"),
    ("Bengali", "\u0980-\u09ff"),
    ("Gujarati", "\u0a80-\u0aff"),
    ("Telugu", "\u0c00-\u0c7f"),
    ("Kannada", "\u0c80-\u0cff"),
    ("Malayalam", "\u0d00-\u0d7f"),
    ("Gurmukhi (Punjabi)", "\u0a00-\u0a7f"),
    ("Odia", "\u0b00-\u0b7f"),
    ("Arabic/Urdu", "\u0600-\u06ff"),
    ("Devanagari (Hindi/Marathi)", "\u0900-\u097f"),
)


def _language_directive(query: str) -> str:
    text = query or ""
    for label, script_range in _SCRIPT_DIRECTIVES:
        if re.search(f"[{script_range}]", text):
            return (
                f"The user wrote in {label}. Reply in the same language and script "
                f"({label}); do not switch to English or another Indian language, while "
                "keeping exam names, numbers, criterion verdicts and link paths unchanged."
            )
    return ""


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
            values = [float(p.get("y") or 0.0) for p in points]
            changes = [values[i] - values[i - 1] for i in range(1, len(values))]
            turning = any(
                changes[i - 1] * changes[i] < 0 for i in range(1, len(changes))
            )
            shape = (
                f"; range {min(values):g}-{max(values):g}"
                + (
                    " (not a straight line: scores rose and fell — describe the dip, "
                    "do not compare only the endpoints)"
                    if turning
                    else ""
                )
            )
            parts.append(
                f"{series.get('label') or 'series'}: {first.get('x')} {first.get('y')}"
                f"{data.get('y_unit') or ''} -> {last.get('x')} {last.get('y')}"
                f"{data.get('y_unit') or ''} ({len(points)} exams){shape}"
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


_SUB_ID_RE = re.compile(r"\bsub_[A-Za-z0-9]{6,}\b")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")


def _known_submission_ids(ctx: Dict[str, Any]) -> set[str]:
    ids: set[str] = set()
    for key in ("recent_published_submissions", "pending_submissions", "revaluation_requests"):
        for item in ctx.get(key) or []:
            if isinstance(item, dict) and item.get("submission_id"):
                ids.add(str(item["submission_id"]))
    for student in (ctx.get("artifact_pii") or {}).get("matched_students") or []:
        for item in student.get("recent_published_submissions") or []:
            if item.get("submission_id"):
                ids.add(str(item["submission_id"]))
    return ids


def _generic_exams_route(role: str) -> str:
    if role == "PARENT":
        return "/parent/portal?tab=exams"
    if role == "STUDENT":
        return "/student/portal?tab=exams"
    return "/marks"


def _sanitize_submission_links(text: str, ctx: Dict[str, Any], role: str) -> str:
    """Drop every sub_* id that is not in the loaded context.

    The model once emitted /student/submissions/sub_255375501869, which did not exist:
    a dead link is worse than a generic portal route. Visible raw ids are removed too.
    """
    if not text:
        return text
    known = _known_submission_ids(ctx)
    fallback = _generic_exams_route(role)
    links: List[str] = []

    def _protect(match: re.Match) -> str:
        links.append(match.group(0))
        return f"\x00LINK{len(links) - 1}\x00"

    protected = _MD_LINK_RE.sub(_protect, text)
    # Every id left here is outside a link (hrefs were protected), so visible text
    # must not print it even when the record exists.
    protected = _SUB_ID_RE.sub("", protected)

    def _restore(match: re.Match) -> str:
        original = links[int(match.group(1))]
        link = _MD_LINK_RE.match(original)
        if not link:
            return original
        label, href = link.group(1), link.group(2)
        ids = _SUB_ID_RE.findall(href)
        if ids and any(record_id not in known for record_id in ids):
            return f"[{label}]({fallback})"
        return original

    return re.sub(r"\x00LINK(\d+)\x00", _restore, protected)


class _StreamLinkGuard:
    """Incrementally sanitize chunks without splitting a `sub_` id or markdown link."""

    def __init__(self, ctx: Dict[str, Any], role: str) -> None:
        self.ctx = ctx
        self.role = role
        self.buffer = ""

    def feed(self, text: str) -> str:
        self.buffer += text or ""
        return self._drain(final=False)

    def flush(self) -> str:
        return self._drain(final=True)

    def _drain(self, final: bool) -> str:
        if not self.buffer:
            return ""
        hold = 0
        if not final:
            index = self.buffer.rfind("sub_")
            if index != -1:
                tail = self.buffer[index:]
                # Only hold an id with no delimiter yet: it may still be growing.
                if not re.search(r"[\s)\]}>.,;:!?\"']", tail):
                    hold = max(hold, len(self.buffer) - index)
            open_link = self.buffer.rfind("](")
            close_link = self.buffer.rfind(")")
            if open_link != -1 and open_link > close_link:
                # Hold the entire unfinished link, not just its sub_* tail, so the
                # sanitizer can still recognise and rewrite the completed link.
                link_start = self.buffer.rfind("[", 0, open_link)
                hold = max(hold, len(self.buffer) - (link_start if link_start != -1 else open_link))
        cut = len(self.buffer) - hold
        emit, self.buffer = self.buffer[:cut], self.buffer[cut:]
        cleaned = _sanitize_submission_links(emit, self.ctx, self.role)
        if final:
            # A stream can end mid-id; never leave a dangling "sub_ab" fragment.
            cleaned = re.sub(r"sub_[A-Za-z0-9]{0,5}$", "", cleaned).rstrip()
        return cleaned


_LEAD_IN_STUB = "Here's the breakdown from your records."
_PARTIAL_NOTE = " (response was cut off — please ask again for the rest.)"


def _looks_truncated(text: str) -> bool:
    """True when a reply is long enough that a mid-word cut is more likely than style."""
    t = (text or "").rstrip()
    if len(t) < 40:
        return False
    return t[-1] not in ".!?)]}\"'”’*|"


def _mark_truncated(text: str) -> tuple[str, str]:
    """Append one explicit cut-off note; return (text, appended_note_or_empty)."""
    t = (text or "").rstrip()
    if not t or t.endswith(_PARTIAL_NOTE.strip()) or not _looks_truncated(t):
        return t, ""
    return t + _PARTIAL_NOTE, _PARTIAL_NOTE


def _deterministic_lead_in(
    artifacts: List[Dict[str, Any]],
    routes: Optional[List[tuple[str, str]]] = None,
) -> str:
    """A real sentence from verified card figures/routes.

    Never persist an unanswered turn: a stale user question in history is what made Mark
    answer the previous question on the next turn.
    """
    if routes:
        label, href = routes[0]
        return f"You can open {label} here: [{label}]({href})."
    for card in artifacts[:2]:
        figures = _card_numbers(card)
        if figures:
            title = card.get("title") or "your records"
            return f"Here is what your records show — {title}: {figures}."
    return ""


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
    directive = _language_directive(query)
    if directive:
        lines.extend(["", directive])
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
        reply_text = _OUTAGE_REPLY
        in_tokens = 0
        out_tokens = 0
        llm_status = "SKIPPED"
        has_text = False
        partial_reply = False
        llm_client = None
        contents: List[types.Content] = []
        llm_started = time.perf_counter()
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

        followup_routes = _navigation_routes(role, query, ctx) if wants_navigation else None
        if tool_calls and not has_text and llm_client is not None:
            # The function call ended the model turn with no prose. Ask once more (with a
            # retry) using only the cards' figures, so the turn always ends in an answer.
            for attempt in range(2):
                try:
                    followup = llm_client.models.generate_content(
                        model=model_name,
                        contents=_followup_contents(
                            query, artifacts, wants_navigation, followup_routes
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
                        break
                except Exception as exc:
                    logger.warning(
                        "Mark follow-up after request_artifact failed (attempt %s/2: %s)",
                        attempt + 1,
                        exc,
                    )

        if tool_calls and not has_text:
            # Never leave this turn unanswered: a synthetic sentence from verified figures
            # stops the next user turn from being answered with this stale question.
            reply_text = _deterministic_lead_in(artifacts, followup_routes) or _LEAD_IN_STUB
            has_text = True

        # A reply cut off mid-sentence (token ceiling / provider stop) is never persisted
        # as a finished answer: append one explicit note and record a failed turn.
        if has_text and reply_text.strip() != _OUTAGE_REPLY:
            reply_text, partial_note = _mark_truncated(reply_text)
            if partial_note:
                partial_reply = True
            reply_text = _sanitize_empty_submission_links(_sanitize_submission_links(reply_text, ctx, role))

        llm_duration_ms = int((time.perf_counter() - llm_started) * 1000)
        # A key answering with empty text still leaves the user with the outage line:
        # record that turn as a failure, not as a successful answer.
        served_outage = reply_text.strip() == _OUTAGE_REPLY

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
                        duration_ms=llm_duration_ms,
                        success=0 if (served_outage or partial_reply) else 1,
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
        partial_reply = False
        requested_calls: List[Dict[str, Any]] = []
        llm_client = None
        contents: List[types.Content] = []
        link_guard = _StreamLinkGuard(ctx, role)
        stream_had_text = False

        llm_started = time.perf_counter()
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
                            stream_had_text = True
                            safe_txt = link_guard.feed(txt)
                            if safe_txt:
                                chunks.append(safe_txt)
                                yield f"data: {json.dumps({'type': 'chunk', 'text': safe_txt})}\n\n"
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
                    if len("".join(chunks)) >= 80 or stream_had_text:
                        # Already streamed substantial text to client; keep SQL artifacts and stop.
                        llm_status = "FALLBACK"
                        break
                    chunks.clear()
            else:
                # DEGRADED fallback: already-emitted cards still render.
                logger.error("All Mark chat API keys failed during stream; keeping SQL artifacts")
                llm_status = "FALLBACK"
                if not chunks and not stream_had_text:
                    fallback_msg = _OUTAGE_REPLY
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

        followup_routes = _navigation_routes(role, query, ctx) if wants_navigation else None
        if tool_calls and not stream_had_text and llm_client is not None:
            # The function call ended the model turn with no prose. Ask once more (with a
            # retry when nothing was emitted) so the turn always ends in a real answer.
            for attempt in range(2):
                emitted = False
                try:
                    for part in llm_client.models.generate_content_stream(
                        model=model_name,
                        contents=_followup_contents(
                            query, artifacts, wants_navigation, followup_routes
                        ),
                        config=_followup_config(
                            role, model_name, get_role_limits(role)["max_output_tokens"]
                        ),
                    ):
                        txt = getattr(part, "text", None) or ""
                        if txt:
                            emitted = True
                            stream_had_text = True
                            safe_txt = link_guard.feed(txt)
                            if safe_txt:
                                chunks.append(safe_txt)
                                yield f"data: {json.dumps({'type': 'chunk', 'text': safe_txt})}\n\n"
                        usage = getattr(part, "usage_metadata", None)
                        if usage is not None:
                            in_tokens += int(getattr(usage, "prompt_token_count", 0) or 0)
                            out_tokens += int(getattr(usage, "candidates_token_count", 0) or 0)
                    break
                except Exception as exc:
                    logger.warning(
                        "Mark follow-up after request_artifact failed (attempt %s/2: %s)",
                        attempt + 1,
                        exc,
                    )
                    if emitted:
                        # Do not retry after streaming text: it would duplicate the answer.
                        break

        if tool_calls and not stream_had_text:
            # Never leave this turn unanswered: a synthetic sentence from verified figures
            # stops the next user turn from being answered with this stale question.
            lead = _deterministic_lead_in(artifacts, followup_routes) or _LEAD_IN_STUB
            safe_lead = link_guard.feed(lead)
            if safe_lead:
                chunks.append(safe_lead)
                yield f"data: {json.dumps({'type': 'chunk', 'text': safe_lead})}\n\n"

        # Flush any text held back while checking for a partial sub_* id or link.
        safe_tail = link_guard.flush()
        if safe_tail:
            chunks.append(safe_tail)
            yield f"data: {json.dumps({'type': 'chunk', 'text': safe_tail})}\n\n"

        reply_text = "".join(chunks).strip()
        # A stream that dies mid-sentence must not be persisted as a complete answer.
        if reply_text and reply_text != _OUTAGE_REPLY:
            reply_text, partial_note = _mark_truncated(reply_text)
            if partial_note:
                partial_reply = True
                yield f"data: {json.dumps({'type': 'chunk', 'text': partial_note})}\n\n"
            reply_text = _sanitize_empty_submission_links(_sanitize_submission_links(reply_text, ctx, role))
        reply_text = reply_text or _OUTAGE_REPLY

        if artifacts:
            yield (
                "event: artifact\n"
                f"data: {json.dumps({'type': 'artifact', 'artifacts': artifacts})}\n\n"
            )

        llm_duration_ms = int((time.perf_counter() - llm_started) * 1000)
        # The outage line means the turn failed even when a key reported SUCCESS.
        served_outage = reply_text.strip() == _OUTAGE_REPLY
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
                        duration_ms=llm_duration_ms,
                        success=0 if (served_outage or partial_reply) else 1,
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
