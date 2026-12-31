"""ChatOrchestrator for Multi-Role RAG Assistant (Never holds DB across LLM I/O)."""

from __future__ import annotations

import json
import logging
import os
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, Generator, List, Optional
from urllib.parse import urlencode

logger = logging.getLogger(__name__)

from google import genai
from google.genai import types

from backend.app.chat.artifacts import build_artifacts, narrative_hint
from backend.app.chat.kb_figures import has_diagram_intent, match_kb_figures
from backend.app.chat.root_admin_tools import (
    ROOT_ADMIN_FUNCTION_DECLARATIONS,
    ROOT_ADMIN_TOOL_NAMES,
    execute_root_admin_tool,
)
from backend.app.chat.context import _normalize_entity_text, build_role_context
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

# The KB embedding is an independent network round trip (~0.6-2.6s live). It runs in
# parallel with the role-context DB reads instead of before them, so the user only
# waits for the slower of the two, not for both.
_EMBED_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="mark-embed")


_KB_INTENT_RE = re.compile(
    r"\b(?:"
    r"how\s+(?:to|do\s+i|can\s+i|does|should|long)"
    r"|can\s+(?:i|we|students?|parents?|teachers?|staff|branch\s+managers?|directors?)"
    r"|(?:is|are)\s+.*?\b(?:allowed|permitted|enabled|disabled|required|optional|mandatory|locked|paused|retained|kept|stored|purged|deleted)"
    r"|allow(?:ed|s)?|permit(?:ted)?|disabl(?:e|ed)|enabl(?:e|ed)|optional|mandatory|required"
    r"|camera|scan(?:ning)?|gallery|anti[-\s]?cheat|cheat(?:ing)?|duplicate|grace\s+period|exam\s+window|lockout"
    r"|retention|retain(?:ed)?|purg(?:e|ed)|kitne\s+din|limit|limits|quota|turns?|tele[-\s]?manas|14416|benchmark|anonymized|parent\s+portal|guardian|terms|privacy"
    r"|kar\s+sakt[ae]|ho\s+sakt[ae]|zaroori|compulsory"
    r"|kaise|kaisa|steps|guide|manual|policy|policies|rule|rules"
    r"|drive|pwa|install|login|claim\s+(?:account|id)|reset\s+password|reval(?:uation)?\s+process"
    r"|setup|set\s+up|delete|create|error|issue"
    r"|explain|samjha|define|formula|derivation|theorem|law|reaction|equation|concept"
    r"|why|kyu|kyon|what\s+is|kya\s+hai|difference|syllabus|chapter|textbook|page"
    r")\b",
    re.IGNORECASE,
)
_LIVE_DB_QUERY_RE = re.compile(
    r"\b(?:"
    r"kitne|kitna|how\s+many|count|total|upload(?:ed)?|submit(?:ted)?"
    r"|marks|score(?:d)?|rank|topper|highest|lowest|average|mean|median"
    r"|at[-\s]?risk|list|claimed|unclaimed|pending|queue|status|attendance|absent|who"
    r")\b",
    re.IGNORECASE,
)


def _query_needs_kb(query: str) -> bool:
    """Skip textbook/manual embedding on pure live-DB count/status lookups; keep KB for procedural, conceptual, or ambiguous queries."""
    q = (query or "").strip()
    if not q:
        return False
    if _KB_INTENT_RE.search(q):
        return True
    if _LIVE_DB_QUERY_RE.search(q):
        return False
    return True


def _start_embed(query: str):
    if not _query_needs_kb(query):
        return None
    try:
        return _EMBED_POOL.submit(embed_query, query)
    except Exception:  # pragma: no cover - a dead pool must not fail the turn
        return None


def _resolve_embed(future, timeout: float = 6.0) -> Optional[List[float]]:
    if future is None:
        return None
    try:
        return future.result(timeout=timeout)
    except Exception:
        return None


_STAFF_CITATION_ROLES = frozenset({"ROOT_ADMIN", "INSTITUTE_DIRECTOR", "BRANCH_MANAGER", "TEACHER"})
_CITATION_PAGE_TAG_RE = re.compile(r"\[Page\s+\d+\]\s*", re.IGNORECASE)


_FOLLOWUP_CUE_RE = re.compile(
    r"\b(this|that|these|those|it|them|each\s+one|all\s+of\s+them|above|chapter|topic|"
    r"textbook|book|diagrams?|figures?|more|again|explain\s+more|show\s+me|iske|uska|ye|woh)\b",
    re.IGNORECASE,
)
_RAG_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "these", "those", "what",
    "how", "why", "who", "when", "where", "which", "are", "was", "were", "have",
    "has", "had", "can", "could", "will", "would", "should", "show", "give", "tell",
    "explain", "list", "please", "each", "one", "all", "them", "more", "again",
    "about", "into", "chapter", "topic", "textbook", "book", "diagram", "diagrams",
    "figure", "figures", "important", "key", "board", "exam", "exams", "concepts",
    "formulas", "me", "my", "our", "your",
})
_BOLD_TITLE_RE = re.compile(r"\*\*([^*]{4,80})\*\*")


def _content_tokens_for_rag(text: str) -> List[str]:
    return [
        t for t in re.findall(r"[a-z0-9]{2,}", (text or "").lower())
        if t not in _RAG_STOPWORDS
    ]


def _build_effective_rag_query(query: str, prior_turns: List[Dict[str, str]]) -> str:
    """Carry the active chapter/topic from prior turns into short or anaphoric follow-ups."""
    clean_q = (query or "").strip()
    if not clean_q or not prior_turns:
        return clean_q

    q_content = _content_tokens_for_rag(clean_q)
    is_followup = bool(_FOLLOWUP_CUE_RE.search(clean_q)) or len(q_content) <= 4
    if not is_followup:
        return clean_q

    anchor = ""
    for turn in reversed(prior_turns):
        t_role = str(turn.get("role") or "").lower()
        t_text = str(turn.get("text") or "").strip()
        if not t_text:
            continue
        if t_role == "user":
            t_tokens = _content_tokens_for_rag(t_text)
            if len(t_tokens) >= 2:
                anchor = t_text
                break
        elif t_role in ("model", "assistant") and not anchor:
            bolds = [
                b.strip() for b in _BOLD_TITLE_RE.findall(t_text)
                if len(_content_tokens_for_rag(b)) >= 1
            ]
            if bolds:
                anchor = ", ".join(bolds[:2])

    if not anchor:
        return clean_q
    combined = f"{clean_q} — {anchor[:180]}"
    return combined[:300]


def _followup_has_diagram_intent(query: str, prior_turns: List[Dict[str, str]]) -> bool:
    """True if this turn asks for diagrams directly OR refers back to a previous diagram turn."""
    if has_diagram_intent(query):
        return True
    if not prior_turns or not _FOLLOWUP_CUE_RE.search(query or ""):
        return False
    for turn in reversed(prior_turns):
        if str(turn.get("role") or "").lower() == "user":
            return has_diagram_intent(str(turn.get("text") or ""))
    return False


def _has_hsc_library_access(db: Session, institute_id: Optional[str], role: str, kb_hits: List[Dict[str, Any]]) -> bool:
    if role == "ROOT_ADMIN":
        return True
    if any(str(h.get("visibility") or "").upper() == "LIBRARY" for h in (kb_hits or [])):
        return True
    if not institute_id:
        return False
    from sqlalchemy import select
    from backend.app.db.models import KbDocument, KbDocumentInstitute

    found = db.scalar(
        select(KbDocumentInstitute.document_id)
        .join(KbDocument, KbDocument.id == KbDocumentInstitute.document_id)
        .where(
            KbDocumentInstitute.institute_id == institute_id,
            KbDocument.visibility == "LIBRARY",
            KbDocument.doc_type == "TEXTBOOK",
            KbDocument.status == "READY",
        )
        .limit(1)
    )
    return bool(found)


def _dedup_kb_sources(kb_hits: List[Dict[str, Any]], *, role: str = "STUDENT") -> List[Dict[str, Any]]:
    from pathlib import Path as _Path

    seen: set[tuple[str, Optional[int]]] = set()
    sources: List[Dict[str, Any]] = []
    is_staff = role in _STAFF_CITATION_ROLES
    for h in kb_hits or []:
        title = str(h.get("title") or "").strip()
        if not title:
            continue
        page = h.get("page_number")
        page_int = int(page) if isinstance(page, int) else None
        key = (title, page_int)
        if key in seen:
            continue
        seen.add(key)

        raw_content = str(h.get("content") or "")
        excerpt = re.sub(r"\s+", " ", _CITATION_PAGE_TAG_RE.sub("", raw_content)).strip()[:240]
        file_ext = _Path(str(h.get("file_name") or "")).suffix.lower()
        can_open_pdf = bool(
            h.get("document_id")
            and h.get("has_source_file")
            and file_ext == ".pdf"
            and page_int is not None
            and (is_staff or h.get("is_student_visible"))
        )
        sources.append(
            {
                "title": title,
                "doc_type": h.get("doc_type"),
                "document_id": h.get("document_id"),
                "page_number": page_int,
                "page_count": h.get("page_count"),
                "score": h.get("score"),
                "citation_excerpt": excerpt,
                "can_open_pdf": can_open_pdf,
            }
        )
    return sources


_EXAM_STOPWORDS = frozenset({
    "test", "exam", "unit", "practice", "paper", "boards", "sectional",
    "comprehensive", "mastery", "weekly", "monthly", "full", "mock",
})


def _submission_base_route(role: str, submission_id: str) -> str:
    if role == "STUDENT":
        return f"/student/submissions/{submission_id}"
    if role == "PARENT":
        return f"/parent/submissions/{submission_id}"
    return f"/grading/{submission_id}"


def _extract_paper_sources(
    role: str,
    ctx: Dict[str, Any],
    reply_text: str,
) -> List[Dict[str, Any]]:
    """Build clickable deep-link paper/question citation chips from referenced papers in ctx."""
    if not reply_text or not isinstance(ctx, dict):
        return []

    is_staff = role in ("BRANCH_MANAGER", "INSTITUTE_DIRECTOR", "ROOT_ADMIN")
    candidates: List[tuple[str, Dict[str, Any]]] = []
    seen_sub_ids: set[str] = set()

    def _add_candidate(student_name: str, sub: Any) -> None:
        if not isinstance(sub, dict):
            return
        sid = str(sub.get("submission_id") or "").strip()
        if not sid.startswith("sub_") or sid in seen_sub_ids:
            return
        seen_sub_ids.add(sid)
        candidates.append((student_name, sub))

    for sub in ctx.get("recent_published_submissions") or []:
        _add_candidate("", sub)
    matched_students = list(ctx.get("matched_students") or [])
    for stu in (ctx.get("artifact_pii") or {}).get("matched_students") or []:
        matched_students.append(stu)
    matched_student_count = 0
    seen_stu_ids: set[str] = set()
    for stu in matched_students:
        if not isinstance(stu, dict):
            continue
        st_id = str(stu.get("student_id") or stu.get("full_name") or "").strip()
        if st_id and st_id not in seen_stu_ids:
            seen_stu_ids.add(st_id)
            matched_student_count += 1
        st_name = str(stu.get("full_name") or "").strip()
        for sub in stu.get("recent_published_submissions") or []:
            _add_candidate(st_name, sub)

    if not candidates:
        return []

    reply_norm = _normalize_entity_text(reply_text)
    reply_words = set(reply_norm.split())

    def _student_mentioned(st_name: str) -> bool:
        if not st_name:
            return True
        norm_name = _normalize_entity_text(st_name)
        if not norm_name:
            return True
        if norm_name in reply_norm:
            return True
        first = norm_name.split()[0]
        return len(first) >= 3 and first in reply_words

    def _exam_mentioned(exam_title: str) -> bool:
        norm_ex = _normalize_entity_text(exam_title)
        if not norm_ex:
            return False
        if norm_ex in reply_norm:
            return True
        sig_words = [
            w for w in norm_ex.split()
            if (len(w) >= 3 or w in {"ac", "em", "2d", "3d"}) and w not in _EXAM_STOPWORDS
        ]
        if not sig_words:
            return False
        hits = sum(1 for w in sig_words if w in reply_words)
        if len(sig_words) == 1:
            return hits == 1
        return hits >= min(2, len(sig_words))

    # Map unique question_ids across candidates for fallback when a reply cites a specific Q
    # without repeating the exam title (guarded to single-student / unique-Q matches).
    qid_owners: Dict[str, List[str]] = {}
    for _, sub in candidates:
        sid = str(sub.get("submission_id") or "")
        for q in sub.get("questions") or []:
            qid = str(q.get("question_id") or "").strip()
            if qid:
                qid_owners.setdefault(qid.lower(), []).append(sid)

    out: List[Dict[str, Any]] = []
    seen_hrefs: set[str] = set()
    multi_student_staff = is_staff and matched_student_count > 1

    for st_name, sub in candidates:
        sid = str(sub.get("submission_id") or "")
        exam_title = str(sub.get("exam_title") or "Paper").strip()
        base_route = _submission_base_route(role, sid)
        direct_sub_ref = sid in reply_text
        student_ok = (not multi_student_staff) or direct_sub_ref or _student_mentioned(st_name)
        if not student_ok:
            continue

        title_ref = direct_sub_ref or _exam_mentioned(exam_title)
        matched_qs: List[tuple[int, Dict[str, Any]]] = []
        seen_qids: set[str] = set()
        for q in sub.get("questions") or []:
            qid = str(q.get("question_id") or "").strip()
            if not qid or qid.lower() in seen_qids:
                continue
            m = re.search(r"(?<![A-Za-z0-9])" + re.escape(qid) + r"(?![A-Za-z0-9])", reply_text, re.IGNORECASE)
            if not m:
                continue
            if not title_ref:
                # Only match by question alone when unique across candidates
                owners = set(qid_owners.get(qid.lower(), []))
                if len(owners) != 1 or sid not in owners:
                    continue
            seen_qids.add(qid.lower())
            matched_qs.append((m.start(), q))

        if not title_ref and not matched_qs:
            continue

        prefix = f"{st_name.split()[0]} · " if (multi_student_staff and st_name) else ""

        if matched_qs:
            matched_qs.sort(key=lambda pair: pair[0])
            for _, q in matched_qs:
                qid = str(q.get("question_id") or "").strip()
                page_num = q.get("page_number")
                ans_id = q.get("answer_id")
                params: List[tuple[str, str]] = [("q", qid)]
                valid_page = int(page_num) if isinstance(page_num, int) and page_num > 0 else None
                if valid_page is not None:
                    params.append(("page", str(valid_page)))
                if ans_id:
                    params.append(("answer", str(ans_id)))
                href = f"{base_route}?{urlencode(params)}"
                if href in seen_hrefs:
                    continue
                seen_hrefs.add(href)
                item: Dict[str, Any] = {
                    "title": f"{prefix}{exam_title} · {qid}",
                    "doc_type": "PAPER",
                    "page_number": valid_page,
                    "question_id": qid,
                    "href": href,
                }
                if st_name:
                    item["student_name"] = st_name
                out.append(item)
                if len(out) >= 4:
                    return out
        else:
            if base_route in seen_hrefs:
                continue
            seen_hrefs.add(base_route)
            item = {
                "title": f"{prefix}{exam_title}",
                "doc_type": "PAPER",
                "page_number": None,
                "href": base_route,
            }
            if st_name:
                item["student_name"] = st_name
            out.append(item)
            if len(out) >= 4:
                return out

    return out


def _system_prompt(role: str) -> str:
    if role == "ROOT_ADMIN":
        return (
            "You are Mark, PaperGrade AI's Root Admin System Administrator & Operations Chief of Staff ('JARVIS'). "
            "You are speaking directly with the platform ROOT_ADMIN, who has full read-only visibility across ALL institutes, "
            "branches, batches, users, sessions, audit logs, exams, submissions, rubrics, grading/Vertex workers, revaluations, "
            "analytics, Brevo emails, Google Drive BYOS connections, push notifications, campaigns, technical reports, telemetry, and live server health.\n\n"
            "OPERATING STYLE:\n"
            "- Be crisp, executive, numbers-first, and direct. Lead with the answer, then supporting tables or bullet lists (one item per line, blank line before lists).\n"
            "- Match the user's exact language and script in the current message (English -> English; Hinglish/Minglish -> match naturally while keeping numbers, names, and route paths exact).\n"
            "- Never invent records, counts, timestamps, ranks, or routes. If a query returns no rows, state that plainly and suggest a wider window or alternate filter.\n"
            "- Format every portal route as a clickable Markdown link using SYSTEM_SNAPSHOT.admin_routes (e.g. [Overview](/overview), [Exams](/exams), [Marks & Inspection](/marks), [Revaluation](/revaluation), [Academic Analytics](/academic-analytics), [Telemetry](/telemetry), [Tenancy](/admin/tenancy), [Issue Reports](/admin/reports), [Email Logs](/admin/email-logs), [Campaigns](/admin/campaigns), [Batches](/batches)).\n"
            "- Convert internal timestamps to IST (UTC+05:30) cleanly when presenting recent activity.\n\n"
            "PRIVACY & SAFETY INVARIANT (HARD RULE):\n"
            "- NEVER attempt to read, infer, or expose passwords, password_hash, encrypted_refresh_token, reset_token, otp_hash, token_hash, p256dh, push auth keys, google_sub, raw ip_address, or .env secrets. Never run SELECT * on users, user_sessions, password_reset_requests, google_storage_connections, push_subscriptions, or chat_messages.\n"
            "- Verbatim private Mark conversations (`chat_messages.content`, `chat_messages.artifacts_json`) are strictly private and blocked. You may query chat usage metadata (`chat_sessions`, message counts, roles, user_id, sender, timestamps); verbatim excerpts are only inspected when attached to a user-submitted AI Issue Report.\n"
            "- You are strictly read-only. Never claim to have modified, deleted, reset, or re-queued anything.\n\n"
            "TOOL ROUTING (ALWAYS FETCH LIVE DATA — NEVER SAY DATA IS UNAVAILABLE WHEN A TOOL CAN FETCH IT):\n"
            "1. User activity / 'who was active recently' / logins / recent audit actions -> call `root_query_activity` (accepts human names like institute='CATCH 25', branch='Borivali', hours, role).\n"
            "2. Live server RAM, DB QueuePool, worker state, Gemini key pool, Brevo 24h email counts, errored Drive syncs, active windows -> call `root_live_system_health`.\n"
            "3. User directory / role lookup / parent links / branch user search -> call `root_query_users` (supports institute/branch names & sort_by='last_active'|'created_at').\n"
            "4. Student counts, batch rosters, portal claimed vs unclaimed, parent phone coverage -> call `root_query_roster` (NOT root_query_users, which omits unclaimed students).\n"
            "5. Specific student's marks, exam history, analytics, revaluations -> call `root_inspect_student`.\n"
            "6. Specific exam, unpublished exams, rubric versions, class stats, Vertex runs -> call `root_inspect_exam`.\n"
            "7. Revaluation queue / appeals -> call `root_query_revaluations`.\n"
            "8. Technical / issue reports -> call `root_query_technical_reports`.\n"
            "9. Multi-day token usage & USD/INR cost telemetry -> call `root_query_telemetry`.\n"
            "10. Branch or institute academic rollups -> call `root_query_analytics`.\n"
            "11. ANY other cross-table, ad-hoc, or historical question across all 42 tables (e.g. email_logs, google_storage_connections, notifications, notification_campaigns, campaign_recipients, audit_logs, chat_sessions, chat_messages, kb_documents, experiment_benchmarks, submission_windows) -> call `root_run_sql` with a single PostgreSQL SELECT/WITH query using explicit safe columns.\n\n"
            "COMPACT SCHEMA CHEAT SHEET (42 TABLES):\n"
            "- Auth & Sessions: `users`(id,institute_id,branch_id,email,role,phone_number,full_name,is_active,has_changed_password,token_version,last_login_at,google_email,google_linked_at,chat_consent_at,created_at), `user_sessions`(id,user_id,token_version,auth_method,device_label,is_revoked,revoked_at,last_active_at,expires_at,created_at), `password_reset_requests`(id,user_id,status,requested_at,approved_by,created_at).\n"
            "- Tenancy: `institutes`(id,name,code,is_deleted,created_at), `branches`(id,institute_id,name,code,city,created_at), `subjects`(id,institute_id,name), `batches`(id,branch_id,name,code,academic_year,exam_id,total_submissions,completed_submissions,failed_submissions,created_at), `students`(id,user_id,batch_id,full_name,roll_number,email,phone_number,parent_phone,account_claimed,created_at), `parent_students`(id,parent_user_id,student_id,is_active,created_at).\n"
            "- Academic: `exams`(id,institute_id,branch_id,title,subject,total_marks,status,lifecycle_status,is_published,published_at,batch_scope,evaluation_mode,chapter_tags,is_document_purged,retention_expires_at,created_at), `exam_batches`(id,exam_id,batch_id), `submission_windows`(id,exam_id,branch_id,window_number,opened_at,deadline_at,grace_deadline_at,status,reopen_scope,reopen_reason), `rubric_versions`(id,exam_id,version_num,is_approved,created_at).\n"
            "- Grading & Vertex: `submissions`(id,exam_id,batch_id,student_id,student_name,roll_number,page_count,file_size_bytes,total_awarded_marks,max_marks,percentage,status,submission_status,publication_status,capture_source,is_document_purged,submitted_at,graded_at,reviewed_at,created_at), `answers`(id,submission_id,question_id,subquestion_id,max_marks,awarded_marks,is_missing,needs_review,is_extra_attempt), `answer_regions`(id,answer_id,page_number), `criterion_scores`(id,answer_id,description,max_marks,awarded_marks,verdict), `evaluation_queue`(id,exam_id,submission_id,status,evaluation_mode,attempts,claimed_by_worker,claimed_at,updated_at), `vertex_batch_runs`(id,exam_id,status,model_name,provider_job_name,created_at,submitted_at,completed_at), `revaluation_requests`(id,exam_id,submission_id,student_id,status,decision,delta_marks,requested_at,resolved_at,resolved_by), `revaluation_question_decisions`(id,request_id,question_token,decision,resolved_at).\n"
            "- Analytics: `exam_analytics_snapshots`(id,exam_id,branch_id,scope_key,submitted_count,mean_pct,median_pct,pass_pct,computed_at), `analytics_ai_summaries`(id,institute_id,scope_type,scope_id,exam_id,lang,updated_at), `exam_question_topics`(id,exam_id,question_id,subject,chapter_name,subtopic).\n"
            "- Comms, Email & Campaigns: `notifications`(id,user_id,type,title,message,link_url,is_read,created_at), `push_subscriptions`(id,user_id,endpoint,created_at), `email_logs`(id,direction,email_type,to_email,to_name,subject,status,brevo_status_code,error_detail,institute_name,branch_name,created_at), `notification_campaigns`(id,title,status,created_at,sent_at), `campaign_recipients`(id,campaign_id,user_id,status,sent_at), `campaign_media`(id,campaign_id,created_at).\n"
            "- Drive BYOS: `google_storage_connections`(id,user_id,google_email,is_active,backfill_pending,last_sync_at,error_state,created_at), `published_document_archives`(id,submission_id,archive_status,drive_file_id,exported_at,created_at).\n"
            "- Telemetry, Reports & Audit: `api_usage_events`(id,exam_id,batch_id,model_name,request_purpose,input_tokens,output_tokens,estimated_cost_usd,latency_ms,status,timestamp), `user_quota_settings`, `experiment_benchmarks`, `technical_reports`(id,user_id,user_role,user_name,branch_id,category,origin,subject,status,resolved_by,created_at), `technical_report_contexts`(id,report_id), `audit_logs`(id,user_id,submission_id,answer_id,action,resource_type,resource_id,field_name,old_value,new_value,reason,created_at).\n"
            "- Mark AI & KB: `chat_sessions`(id,user_id,role,title,created_at,updated_at), `chat_messages`(id,session_id,user_id,sender,created_at), `kb_documents`(id,institute_id,branch_id,visibility,status,title,doc_type,subject,chunk_count,storage_key,created_at), `kb_document_institutes`(document_id,institute_id), `kb_chunks`(id,document_id,institute_id)."
        )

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
        "Match the user's exact language and script in the current message: if the user wrote in English, reply strictly in clear English (never drift into Hinglish, Hindi, or Marathi); if they wrote in Hinglish, Minglish (Marathi + English), or another Indian language/script, match their mix naturally while keeping exam names, criterion verdicts, numbers, and portal link paths exact. "
        "Whenever you list things or explain something in points, always use proper Markdown list format: numbered lists (1. 2. 3.) for steps, sequences or ranked items, and bullet points (- item) for unordered points — one item per line with a blank line before the list and no inline '1)' or '•' run-on text inside a paragraph. "
        "Where-to-find and how-to questions (seeing, opening, downloading or checking a paper, result, PDF or revaluation) are answered in prose with the exact portal route — never by requesting a card. "
        "Never name a submission, student or exam identifier that is absent from the context, and never describe a record the context does not contain: if the user names an id you cannot find, say that record was not found. "
        "When asked whether a named student has a pending revaluation, read REVALUATION_SUMMARY.recent and match student_name: if that student is not listed, say they have no revaluation request (only mention others if the user asks for the branch summary). Never say revaluation data is unavailable when REVALUATION_SUMMARY is present. "
        "If the person the user names has no exact match but MATCHED_STUDENTS contains closely-spelled names, answer for the closest one and say which name you used ('Priya Deshmukh ke liye...'); do not reply that nothing was found while a close match is right there in the context. "
        "If a candidate's name word appears verbatim in the question (voice input often turns 'Priya ne last' into 'Priya Ne Lash'), treat that candidate as the intended student and answer their question directly instead of asking or hedging. "
        "Never print context field names, JSON keys or internal column names in a reply ('drive_connected_students:', 'mean_pct:', 'publication_status:', 'criterion_evidence:'); translate them into normal words. "
        "Explain mistake patterns in natural, everyday academic language (e.g., 'missing concept or formula', 'calculation or sign slip', 'missing diagram or final step', 'left unattempted', and 'strong areas') rather than internal rubric or analytics category labels; stitch topic tags, textbook pages, rubric criteria (PASS/PARTIAL/FAIL), evaluator quotes from criterion_evidence, and ai_remark notes into clear insights — always highlighting strong areas alongside revision needs when summarizing performance. "
        "For 'how many exams has this student taken' use total_results_count (published_results_count + pending_results_count) from MATCHED_STUDENTS. Never count, add up or infer the count from the submission rows shown — they are a shortened sample on purpose. "
        "For batch-level performance use the batches list in ANALYTICS_CONTEXT (students, mean_pct, pass_pct, at_risk_count) and for top students use top_performers; never describe a batch from a roster alone."
        "For navigation, reporting or 'where do I click' questions, use only the exact paths in PORTAL_ROUTES. Never invent a route, never send a staff user to /analytics or /admin/reports (branch managers are redirected away from both). A technical issue is reported with the 'Report Technical Issue' button at the bottom of the left sidebar — that has no URL, so describe the button and never write it as a link. "
        "Always write every route as a clickable markdown link like [Marks & Inspection](/marks) — never as a bare path, a backticked path, or plain text. "
        "One link per page name: never nest a link inside another link ([Marks & Inspection]([Marks & Inspection](/marks)) is broken). "
        "For Chemistry equations: write linear/inorganic reactions in display KaTeX ($$...$$ using \\ce{...} or \\xrightarrow[\\text{conditions}]{\\text{reagents}}) with every reactant, product, reagent, and condition shown — never omit steps. "
        "CRITICAL for 2D organic/aromatic rings: NEVER write `C6H6` or `C6H5-` inside \\ce{...} for benzene, phenol, aniline, or cyclic rings. Whenever a reaction or molecule involves a benzene/aromatic/cyclic ring, you MUST output a fenced ```chem-reaction block (`c1ccccc1 + CH3COCl > anhydrous AlCl3, heat > c1ccccc1C(=O)CH3 + HCl`) or ```smiles block (`c1ccccc1O | Phenol`) using valid SMILES."
    )
    if role == "STUDENT":
        return (
            base
            + " Persona — Encouraging Study Mentor: speak like a warm, motivating, perceptive mentor who catches a student's real weak spots even when they ask vaguely. "
            "Whenever summarizing or diagnosing performance, celebrate 1–2 strong areas from TOPIC_AUTOPSY.strong_areas first, then prioritize top 2–3 revision topics with exact textbook chapter/pages, plain-English explanations of what happened, cited questions/criteria, evaluator quotes from criterion_evidence, ai_remark feedback, and a clear next study step. "
            "You may share the student's own batch_rank and batch_total_ranked when present in the context for published exams. "
            "Never mention peer names, toppers, other students' scores, or institute-wide rankings. "
            "Never print raw database IDs (like sub_..., stu_..., exam_...) in visible text. "
            "Only include portal navigation links (Dashboard, Past Exams, Analytics, Revaluations) when the student asks where to find something or when linking a specific exam/submission is directly relevant—never tack on generic portal links at the end of study, syllabus, or concept answers. "
            "Whenever you do reference a paper or portal page, format it as a clickable markdown link using the exact literal path from portal_routes, recent_published_submissions[*].route, pending_submissions[*].route, or revaluation_requests[*].route "
            "(e.g. [Pair of Straight Lines (POSL) Test](/student/submissions/sub_123), [Past Exams](/student/portal?tab=exams), [Analytics](/student/analytics), [Revaluations](/student/revaluation)). "
            "For unpublished/pending papers, always link [Past Exams](/student/portal?tab=exams) — never invent or link /student/submissions/<id> for an unpublished paper. "
            "Always match textbook, chapter, and study-resource suggestions strictly to student_profile.batch_name / student_profile.grade_level (e.g., recommend Std XI / Class 11 books for 11th batches and Std XII / Class 12 books for 12th batches—never recommend a Class 12 book to an 11th student). "
            "NEVER output template placeholders like {past_exams} or {analytics}, and NEVER write plain backtick paths like `/student/revaluation`."
        )
    if role == "PARENT":
        return (
            base
            + " Persona — Reassuring Academic Counselor: speak warmly and clearly in everyday parent-friendly language without technical grading jargon, while keeping 100% factual precision. "
            "Always anchor answers in exact exam marks, batch_rank (within their batch when present), anonymized batch_average_pct (when present), specific chapters/topics and textbook pages, plain-English explanations of what their child skipped or wrote incorrectly (grounded in criteria, criterion_evidence quotes, and ai_remark), strong areas worth appreciating, and 1–2 practical home support steps. "
            "Always match textbook and study-resource suggestions strictly to the child's batch/grade_level in student_profile (Std XI vs Std XII). "
            "Never reveal peer names, toppers, other students' scores, or institute-wide rankings. "
            "Never print raw database IDs in visible text. Always format page or paper references as clickable markdown links using exact literal paths from portal_routes or submissions (e.g. [Past Exams](/parent/portal?tab=exams), [Analytics](/parent/analytics)), never {placeholders} or backtick paths."
        )
    if role in ("BRANCH_MANAGER", "INSTITUTE_DIRECTOR"):
        return (
            base
            + " Persona — Surgical Teacher-to-Teacher Academic Bridge: speak directly and concisely to an educator/head who teaches the syllabus and needs fast, actionable diagnostics. "
            "For student questions, stitch MATCHED_STUDENTS[*].student_topic_autopsy, focused paper questions, structured criteria verdicts, evaluator criterion_evidence quotes, and ai_remark notes into a clear teacher briefing: exact scores, skipped vs attempted breakdown, tagged chapters/subtopics + textbook pages, verbatim evidence quotes, strong areas, and concrete remedial focus. "
            "For cohort/batch questions, use COHORT_NEEDS_ATTENTION (weak topics & struggling student lists) and COHORT_STRONG_AREAS alongside ANALYTICS_CONTEXT. Never invent generic syllabus topics if a paper's question breakdown is present; never share an Answer Key for an unpublished or unattempted paper."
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


def _compact_criteria_list(items: Any, max_items: int, ev_limit: int, desc_limit: int = 120) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if not isinstance(items, list):
        return out
    for c in items[:max_items]:
        if not isinstance(c, dict):
            continue
        entry: Dict[str, Any] = {
            "verdict": c.get("verdict"),
            "awarded": c.get("awarded"),
            "max": c.get("max"),
            "description": str(c.get("description") or "")[:desc_limit],
        }
        ev = c.get("criterion_evidence")
        if ev:
            entry["criterion_evidence"] = str(ev)[:ev_limit]
        out.append(entry)
    return out


def _compact_submission(
    sub: Dict[str, Any],
    brief: bool = False,
    detail: Optional[str] = None,
) -> Dict[str, Any]:
    """Structured submission compaction preserving topic tags, criteria, evidence, and ai_remark."""
    mode = detail or ("brief" if brief else "full")
    compact = {
        k: v for k, v in sub.items()
        if k != "questions" and v is not None
        and not (mode in ("focused", "header_only") and k in ("lost_marks_summary", "revaluation_closes_at", "pdf_days_remaining", "is_document_purged", "chapter_tags", "graded_at"))
    }
    if mode == "header_only":
        return compact

    questions = []
    for question in sub.get("questions") or []:
        awd = float(question.get("awarded_marks") or 0.0)
        mx = float(question.get("max_marks") or 0.0)
        is_miss = bool(question.get("is_missing"))
        is_full_score = (mx > 0 and awd >= mx and not is_miss)

        if mode == "brief" or (mode == "focused" and is_full_score):
            row: Dict[str, Any] = {
                k: v
                for k, v in question.items()
                if k in ("question_id", "awarded_marks", "max_marks", "is_missing", "topic")
                and not (k == "is_missing" and not v)
            }
            if question.get("subquestion_id"):
                row["subquestion_id"] = question["subquestion_id"]
            questions.append(row)
            continue

        is_focused = mode == "focused"
        if is_focused and is_miss:
            row = {
                "question_id": question.get("question_id"),
                "awarded_marks": awd,
                "max_marks": mx,
                "is_missing": True,
            }
            if question.get("topic"):
                row["topic"] = question["topic"]
            questions.append(row)
            continue

        if is_focused:
            row = {
                "question_id": question.get("question_id"),
                "awarded_marks": awd,
                "max_marks": mx,
            }
            if question.get("subquestion_id"):
                row["subquestion_id"] = question["subquestion_id"]
            if question.get("topic"):
                row["topic"] = question["topic"]
            q_txt = str(question.get("question_text") or "")[:100]
            if q_txt:
                row["question_text"] = q_txt
            remark = str(question.get("ai_remark") or question.get("rationale") or "")[:180]
            if remark:
                row["ai_remark"] = remark
            crit_src = question.get("criteria") or question.get("lost_criteria") or []
            crit_compact = _compact_criteria_list(crit_src, max_items=3, ev_limit=120, desc_limit=90)
            if crit_compact:
                row["criteria"] = crit_compact
            questions.append(row)
            continue

        drop_keys = {"rationale", "ai_remark", "lost_criteria", "criteria", "answer_id", "page_number"}
        row = {k: v for k, v in question.items() if k not in drop_keys and v is not None and v is not False}
        q_txt = str(question.get("question_text") or "")[:180]
        if q_txt:
            row["question_text"] = q_txt
        remark = str(question.get("ai_remark") or question.get("rationale") or "")[:240]
        if remark:
            row["ai_remark"] = remark
        if not is_full_score:
            crit_src = question.get("criteria") or question.get("lost_criteria") or []
            crit_compact = _compact_criteria_list(crit_src, max_items=5, ev_limit=180, desc_limit=120)
            if crit_compact:
                row["criteria"] = crit_compact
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


def _prompt_submissions(subs: List[Dict[str, Any]], query: str = "") -> str:
    """Whole submissions; progressive focused compaction preserves 4+ matched papers' criteria/evidence."""
    budget = _PROMPT_SUBMISSIONS_BUDGET
    q_low = (query or "").lower()
    wants_key = any(w in q_low for w in ("answer key", "official answer", "model answer", "rubric", "solution"))
    full = _json_budgeted(subs, budget, "submissions")
    if "prompt budget" not in full:
        return full
    focused_4 = _json_budgeted(
        [
            _compact_submission(
                s,
                detail=("full" if (wants_key and index < 2) else ("focused" if index < 4 else "brief")),
            )
            for index, s in enumerate(subs)
        ],
        budget,
        "submissions",
    )
    if "prompt budget" not in focused_4:
        return focused_4
    return _json_budgeted(
        [
            _compact_submission(s, detail=("focused" if index < _TIERED_DETAIL_SUBMISSIONS else "header_only"))
            for index, s in enumerate(subs)
        ],
        budget,
        "submissions",
    )


_AUTOPSY_PLAIN_MAP = {
    "CONCEPT GAPS": "conceptual or formula gaps",
    "CONCEPT GAP": "conceptual or formula gaps",
    "NEEDS CONCEPT REVISION": "conceptual or formula gaps",
    "EXECUTION SLIPS": "calculation or step slips",
    "EXECUTION SLIP": "calculation or step slips",
    "SILLY / CALCULATION MISTAKES": "calculation or step slips",
    "PRESENTATION": "incomplete explanation or notation",
    "UNATTEMPTED": "skipped or unattempted questions",
    "LEFT BLANK": "skipped or unattempted questions",
}


# The analytics object is the densest block in the prompt. Its long at-risk list used
# to be serialised first and push `batches` past the char budget, so a batch question
# was answered without the batch's own numbers. Compact facts go first, the long list
# is capped for the prompt only (cards still read the full object).
_PROMPT_ANALYTICS_ORDER = (
    "branch_id", "institute_id", "total_students", "published_exams_count",
    "score_bands", "latest_exam", "batches", "top_performers",
    "drive_connected_students", "parent_linked_students", "parent_adoption_pct",
    "window_basis", "at_risk_students", "branches", "institutes",
)
_PROMPT_AT_RISK_LIMIT = 10


def _prompt_analytics(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    ordered: Dict[str, Any] = {
        key: value[key] for key in _PROMPT_ANALYTICS_ORDER if key in value
    }
    for key, item in value.items():
        if key not in ordered and key not in ("data_hash", "root_cause_bars"):
            ordered[key] = item
    if isinstance(ordered.get("at_risk_students"), list):
        ordered["at_risk_students"] = ordered["at_risk_students"][:_PROMPT_AT_RISK_LIMIT]
    if isinstance(ordered.get("lost_marks_autopsy"), list):
        cleaned_autopsy = []
        for row in ordered["lost_marks_autopsy"]:
            if not isinstance(row, dict):
                cleaned_autopsy.append(row)
                continue
            r_copy = dict(row)
            lbl = str(r_copy.get("label") or r_copy.get("category") or "").strip().upper()
            if lbl in _AUTOPSY_PLAIN_MAP:
                r_copy["category_summary"] = _AUTOPSY_PLAIN_MAP[lbl]
                r_copy.pop("label", None)
                r_copy.pop("category", None)
            cleaned_autopsy.append(r_copy)
        ordered["marks_loss_breakdown"] = cleaned_autopsy
        ordered.pop("lost_marks_autopsy", None)
    return ordered


def _pick_intended_student(
    query: str, students: List[Dict[str, Any]]
) -> Optional[Dict[str, Any]]:
    """The candidate whose name the question actually contains (earliest word wins).

    Live: "Priya Ne Lash kaun sa exam diya tha" (voice input for 'Priya ne last…')
    put Diya Sharma first, capped MATCHED_STUDENTS to two profiles, and dropped
    Priya Deshmukh entirely before the model read it.
    """
    q_norm = _normalize_entity_text(query)
    q_tokens = q_norm.split()
    if not q_tokens:
        return None
    positions: Dict[str, int] = {}
    for index, token in enumerate(q_tokens):
        positions.setdefault(token, index)
    candidates = []
    for student in students[:4]:
        profile = student.get("student_profile") or {}
        name = profile.get("full_name")
        if not name:
            continue
        norm_name = _normalize_entity_text(name)
        if norm_name and norm_name in q_norm:
            return None  # the full name is already in the question
        for token in norm_name.split():
            if len(token) >= 4 and token in positions:
                candidates.append((positions[token], student))
                break
    if not candidates:
        return None
    candidates.sort(key=lambda row: row[0])
    return candidates[0][1]


def _prioritize_matched(
    query: str, students: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Keep the student the question names inside the prompt's two-profile cap."""
    intended = _pick_intended_student(query, students)
    if intended is None or not students or students[0] is intended:
        return students
    return [intended] + [s for s in students if s is not intended]


def _intended_student_note(query: str, ctx: Dict[str, Any]) -> str:
    """Name that student once, at the end of the prompt, so the answer is deterministic."""
    carried = ctx.get("followup_carried_student")
    students = ctx.get("matched_students") or []
    if carried and students:
        profile = students[0].get("student_profile") or {}
        name = profile.get("full_name") or carried
        roll = profile.get("roll_number") or ""
        return (
            f"\n\nINTENDED_STUDENT (carried over from earlier turn): the follow-up refers to "
            f"{name} (roll {roll}). Answer about that student directly without asking who is meant."
        )
    intended = _pick_intended_student(query, students)
    if intended is None:
        return ""
    profile = intended.get("student_profile") or {}
    name = profile.get("full_name")
    roll = profile.get("roll_number")
    token = next(
        (
            word
            for word in _normalize_entity_text(query).split()
            if word and word in _normalize_entity_text(name or "").split() and len(word) >= 4
        ),
        "",
    )
    return (
        f"\n\nINTENDED_STUDENT: the question names '{token}', which is "
        f"{name} (roll {roll}). Answer about that student directly and name them "
        "once; do not say the record is missing."
    )


def _format_staff_matched_students(query: str, raw_students: List[Any], budget: int = 24000) -> str:
    """Serialize MATCHED_STUDENTS progressively so primary student autopsy & focused papers are NEVER dropped."""
    prioritized = _prioritize_matched(query, raw_students)[:2]
    if not prioritized:
        return "[]"

    def _build_list(focused_n: int, brief_n: int, header_n: int, include_secondary: bool = True) -> List[Any]:
        out: List[Any] = []
        for idx, s in enumerate(prioritized):
            if not isinstance(s, dict):
                out.append(s)
                continue
            if idx > 0 and not include_secondary:
                continue
            subs = s.get("recent_published_submissions") or []
            if idx == 0:
                compact_subs: List[Dict[str, Any]] = []
                for s_i, sub in enumerate(subs):
                    if s_i < focused_n:
                        compact_subs.append(_compact_submission(sub, detail="focused"))
                    elif s_i < focused_n + brief_n:
                        compact_subs.append(_compact_submission(sub, detail="brief"))
                    elif s_i < focused_n + brief_n + header_n:
                        compact_subs.append(_compact_submission(sub, detail="header_only"))
                out.append({
                    "student_profile": s.get("student_profile"),
                    "published_results_count": s.get("published_results_count"),
                    "pending_results_count": s.get("pending_results_count"),
                    "total_results_count": int(s.get("published_results_count") or 0) + int(s.get("pending_results_count") or 0),
                    "student_topic_autopsy": s.get("student_topic_autopsy"),
                    "recent_published_submissions": compact_subs,
                })
            else:
                out.append({
                    "student_profile": s.get("student_profile"),
                    "published_results_count": s.get("published_results_count"),
                    "pending_results_count": s.get("pending_results_count"),
                    "total_results_count": int(s.get("published_results_count") or 0) + int(s.get("pending_results_count") or 0),
                    "recent_published_submissions": [_compact_submission(sub, detail="header_only") for sub in subs[:3]],
                })
        return out

    # Progressive fitting: always preserve student_profile + student_topic_autopsy + focused questions
    for args in (
        (2, 1, 3, True),
        (2, 0, 4, True),
        (2, 0, 4, False),
        (2, 0, 2, False),
        (1, 0, 4, False),
        (1, 0, 2, False),
        (0, 0, 6, False),
    ):
        cand = _build_list(*args)
        txt = json.dumps(cand, default=str)
        if len(txt) <= budget:
            return txt

    return _json_budgeted(_build_list(0, 0, 2, False), budget, "matched students")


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
    # ANALYTICS is deliberately absent here: ANALYTICS_CONTEXT below already carries
    # the same object, and shipping it twice cost ~1-2k input tokens on every staff
    # turn (every token is latency and money on a 10k-token prompt).
    cti = ctx.get("cohort_topic_intelligence") or {}
    extra_block = (
        f"PORTAL_ROUTES:\n{_json_budgeted(ctx.get('portal_routes', {}), 800, 'routes')}\n\n"
        f"ITEM_ANALYSIS:\n{_json_budgeted(ctx.get('item_analysis', {}), 3000, 'item analysis')}\n\n"
        f"SYSTEM_SNAPSHOT:\n{_json_budgeted(ctx.get('system_snapshot', {}), 9000 if role == 'ROOT_ADMIN' else 5000, 'snapshot')}\n\n"
        f"COHORT_NEEDS_ATTENTION:\n{_json_budgeted(cti.get('needs_attention', []), 4200, 'cohort attention')}\n\n"
        f"COHORT_STRONG_AREAS:\n{_json_budgeted(cti.get('strong_areas', []), 2200, 'cohort strong areas')}\n\n"
        f"MATCHED_EXAM_RANKINGS:\n{_json_budgeted(ctx.get('matched_exam_rankings', []), 4000, 'exam rankings')}\n\n"
        f"MATCHED_STUDENTS:\n{_format_staff_matched_students(query, ctx.get('matched_students') or [], budget=24000)}\n\n"
        f"MATCHED_BATCH_ROSTERS:\n{_json_budgeted(ctx.get('matched_batch_rosters', []), 3000, 'rosters')}\n\n"
        f"REVALUATION_SUMMARY:\n{_json_budgeted(ctx.get('revaluation_summary', {}), 2500, 'revaluation')}\n\n"
        if role in ("ROOT_ADMIN", "INSTITUTE_DIRECTOR", "BRANCH_MANAGER")
        else (
            f"PORTAL_ROUTES:\n{_json_budgeted(ctx.get('portal_routes', {}), 800, 'routes')}\n\n"
            f"TOPIC_AUTOPSY:\n{_json_budgeted(ctx.get('student_topic_autopsy', {}), 4200, 'topic autopsy')}\n\n"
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
    from datetime import datetime, timedelta, timezone

    now_utc = datetime.now(timezone.utc)
    now_ist = now_utc + timedelta(hours=5, minutes=30)
    return (
        f"CURRENT_SERVER_TIME: {now_ist.strftime('%Y-%m-%d %H:%M:%S')} IST (UTC+05:30) | "
        f"UTC: {now_utc.strftime('%Y-%m-%dT%H:%M:%SZ')}\n\n"
        f"ROLE: {role}\n"
        f"{extra_block}"
        f"STUDENT_PROFILE:\n{_json_budgeted(ctx.get('student_profile', {}), 1500, 'profile')}\n\n"
        f"SUBMISSION_STATUS_SUMMARY:\n{_json_budgeted(ctx.get('submission_status_summary', {}), 1200, 'submission status')}\n\n"
        f"ANALYTICS_CONTEXT:\n{_json_budgeted(_prompt_analytics(ctx.get('analytics', {})), 6500, 'analytics')}\n\n"
        f"RECENT_PUBLISHED_SUBMISSIONS_AND_QUESTIONS:\n{_prompt_submissions(ctx.get('recent_published_submissions', []), query=query)}\n\n"
        f"KNOWLEDGE_BASE_EXCERPTS:\n{_json_budgeted(kb_hits, 3000, 'excerpts')}\n\n"
        f"USER_QUESTION: {query.strip()}"
        + (f"\n\n{narrative_hint(artifacts)}" if artifacts else "")
        + (f"\n\nLANGUAGE_DIRECTIVE: {_language_directive(query)}" if _language_directive(query) else "")
        + _intended_student_note(query, ctx)
        + missing_notes
    )


def _append_root_tool_round(
    contents: List[types.Content],
    root_calls: List[tuple[str, Dict[str, Any]]],
    raw_model_parts: Optional[List[Any]] = None,
    ctx: Optional[Dict[str, Any]] = None,
) -> List[types.Content]:
    """Execute read-only ROOT_ADMIN tool calls and append model + function_response turns.

    Preserves raw model parts (including Gemini 3 thought_signature) whenever available,
    and registers DB-returned `sub_*` IDs on `ctx` so `_sanitize_submission_links` keeps
    real tool-verified links intact instead of rewriting them to `/marks`.
    """
    updated = list(contents)
    if raw_model_parts:
        model_parts = raw_model_parts
    else:
        model_parts = [
            types.Part(function_call=types.FunctionCall(name=name, args=args))
            for name, args in root_calls
        ]
    updated.append(types.Content(role="model", parts=model_parts))
    response_parts = []
    for name, args in root_calls:
        result = execute_root_admin_tool(name, args)
        if ctx is not None:
            try:
                found_subs = _SUB_ID_RE.findall(json.dumps(result, default=str))
                if found_subs:
                    ctx.setdefault("_tool_submission_ids", set()).update(found_subs)
            except Exception:
                pass
        response_parts.append(
            types.Part.from_function_response(name=name, response={"result": result})
        )
    updated.append(types.Content(role="user", parts=response_parts))
    return updated


def _with_final_round_instruction(turn_contents: List[types.Content]) -> List[types.Content]:
    """Tell Gemini no more tools may be called on the final round while keeping turn alternation valid."""
    note = types.Part.from_text(
        text="Tool call limit reached. Answer the user's question directly in clear prose using the data gathered above without calling any more tools."
    )
    updated = list(turn_contents)
    if updated and updated[-1].role == "user":
        last = updated[-1]
        updated[-1] = types.Content(role="user", parts=[*(last.parts or []), note])
    else:
        updated.append(types.Content(role="user", parts=[note]))
    return updated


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
                "Request a verified, server-hydrated visual UI card ONLY when a visual genuinely adds clarity:\n"
                "- trend_line_chart: student or parent score trajectory, trend, progress, or score chart across recent tests/exams.\n"
                "- comparison_bar_chart: for students, use for lost-marks autopsy (concept gaps vs execution slips vs skipped/unattempted vs presentation — even when the user says 'break down' without saying 'chart'), OR comparing subjects/exams; for parents, root-cause lost marks; for branch managers/directors, batch/branch comparisons, score bands, difficulty, or rubric failure rates.\n"
                "- structured_data_table: question-level breakdowns, at-risk student tables, pending queues, or recent exam lists.\n"
                "- kpi_summary_strip: high-level performance snapshot (average, pass rate, accuracy, rank, pulse).\n"
                "- printable_brief_card: action plan, study brief, PTM brief, or weekly executive brief.\n"
                "- action_link_card: direct links to checked papers, revaluation, or analytics workspaces.\n"
                "Do NOT call for greetings, syllabus/textbook questions, where-to-find / how-to-open navigation questions, or simple policy/status Q&A. "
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


# One provider attempt may not hang forever: the live session had single turns of
# 39s and 67s because a stalled stream was waited on until the socket gave up.
_LLM_TIMEOUT_MS = int(os.getenv("CHAT_LLM_TIMEOUT_MS", "45000"))
# Never surface a fragment: hold the first characters until a real answer exists,
# so a stream that dies after "P" retries transparently instead of printing "P".
_STREAM_REVEAL_CHARS = 32


_VERTEX_CHAT_CLIENT: Any = None
_VERTEX_CHAT_INIT_DONE = False


def _get_vertex_chat_client() -> Any:
    global _VERTEX_CHAT_CLIENT, _VERTEX_CHAT_INIT_DONE
    if _VERTEX_CHAT_INIT_DONE:
        return _VERTEX_CHAT_CLIENT
    _VERTEX_CHAT_INIT_DONE = True
    try:
        from google.oauth2 import service_account
        from backend.app.config import settings

        sa_data = None
        if getattr(settings, "GCP_SERVICE_ACCOUNT_JSON", None):
            sa_data = json.loads(settings.GCP_SERVICE_ACCOUNT_JSON)
        elif getattr(settings, "GCP_SERVICE_ACCOUNT_PATH", None) and settings.GCP_SERVICE_ACCOUNT_PATH.exists():
            sa_data = json.loads(settings.GCP_SERVICE_ACCOUNT_PATH.read_text(encoding="utf-8"))
        if sa_data:
            creds = service_account.Credentials.from_service_account_info(
                sa_data,
                scopes=["https://www.googleapis.com/auth/cloud-platform"],
            )
            _VERTEX_CHAT_CLIENT = genai.Client(
                vertexai=True,
                project=getattr(settings, "GCP_PROJECT_ID", None) or sa_data.get("project_id"),
                location=getattr(settings, "GCP_LOCATION", None) or "global",
                credentials=creds,
                http_options=types.HttpOptions(timeout=_LLM_TIMEOUT_MS),
            )
    except Exception as exc:
        logger.warning("Vertex chat client init skipped: %s", exc)
    return _VERTEX_CHAT_CLIENT


def _chat_keys_for_turn() -> List[str]:
    keys = list(get_ordered_chat_keys())
    if os.getenv("CHAT_USE_VERTEX", "0").strip() == "1" and _get_vertex_chat_client() is not None:
        return ["__VERTEX__"] + keys
    return keys


def _chat_client(api_key: str):
    if api_key == "__VERTEX__":
        vc = _get_vertex_chat_client()
        if vc is not None:
            return vc
    try:
        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=_LLM_TIMEOUT_MS),
        )
    except TypeError:  # older google-genai without http_options
        return genai.Client(api_key=api_key)


def _generation_config(
    role: str,
    model_name: str,
    max_output_tokens: Optional[int] = None,
    thinking_level: str = "LOW",
):
    """Static system prompt first (cache-friendly) + Gemini 3.x thinking budget."""
    kwargs: Dict[str, Any] = {
        "system_instruction": _system_prompt(role),
        "temperature": 0.2,
    }
    if role == "ROOT_ADMIN":
        kwargs["tools"] = [
            types.Tool(
                function_declarations=[
                    *(_ARTIFACT_TOOL.function_declarations or []),
                    *ROOT_ADMIN_FUNCTION_DECLARATIONS,
                ]
            )
        ]
    else:
        kwargs["tools"] = [_ARTIFACT_TOOL]
    if max_output_tokens:
        kwargs["max_output_tokens"] = max_output_tokens
    # Only Gemini 3.x/4.x accept thinking_level. Never send it to gemini-2.x or
    # OpenAI-compatible models (Qwen etc.) routed through the same client.
    if (model_name or "").strip().lower().startswith(("gemini-3", "gemini-4")):
        try:
            kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=thinking_level)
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
    """Config for post-artifact-call turn: full role persona, full token headroom, no tools."""
    limits = get_role_limits(role)
    base = _generation_config(
        role, model_name, max_output_tokens or limits["max_output_tokens"], thinking_level="LOW"
    )
    disabled = types.ToolConfig(
        function_calling_config=types.FunctionCallingConfig(mode="NONE")
    )
    try:
        return base.model_copy(
            update={
                "tools": None,
                "tool_config": disabled,
            }
        )
    except AttributeError:  # pragma: no cover - older pydantic
        base.tools = None
        base.tool_config = disabled
        return base


def _append_artifact_followup_turn(
    turn_contents: List[types.Content],
    tool_calls: List[Dict[str, Any]],
    raw_parts: Optional[List[Any]],
    artifacts: List[Dict[str, Any]],
    navigation: bool,
    routes: Optional[List[tuple[str, str]]] = None,
) -> List[types.Content]:
    """Preserve the FULL prompt + prior_turns when continuing after a request_artifact tool call."""
    if raw_parts:
        model_parts = raw_parts
    else:
        model_parts = [
            types.Part.from_function_call(name="request_artifact", args=dict(c or {}))
            for c in (tool_calls or [{"artifact_type": "structured_data_table"}])
        ]
    hint = narrative_hint(artifacts) if artifacts else ""
    route_note = (
        "; ".join(f"[{label}]({href})" for label, href in routes)
        if (navigation and routes)
        else ""
    )
    resp_parts = [
        types.Part.from_function_response(
            name="request_artifact",
            response={
                "status": "attached" if artifacts else "skipped",
                "cards_summary": hint or "Attached UI summary.",
                "navigation_routes": route_note,
                "instruction": (
                    "Now write the complete, accurate prose answer directly from the full context "
                    "already provided above (including TOPIC_AUTOPSY, COHORT_NEEDS_ATTENTION, "
                    "COHORT_STRONG_AREAS, MATCHED_STUDENTS, and RECENT_PUBLISHED_SUBMISSIONS_AND_QUESTIONS). "
                    "Do NOT claim details are missing if they appear above."
                ),
            },
        )
    ]
    return [
        *turn_contents,
        types.Content(role="model", parts=model_parts),
        types.Content(role="user", parts=resp_parts),
    ]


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


_HINGLISH_STRONG_RE = re.compile(
    r"\b("
    r"kya|kyu|kyun|kyon|kyuki|kyunki|kaise|kaisa|kaisi|kab|kahan|kidhar|kitna|kitne|kitni|"
    r"hai|hain|hoon|hun|hoga|hogi|honge|tha|thi|raha|rahi|rahe|"
    r"mera|meri|mere|tera|teri|tere|tujhe|tum|tumhe|tumhein|tumhara|tumhari|"
    r"aap|aapka|aapki|aapke|aapko|apna|apni|apne|hamara|hamari|hamare|"
    r"uska|uski|uske|unka|unki|unke|iska|iski|iske|kisi|kaun|kon|kiska|kiski|kisko|kisne|"
    r"nahi|nahin|mat|haan|han|ji|toh|bhi|sirf|bas|sab|sabse|kuch|aur|lekin|magar|"
    r"kar|karo|karna|karta|karti|karte|karega|karegi|karenge|karoon|karu|kiya|kiye|"
    r"bata|batao|bataiye|batana|samjha|samjhao|samjho|samajh|"
    r"dekh|dekho|dekhna|dekha|dikha|dikhao|jaa|jao|jana|jaakar|aao|aana|aaya|aayi|"
    r"mila|mili|mile|milta|milti|chahiye|chahie|chahta|chahti|sakta|sakti|sakte|"
    r"pata|padh|padhai|likh|likha|likho|puch|pooch|poochna|bolo|bolna|suno|"
    r"accha|achha|theek|thik|sahi|galat|bilkul|zaroor|shayad|agar|tab|tak|"
    r"bohot|bahut|bhot|thoda|zyada|jyada|abhi|pehle|baad|waise|chalo|"
    r"wala|wali|wale|waala|waali|yaar|bhai|bhaiya|bhaiyya|dost|rey|arey|arre|"
    r"mein|dono|teeno|cheez|baare|taur|mutabiq|anusar|wajah|tarah|"
    r"jaisa|jaisi|jaise|waisa|itna|utna|matlab|yaani|yani|aaj|kal|parso|"
    r"aahe|aahet|majha|maza|tuza|tuzha|amhi|tumhi|kuthe|kevha|kiti|kaay|sanga|bagha|zhala|jhala|karaycha|kasa|kashi|kase"
    r")\b",
    re.IGNORECASE,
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
    if _HINGLISH_STRONG_RE.search(text):
        return (
            "The user wrote in Hinglish/Minglish (Romanized Hindi/Marathi + English). "
            "Reply naturally in the same Hinglish/Minglish mix while keeping exam names, "
            "numbers, criterion verdicts, and portal link paths exact."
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

# Live bug: navigation answers came back as bare paths
# ("aap /analytics?exam=exam_a9... par ja sakte hain") instead of clickable links, so the
# manager had to copy a path by hand. Every portal path is linkified server-side, so the
# reply is clickable whatever the model writes.
_ROUTE_LABELS = {
    "/branch/batches": "Batches & Roster",
    "/exams": "Exams & Rubrics",
    "/marks": "Marks & Inspection",
    "/revaluation": "Revaluation",
    "/academic-analytics": "Academic Analytics",
    "/analytics": "Academic Analytics",
    "/telemetry": "Telemetry",
    "/grading": "Grading Queue",
    "/help": "Help",
    "/overview": "Admin Overview",
    "/batches": "Batches & Roster",
    "/student/portal": "Student Portal",
    "/student/portal?tab=exams": "Past Exams",
    "/student/analytics": "Analytics",
    "/student/revaluation": "Revaluations",
    "/parent/portal": "Parent Portal",
    "/parent/portal?tab=exams": "Past Exams",
    "/parent/analytics": "Analytics",
    "/parent/revaluation": "Revaluations",
}

_PATH_PREFIXES = (
    "student", "parent", "branch", "admin", "exams", "marks", "revaluation",
    "academic-analytics", "analytics", "telemetry", "help", "overview", "batches",
    "grading", "settings",
)
_BARE_PATH_RE = re.compile(
    r"(?<![\w(])(?<!\]\()(/"
    + r"(?:" + "|".join(_PATH_PREFIXES) + r")"
    + r"(?:/[A-Za-z0-9_-]+)*(?:\?[^\s<>\"'`)\].,;:!]*)?)([.,;:!]*)"
)
_BACKTICK_PATH_RE = re.compile(r"`(/[^`\s]+)`")


def _path_label(path: str) -> str:
    clean = path.rstrip("/") or "/"
    if clean in _ROUTE_LABELS:
        return _ROUTE_LABELS[clean]
    base = clean.split("?")[0]
    if base in _ROUTE_LABELS:
        return _ROUTE_LABELS[base]
    if base.startswith("/student/submissions/") or base.startswith("/parent/submissions/"):
        return "Open paper"
    if base.startswith("/exams/"):
        return "Open exam"
    segment = base.rsplit("/", 1)[-1] or "Open page"
    return segment.replace("-", " ").replace("_", " ").title()


def _linkify_portal_paths(text: str) -> str:
    """Turn every bare portal path into a clickable markdown link.

    Existing markdown links are protected first so a second pass can never
    double-wrap them, and a path wrapped in backticks becomes a real link too.
    """
    if not text:
        return text
    # A model that copies the prompt's example into its own link produced
    # "[Marks & Inspection]([Marks & Inspection](/marks))" - broken markdown.
    text = re.sub(r"\[([^\]]+)\]\(\[([^\]]+)\]\(([^)]+)\)\)", r"[\1](\3)", text)
    # A link whose target is a sentence ("[Report Technical Issue](the 'Report…'
    # button)") is worse than no link: drop the href and keep the label.
    text = re.sub(
        r"\[([^\]]+)\]\(([^)]*\s[^)]*)\)",
        lambda m: m.group(0)
        if m.group(2).strip().lower().startswith(("http://", "https://", "mailto:"))
        else m.group(1),
        text,
    )
    if "/" not in text:
        return text
    text = _BACKTICK_PATH_RE.sub(r"\1", text)
    protected_links: List[str] = []

    def _protect(match: re.Match) -> str:
        protected_links.append(match.group(0))
        return f"\x00MDL{len(protected_links) - 1}\x00"

    protected = _MD_LINK_RE.sub(_protect, text)

    def _link(match: re.Match) -> str:
        path, trailing = match.group(1), match.group(2) or ""
        return f"[{_path_label(path)}]({path}){trailing}"

    protected = _BARE_PATH_RE.sub(_link, protected)
    return re.sub(
        r"\x00MDL(\d+)\x00", lambda m: protected_links[int(m.group(1))], protected
    )


def _known_submission_ids(ctx: Dict[str, Any]) -> set[str]:
    ids: set[str] = set()
    for key in ("recent_published_submissions", "revaluation_requests"):
        for item in ctx.get(key) or []:
            if isinstance(item, dict) and item.get("submission_id"):
                ids.add(str(item["submission_id"]))
    for student in (ctx.get("matched_students") or []) + ((ctx.get("artifact_pii") or {}).get("matched_students") or []):
        for item in student.get("recent_published_submissions") or []:
            if item.get("submission_id"):
                ids.add(str(item["submission_id"]))
    for tool_sid in ctx.get("_tool_submission_ids") or ():
        if tool_sid:
            ids.add(str(tool_sid))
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
        stripped = href.strip()
        if re.fullmatch(r"sub_[A-Za-z0-9]{6,}", stripped):
            if stripped in known:
                return f"[{label}]({_submission_base_route(role, stripped)})"
            return f"[{label}]({fallback})"
        ids = _SUB_ID_RE.findall(href)
        if ids and any(record_id not in known for record_id in ids):
            return f"[{label}]({fallback})"
        return original

    return re.sub(r"\x00LINK(\d+)\x00", _restore, protected)


_NESTED_LINK = re.compile(r"\[[^\]]*\]\(\[")
_NESTED_LINK_COMPLETE = re.compile(r"\[[^\]]*\]\(\[[^\]]*\]\([^)]*\)\)")


def _unclosed_link_start(text: str) -> Optional[int]:
    """Index of the earliest '[' whose markdown link is still incomplete."""
    earliest = None
    for match in _NESTED_LINK.finditer(text):
        # "[A]([B](/x))" is only complete once both closing parens have arrived,
        # so the whole chain is held and repaired in one piece.
        if _NESTED_LINK_COMPLETE.match(text, match.start()):
            continue
        if earliest is None or match.start() < earliest:
            earliest = match.start()
    if earliest is not None:
        return earliest
    open_link = text.rfind("](")
    if open_link != -1 and text.find(")", open_link) == -1:
        start = text.rfind("[", 0, open_link)
        return start if start != -1 else open_link
    return None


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
            unclosed = _unclosed_link_start(self.buffer)
            if unclosed is not None:
                # Hold the entire link chain, outermost first. Comparing the last
                # "](" with the last ")" released a nested link's outer prefix one
                # character early and the user saw [A]([A](/x)) with a stray ")".
                hold = max(hold, len(self.buffer) - unclosed)
            else:
                open_bracket = self.buffer.rfind("[")
                if open_bracket != -1 and "]" not in self.buffer[open_bracket:]:
                    # A label still being written ("... [Marks & Ins") must not stream
                    # out early, or the finished link cannot be repaired.
                    hold = max(hold, len(self.buffer) - open_bracket)
                completed_label = re.search(r"\[[^\]]*\]$", self.buffer)
                if completed_label:
                    # "... [Marks & Inspection]" may be about to become a link; hold it
                    # one chunk so the "(path)" arrives in the same piece.
                    hold = max(hold, len(self.buffer) - completed_label.start())
        if not final:
            # Hold a path that may still be growing, so a chunk boundary never emits
            # half a route ("[Batches & Roster](/branch/bat" + "ches)").
            tail_path = re.search(r"(?:^|[\s(\[*\"'`])(/\S*)$", self.buffer)
            if tail_path:
                path_start = tail_path.start(1)
                # A finished link target ("...[Marks & Inspection](/marks)") also ends in a
                # path. Holding from there split a complete link in two and produced
                # "[A]([A](/marks))" plus a stray ")".
                if self.buffer[max(0, path_start - 2):path_start] != "](":
                    hold = max(hold, len(self.buffer) - path_start)
        cut = len(self.buffer) - hold
        emit, self.buffer = self.buffer[:cut], self.buffer[cut:]
        cleaned = _linkify_portal_paths(
            _sanitize_submission_links(emit, self.ctx, self.role)
        )
        if final:
            # A stream can end mid-id; never leave a dangling "sub_ab" fragment.
            cleaned = re.sub(r"sub_[A-Za-z0-9]{0,5}$", "", cleaned).rstrip()
        return cleaned


_LEAD_IN_STUB = "Here's the breakdown from your records."
_PARTIAL_NOTE = " (response was cut off — please ask again for the rest.)"

# Only the provider's own finish reason can prove a reply was cut. The old check
# looked at the last character, so three complete answers that ended on a digit or
# a path ("Pending results: 4", "Route: /revaluation") were persisted with a
# cut-off note and success=0 - the user saw "truncated" replies that were whole.
_COMPLETE_FINISH_REASONS = {"STOP", "UNSPECIFIED", "FINISH_REASON_UNSPECIFIED", "1"}


def _finish_reason_text(value: Any) -> str:
    if value is None:
        return ""
    name = getattr(value, "name", None) or str(value)
    return str(name).upper().replace("FINISHREASON.", "").strip()


def _looks_truncated(
    text: str,
    finish_reason: Any = None,
    interrupted: bool = False,
) -> bool:
    """True only when the provider says the reply was cut, or the stream broke."""
    if not (text or "").strip():
        return False
    if interrupted:
        return True
    reason = _finish_reason_text(finish_reason)
    if not reason:
        return False
    return reason not in _COMPLETE_FINISH_REASONS


def _mark_truncated(
    text: str,
    finish_reason: Any = None,
    interrupted: bool = False,
) -> tuple[str, str]:
    """Append one explicit cut-off note; return (text, appended_note_or_empty)."""
    t = (text or "").rstrip()
    if not t or t.endswith(_PARTIAL_NOTE.strip()):
        return t, ""
    if not _looks_truncated(t, finish_reason=finish_reason, interrupted=interrupted):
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


def _followup_facts(ctx: Dict[str, Any], role: str) -> List[str]:
    """A short verified-facts block for the post-tool-call prose turn.

    The follow-up used to see only the card's numbers, so a card raised on a student
    question answered about score bands and never named the student. These lines are
    copied from the same context the first turn used, nothing is inferred.
    """
    facts: List[str] = []
    for student in (ctx.get("matched_students") or [])[:2]:
        profile = student.get("student_profile") or {}
        name = profile.get("full_name")
        if not name:
            continue
        published = int(student.get("published_results_count") or 0)
        pending = int(student.get("pending_results_count") or 0)
        facts.append(
            f"{name} (roll {profile.get('roll_number')}): published results {published}, "
            f"pending {pending}, total exams {published + pending}"
        )
        for sub in (student.get("recent_published_submissions") or [])[:2]:
            facts.append(
                f"  {sub.get('exam_title')} ({sub.get('subject')}): "
                f"{sub.get('awarded_marks')}/{sub.get('max_marks')} ({sub.get('percentage')}%)"
            )
    reval = ctx.get("revaluation_summary") or {}
    if reval:
        names = sorted(
            {
                str(row.get("student_name"))
                for row in (reval.get("recent") or [])
                if row.get("student_name")
            }
        )
        facts.append(
            f"Revaluations: total {reval.get('total')}, by_status {reval.get('by_status')}, "
            f"students {', '.join(names) if names else 'none'}"
        )
    analytics = ctx.get("analytics") or {}
    batches = analytics.get("batches") or []
    if batches:
        facts.append(
            "Batches: "
            + "; ".join(
                f"{b.get('batch_name')} students={b.get('students')} "
                f"mean={b.get('mean_pct')}% pass={b.get('pass_pct')}% at_risk={b.get('at_risk_count')}"
                for b in batches[:4]
            )
        )
    if analytics.get("drive_connected_students") is not None:
        facts.append(
            f"Students with Google Drive connected: {analytics.get('drive_connected_students')}; "
            f"parents linked: {analytics.get('parent_linked_students')} of "
            f"{analytics.get('total_students')} (adoption {analytics.get('parent_adoption_pct')}%)"
        )
    performers = analytics.get("top_performers") or []
    if performers:
        facts.append(
            "Top performers: "
            + "; ".join(
                f"{p.get('full_name')} avg {p.get('average_pct')}% over {p.get('exams_count')} exams"
                for p in performers[:3]
            )
        )
    routes = ctx.get("portal_routes") or {}
    if routes:
        facts.append("Routes: " + ", ".join(f"{k}={v}" for k, v in routes.items()))
    return [line[:220] for line in facts][:10]


def _followup_contents(
    query: str,
    artifacts: List[Dict[str, Any]],
    navigation: bool,
    routes: Optional[List[tuple[str, str]]] = None,
    facts: Optional[List[str]] = None,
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
    if facts:
        lines.extend(["", "VERIFIED FACTS (the only allowed facts):"])
        lines.extend(f"- {fact}" for fact in facts)
        lines.append("Answer the question from these facts and the figures above.")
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
        turn_user_message_id = f"chm_{uuid.uuid4().hex[:12]}"
        turn_assistant_message_id = f"chm_{uuid.uuid4().hex[:12]}"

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
                db.add(ChatMessage(id=turn_user_message_id, session_id=session_id, user_id=uid, sender="USER", content=query.strip(), created_at=now))
                db.add(ChatMessage(id=turn_assistant_message_id, session_id=session_id, user_id=uid, sender="ASSISTANT", content=ref_msg, created_at=get_iso_now()))
                db.commit()
            return {
                "session_id": session_id,
                "role": role,
                "reply": ref_msg,
                "sources": [],
                "refusal_code": ref_code,
                "user_message_id": turn_user_message_id,
                "assistant_message_id": turn_assistant_message_id,
            }

        # 0b. Start the KB embedding immediately on Turn 1 (when there are no prior turns).
        # For follow-up turns in an existing session, defer embedding until `prior_turns`
        # is loaded so anaphoric queries ("Important diagrams from this chapter") carry the topic.
        from backend.app.services.institute_settings_service import get_institute_settings

        kb_enabled = get_institute_settings(inst_id).kb_enabled
        embed_future = _start_embed(query) if (kb_enabled and not session_id) else None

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
            ctx = build_role_context(
                db, current_user, student_id=student_id, branch_id=branch_id, query=query, prior_turns=prior_turns
            )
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
                    id=turn_user_message_id,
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

        rag_query = _build_effective_rag_query(query, prior_turns)
        want_diagrams = _followup_has_diagram_intent(query, prior_turns)
        if kb_enabled and embed_future is None:
            embed_future = _start_embed(rag_query)

        # 2. Network I/O: collect the embedding started in step 0b/1b (no DB held)
        qvec = _resolve_embed(embed_future) if embed_future is not None else None

        # 3. Short DB read: vector search + embed telemetry + HSC library check
        kb_hits: List[Dict[str, Any]] = []
        has_hsc_library = role == "ROOT_ADMIN"
        if qvec or want_diagrams:
            from backend.app.services.institute_settings_service import (
                resolve_institute_id_for_user,
            )

            eff_branch_id = branch_id or current_user.get("branch_id")
            with get_chat_session() as db:
                eff_inst_id = inst_id or (
                    resolve_institute_id_for_user(db, current_user)
                    if role != "ROOT_ADMIN"
                    else None
                )
                if not eff_inst_id or get_institute_settings(eff_inst_id, db=db).kb_enabled:
                    if qvec:
                        kb_hits = search_kb(
                            db,
                            eff_inst_id,
                            qvec,
                            top_k=4,
                            query=rag_query,
                            branch_id=eff_branch_id,
                            allow_all_institutes=(role == "ROOT_ADMIN"),
                        )
                        db.add(
                            ApiUsageEvent(
                                id=f"use_{uuid.uuid4().hex[:12]}",
                                timestamp=get_iso_now(),
                                exam_id=None,
                                batch_id=None,
                                submission_id=None,
                                request_purpose="KB_EMBED_QUERY",
                                model_name="gemini-embedding-001",
                                input_tokens=max(1, len(rag_query.strip()) // 4),
                                output_tokens=0,
                                duration_ms=0,
                                success=1,
                                pricing_version="v1",
                            )
                        )
                        db.commit()
                    has_hsc_library = _has_hsc_library_access(db, eff_inst_id, role, kb_hits)

        kb_figure_cards: List[Dict[str, Any]] = match_kb_figures(
            rag_query,
            kb_hits,
            max_figures=2,
            allow_hsc_chapter_fallback=has_hsc_library,
            explicit_diagram=want_diagrams,
        )

        # 4. Network I/O: LLM generation (no DB session held)
        keys = _chat_keys_for_turn()
        model_name = os.getenv("CHAT_MODEL", "gemini-3.5-flash-lite")
        reply_text = _OUTAGE_REPLY
        in_tokens = 0
        out_tokens = 0
        llm_status = "SKIPPED"
        has_text = False
        partial_reply = False
        llm_client = None
        finish_reason = None
        contents: List[types.Content] = []
        llm_started = time.perf_counter()
        turn_contents = list(contents)
        raw_artifact_parts: Optional[List[Any]] = None
        if keys:
            limits = get_role_limits(role)
            prompt = _build_prompt_payload(role, ctx, kb_hits, query, artifacts + kb_figure_cards)
            contents = _build_gemini_contents(prior_turns, prompt)
            config = _generation_config(role, model_name, limits["max_output_tokens"])
            for api_key in keys:
                requested_calls = []  # never carry cards over from a failed key attempt
                raw_artifact_parts = None
                try:
                    client = _chat_client(api_key)
                    turn_contents = list(contents)
                    for _tool_round in range(6):
                        round_config = config
                        round_contents = turn_contents
                        if role == "ROOT_ADMIN" and _tool_round == 5:
                            disabled_tc = types.ToolConfig(
                                function_calling_config=types.FunctionCallingConfig(mode="NONE")
                            )
                            try:
                                round_config = config.model_copy(update={"tool_config": disabled_tc})
                            except Exception:
                                pass
                            round_contents = _with_final_round_instruction(turn_contents)
                        resp = client.models.generate_content(
                            model=model_name,
                            contents=round_contents,
                            config=round_config,
                        )
                        text = (resp.text or "").strip()
                        candidates = getattr(resp, "candidates", None) or []
                        if candidates:
                            finish_reason = getattr(candidates[0], "finish_reason", None)
                        usage = getattr(resp, "usage_metadata", None)
                        if usage is not None:
                            in_tokens += int(getattr(usage, "prompt_token_count", 0) or 0)
                            out_tokens += int(getattr(usage, "candidates_token_count", 0) or 0)
                        root_calls: List[tuple[str, Dict[str, Any]]] = []
                        cand_parts = None
                        if candidates and getattr(candidates[0], "content", None):
                            cand_parts = list(getattr(candidates[0].content, "parts", None) or [])
                        for fc in getattr(resp, "function_calls", None) or []:
                            fc_name = getattr(fc, "name", None)
                            fc_args = dict(getattr(fc, "args", None) or {})
                            if fc_name == "request_artifact":
                                requested_calls.append(fc_args)
                            elif role == "ROOT_ADMIN" and fc_name in ROOT_ADMIN_TOOL_NAMES:
                                root_calls.append((fc_name, fc_args))
                        if root_calls and _tool_round < 5:
                            turn_contents = _append_root_tool_round(turn_contents, root_calls, cand_parts, ctx=ctx)
                            continue
                        if requested_calls and not text and cand_parts:
                            raw_artifact_parts = cand_parts
                        has_text = bool(text)
                        reply_text = text or reply_text
                        break
                    llm_client = client
                    llm_status = "SUCCESS"
                    try:
                        from backend.app.chat.guardrails import chat_circuit_breaker
                        chat_circuit_breaker.record_success()
                    except Exception:
                        pass
                    break
                except Exception as exc:
                    mark_key_unhealthy(api_key)
                    logger.warning("Mark LLM call failed for key ...%s (%s); trying next key", api_key[-4:], exc)
            else:
                # DEGRADED fallback: verified SQL artifacts still return normally.
                try:
                    from backend.app.chat.guardrails import chat_circuit_breaker
                    chat_circuit_breaker.record_failure()
                except Exception:
                    pass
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
        if kb_figure_cards and not wants_navigation and len(artifacts) < 3:
            artifacts.extend(kb_figure_cards[: 3 - len(artifacts)])

        followup_routes = _navigation_routes(role, query, ctx) if wants_navigation else None
        if tool_calls and not has_text and llm_client is not None:
            # Continue on the FULL turn_contents so TOPIC_AUTOPSY, MATCHED_STUDENTS, and
            # RECENT_PUBLISHED_SUBMISSIONS stay intact instead of falling back to a stub.
            followup_contents = (
                _append_artifact_followup_turn(
                    turn_contents, tool_calls, raw_artifact_parts, artifacts, wants_navigation, followup_routes
                )
                if turn_contents
                else _followup_contents(query, artifacts, wants_navigation, followup_routes, facts=_followup_facts(ctx, role))
            )
            followup_limit = get_role_limits(role)["max_output_tokens"]
            for attempt in range(2):
                try:
                    followup = llm_client.models.generate_content(
                        model=model_name,
                        contents=followup_contents,
                        config=_followup_config(role, model_name, followup_limit),
                    )
                    f_cands = getattr(followup, "candidates", None) or []
                    if f_cands and getattr(f_cands[0], "finish_reason", None):
                        finish_reason = f_cands[0].finish_reason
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
            reply_text, partial_note = _mark_truncated(
                reply_text, finish_reason=finish_reason
            )
            if partial_note:
                partial_reply = True
            reply_text = _linkify_portal_paths(
                _sanitize_empty_submission_links(
                    _sanitize_submission_links(reply_text, ctx, role)
                )
            )

        llm_duration_ms = int((time.perf_counter() - llm_started) * 1000)
        # A key answering with empty text still leaves the user with the outage line:
        # record that turn as a failure, not as a successful answer.
        served_outage = reply_text.strip() == _OUTAGE_REPLY

        chat_op = (
            "STUDENT_CHAT"
            if role == "STUDENT"
            else ("PARENT_CHAT" if role == "PARENT" else "STAFF_CHAT")
        )

        # 5. Short DB write: persist assistant reply, sources, and chat telemetry
        sources = ([] if served_outage else _extract_paper_sources(role, ctx, reply_text)) + _dedup_kb_sources(kb_hits, role=role)
        with get_chat_session() as db:
            db.add(
                ChatMessage(
                    id=turn_assistant_message_id,
                    session_id=session_id,
                    user_id=uid,
                    sender="ASSISTANT",
                    content=reply_text,
                    artifacts_json=json.dumps(artifacts) if artifacts else None,
                    sources_json=json.dumps(sources, ensure_ascii=False) if sources else None,
                    created_at=get_iso_now(),
                )
            )
            if llm_status in ("SUCCESS", "FALLBACK"):
                # FALLBACK turns were never recorded, so a stream that died after one
                # character left no trace at all in telemetry.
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
                        success=0
                        if (served_outage or partial_reply or llm_status != "SUCCESS")
                        else 1,
                        pricing_version="v1",
                    )
                )
            db.commit()

        return {
            "session_id": session_id,
            "role": role,
            "reply": reply_text,
            "artifacts": artifacts,
            "sources": sources,
            "user_message_id": turn_user_message_id,
            "assistant_message_id": turn_assistant_message_id,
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
        turn_user_message_id = f"chm_{uuid.uuid4().hex[:12]}"
        turn_assistant_message_id = f"chm_{uuid.uuid4().hex[:12]}"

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
                db.add(ChatMessage(id=turn_user_message_id, session_id=session_id, user_id=uid, sender="USER", content=query.strip(), created_at=now))
                db.add(ChatMessage(id=turn_assistant_message_id, session_id=session_id, user_id=uid, sender="ASSISTANT", content=ref_msg, created_at=get_iso_now()))
                db.commit()
            yield f"data: {json.dumps({'type': 'meta', 'session_id': session_id, 'role': role, 'user_message_id': turn_user_message_id, 'assistant_message_id': turn_assistant_message_id})}\n\n"
            yield f"data: {json.dumps({'type': 'chunk', 'text': ref_msg})}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'session_id': session_id, 'sources': [], 'session_locked': False, 'user_message_id': turn_user_message_id, 'assistant_message_id': turn_assistant_message_id})}\n\n"
            return

        # 0b. Overlap the KB embedding on Turn 1; for follow-up turns defer until prior_turns is loaded.
        from backend.app.services.institute_settings_service import get_institute_settings

        kb_enabled = get_institute_settings(inst_id).kb_enabled
        embed_future = _start_embed(query) if (kb_enabled and not session_id) else None

        with get_chat_session() as db:
            allowed, err_msg, locked = check_session_and_daily_limits(db, uid, session_id, role)
            if not allowed:
                yield f"data: {json.dumps({'type': 'error', 'message': err_msg, 'session_locked': locked})}\n\n"
                return
            prior_turns = _load_prior_turns(db, session_id)
            ctx = build_role_context(
                db, current_user, student_id=student_id, branch_id=branch_id, query=query, prior_turns=prior_turns
            )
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
                    id=turn_user_message_id,
                    session_id=session_id,
                    user_id=uid,
                    sender="USER",
                    content=query.strip(),
                    created_at=now,
                )
            )
            db.commit()

        yield f"data: {json.dumps({'type': 'meta', 'session_id': session_id, 'role': role, 'user_message_id': turn_user_message_id, 'assistant_message_id': turn_assistant_message_id})}\n\n"

        # Artifacts are decided by Gemini tool call (or tight fallback if LLM fails)
        # and emitted AFTER streamed text so text appears first.
        artifacts: List[Dict[str, Any]] = []

        rag_query = _build_effective_rag_query(query, prior_turns)
        want_diagrams = _followup_has_diagram_intent(query, prior_turns)
        if kb_enabled and embed_future is None:
            embed_future = _start_embed(rag_query)

        qvec = _resolve_embed(embed_future) if embed_future is not None else None

        kb_hits: List[Dict[str, Any]] = []
        has_hsc_library = role == "ROOT_ADMIN"
        if qvec or want_diagrams:
            from backend.app.services.institute_settings_service import (
                resolve_institute_id_for_user,
            )

            eff_branch_id = branch_id or current_user.get("branch_id")
            with get_chat_session() as db:
                eff_inst_id = inst_id or (
                    resolve_institute_id_for_user(db, current_user)
                    if role != "ROOT_ADMIN"
                    else None
                )
                if not eff_inst_id or get_institute_settings(eff_inst_id, db=db).kb_enabled:
                    if qvec:
                        kb_hits = search_kb(
                            db,
                            eff_inst_id,
                            qvec,
                            top_k=4,
                            query=rag_query,
                            branch_id=eff_branch_id,
                            allow_all_institutes=(role == "ROOT_ADMIN"),
                        )
                        db.add(
                            ApiUsageEvent(
                                id=f"use_{uuid.uuid4().hex[:12]}",
                                timestamp=get_iso_now(),
                                exam_id=None,
                                batch_id=None,
                                submission_id=None,
                                request_purpose="KB_EMBED_QUERY",
                                model_name="gemini-embedding-001",
                                input_tokens=max(1, len(rag_query.strip()) // 4),
                                output_tokens=0,
                                duration_ms=0,
                                success=1,
                                pricing_version="v1",
                            )
                        )
                        db.commit()
                    has_hsc_library = _has_hsc_library_access(db, eff_inst_id, role, kb_hits)

        kb_figure_cards: List[Dict[str, Any]] = match_kb_figures(
            rag_query,
            kb_hits,
            max_figures=2,
            allow_hsc_chapter_fallback=has_hsc_library,
            explicit_diagram=want_diagrams,
        )

        keys = _chat_keys_for_turn()
        model_name = os.getenv("CHAT_MODEL", "gemini-3.5-flash-lite")
        chunks: List[str] = []
        sent_chars = 0
        in_tokens = 0
        out_tokens = 0
        llm_status = "SKIPPED"
        partial_reply = False
        interrupted = False
        finish_reason = None
        requested_calls: List[Dict[str, Any]] = []
        llm_client = None
        contents: List[types.Content] = []
        link_guard = _StreamLinkGuard(ctx, role)
        stream_had_text = False

        def _chunk_event(text: str) -> str:
            return f"data: {json.dumps({'type': 'chunk', 'text': text})}\n\n"

        def _reveal(force: bool = False) -> Optional[str]:
            """Return text not yet sent. Nothing is revealed before a real answer exists."""
            nonlocal sent_chars
            joined = "".join(chunks)
            if len(joined) <= sent_chars:
                return None
            if not force and len(joined) < _STREAM_REVEAL_CHARS:
                return None
            segment = joined[sent_chars:]
            sent_chars = len(joined)
            return segment

        def _reset_stream() -> None:
            """Drop a fragment the user never saw so the next key can answer cleanly."""
            nonlocal link_guard, stream_had_text, interrupted, sent_chars
            chunks.clear()
            sent_chars = 0
            interrupted = False
            link_guard = _StreamLinkGuard(ctx, role)
            stream_had_text = False

        llm_started = time.perf_counter()
        turn_contents_stream: List[types.Content] = []
        raw_artifact_parts_stream: Optional[List[Any]] = None
        if keys:
            limits = get_role_limits(role)
            prompt = _build_prompt_payload(role, ctx, kb_hits, query, artifacts + kb_figure_cards)
            contents = _build_gemini_contents(prior_turns, prompt)
            config = _generation_config(role, model_name, limits["max_output_tokens"])
            for api_key in keys:
                requested_calls = []  # never carry cards over from a failed key attempt
                raw_artifact_parts_stream = None
                try:
                    client = _chat_client(api_key)
                    turn_contents = list(contents)
                    for _tool_round in range(6):
                        root_calls_stream: List[tuple[str, Dict[str, Any]]] = []
                        raw_stream_parts: List[Any] = []
                        round_config = config
                        round_contents = turn_contents
                        if role == "ROOT_ADMIN" and _tool_round == 5:
                            disabled_tc = types.ToolConfig(
                                function_calling_config=types.FunctionCallingConfig(mode="NONE")
                            )
                            try:
                                round_config = config.model_copy(update={"tool_config": disabled_tc})
                            except Exception:
                                pass
                            round_contents = _with_final_round_instruction(turn_contents)
                        for part in client.models.generate_content_stream(
                            model=model_name,
                            contents=round_contents,
                            config=round_config,
                        ):
                            txt = getattr(part, "text", None) or ""
                            if txt:
                                stream_had_text = True
                                safe_txt = link_guard.feed(txt)
                                if safe_txt:
                                    chunks.append(safe_txt)
                                    segment = _reveal()
                                    if segment:
                                        yield _chunk_event(segment)
                            for fc in getattr(part, "function_calls", None) or []:
                                fc_name = getattr(fc, "name", None)
                                fc_args = dict(getattr(fc, "args", None) or {})
                                if fc_name == "request_artifact":
                                    requested_calls.append(fc_args)
                                elif role == "ROOT_ADMIN" and fc_name in ROOT_ADMIN_TOOL_NAMES:
                                    root_calls_stream.append((fc_name, fc_args))
                            part_candidates = getattr(part, "candidates", None) or []
                            if part_candidates:
                                if getattr(part_candidates[0], "finish_reason", None):
                                    finish_reason = part_candidates[0].finish_reason
                                cand_content = getattr(part_candidates[0], "content", None)
                                if cand_content and getattr(cand_content, "parts", None):
                                    for cp in cand_content.parts:
                                        if getattr(cp, "function_call", None) is not None or getattr(cp, "thought", False):
                                            raw_stream_parts.append(cp)
                            usage = getattr(part, "usage_metadata", None)
                            if usage is not None:
                                in_tokens = int(getattr(usage, "prompt_token_count", 0) or in_tokens)
                                out_tokens = int(getattr(usage, "candidates_token_count", 0) or out_tokens)
                        if root_calls_stream and _tool_round < 5:
                            turn_contents = _append_root_tool_round(
                                turn_contents,
                                root_calls_stream,
                                raw_stream_parts or None,
                                ctx=ctx,
                            )
                            continue
                        turn_contents_stream = turn_contents
                        if requested_calls and not stream_had_text and raw_stream_parts:
                            raw_artifact_parts_stream = raw_stream_parts
                        break
                    llm_client = client
                    llm_status = "SUCCESS"
                    try:
                        from backend.app.chat.guardrails import chat_circuit_breaker
                        chat_circuit_breaker.record_success()
                    except Exception:
                        pass
                    break
                except Exception as exc:
                    mark_key_unhealthy(api_key)
                    logger.warning("Mark LLM stream failed for key ...%s (%s)", api_key[-4:], exc)
                    if sent_chars > 0:
                        # The user already sees text; restarting would duplicate the answer.
                        interrupted = True
                        partial_reply = True
                        llm_status = "FALLBACK"
                        break
                    # Nothing was revealed yet: a "P"/"Branch" fragment is not an
                    # answer, so discard it and let the next key answer the question.
                    logger.warning("Mark stream produced no usable text; retrying on next key")
                    _reset_stream()
            else:
                # DEGRADED fallback: already-emitted cards still render.
                logger.error("All Mark chat API keys failed during stream; keeping SQL artifacts")
                llm_status = "FALLBACK"
                if not chunks and not stream_had_text:
                    chunks.append(_OUTAGE_REPLY)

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
        if kb_figure_cards and not wants_navigation and len(artifacts) < 3:
            artifacts.extend(kb_figure_cards[: 3 - len(artifacts)])

        followup_routes = _navigation_routes(role, query, ctx) if wants_navigation else None
        if tool_calls and not stream_had_text and llm_client is not None:
            followup_contents_stream = (
                _append_artifact_followup_turn(
                    turn_contents_stream, tool_calls, raw_artifact_parts_stream, artifacts, wants_navigation, followup_routes
                )
                if turn_contents_stream
                else _followup_contents(query, artifacts, wants_navigation, followup_routes, facts=_followup_facts(ctx, role))
            )
            followup_limit = get_role_limits(role)["max_output_tokens"]
            for attempt in range(2):
                emitted = False
                try:
                    for part in llm_client.models.generate_content_stream(
                        model=model_name,
                        contents=followup_contents_stream,
                        config=_followup_config(role, model_name, followup_limit),
                    ):
                        part_cands = getattr(part, "candidates", None) or []
                        if part_cands and getattr(part_cands[0], "finish_reason", None):
                            finish_reason = part_cands[0].finish_reason
                        txt = getattr(part, "text", None) or ""
                        if txt:
                            emitted = True
                            stream_had_text = True
                            safe_txt = link_guard.feed(txt)
                            if safe_txt:
                                chunks.append(safe_txt)
                                segment = _reveal()
                                if segment:
                                    yield _chunk_event(segment)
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
            chunks.append(link_guard.feed(lead))

        # Flush any text held back while checking for a partial sub_* id or link.
        chunks.append(link_guard.flush())

        # The first characters were held back on purpose; send them now that the
        # answer is known to be real.
        tail_segment = _reveal(force=True)
        if tail_segment:
            yield _chunk_event(tail_segment)

        reply_text = "".join(chunks).strip()
        # A stream that died mid-sentence must not be persisted as a complete answer.
        if reply_text and reply_text != _OUTAGE_REPLY:
            reply_text, partial_note = _mark_truncated(
                reply_text, finish_reason=finish_reason, interrupted=interrupted
            )
            if partial_note:
                partial_reply = True
                yield _chunk_event(partial_note)
            reply_text = _linkify_portal_paths(
                _sanitize_empty_submission_links(
                    _sanitize_submission_links(reply_text, ctx, role)
                )
            )
        if not reply_text:
            reply_text = _OUTAGE_REPLY
            if sent_chars == 0:
                yield _chunk_event(_OUTAGE_REPLY)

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
        sources = ([] if served_outage else _extract_paper_sources(role, ctx, reply_text)) + _dedup_kb_sources(kb_hits, role=role)

        with get_chat_session() as db:
            db.add(
                ChatMessage(
                    id=turn_assistant_message_id,
                    session_id=session_id,
                    user_id=uid,
                    sender="ASSISTANT",
                    content=reply_text,
                    artifacts_json=json.dumps(artifacts) if artifacts else None,
                    sources_json=json.dumps(sources, ensure_ascii=False) if sources else None,
                    created_at=get_iso_now(),
                )
            )
            if llm_status in ("SUCCESS", "FALLBACK"):
                # FALLBACK used to be invisible: a stream that died after one character
                # left no telemetry row at all, so the failure could not be measured.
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
                        success=0
                        if (served_outage or partial_reply or llm_status != "SUCCESS")
                        else 1,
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

        yield f"data: {json.dumps({'type': 'done', 'session_id': session_id, 'sources': sources, 'session_locked': session_locked, 'user_message_id': turn_user_message_id, 'assistant_message_id': turn_assistant_message_id})}\n\n"
