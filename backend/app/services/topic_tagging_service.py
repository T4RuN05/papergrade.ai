"""Stage 1 Question-to-Curriculum Topic Tagging Service.

Runs ONCE per exam (at Rubric Approval or lazily during Exam Snapshot / Publish),
never per student:
1. Batch-embeds the exam's questions + official answers via gemini-embedding-001 (1 call).
2. Queries shared HSC textbook chunks (kb_chunks WHERE doc_type='TEXTBOOK') and
   resolves [Page N] against hsc_syllabus_index.json.
3. Consolidates canonical {book_title, chapter_name, subtopic, textbook_pages} in
   1 structured JSON call to gemini-3.5-flash-lite (falling back deterministically
   to the top vector-matched HSC chapter if API keys are unavailable).
4. Persists rows in `exam_question_topics` and updates `exams.chapter_tags`.
"""

from __future__ import annotations

import json
import logging
import os
import re
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from google import genai
from google.genai import types
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.app.chat.key_pool import get_ordered_chat_keys, mark_key_unhealthy
from backend.app.chat.vector_store import embed_texts_batch, search_textbook_chunks
from backend.app.db.base import get_iso_now
from backend.app.db.models import ApiUsageEvent, Branch, Exam, ExamQuestionTopic, KbDocument, KbDocumentInstitute, RubricVersion

logger = logging.getLogger(__name__)

_SYLLABUS_INDEX_PATH = Path(__file__).resolve().parent.parent / "data" / "hsc_syllabus_index.json"
_TAGGING_MODEL = "gemini-3.5-flash-lite"


def canonical_question_key(question_id: Optional[str], subquestion_id: Optional[str] = None) -> str:
    """Stable composite key matching both RubricVersion items and Answer rows."""
    q = str(question_id or "").strip()
    s = str(subquestion_id or "").strip()
    if s:
        return f"{q}::{s}"
    return q


def format_question_label(question_key: str) -> str:
    if "::" in question_key:
        q, s = question_key.split("::", 1)
        return q if s in q else f"{q} ({s})"
    return question_key


def lookup_topic_for_answer(
    topic_map: Dict[str, Any],
    question_id: Optional[str],
    subquestion_id: Optional[str] = None,
) -> Optional[Any]:
    """Resolve ExamQuestionTopic row for an Answer handling composite & legacy Q1/1 keys."""
    if not topic_map:
        return None
    ck = canonical_question_key(question_id, subquestion_id)
    if ck in topic_map:
        return topic_map[ck]
    q = str(question_id or "").strip()
    if q in topic_map:
        return topic_map[q]
    stripped = q.lstrip("Qq")
    if stripped and stripped in topic_map:
        return topic_map[stripped]
    prefixed = f"Q{stripped}" if stripped else ""
    if prefixed and prefixed in topic_map:
        return topic_map[prefixed]
    if subquestion_id:
        for k, val in topic_map.items():
            if k.startswith(f"{q}::") or k == f"{stripped}::{subquestion_id}":
                return val
    return None


@lru_cache(maxsize=1)
def _load_syllabus_index() -> Dict[str, Any]:
    if not _SYLLABUS_INDEX_PATH.exists():
        return {"books": []}
    try:
        return json.loads(_SYLLABUS_INDEX_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Failed to load hsc_syllabus_index.json: %s", exc)
        return {"books": []}


def resolve_hsc_chapter(book_title: Optional[str], pdf_page: Optional[int]) -> Optional[Dict[str, Any]]:
    """Map (book_title, pdf_page) to the exact printed HSC textbook chapter and printed page."""
    if not book_title or pdf_page is None:
        return None
    idx = _load_syllabus_index()
    target_book = None
    norm_title = book_title.strip().lower()
    for b in idx.get("books") or []:
        if (b.get("book_title") or "").strip().lower() == norm_title:
            target_book = b
            break
    if not target_book:
        return None

    offset = int(target_book.get("page_offset") or 10)
    printed_page = max(1, int(pdf_page) - offset)
    for ch in target_book.get("chapters") or []:
        p_start = int(ch.get("page_start") or 0)
        p_end = int(ch.get("page_end") or 0)
        if p_start <= printed_page <= p_end:
            return {
                "book_title": target_book["book_title"],
                "subject": target_book.get("subject"),
                "chapter_num": ch.get("chapter_num"),
                "chapter_title": ch.get("chapter_title"),
                "printed_page": printed_page,
                "page_range": f"pp. {p_start}–{p_end}",
            }
    return {
        "book_title": target_book["book_title"],
        "subject": target_book.get("subject"),
        "chapter_num": None,
        "chapter_title": None,
        "printed_page": printed_page,
        "page_range": f"p. {printed_page}",
    }


def _extract_rubric_questions(rubric_json_str: Any) -> List[Dict[str, Any]]:
    if not rubric_json_str:
        return []
    try:
        rd = rubric_json_str if isinstance(rubric_json_str, dict) else json.loads(rubric_json_str)
    except Exception:
        return []
    raw_qs = rd.get("questions") or []
    items: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for q in raw_qs:
        qid = q.get("question_id")
        subq = q.get("subquestion_id")
        ck = canonical_question_key(qid, subq)
        if not ck or ck in seen:
            continue
        seen.add(ck)
        items.append({
            "question_key": ck,
            "question_text": str(q.get("question_text") or "").strip(),
            "official_answer": str(q.get("official_answer") or "").strip(),
            "max_marks": float(q.get("max_marks") or 0.0),
        })
    return items


def _clean_json_text(raw: str) -> str:
    txt = (raw or "").strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.IGNORECASE)
        txt = re.sub(r"\s*```$", "", txt)
    return txt.strip()


def _consolidate_topics_with_llm(
    db: Session,
    exam: Exam,
    candidates: List[Dict[str, Any]],
    use_hsc_syllabus: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """Single-shot gemini-3.5-flash-lite call mapping all questions in an exam."""
    keys = get_ordered_chat_keys()
    if not keys or not candidates:
        return {}

    valid_chapters: List[str] = []
    if use_hsc_syllabus:
        syllabus = _load_syllabus_index()
        subj_norm = (exam.subject or "").strip().lower()
        for b in syllabus.get("books") or []:
            b_subj = (b.get("subject") or "").strip().lower()
            if not subj_norm or b_subj in subj_norm or subj_norm in b_subj or (subj_norm.startswith("math") and b_subj == "maths"):
                for ch in b.get("chapters") or []:
                    title = f"{ch['chapter_title']} ({b['book_title']}, pp. {ch['page_start']}-{ch['page_end']})"
                    valid_chapters.append(title)

    compact_questions = [
        {
            "question_key": c["question_key"],
            "question_snippet": c["question_text"][:260],
            "answer_snippet": c["official_answer"][:160],
            "vector_candidates": [
                {
                    "book_title": h.get("book_title"),
                    "chapter_title": h.get("chapter_title"),
                    "printed_page": h.get("printed_page"),
                    "page_range": h.get("page_range"),
                    "score": h.get("score"),
                    "excerpt": (h.get("excerpt") or "")[:140],
                }
                for h in (c.get("hits") or [])[:2]
            ],
        }
        for c in candidates
    ]

    if use_hsc_syllabus and valid_chapters:
        prompt = (
            f"You are tagging exam questions to Maharashtra HSC Class 11/12 curriculum chapters.\n"
            f"Exam Title: {exam.title}\nSubject: {exam.subject}\n\n"
            f"Reference HSC Chapters:\n- " + "\n- ".join(valid_chapters[:45]) + "\n\n"
            f"Return a JSON array ONLY (one object per input question_key) with exact keys:\n"
            f'[{{"question_key": "...", "book_title": "...", "chapter_name": "...", '
            f'"subtopic": "specific concept in 3-6 words", "textbook_pages": "pp. X-Y", "confidence": 0.0-1.0}}]\n'
            f"Prefer chapter_name from Reference HSC Chapters or the vector_candidates when accurate. "
            f"If the exam is Std 12 Maths Part 1 (Logic, Matrices, Trigonometric Functions, Pair of Straight Lines, Vectors, Line and Plane, Linear Programming), use the true Std 12 Maths chapter name.\n\n"
            f"Questions:\n{json.dumps(compact_questions, ensure_ascii=False)}"
        )
    else:
        prompt = (
            f"You are tagging exam questions to curriculum chapters and subtopics using the institute's own textbook excerpts when provided.\n"
            f"Exam Title: {exam.title}\nSubject: {exam.subject}\n\n"
            f"Return a JSON array ONLY (one object per input question_key) with exact keys:\n"
            f'[{{"question_key": "...", "book_title": "...", "chapter_name": "...", '
            f'"subtopic": "specific concept in 3-6 words", "textbook_pages": "pp. X-Y", "confidence": 0.0-1.0}}]\n'
            f"Ground chapter_name and book_title in vector_candidates when relevant; otherwise use the standard topic/chapter name for {exam.subject}.\n\n"
            f"Questions:\n{json.dumps(compact_questions, ensure_ascii=False)}"
        )

    model_name = (os.getenv("TOPIC_TAGGING_MODEL") or _TAGGING_MODEL).strip() or _TAGGING_MODEL
    # Ensure deprecated 2.5 models are never selected even via stale env
    if "2.5" in model_name:
        model_name = _TAGGING_MODEL

    for api_key in keys:
        try:
            client = genai.Client(api_key=api_key)
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.1,
                    response_mime_type="application/json",
                ),
            )
            parsed = json.loads(_clean_json_text(resp.text or "[]"))
            if isinstance(parsed, dict):
                parsed = parsed.get("questions") or parsed.get("items") or []
            if not isinstance(parsed, list):
                continue
            out: Dict[str, Dict[str, Any]] = {}
            for row in parsed:
                if not isinstance(row, dict):
                    continue
                qk = str(row.get("question_key") or "").strip()
                ch = str(row.get("chapter_name") or "").strip()
                if qk and ch:
                    out[qk] = row
            if out:
                try:
                    from backend.app.chat.guardrails import compute_chat_cost_usd

                    usage = getattr(resp, "usage_metadata", None)
                    in_tok = int(getattr(usage, "prompt_token_count", 0) or 0) if usage else 0
                    out_tok = int(getattr(usage, "candidates_token_count", 0) or 0) if usage else 0
                    db.add(
                        ApiUsageEvent(
                            id=f"use_{uuid.uuid4().hex[:12]}",
                            timestamp=get_iso_now(),
                            exam_id=exam.id,
                            batch_id=None,
                            submission_id=None,
                            request_purpose="TOPIC_TAGGING",
                            model_name=model_name,
                            input_tokens=in_tok,
                            output_tokens=out_tok,
                            duration_ms=0,
                            success=1,
                            estimated_cost_usd=compute_chat_cost_usd(model_name, in_tok, out_tok),
                            pricing_version="2027-01-01",
                        )
                    )
                except Exception:
                    pass
                return out
        except Exception as exc:
            logger.warning("Topic tagging LLM failed on key: %s", exc)
            mark_key_unhealthy(api_key)
    return {}


def _refresh_exam_chapter_tags(db: Session, exam: Exam) -> List[str]:
    rows = db.scalars(
        select(ExamQuestionTopic)
        .where(ExamQuestionTopic.exam_id == exam.id)
        .order_by(ExamQuestionTopic.chapter_name)
    ).all()
    unique_chapters: List[str] = []
    seen: set[str] = set()
    for r in rows:
        ch = (r.chapter_name or "").strip()
        if ch and ch not in seen:
            seen.add(ch)
            unique_chapters.append(ch)
    exam.chapter_tags = json.dumps(unique_chapters, ensure_ascii=False)
    return unique_chapters


def tag_exam_questions(
    db: Session,
    exam_id: str,
    force: bool = False,
) -> List[Dict[str, Any]]:
    """Run Stage 1 topic tagging for an exam's approved (or latest) rubric."""
    exam = db.scalar(select(Exam).where(Exam.id == exam_id))
    if not exam:
        return []

    rubric = None
    if exam.current_rubric_version_id:
        rubric = db.scalar(
            select(RubricVersion).where(RubricVersion.id == exam.current_rubric_version_id)
        )
    if not rubric:
        rubric = db.scalar(
            select(RubricVersion)
            .where(RubricVersion.exam_id == exam_id)
            .order_by(RubricVersion.is_approved.desc(), RubricVersion.version_num.desc())
        )
    if not rubric:
        return []

    questions = _extract_rubric_questions(rubric.rubric_data)
    if not questions:
        return []

    existing = {
        r.question_id: r
        for r in db.scalars(
            select(ExamQuestionTopic).where(ExamQuestionTopic.exam_id == exam_id)
        ).all()
    }

    pending = [
        q for q in questions
        if not (
            q["question_key"] in existing
            and (existing[q["question_key"]].source == "MANUAL" or not force)
        )
    ]
    if not pending:
        return [
            {
                "question_key": r.question_id,
                "book_title": r.book_title,
                "chapter_name": r.chapter_name,
                "subtopic": r.subtopic,
                "textbook_pages": r.textbook_pages,
                "source": r.source,
            }
            for r in existing.values()
        ]

    # Step 1a: 1 batch embed + shared TEXTBOOK pgvector lookup
    embed_inputs = [
        f"{exam.subject} {exam.title}: {q['question_text'][:320]} Answer: {q['official_answer'][:180]}"
        for q in pending
    ]
    vectors = embed_texts_batch(embed_inputs)

    eff_inst_id = exam.institute_id
    if not eff_inst_id and exam.branch_id:
        eff_inst_id = db.scalar(
            select(Branch.institute_id).where(Branch.id == exam.branch_id)
        )

    use_hsc_syllabus = False
    if eff_inst_id:
        has_library_grant = db.scalar(
            select(KbDocumentInstitute.document_id)
            .join(KbDocument, KbDocument.id == KbDocumentInstitute.document_id)
            .where(
                KbDocumentInstitute.institute_id == eff_inst_id,
                KbDocument.visibility == "LIBRARY",
                KbDocument.doc_type == "TEXTBOOK",
            )
            .limit(1)
        )
        use_hsc_syllabus = bool(has_library_grant)

    candidates: List[Dict[str, Any]] = []
    for q, vec in zip(pending, vectors):
        hits_meta: List[Dict[str, Any]] = []
        if vec and eff_inst_id:
            raw_hits = search_textbook_chunks(
                db, vec, subject=exam.subject, top_k=3, institute_id=eff_inst_id
            )
            for h in raw_hits:
                is_library_hit = str(h.get("visibility") or "").upper() == "LIBRARY"
                resolved = (
                    resolve_hsc_chapter(h.get("title"), h.get("page_number"))
                    if is_library_hit
                    else None
                )
                if is_library_hit:
                    use_hsc_syllabus = True
                hits_meta.append({
                    "book_title": (resolved or {}).get("book_title") or h.get("title"),
                    "chapter_title": (resolved or {}).get("chapter_title") or exam.title,
                    "printed_page": (resolved or {}).get("printed_page"),
                    "page_range": (resolved or {}).get("page_range"),
                    "score": h.get("score", 0.0),
                    "excerpt": h.get("content", "")[:160],
                })
        candidates.append({**q, "hits": hits_meta})

    # Step 1b: 1 micro-LLM consolidation call (gemini-3.5-flash-lite)
    llm_map = _consolidate_topics_with_llm(
        db, exam, candidates, use_hsc_syllabus=use_hsc_syllabus
    )

    now = get_iso_now()
    saved: List[Dict[str, Any]] = []
    for c in candidates:
        qk = c["question_key"]
        llm_item = llm_map.get(qk)
        top_hit = (c.get("hits") or [{}])[0] if c.get("hits") else {}

        if llm_item:
            book_title = str(llm_item.get("book_title") or top_hit.get("book_title") or "").strip() or None
            chapter_name = str(llm_item.get("chapter_name") or top_hit.get("chapter_title") or exam.title).strip()
            subtopic = str(llm_item.get("subtopic") or "").strip()[:160]
            pages = str(llm_item.get("textbook_pages") or top_hit.get("page_range") or "").strip() or None
            conf = float(llm_item.get("confidence") or max(0.75, float(top_hit.get("score") or 0.75)))
        else:
            book_title = top_hit.get("book_title")
            chapter_name = top_hit.get("chapter_title") or exam.title
            subtopic = exam.title
            pages = top_hit.get("page_range")
            conf = round(float(top_hit.get("score") or 0.5), 3)

        row = existing.get(qk)
        if row and row.source == "MANUAL":
            continue
        if not row:
            row = ExamQuestionTopic(
                id=f"eqt_{uuid.uuid4().hex[:12]}",
                exam_id=exam_id,
                question_id=qk,
                subject=exam.subject or "",
                book_title=book_title,
                chapter_name=chapter_name,
                subtopic=subtopic,
                textbook_pages=pages,
                confidence=min(1.0, max(0.0, conf)),
                source="AI_VECTOR",
                updated_at=now,
            )
            db.add(row)
        else:
            row.subject = exam.subject or ""
            row.book_title = book_title
            row.chapter_name = chapter_name
            row.subtopic = subtopic
            row.textbook_pages = pages
            row.confidence = min(1.0, max(0.0, conf))
            row.source = "AI_VECTOR"
            row.updated_at = now

        saved.append({
            "question_key": qk,
            "book_title": book_title,
            "chapter_name": chapter_name,
            "subtopic": subtopic,
            "textbook_pages": pages,
            "confidence": round(min(1.0, max(0.0, conf)), 3),
        })

    db.flush()
    _refresh_exam_chapter_tags(db, exam)
    try:
        from backend.app.db.models.analytics import ExamAnalyticsSnapshot
        from backend.app.services.analytics_service import invalidate_analytics_ram_caches
        db.execute(
            update(ExamAnalyticsSnapshot)
            .where(ExamAnalyticsSnapshot.exam_id == exam_id)
            .values(topic_snapshot_json=None)
        )
        invalidate_analytics_ram_caches(exam_id)
    except Exception:
        pass
    return saved


def update_exam_question_topic(
    db: Session,
    exam_id: str,
    question_id: str,
    chapter_name: str,
    subtopic: str = "",
    book_title: Optional[str] = None,
    textbook_pages: Optional[str] = None,
) -> Optional[ExamQuestionTopic]:
    exam = db.scalar(select(Exam).where(Exam.id == exam_id))
    if not exam:
        return None
    qkey = question_id.strip()
    row = db.scalar(
        select(ExamQuestionTopic)
        .where(ExamQuestionTopic.exam_id == exam_id)
        .where(ExamQuestionTopic.question_id == qkey)
    )
    now = get_iso_now()
    if not row:
        row = ExamQuestionTopic(
            id=f"eqt_{uuid.uuid4().hex[:12]}",
            exam_id=exam_id,
            question_id=qkey,
            subject=exam.subject or "",
            book_title=book_title,
            chapter_name=chapter_name.strip(),
            subtopic=(subtopic or "").strip(),
            textbook_pages=textbook_pages,
            confidence=1.0,
            source="MANUAL",
            updated_at=now,
        )
        db.add(row)
    else:
        row.chapter_name = chapter_name.strip()
        row.subtopic = (subtopic or "").strip()
        if book_title is not None:
            row.book_title = book_title.strip() or None
        if textbook_pages is not None:
            row.textbook_pages = textbook_pages.strip() or None
        row.confidence = 1.0
        row.source = "MANUAL"
        row.updated_at = now
    db.flush()
    _refresh_exam_chapter_tags(db, exam)
    try:
        from backend.app.db.models.analytics import ExamAnalyticsSnapshot
        from backend.app.services.analytics_service import invalidate_analytics_ram_caches
        db.execute(
            update(ExamAnalyticsSnapshot)
            .where(ExamAnalyticsSnapshot.exam_id == exam_id)
            .values(topic_snapshot_json=None)
        )
        invalidate_analytics_ram_caches(exam_id)
    except Exception:
        pass
    return row
