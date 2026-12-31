"""Role Context Adapters for Multi-Role RAG Assistant (Consumes Layer 1 Analytics)."""

import difflib
import json
import re
from typing import Any, Dict, List, Optional
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from backend.app.db.models import (
    Answer,
    ApiUsageEvent,
    Batch,
    Branch,
    CriterionScore,
    EvaluationQueue,
    Exam,
    GoogleStorageConnection,
    Institute,
    ParentStudent,
    PublishedDocumentArchive,
    RevaluationRequest,
    RubricVersion,
    Student,
    Submission,
    SubmissionWindow,
    User,
)
from backend.app.services import analytics_service
from backend.app.services.retention_service import RetentionService


# Entity lookup is typo tolerant, but only for name-like tokens: Hinglish/English
# question words must never be mistaken for a student's name.
_ENTITY_STOPWORDS = {
    "the", "and", "for", "with", "this", "that", "from", "have", "has", "had",
    "what", "when", "where", "which", "who", "whom", "whose", "why", "how",
    "marks", "mark", "score", "scores", "grade", "grades", "result", "results",
    "last", "time", "times", "latest", "recent", "exam", "exams", "test", "tests",
    "paper", "papers", "subject", "subjects", "chapter", "chapters",
    "branch", "batch", "batches", "student", "students", "teacher", "class",
    "average", "mean", "median", "total", "percentage", "percent", "rank",
    "show", "tell", "give", "list", "compare", "analysis", "report", "reports",
    "kitne", "kaun", "kaise", "kya", "kyu", "hai", "hain", "tha", "thi",
    "bata", "batao", "dikhao", "karo", "kar", "ke", "ka", "ki", "me", "mein",
    "nahi", "nhi", "aur", "par", "se", "ko", "mera", "meri", "mere",
    "please", "about", "record", "records", "details", "status",
    # Generic nouns that used to fuzzy-match real people: "students" scored 0.93
    # against the synthetic name "Test Student 23" and injected three junk
    # profiles into every branch-level question.
    "parent", "parents", "account", "accounts", "drive", "link", "links",
    "connected", "perform", "performance", "progress", "risk", "radar",
    "pending", "request", "requests", "revaluation", "glitch", "issue",
    "problems", "help", "page", "tab", "portal", "open", "navigate",
}
_FUZZY_MIN_RATIO = 0.82


def _normalize_entity_text(text: str) -> str:
    """Case/punctuation-insensitive form used for batch, exam and name matching.

    Live failure: "CET – 1" (en dash) and "CET 2" never matched the stored
    names "CET - 1"/"CET - 2" because the lookup was a raw substring compare.
    """
    lowered = (text or "").lower()
    for dash in ("\u2013", "\u2014", "\u2212", "\u2010", "\u2011", "\u2012", "\u2015"):
        lowered = lowered.replace(dash, "-")
    lowered = re.sub(r"[^a-z0-9]+", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def _is_generic_word(word: str) -> bool:
    """True for question words and domain nouns that must never resolve to a person."""
    if not word:
        return True
    if word in _ENTITY_STOPWORDS:
        return True
    # Plural form of a stopword ("students", "parents", "exams").
    return len(word) > 3 and word.endswith("s") and word[:-1] in _ENTITY_STOPWORDS


def _entity_name_matches(name: Optional[str], q_lower: str, q_words: List[str]) -> float:
    """0 when the query does not name this exam/batch, else a match strength.

    Compares normalized text so "CET 2", "CET-2" and "CET – 2" all hit the
    stored "CET - 2", instead of requiring the stored string verbatim.
    """
    haystack = _normalize_entity_text(q_lower)
    needle = _normalize_entity_text(name or "")
    if not needle or not haystack:
        return 0.0
    if needle in haystack:
        return 1.0
    if needle.replace(" ", "") and needle.replace(" ", "") in haystack.replace(" ", ""):
        return 0.98
    name_tokens = [t for t in needle.split() if t]
    hay_tokens = set(haystack.split())
    if name_tokens and all(t in hay_tokens for t in name_tokens):
        return 0.95
    return 0.0


def _student_match_score(student: Any, q_lower: str, q_words: List[str]) -> float:
    """0 when no name-like match; exact roll/substring wins over fuzzy typo matches."""
    q_norm = _normalize_entity_text(q_lower)
    roll = _normalize_entity_text(student.roll_number or "")
    if roll and roll in q_norm:
        return 1.0
    full = _normalize_entity_text(student.full_name or "")
    if not full:
        return 0.0
    # A whole-name mention ("Test Student 27") is always a match, even when the
    # individual tokens are generic words. A one-word name still has to be a real
    # name: a student literally called "Test" matched every query containing "test".
    tokens = [t for t in full.split() if t]
    q_tokens = set(q_norm.split())
    if tokens and all(t in q_tokens for t in tokens):
        if len(tokens) >= 2 or (len(full) >= 4 and not _is_generic_word(full)):
            return 1.0
    score = 0.0
    for word in q_words:
        if len(word) < 3 or _is_generic_word(word):
            continue
        if word in tokens or (len(word) >= 4 and not _is_generic_word(word) and word in full):
            score = max(score, 0.99)
            continue
        for token in tokens:
            if len(token) < 4 or _is_generic_word(token):
                continue
            if abs(len(token) - len(word)) > 2:
                continue
            # Typos keep the initial letter; without this "krdiya" scored 0.82
            # against the surname "Diya".
            if token[0] != word[0]:
                continue
            ratio = difflib.SequenceMatcher(None, word, token).ratio()
            if ratio >= _FUZZY_MIN_RATIO:
                score = max(score, ratio)
    return score


def _normalize_mistake_key(val: Optional[str]) -> str:
    return re.sub(r"[\s\-]+", "_", (val or "").strip().upper())


_PLAIN_MISTAKE_DESCRIPTIONS = {
    "CONCEPT_GAP": "conceptual misunderstanding or missing formula/mechanism",
    "CONCEPT_GAPS": "conceptual misunderstanding or missing formula/mechanism",
    "EXECUTION_SLIP": "calculation, sign, or step-level slip",
    "EXECUTION_SLIPS": "calculation, sign, or step-level slip",
    "UNATTEMPTED": "skipped or left unattempted (pacing/coverage)",
    "PRESENTATION": "incomplete explanation, missing derivation steps, or notation gap",
}


def _translate_mistake_pattern(val: Optional[str]) -> str:
    norm = _normalize_mistake_key(val)
    if norm in _PLAIN_MISTAKE_DESCRIPTIONS:
        return _PLAIN_MISTAKE_DESCRIPTIONS[norm]
    if norm == "MASTERED":
        return "consistent accuracy on tested questions"
    return "mixed errors across steps and concepts"


def _recent_user_texts(prior_turns: Optional[List[Dict[str, str]]], limit: int = 3) -> List[str]:
    if not prior_turns:
        return []
    out: List[str] = []
    for t in reversed(prior_turns):
        if str(t.get("role") or "").lower() == "user":
            txt = (t.get("text") or "").strip()
            if txt:
                out.append(txt)
                if len(out) >= limit:
                    break
    return out


def _get_student_extras(
    db: Session, student_id: str, batch_id: Optional[str], role: str = "STUDENT"
) -> Dict[str, Any]:
    """Load live windows, pending/missed exams, and revaluation requests for a student."""
    missed_or_upcoming: List[Dict[str, Any]] = []
    live_windows: List[Dict[str, Any]] = []
    submitted_exam_ids = set(
        db.scalars(select(Submission.exam_id).where(Submission.student_id == student_id)).all()
    )
    if batch_id:
        batch = db.get(Batch, batch_id)
        if batch and batch.branch_id:
            batch_exams = db.scalars(
                select(Exam).where(Exam.branch_id == batch.branch_id).order_by(desc(Exam.created_at)).limit(25)
            ).all()
            eligible_exams: List[Exam] = []
            for ex in batch_exams:
                if ex.batch_scope == "SELECTED_BATCHES" and ex.batch_ids and batch_id not in str(ex.batch_ids):
                    continue
                eligible_exams.append(ex)
                if ex.id not in submitted_exam_ids and len(missed_or_upcoming) < 15:
                    missed_or_upcoming.append({
                        "exam_id": ex.id,
                        "title": ex.title,
                        "subject": ex.subject,
                        "status": ex.status,
                    })
            eligible_ids = [ex.id for ex in eligible_exams]
            ex_by_id = {ex.id: ex for ex in eligible_exams}
            if eligible_ids:
                win_rows = db.scalars(
                    select(SubmissionWindow)
                    .where(SubmissionWindow.exam_id.in_(eligible_ids))
                    .where(SubmissionWindow.status.in_(("OPEN", "GRACE")))
                    .order_by(desc(SubmissionWindow.opened_at))
                ).all()
                for w in win_rows:
                    ex = ex_by_id.get(w.exam_id)
                    live_windows.append({
                        "exam_id": w.exam_id,
                        "title": ex.title if ex else None,
                        "subject": ex.subject if ex else None,
                        "window_status": w.status,
                        "opened_at": w.opened_at,
                        "deadline_at": w.deadline_at,
                        "grace_deadline_at": w.grace_deadline_at,
                        "already_submitted": w.exam_id in submitted_exam_ids,
                    })

    sub_prefix = "/parent/submissions" if role == "PARENT" else "/student/submissions"
    reval_route = "/parent/revaluation" if role == "PARENT" else "/student/revaluation"

    pending_rows = db.execute(
        select(Submission, Exam.title, Exam.subject)
        .join(Exam, Exam.id == Submission.exam_id)
        .where(Submission.student_id == student_id)
        .where(Submission.publication_status != "PUBLISHED")
        .order_by(desc(Submission.created_at))
        .limit(5)
    ).all()
    pending_submissions = [
        {
            "submission_id": sub.id,
            "exam_title": title,
            "subject": subj,
            "submission_status": sub.submission_status,
            "publication_status": sub.publication_status,
            "submitted_at": sub.created_at,
            "route": "/parent/portal?tab=exams" if role == "PARENT" else "/student/portal?tab=exams",
        }
        for sub, title, subj in pending_rows
    ]

    revals = db.execute(
        select(RevaluationRequest, Submission.exam_id, Exam.title, Exam.subject)
        .join(Submission, Submission.id == RevaluationRequest.submission_id)
        .join(Exam, Exam.id == Submission.exam_id)
        .where(Submission.student_id == student_id)
        .order_by(desc(RevaluationRequest.requested_at))
        .limit(8)
    ).all()
    revaluation_requests = [
        {
            "id": r.id,
            "exam_id": eid,
            "exam_title": etitle,
            "subject": esubj,
            "status": r.status,
            "decision": r.decision,
            "reason": (r.student_reason or "")[:200],
            "reviewer_notes": (r.reviewer_notes or "")[:240] if r.reviewer_notes else None,
            "requested_at": r.requested_at,
            "resolved_at": r.resolved_at,
            "route": reval_route,
        }
        for r, eid, etitle, esubj in revals
    ]
    drive_conn = db.scalar(
        select(GoogleStorageConnection)
        .where(GoogleStorageConnection.user_id == (db.scalar(select(Student.user_id).where(Student.id == student_id)) or ""))
    )
    exported_count = len(
        db.scalars(
            select(PublishedDocumentArchive.id)
            .join(Submission, Submission.id == PublishedDocumentArchive.submission_id)
            .where(Submission.student_id == student_id)
            .where(PublishedDocumentArchive.archive_status == "EXPORTED")
        ).all()
    )

    status_rows = db.execute(
        select(Submission.publication_status, func.count(Submission.id))
        .where(Submission.student_id == student_id)
        .group_by(Submission.publication_status)
    ).all()
    status_counts = {
        str(status or "").upper(): int(count or 0) for status, count in status_rows
    }
    newest_pending = pending_submissions[0] if pending_submissions else None
    submission_status_summary = {
        "total_submissions": sum(status_counts.values()),
        "published": status_counts.get("PUBLISHED", 0),
        "pending_or_unpublished": sum(
            count for status, count in status_counts.items() if status != "PUBLISHED"
        ),
        "by_publication_status": status_counts,
        "newest_pending": {
            "exam_title": newest_pending.get("exam_title"),
            "publication_status": newest_pending.get("publication_status"),
            "submission_status": newest_pending.get("submission_status"),
            "submitted_at": newest_pending.get("submitted_at"),
            "route": newest_pending.get("route"),
        }
        if newest_pending
        else None,
    }

    return {
        "live_windows": live_windows,
        "pending_submissions": pending_submissions,
        "submission_status_summary": submission_status_summary,
        "missed_or_upcoming_exams": missed_or_upcoming,
        "revaluation_requests": revaluation_requests,
        "drive_backup_summary": {
            "drive_connected": bool(drive_conn and getattr(drive_conn, "is_active", 1)),
            "backed_up_papers_count": exported_count,
        },
    }


def _get_staff_revaluation_summary(
    db: Session,
    institute_id: Optional[str] = None,
    branch_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Revaluation counts and recent cases for staff, scoped to their branch or institute.

    Without this, a branch manager asking "how many revaluations are pending" had no
    verified rows in context and had to guess.
    """
    stmt = (
        select(RevaluationRequest, Exam.title, Exam.subject, Student.full_name, Student.roll_number)
        .join(Exam, Exam.id == RevaluationRequest.exam_id)
        .join(Student, Student.id == RevaluationRequest.student_id)
    )
    if branch_id:
        stmt = stmt.join(Batch, Batch.id == Student.batch_id).where(Batch.branch_id == branch_id)
    elif institute_id:
        stmt = stmt.where(Exam.institute_id == institute_id)
    rows = db.execute(stmt.order_by(desc(RevaluationRequest.requested_at)).limit(200)).all()
    if not rows:
        return {"total": 0, "by_status": {}, "recent": []}

    by_status: Dict[str, int] = {}
    for req, _title, _subject, _name, _roll in rows:
        key = str(req.status or "UNKNOWN")
        by_status[key] = by_status.get(key, 0) + 1
    recent = [
        {
            "exam_title": title,
            "subject": subject,
            "student_name": name,
            "roll_number": roll,
            "status": req.status,
            "decision": req.decision,
            "requested_at": req.requested_at,
            "resolved_at": req.resolved_at,
            "route": "/revaluation",
        }
        for req, title, subject, name, roll in rows[:8]
    ]
    return {"total": len(rows), "by_status": by_status, "recent": recent}


def _get_scoped_entity_lookup(
    db: Session,
    query: str,
    institute_id: Optional[str] = None,
    branch_id: Optional[str] = None,
    prior_turns: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """Shared exam, student, and batch roster lookup scoped by institute/branch."""
    q_lower = (query or "").lower().strip()
    if not q_lower:
        return {}

    targeted: Dict[str, Any] = {}
    q_words = [w for w in q_lower.split() if len(w) >= 3]
    prior_user_msgs = _recent_user_texts(prior_turns, limit=3)

    # 1. Exam rankings + rubric summary
    exam_stmt = select(Exam).order_by(desc(Exam.created_at)).limit(25)
    if branch_id:
        exam_stmt = select(Exam).where(Exam.branch_id == branch_id).order_by(desc(Exam.created_at)).limit(25)
    elif institute_id:
        exam_stmt = select(Exam).where(Exam.institute_id == institute_id).order_by(desc(Exam.created_at)).limit(25)
    exams = db.scalars(exam_stmt).all()

    exam_sub_stats: Dict[str, Dict[str, int]] = {}
    if exams:
        exam_id_list = [e.id for e in exams]
        for eid, st_val, cnt_val in db.execute(
            select(Submission.exam_id, Submission.status, func.count(Submission.id))
            .where(Submission.exam_id.in_(exam_id_list))
            .where(Submission.submission_status == "SUBMITTED")
            .group_by(Submission.exam_id, Submission.status)
        ).all():
            bucket = exam_sub_stats.setdefault(eid, {"submitted_count": 0, "graded_count": 0})
            c_int = int(cnt_val or 0)
            bucket["submitted_count"] += c_int
            if str(st_val or "").upper() in ("GRADED", "GRADED_OK", "REVIEWED", "COMPLETED"):
                bucket["graded_count"] += c_int

    targeted["recent_branch_exams"] = [
        {
            "exam_id": e.id,
            "title": e.title,
            "subject": e.subject,
            "exam_status": e.status,
            "is_published": bool(e.is_published),
            "submitted_count": exam_sub_stats.get(e.id, {}).get("submitted_count", 0),
            "graded_count": exam_sub_stats.get(e.id, {}).get("graded_count", 0),
            "ungraded_count": max(
                0,
                exam_sub_stats.get(e.id, {}).get("submitted_count", 0)
                - exam_sub_stats.get(e.id, {}).get("graded_count", 0),
            ),
            "route": f"/exams/{e.id}",
        }
        for e in exams[:12]
    ]

    def _match_exams(text_val: str) -> List[Any]:
        t_low = text_val.lower().strip()
        t_words = [w for w in t_low.split() if len(w) >= 3]
        scored = []
        for exam in exams:
            sc = _entity_name_matches(exam.title, t_low, t_words)
            if sc:
                scored.append((sc, exam))
        if not scored and t_words:
            meaningful = [w for w in t_words if len(w) >= 4 and not _is_generic_word(w)]
            for exam in exams:
                title_tokens = _normalize_entity_text(exam.title).split()
                if meaningful and any(w in title_tokens for w in meaningful):
                    scored.append((0.5, exam))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [ex for _sc, ex in scored[:2]]

    matched_exams = _match_exams(q_lower)
    carried_exam_text = ""
    if not matched_exams and prior_user_msgs:
        for prev_txt in prior_user_msgs:
            cand_exams = _match_exams(prev_txt)
            if cand_exams:
                matched_exams = cand_exams
                carried_exam_text = prev_txt
                break
        if not carried_exam_text:
            # Carry over subject words ("chemistry", "physics", "maths", "biology") if present
            subj_hits = [
                w for prev_txt in prior_user_msgs
                for w in ("chemistry", "physics", "maths", "mathematics", "biology")
                if w in prev_txt.lower()
            ]
            if subj_hits:
                carried_exam_text = " ".join(subj_hits)

    effective_query = f"{query} {carried_exam_text}".strip() if carried_exam_text else query

    if matched_exams:
        exam_rankings = []
        for ex in matched_exams[:2]:
            st_counts = exam_sub_stats.get(ex.id, {"submitted_count": 0, "graded_count": 0})
            top_subs = db.execute(
                select(Submission, Student.full_name, Student.roll_number)
                .join(Student, Student.id == Submission.student_id)
                .where(Submission.exam_id == ex.id)
                .order_by(desc(Submission.total_awarded_marks))
                .limit(10)
            ).all()
            exam_rankings.append({
                "exam_id": ex.id,
                "title": ex.title,
                "subject": ex.subject,
                "exam_status": ex.status,
                "submitted_count": st_counts["submitted_count"],
                "graded_count": st_counts["graded_count"],
                "ungraded_count": max(0, st_counts["submitted_count"] - st_counts["graded_count"]),
                "chapter_tags": ex.chapter_tags,
                "is_published": bool(ex.is_published),
                "route": f"/exams/{ex.id}",
                "top_scorers": [
                    {
                        "student_id": s.student_id,
                        "awarded_marks": s.total_awarded_marks,
                        "max_marks": s.max_marks,
                        "percentage": s.percentage,
                        "status": s.publication_status,
                    }
                    for s, _name, _roll in top_subs
                ],
            })
        targeted["matched_exam_rankings"] = exam_rankings

    # 2. Student lookup (with multi-turn pronoun carryover from recent user turns)
    if q_words or prior_user_msgs:
        stu_stmt = select(Student).limit(200)
        if branch_id:
            stu_stmt = select(Student).join(Batch, Batch.id == Student.batch_id).where(Batch.branch_id == branch_id).limit(200)
        elif institute_id:
            stu_stmt = select(Student).join(Batch, Batch.id == Student.batch_id).join(Branch, Branch.id == Batch.branch_id).where(Branch.institute_id == institute_id).limit(200)
        all_students = db.scalars(stu_stmt).all()

        def _match_students_for(text_val: str) -> List[Any]:
            t_low = (text_val or "").lower().strip()
            t_words = [w for w in t_low.split() if len(w) >= 3]
            if not t_words:
                return []
            scored = []
            for s in all_students:
                sc = _student_match_score(s, t_low, t_words)
                if sc > 0:
                    scored.append((sc, s))
            if not scored:
                from difflib import SequenceMatcher
                def _phonetic(s: str) -> str:
                    return s.replace("oo", "u").replace("ee", "i").replace("aa", "a").replace("w", "v")
                name_words = [w for w in t_words if len(w) >= 4 and not _is_generic_word(w)]
                for s in all_students:
                    name_tokens = [
                        tok
                        for tok in (s.full_name or "").lower().split()
                        if len(tok) >= 4 and not _is_generic_word(tok)
                    ]
                    if not name_tokens or not name_words:
                        continue
                    best = max(
                        (
                            SequenceMatcher(None, _phonetic(w), _phonetic(tok)).ratio()
                            for w in name_words
                            for tok in name_tokens
                            if w[0] == tok[0]
                        ),
                        default=0.0,
                    )
                    if best >= 0.80:
                        scored.append((best, s))
            scored.sort(key=lambda pair: pair[0], reverse=True)
            return [s for _sc, s in scored[:3]]

        matched_students = _match_students_for(q_lower)
        carried_from_turn: Optional[str] = None
        if not matched_students and prior_user_msgs:
            for prev_txt in prior_user_msgs:
                cand = _match_students_for(prev_txt)
                if cand:
                    matched_students = cand
                    carried_from_turn = prev_txt
                    break

        if matched_students:
            profiles = [
                _get_student_full_profile(
                    db, s.id, query=effective_query, role="BRANCH_MANAGER", include_pii=True, prior_turns=prior_turns
                )
                for s in matched_students
            ]
            # Attach rich per-student topic autopsy & solid mastery strictly to primary matched student
            profiles[0]["student_topic_autopsy"] = _build_student_topic_autopsy(
                db, matched_students[0].id, query=effective_query
            )
            if carried_from_turn:
                targeted["followup_carried_student"] = matched_students[0].full_name
            targeted["matched_students"] = profiles
            # PII for server-side artifact hydration ONLY. `_build_prompt_payload`
            # never serializes this key, so student names never reach the LLM.
            targeted["artifact_pii"] = {
                "matched_students": [
                    {
                        "student_id": s.id,
                        "name": s.full_name,
                        "roll_number": s.roll_number,
                        "student_profile": prof.get("student_profile", {}),
                        "recent_published_submissions": (prof.get("recent_published_submissions") or [])[:4],
                    }
                    for s, prof in zip(matched_students, profiles)
                ]
            }

    # 3. Batch roster lookup
    batch_stmt = select(Batch).limit(25)
    if branch_id:
        batch_stmt = select(Batch).where(Batch.branch_id == branch_id).limit(25)
    elif institute_id:
        batch_stmt = select(Batch).join(Branch, Branch.id == Batch.branch_id).where(Branch.institute_id == institute_id).limit(25)
    batches = db.scalars(batch_stmt).all()
    scored_batches = [
        (score, b)
        for b in batches
        if (score := _entity_name_matches(b.name, q_lower, q_words))
    ]
    scored_batches.sort(key=lambda pair: pair[0], reverse=True)
    matched_batches = [b for _score, b in scored_batches[:2]]
    if matched_batches:
        rosters = []
        for b in matched_batches:
            b_students = db.scalars(select(Student).where(Student.batch_id == b.id).limit(30)).all()
            rosters.append({
                "batch_id": b.id,
                "batch_name": b.name,
                "academic_year": b.academic_year,
                "students": [{"id": s.id, "name": s.full_name, "roll_number": s.roll_number} for s in b_students],
            })
        targeted["matched_batch_rosters"] = rosters

    return targeted


def _get_root_admin_system_snapshot(db: Session, query: str = "") -> Dict[str, Any]:
    """Comprehensive system-wide control-plane snapshot + targeted entity lookup for ROOT_ADMIN."""
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import func
    from backend.app.db.models import TechnicalReport, RubricVersion
    from backend.app.db.models.auth import PasswordResetRequest
    from backend.app.db.models.grading import VertexBatchRun

    institutes = db.scalars(select(Institute).limit(20)).all()
    branches = db.scalars(select(Branch).limit(50)).all()
    batches = db.scalars(select(Batch).order_by(desc(Batch.created_at)).limit(40)).all()
    exams = db.scalars(select(Exam).order_by(desc(Exam.created_at)).limit(20)).all()

    exam_status_counts = {
        str(st): int(cnt)
        for st, cnt in db.execute(select(Exam.status, func.count(Exam.id)).group_by(Exam.status)).all()
    }
    user_role_counts = {
        str(r): int(cnt)
        for r, cnt in db.execute(select(User.role, func.count(User.id)).group_by(User.role)).all()
    }
    batch_student_counts: Dict[str, int] = {}
    batch_claimed_counts: Dict[str, int] = {}
    for bid, claimed_val, cnt in db.execute(
        select(Student.batch_id, Student.account_claimed, func.count(Student.id))
        .group_by(Student.batch_id, Student.account_claimed)
    ).all():
        if not bid:
            continue
        c_int = int(cnt or 0)
        batch_student_counts[bid] = batch_student_counts.get(bid, 0) + c_int
        if claimed_val:
            batch_claimed_counts[bid] = batch_claimed_counts.get(bid, 0) + c_int

    branch_student_counts: Dict[str, int] = {}
    branch_claimed_counts: Dict[str, int] = {}
    for b in batches:
        total_b = batch_student_counts.get(b.id, 0)
        claimed_b = batch_claimed_counts.get(b.id, 0)
        if b.branch_id:
            branch_student_counts[b.branch_id] = branch_student_counts.get(b.branch_id, 0) + total_b
            branch_claimed_counts[b.branch_id] = branch_claimed_counts.get(b.branch_id, 0) + claimed_b
    exam_ids = [e.id for e in exams]
    rubric_counts = {
        eid: int(cnt)
        for eid, cnt in db.execute(
            select(RubricVersion.exam_id, func.count(RubricVersion.id))
            .where(RubricVersion.exam_id.in_(exam_ids))
            .group_by(RubricVersion.exam_id)
        ).all()
    } if exam_ids else {}

    cutoff_24h = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    telemetry_rows = db.execute(
        select(
            ApiUsageEvent.request_purpose,
            func.count(ApiUsageEvent.id),
            func.coalesce(func.sum(ApiUsageEvent.input_tokens), 0),
            func.coalesce(func.sum(ApiUsageEvent.output_tokens), 0),
            func.coalesce(func.sum(ApiUsageEvent.estimated_cost_usd), 0.0),
        )
        .where(ApiUsageEvent.timestamp >= cutoff_24h)
        .group_by(ApiUsageEvent.request_purpose)
    ).all()

    queue_counts = db.execute(
        select(EvaluationQueue.status, func.count(EvaluationQueue.id))
        .group_by(EvaluationQueue.status)
    ).all()

    recent_vertex_runs = db.scalars(
        select(VertexBatchRun).order_by(desc(VertexBatchRun.created_at)).limit(8)
    ).all()

    report_counts = {
        str(st): int(cnt)
        for st, cnt in db.execute(
            select(TechnicalReport.status, func.count(TechnicalReport.id)).group_by(TechnicalReport.status)
        ).all()
    }
    pending_resets = int(
        db.scalar(select(func.count(PasswordResetRequest.id)).where(PasswordResetRequest.status == "PENDING")) or 0
    )

    staff_users = db.scalars(
        select(User).where(User.role.in_(("ROOT_ADMIN", "INSTITUTE_DIRECTOR", "BRANCH_MANAGER"))).limit(30)
    ).all()

    targeted = _get_scoped_entity_lookup(db, query=query)

    return {
        "system_snapshot": {
            "institutes": [{"id": i.id, "name": i.name, "code": i.code} for i in institutes],
            "branches": [
                {
                    "id": b.id,
                    "institute_id": b.institute_id,
                    "name": b.name,
                    "code": b.code,
                    "city": b.city,
                    "students_count": branch_student_counts.get(b.id, 0),
                    "claimed_count": branch_claimed_counts.get(b.id, 0),
                    "unclaimed_count": branch_student_counts.get(b.id, 0) - branch_claimed_counts.get(b.id, 0),
                }
                for b in branches
            ],
            "batches": [
                {
                    "id": b.id,
                    "name": b.name,
                    "academic_year": b.academic_year,
                    "branch_id": b.branch_id,
                    "students_count": batch_student_counts.get(b.id, 0),
                    "claimed_count": batch_claimed_counts.get(b.id, 0),
                    "unclaimed_count": batch_student_counts.get(b.id, 0) - batch_claimed_counts.get(b.id, 0),
                    "route": f"/batches/{b.id}",
                }
                for b in batches
            ],
            "exam_counts_by_status": exam_status_counts,
            "recent_exams": [
                {
                    "id": e.id,
                    "title": e.title,
                    "subject": e.subject,
                    "status": e.status,
                    "is_published": bool(e.is_published),
                    "total_marks": e.total_marks,
                    "evaluation_mode": e.evaluation_mode,
                    "rubric_versions": rubric_counts.get(e.id, 0),
                    "branch_id": e.branch_id,
                    "route": f"/exams/{e.id}",
                }
                for e in exams
            ],
            "user_counts_by_role": user_role_counts,
            "staff_directory": [{"id": u.id, "name": u.full_name, "email": u.email, "role": u.role, "branch_id": u.branch_id} for u in staff_users],
            "telemetry_24h": [
                {"purpose": p, "calls": int(c), "input_tokens": int(it), "output_tokens": int(ot), "cost_usd": round(float(usd or 0.0), 4)}
                for p, c, it, ot, usd in telemetry_rows
            ],
            "evaluation_queue": {str(st): int(cnt) for st, cnt in queue_counts},
            "recent_vertex_batch_runs": [
                {"id": r.id, "exam_id": r.exam_id, "status": r.status, "model": r.model_name, "completed_at": r.completed_at}
                for r in recent_vertex_runs
            ],
            "technical_reports_by_status": report_counts,
            "pending_password_resets": pending_resets,
            "admin_routes": {
                "overview": "/overview",
                "batches_and_students": "/batches",
                "exams": "/exams",
                "marks": "/marks",
                "grading": "/grading",
                "revaluation": "/revaluation",
                "academic_analytics": "/academic-analytics",
                "telemetry": "/telemetry",
                "institutes_and_branches": "/admin/tenancy",
                "issue_reports": "/admin/reports",
                "email_logs": "/admin/email-logs",
                "campaigns": "/admin/campaigns",
                "settings": "/settings",
                "help": "/help",
            },
        },
        "revaluation_summary": _get_staff_revaluation_summary(db),
        **targeted,
    }


# Routes a branch manager can actually open. RouteGuard redirects /analytics and
# /admin/reports to /branch/batches for this role, so Mark must never send them there:
# it did exactly that ("report a technical glitch -> /analytics?exam=...").
_STAFF_PORTAL_ROUTES: Dict[str, Dict[str, str]] = {
    "BRANCH_MANAGER": {
        "batches_and_students": "/branch/batches",
        "exams_and_rubrics": "/exams",
        "marks_and_inspection": "/marks",
        "revaluation": "/revaluation",
        "academic_analytics": "/academic-analytics",
        "help": "/help",
    },
    "INSTITUTE_DIRECTOR": {
        "batches_and_students": "/branch/batches",
        "exams_and_rubrics": "/exams",
        "marks_and_inspection": "/marks",
        "revaluation": "/revaluation",
        "academic_analytics": "/academic-analytics",
        "telemetry": "/telemetry",
        "help": "/help",
    },
}


def _staff_portal_routes(role: str) -> Dict[str, str]:
    return dict(_STAFF_PORTAL_ROUTES.get(role) or {})


_DETAIL_LEVELS = ("OFF", "MARKS", "CRITERIA", "FULL")


def normalize_detail_level(detail_level: Optional[str]) -> str:
    """Clamp the per-exam chat detail level to a known value (defaults to CRITERIA)."""
    level = (detail_level or "CRITERIA").strip().upper()
    return level if level in _DETAIL_LEVELS else "CRITERIA"


def format_criterion_verdict(cs: CriterionScore, detail_level: str = "FULL") -> Dict[str, Any]:
    """Deterministic PASS | PARTIAL | FAIL verdict & truncated quote from criterion_scores only."""
    awarded = float(cs.awarded_marks or 0.0)
    max_m = float(cs.max_marks or 0.0)
    ev_raw = (cs.evidence or "").strip()
    if ev_raw.upper().startswith("FAIL:") or awarded == 0.0:
        verdict = "FAIL"
    elif max_m > 0 and awarded >= max_m:
        verdict = "PASS"
    else:
        verdict = "PARTIAL"
    item: Dict[str, Any] = {
        "description": (cs.description or "")[:160],
        "awarded": awarded,
        "max": max_m,
        "verdict": verdict,
    }
    level = normalize_detail_level(detail_level)
    if level in ("CRITERIA", "FULL") and ev_raw and ev_raw.upper() != "MISSING":
        # The verdict is already emitted separately; strip redundant leading
        # "FAIL:" prefixes the grader may have left inside the quoted evidence.
        ev_body = re.sub(r"^(?:FAIL\s*:\s*)+", "", ev_raw, flags=re.IGNORECASE).strip()
        ev_clean = ev_body[:200].replace('"', "'")
        item["criterion_evidence"] = f'{verdict} : quote : "{ev_clean}"'
    return item


def _compute_own_batch_rank(
    db: Session, exam_id: str, batch_id: Optional[str], student_id: str
) -> Optional[Dict[str, Any]]:
    """Compute student's own dense rank strictly inside their batch for a published exam."""
    if not batch_id:
        return None
    rows = db.execute(
        select(Submission.student_id, Submission.total_awarded_marks)
        .join(Student, Student.id == Submission.student_id)
        .where(Submission.exam_id == exam_id)
        .where(Student.batch_id == batch_id)
        .where(Submission.publication_status == "PUBLISHED")
        .where(Submission.submission_status == "SUBMITTED")
        # SUPERSEDED/WITHDRAWN re-uploads and ungraded rows must never enter the rank pool.
        .where(Submission.status.in_(("GRADED", "REVIEWED", "COMPLETED")))
    ).all()
    if not rows:
        return None
    sorted_rows = sorted(rows, key=lambda r: round(float(r[1] or 0.0), 1), reverse=True)
    rank = 1
    prev_score = None
    my_rank = None
    for sid, marks in sorted_rows:
        score = round(float(marks or 0.0), 1)
        if prev_score is not None and abs(score - prev_score) > 0.001:
            rank += 1
        prev_score = score
        if sid == student_id:
            my_rank = rank
            break
    if my_rank is None:
        return None
    return {"batch_rank": my_rank, "batch_total_ranked": len(sorted_rows)}


def _question_payload(
    answer: Answer,
    rubric_questions: Dict[Any, Dict[str, Any]],
    detail_level: str,
    criteria: List[CriterionScore],
    topic_map: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """One graded question with the wording and the student's transcribed answer.

    Marks alone cannot answer "which question was that" or "what did he write".
    """
    from backend.app.services.grading_service import _rubric_question_key
    from backend.app.services.topic_tagging_service import lookup_topic_for_answer

    info = rubric_questions.get(
        _rubric_question_key(answer.question_id, answer.subquestion_id), {}
    )
    sorted_criteria = sorted(
        criteria,
        key=lambda cs: (0 if (cs.awarded_marks or 0) < (cs.max_marks or 0) else 1, -(cs.max_marks or 0)),
    )
    payload: Dict[str, Any] = {
        "answer_id": answer.id,
        "page_number": getattr(answer, "page_number", None),
        "question_id": answer.question_id,
        "subquestion_id": answer.subquestion_id,
        "awarded_marks": answer.awarded_marks,
        "max_marks": answer.max_marks,
        "is_missing": bool(answer.is_missing),
        "is_extra_attempt": bool(answer.is_extra_attempt),
        "needs_review": bool(answer.needs_review),
        "low_confidence_reading": bool(
            (answer.transcription_uncertainty or 0.0) >= 0.5
            or (answer.grading_uncertainty or 0.0) >= 0.5
        ),
        "review_reason": (answer.review_reason or "")[:160] if answer.review_reason else None,
        "is_manual_override": bool(answer.is_manual_override),
        "override_reason": (answer.override_reason or "")[:200] if answer.override_reason else None,
        "revaluation_note": (answer.revaluation_note or "")[:200] if answer.revaluation_note else None,
        "rationale": (answer.grading_rationale or "")[:280],
        "ai_remark": (answer.grading_rationale or "")[:280],
        "lost_criteria": [
            format_criterion_verdict(cs, detail_level=detail_level)
            for cs in criteria
            if (cs.awarded_marks or 0) < (cs.max_marks or 0)
        ] if detail_level in ("CRITERIA", "FULL") else [],
        "criteria": [
            format_criterion_verdict(cs, detail_level=detail_level)
            for cs in sorted_criteria[:6]
        ] if detail_level in ("CRITERIA", "FULL") else [],
    }
    if topic_map:
        t_row = lookup_topic_for_answer(topic_map, answer.question_id, answer.subquestion_id)
        if t_row:
            tb = " · ".join(p for p in (t_row.book_title, t_row.textbook_pages) if p) or None
            payload["topic"] = {
                "chapter": t_row.chapter_name,
                "subtopic": t_row.subtopic or None,
                "textbook": tb,
            }
    question_text = str(info.get("question_text") or info.get("title") or "").strip()
    if question_text:
        payload["question_text"] = question_text[:240]
    # The approved rubric is the only source of truth for explaining a graded
    # question. Without it the model re-derived a different equation and answer
    # (k=-6 instead of k=-2) from memory.
    approved_answer = str(info.get("official_answer") or "").strip()
    if approved_answer:
        payload["approved_answer"] = approved_answer[:600]
    alternatives = [
        str(a).strip()[:280]
        for a in (info.get("accepted_alternatives") or [])
        if str(a).strip()
    ]
    if alternatives:
        payload["accepted_alternatives"] = alternatives[:3]
    if detail_level in ("CRITERIA", "FULL"):
        rubric_criteria = [
            {
                "description": str(c.get("description") or "")[:160],
                "marks": c.get("marks"),
            }
            for c in (info.get("criteria") or [])
            if c.get("description")
        ]
        if rubric_criteria:
            payload["rubric_criteria"] = rubric_criteria[:8]
    # The raw transcription stays out of chat by directive: what the student wrote is
    # quoted only through criterion_evidence in lost_criteria.
    return payload


def _lost_marks_summary(sub: Submission, answers: List[Answer]) -> Dict[str, Any]:
    """Deterministic per-question lost marks, reconciled against the paper total.

    Prose that was left to add up loose rows omitted some questions and produced a
    total that did not match the submission (9 lost vs 8). Compute it once here and
    flag when the answer maxima do not even add up to the paper's max.
    """
    scored = [a for a in answers if not bool(a.is_extra_attempt)]
    answer_max_total = round(sum(float(a.max_marks or 0.0) for a in scored), 1)
    submission_max = round(float(sub.max_marks or 0.0), 1)
    awarded = round(float(sub.total_awarded_marks or 0.0), 1)
    submission_lost = round(max(0.0, submission_max - awarded), 1)

    rows: List[Dict[str, Any]] = []
    lost_total = 0.0
    for a in scored:
        lost = round(max(0.0, float(a.max_marks or 0.0) - float(a.awarded_marks or 0.0)), 1)
        if lost <= 0:
            continue
        lost_total += lost
        rows.append(
            {
                "question_id": a.question_id,
                "subquestion_id": a.subquestion_id,
                "lost_marks": lost,
                "awarded_marks": round(float(a.awarded_marks or 0.0), 1),
                "max_marks": round(float(a.max_marks or 0.0), 1),
                "is_missing": bool(a.is_missing),
            }
        )
    lost_total = round(lost_total, 1)
    max_matches = abs(answer_max_total - submission_max) <= 0.5
    lost_matches = abs(lost_total - submission_lost) <= 0.5
    rows.sort(key=lambda r: r["lost_marks"], reverse=True)

    note = None
    if not max_matches:
        note = (
            f"Per-question maximum marks total {answer_max_total:g}, but the paper's "
            f"maximum is {submission_max:g}; question-level losses cannot be summed "
            "to the paper total."
        )
    elif not lost_matches:
        note = (
            f"Per-question losses total {lost_total:g}, but the paper lost "
            f"{submission_lost:g}; use the paper total for the overall figure."
        )

    return {
        "submission_max_marks": submission_max,
        "answers_max_total": answer_max_total,
        "submission_lost_marks": submission_lost,
        "questions_lost_total": lost_total,
        "reconciled": bool(max_matches and lost_matches),
        "integrity_note": note,
        "by_question": rows,
    }


def _get_student_full_profile(
    db: Session,
    student_id: str,
    query: str = "",
    role: str = "STUDENT",
    include_pii: bool = True,
    prior_turns: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    stu = db.scalar(select(Student).where(Student.id == student_id))
    if not stu:
        return {}
    batch = db.scalar(select(Batch).where(Batch.id == stu.batch_id)) if stu.batch_id else None
    branch = db.scalar(select(Branch).where(Branch.id == batch.branch_id)) if (batch and batch.branch_id) else None

    # Whether a student exists at all matters as much as their published results:
    # "not in your records" is wrong for a student whose papers are still awaiting
    # publication (Aarav Mehta). Count every status, not just PUBLISHED.
    status_counts = {
        str(status or "").upper(): int(count or 0)
        for status, count in db.execute(
            select(Submission.publication_status, func.count(Submission.id))
            .where(Submission.student_id == student_id)
            .group_by(Submission.publication_status)
        ).all()
    }
    published_results_count = status_counts.get("PUBLISHED", 0)
    pending_results_count = sum(
        count for status, count in status_counts.items() if status != "PUBLISHED"
    )

    subs = db.execute(
        select(
            Submission,
            Exam.title,
            Exam.subject,
            Exam.published_at,
            Exam.retention_expires_at,
            Exam.is_document_purged,
            Exam.chapter_tags,
            Exam.is_published,
            Exam.chat_detail_level,
            Exam.revaluation_window_until,
        )
        .join(Exam, Exam.id == Submission.exam_id)
        .where(Submission.student_id == student_id)
        .where(Submission.publication_status == "PUBLISHED")
        .order_by(desc(Submission.graded_at))
        .limit(20)
    ).all()

    def _sub_match_score(row: Any, text_words: List[str], full_low: str) -> int:
        if not text_words:
            return 0
        blob = f"{row[1] or ''} {row[2] or ''} {row[6] or ''}".lower()
        title_low = str(row[1] or "").lower()
        score = sum(
            (3 if w in title_low else 1)
            for w in text_words
            if w in blob
        )
        # Disambiguate similar titles ("Carboxylic" vs "Sectional", "POSL", "KTG", etc.)
        for hint in ("carboxylic", "sectional", "electrochemistry", "coordination", "solid state", "gravitation", "current electricity", "trigonometry", "posl", "straight lines", "ktg", "flash"):
            if hint in full_low and hint in title_low:
                score += 6
        return score

    q_lower = (query or "").lower().strip()
    q_words = [w for w in _normalize_entity_text(q_lower).split() if len(w) >= 3 and not _is_generic_word(w)]
    if subs:
        scored_rows = [( _sub_match_score(r, q_words, q_lower), i, r ) for i, r in enumerate(subs)]
        if not any(sc > 0 for sc, _, _ in scored_rows) and prior_turns:
            for prev_txt in _recent_user_texts(prior_turns, limit=3):
                p_low = prev_txt.lower()
                p_words = [w for w in _normalize_entity_text(p_low).split() if len(w) >= 3 and not _is_generic_word(w)]
                if not p_words:
                    continue
                cand_scored = [( _sub_match_score(r, p_words, p_low), i, r ) for i, r in enumerate(subs)]
                if any(sc > 0 for sc, _, _ in cand_scored):
                    scored_rows = cand_scored
                    break
        if any(sc > 0 for sc, _, _ in scored_rows):
            scored_rows.sort(key=lambda item: (-item[0], item[1]))
            subs = [r for _sc, _i, r in scored_rows]

    selected_subs = subs[:8]
    sub_ids = [r[0].id for r in selected_subs]

    ans_by_sub: Dict[str, List[Answer]] = {}
    crit_by_ans: Dict[str, List[CriterionScore]] = {}
    if sub_ids:
        ans_rows = db.scalars(
            select(Answer).where(Answer.submission_id.in_(sub_ids)).order_by(Answer.question_id)
        ).all()
        ans_ids = [a.id for a in ans_rows]
        for a in ans_rows:
            ans_by_sub.setdefault(a.submission_id, []).append(a)
        if ans_ids:
            cs_rows = db.scalars(
                select(CriterionScore).where(CriterionScore.answer_id.in_(ans_ids))
            ).all()
            for cs in cs_rows:
                crit_by_ans.setdefault(cs.answer_id, []).append(cs)

    # Question wording lives in the approved rubric, not on the answer row: without it
    # "what was Q2.1" was answered from the model's own memory of the syllabus.
    rubric_maps: Dict[str, Dict[Any, Dict[str, Any]]] = {}
    topic_maps: Dict[str, Dict[str, Any]] = {}
    if sub_ids:
        from backend.app.services.grading_service import _build_rubric_question_map
        from backend.app.db.models import ExamQuestionTopic

        selected_exam_ids = list({r[0].exam_id for r in selected_subs if r[0].exam_id})
        rubric_rows = db.scalars(
            select(RubricVersion)
            .where(RubricVersion.exam_id.in_(selected_exam_ids))
            .where(RubricVersion.is_approved == 1)
            .order_by(RubricVersion.exam_id, desc(RubricVersion.version_num))
        ).all()
        for rubric in rubric_rows:
            if rubric.exam_id in rubric_maps:
                continue
            try:
                data = json.loads(rubric.rubric_data or "{}")
            except (TypeError, ValueError):
                continue
            rubric_maps[rubric.exam_id] = _build_rubric_question_map(
                data.get("questions") or []
            )
        if selected_exam_ids:
            topic_maps = analytics_service._load_topic_maps_for_exams(db, selected_exam_ids)

    sub_prefix = "/parent/submissions" if role == "PARENT" else "/student/submissions"
    wants_rank = any(w in q_lower for w in ("rank", "standing", "position", "percentile"))
    question_details: List[Dict[str, Any]] = []
    from backend.app.services.institute_settings_service import get_institute_settings

    ctx_inst_cfg = get_institute_settings(branch.institute_id if branch else None, db=db)
    for sub, exam_title, subject, pub_at, ex_ret_exp, ex_purged, chapter_tags, ex_is_pub, ex_detail_level, ex_reval_window_until in selected_subs:
        ret = RetentionService.get_retention_info(
            {
                "is_document_purged": bool(sub.is_document_purged or ex_purged),
                "graded_at": sub.graded_at,
                "retention_expires_at": sub.retention_expires_at or ex_ret_exp,
                "exam_published_at": pub_at,
                "exam_revaluation_window_until": ex_reval_window_until,
            },
            revaluation_window_days=ctx_inst_cfg.revaluation_window_days,
            revaluation_enabled=ctx_inst_cfg.revaluation_enabled,
        )
        rank_info = (
            _compute_own_batch_rank(db, sub.exam_id, stu.batch_id, stu.id)
            if (wants_rank and ex_is_pub == 1)
            else None
        )
        detail_level = normalize_detail_level(ex_detail_level)
        q_map = rubric_maps.get(sub.exam_id, {})
        t_map = topic_maps.get(sub.exam_id)
        questions = [
            _question_payload(a, q_map, detail_level, crit_by_ans.get(a.id, []), topic_map=t_map)
            for a in ans_by_sub.get(sub.id, [])
        ]
        route_val = (
            f"/grading/{sub.exam_id}"
            if role in ("BRANCH_MANAGER", "INSTITUTE_DIRECTOR", "ROOT_ADMIN")
            else f"{sub_prefix}/{sub.id}"
        )
        entry: Dict[str, Any] = {
            "submission_id": sub.id,
            "exam_title": exam_title,
            "subject": subject,
            "chapter_tags": chapter_tags,
            "awarded_marks": sub.total_awarded_marks,
            "max_marks": sub.max_marks,
            "percentage": sub.percentage,
            "graded_at": sub.graded_at,
            "revaluation_window_open": ret.get("revaluation_window_open"),
            "revaluation_closes_at": ret.get("revaluation_closes_at"),
            "pdf_days_remaining": ret.get("days_remaining"),
            "is_document_purged": bool(sub.is_document_purged or ex_purged),
            "route": route_val,
            "questions": questions,
            "lost_marks_summary": _lost_marks_summary(
                sub, ans_by_sub.get(sub.id, [])
            ),
        }
        if rank_info:
            entry["batch_rank"] = rank_info["batch_rank"]
            entry["batch_total_ranked"] = rank_info["batch_total_ranked"]
            entry["batch_name"] = batch.name if batch else None
        question_details.append(entry)

    batch_name_str = batch.name if batch else None
    grade_level: Optional[str] = None
    if batch_name_str:
        b_low = batch_name_str.lower()
        if re.search(r"\b(?:11|11th|xi)\b", b_low):
            grade_level = "Std XI (Class 11)"
        elif re.search(r"\b(?:12|12th|xii)\b", b_low):
            grade_level = "Std XII (Class 12)"

    profile: Dict[str, Any] = {
        "batch_name": batch_name_str,
        "grade_level": grade_level,
        "academic_year": batch.academic_year if batch else None,
        "branch_name": branch.name if branch else None,
        "branch_code": branch.code if branch else None,
        "branch_city": branch.city if branch else None,
    }
    if include_pii:
        profile["full_name"] = stu.full_name
        profile["roll_number"] = stu.roll_number

    return {
        "student_profile": profile,
        "published_results_count": published_results_count,
        "pending_results_count": pending_results_count,
        "recent_published_submissions": question_details,
    }


def _get_item_analysis_summary(db: Session, exam_id: str, exam_title: str) -> Optional[Dict[str, Any]]:
    """Compact exam_analytics_snapshots digest for staff cards (D_q floors already applied)."""
    try:
        data = analytics_service.get_exam_item_analysis(db, exam_id)
    except Exception:
        return None
    if not data:
        return None
    return {
        "exam_id": exam_id,
        "exam_title": exam_title,
        "graded_analyzed_count": int(data.get("submitted_count") or 0),
        "mean_pct": data.get("mean_pct", 0.0),
        "median_pct": data.get("median_pct", 0.0),
        "question_stats": (data.get("question_stats") or [])[:12],
        "criterion_stats": (data.get("criterion_stats") or [])[:8],
        "integrity_stats": data.get("integrity_stats") or {},
    }


def _effective_query_text(query: str, prior_turns: Optional[List[Dict[str, str]]] = None) -> str:
    prevs = _recent_user_texts(prior_turns, limit=3)
    if not prevs:
        return query or ""
    return f"{query or ''} {' '.join(prevs)}".strip()


def _build_student_topic_autopsy(
    db: Session,
    student_id: str,
    query: str = "",
) -> Dict[str, Any]:
    """Compile plain-English per-student Needs Attention & Solid Mastery autopsy from analytics_service."""
    try:
        rev = analytics_service.get_student_topic_revision(db, student_id)
    except Exception:
        return {"needs_attention": [], "solid_mastery": [], "summary": {}}

    q_words = [
        w for w in _normalize_entity_text(query or "").split()
        if len(w) >= 3 and not _is_generic_word(w)
    ]

    def _match_score(t: Dict[str, Any]) -> int:
        if not q_words:
            return 0
        blob = " ".join([
            str(t.get("subject") or ""),
            str(t.get("chapter_name") or ""),
            str(t.get("subtopic") or ""),
            " ".join(str(it.get("exam_title") or "") for it in (t.get("items") or [])),
        ]).lower()
        return sum(1 for w in q_words if w in blob)

    attn_raw = list(rev.get("topics") or [])
    attn_raw.sort(key=lambda t: (-_match_score(t), -(float(t.get("marks_lost") or 0.0))))

    needs_attention: List[Dict[str, Any]] = []
    for t in attn_raw[:10]:
        tb = " · ".join(p for p in (t.get("book_title"), t.get("textbook_pages")) if p) or None
        q_labels: List[str] = []
        for it in (t.get("items") or [])[:4]:
            if float(it.get("lost_marks") or 0.0) <= 0:
                continue
            ql = str(it.get("question_label") or it.get("question_id") or "")
            ex = str(it.get("exam_title") or "")
            q_labels.append(f"{ql} ({ex}: {it.get('awarded_marks')}/{it.get('max_marks')})")
        needs_attention.append({
            "subject": t.get("subject"),
            "chapter": t.get("chapter_name"),
            "subtopic": t.get("subtopic"),
            "textbook": tb,
            "marks_lost": t.get("marks_lost"),
            "mastery_pct": t.get("mastery_pct"),
            "mistake_pattern": _translate_mistake_pattern(t.get("dominant_mistake")),
            "questions": q_labels,
        })

    mast_raw = list(rev.get("mastered_topics") or [])
    mast_raw.sort(key=lambda t: (-_match_score(t), -(float(t.get("mastery_pct") or 0.0))))
    solid_mastery: List[Dict[str, Any]] = []
    for t in mast_raw[:8]:
        tb = " · ".join(p for p in (t.get("book_title"), t.get("textbook_pages")) if p) or None
        solid_mastery.append({
            "subject": t.get("subject"),
            "chapter": t.get("chapter_name"),
            "subtopic": t.get("subtopic"),
            "textbook": tb,
            "mastery_pct": t.get("mastery_pct"),
            "awarded_marks": t.get("awarded_marks"),
            "max_marks_tested": t.get("max_marks_tested"),
        })

    summ = rev.get("summary") or {}
    return {
        "needs_attention": needs_attention,
        "strong_areas": solid_mastery,
        "summary": {
            "attention_areas_count": int(summ.get("total_topics") or len(attn_raw)),
            "strong_areas_count": int(summ.get("mastered_count") or len(mast_raw)),
            "total_marks_lost": summ.get("total_marks_lost", 0.0),
        },
    }


def _build_cohort_topic_digest(
    db: Session,
    institute_id: Optional[str],
    branch_id: Optional[str] = None,
    query: str = "",
    matched_exams: Optional[List[Dict[str, Any]]] = None,
    include_students: bool = False,
) -> Dict[str, Any]:
    """Compile staff cohort topic attention & solid mastery summary (plain-English patterns)."""
    if not institute_id:
        return {"needs_attention": [], "solid_mastery": []}

    q_low = (query or "").lower()
    subj_filter: Optional[str] = None
    for s_key, s_val in (
        ("chemistry", "Chemistry"),
        ("physics", "Physics"),
        ("mathematics", "Maths"),
        ("maths", "Maths"),
        ("biology", "Biology"),
    ):
        if s_key in q_low:
            subj_filter = s_val
            break

    exam_filter: Optional[str] = None
    if matched_exams:
        exam_filter = matched_exams[0].get("exam_id")

    if branch_id:
        try:
            coh = analytics_service.get_cohort_topic_attention(
                db, institute_id=institute_id, branch_id=branch_id, subject=subj_filter, exam_id=exam_filter
            )
            if not (coh.get("topics") or coh.get("mastered_topics")) and (exam_filter or subj_filter):
                coh = analytics_service.get_cohort_topic_attention(
                    db, institute_id=institute_id, branch_id=branch_id, subject=subj_filter
                )
            if not (coh.get("topics") or coh.get("mastered_topics")):
                coh = analytics_service.get_cohort_topic_attention(db, institute_id=institute_id, branch_id=branch_id)
        except Exception:
            return {"needs_attention": [], "solid_mastery": []}

        q_words = [w for w in _normalize_entity_text(q_low).split() if len(w) >= 3 and not _is_generic_word(w)]
        attn_raw = list(coh.get("topics") or [])
        if q_words:
            attn_raw.sort(
                key=lambda t: (
                    -sum(
                        1 for w in q_words
                        if w in f"{t.get('subject') or ''} {t.get('chapter_name') or ''} {t.get('subtopic') or ''}".lower()
                    ),
                    -(float(t.get("struggling_pct") or 0.0)),
                    -(float(t.get("total_marks_lost") or 0.0)),
                )
            )
        needs_attention: List[Dict[str, Any]] = []
        for idx, t in enumerate(attn_raw[:8]):
            tb = " · ".join(p for p in (t.get("book_title"), t.get("textbook_pages")) if p) or None
            entry: Dict[str, Any] = {
                "subject": t.get("subject"),
                "chapter": t.get("chapter_name"),
                "subtopic": t.get("subtopic"),
                "textbook": tb,
                "students_struggling": t.get("students_struggling"),
                "students_tested": t.get("students_tested"),
                "struggling_pct": t.get("struggling_pct"),
                "avg_mastery_pct": t.get("avg_mastery_pct"),
                "mistake_pattern": _translate_mistake_pattern(t.get("dominant_mistake")),
                "recommended_action": t.get("recommended_action"),
            }
            if include_students and idx < 4 and t.get("chapter_name") and t.get("subtopic"):
                try:
                    st_res = analytics_service.get_cohort_topic_students(
                        db,
                        institute_id=institute_id,
                        branch_id=branch_id,
                        chapter_name=t["chapter_name"],
                        subtopic=t["subtopic"],
                        subject=t.get("subject"),
                        exam_id=exam_filter,
                        mode="attention",
                    )
                    struggling = [
                        {
                            "name": s.get("full_name"),
                            "roll": s.get("roll_number"),
                            "mastery_pct": s.get("mastery_pct"),
                            "marks": f"{s.get('awarded_marks')}/{s.get('max_marks')}",
                            "pattern": _translate_mistake_pattern(s.get("dominant_mistake")),
                        }
                        for s in (st_res.get("students") or [])[:6]
                        if float(s.get("mastery_pct") or 0.0) < 50.0 or float(s.get("marks_lost") or 0.0) > 0
                    ]
                    if struggling:
                        entry["struggling_students"] = struggling
                except Exception:
                    pass
            needs_attention.append(entry)

        solid_mastery: List[Dict[str, Any]] = []
        mast_raw = list(coh.get("mastered_topics") or [])
        if q_words:
            mast_raw.sort(
                key=lambda t: (
                    -sum(
                        1 for w in q_words
                        if w in f"{t.get('subject') or ''} {t.get('chapter_name') or ''} {t.get('subtopic') or ''}".lower()
                    ),
                    -(float(t.get("avg_mastery_pct") or 0.0)),
                )
            )
        for t in mast_raw[:8]:
            tb = " · ".join(p for p in (t.get("book_title"), t.get("textbook_pages")) if p) or None
            solid_mastery.append({
                "subject": t.get("subject"),
                "chapter": t.get("chapter_name"),
                "subtopic": t.get("subtopic"),
                "textbook": tb,
                "avg_mastery_pct": t.get("avg_mastery_pct"),
                "students_mastered": t.get("students_mastered"),
                "students_tested": t.get("students_tested"),
            })
        return {
            "scope": "branch",
            "needs_attention": needs_attention,
            "strong_areas": solid_mastery,
        }

    # Executive (Institute-wide) topic matrix
    try:
        mat = analytics_service.get_executive_topic_matrix(db, institute_id=institute_id, subject=subj_filter)
        if not (mat.get("topics") or mat.get("mastered_topics")) and subj_filter:
            mat = analytics_service.get_executive_topic_matrix(db, institute_id=institute_id)
    except Exception:
        return {"needs_attention": [], "strong_areas": []}

    needs_attention = [
        {
            "subject": t.get("subject"),
            "chapter": t.get("chapter_name"),
            "textbook": " · ".join(p for p in (t.get("book_title"), t.get("textbook_pages")) if p) or None,
            "avg_mastery_pct": t.get("avg_mastery_pct"),
            "struggling_pct": t.get("struggling_pct"),
            "branches_struggling": t.get("branches_struggling"),
            "mistake_pattern": _translate_mistake_pattern(t.get("dominant_mistake")),
        }
        for t in (mat.get("topics") or [])[:8]
    ]
    solid_mastery = [
        {
            "subject": t.get("subject"),
            "chapter": t.get("chapter_name"),
            "textbook": " · ".join(p for p in (t.get("book_title"), t.get("textbook_pages")) if p) or None,
            "avg_mastery_pct": t.get("avg_mastery_pct"),
            "struggling_pct": t.get("struggling_pct"),
        }
        for t in (mat.get("mastered_topics") or [])[:6]
    ]
    if not solid_mastery:
        try:
            coh_fallback = analytics_service.get_cohort_topic_attention(db, institute_id=institute_id, subject=subj_filter)
            if not (coh_fallback.get("mastered_topics")) and subj_filter:
                coh_fallback = analytics_service.get_cohort_topic_attention(db, institute_id=institute_id)
            for t in (coh_fallback.get("mastered_topics") or [])[:8]:
                solid_mastery.append({
                    "subject": t.get("subject"),
                    "chapter": t.get("chapter_name"),
                    "subtopic": t.get("subtopic"),
                    "textbook": " · ".join(p for p in (t.get("book_title"), t.get("textbook_pages")) if p) or None,
                    "avg_mastery_pct": t.get("avg_mastery_pct"),
                    "students_mastered": t.get("students_mastered"),
                    "students_tested": t.get("students_tested"),
                })
        except Exception:
            pass
    return {
        "scope": "institute",
        "needs_attention": needs_attention,
        "strong_areas": solid_mastery,
    }


def build_role_context(
    db: Session,
    current_user: Dict[str, Any],
    student_id: Optional[str] = None,
    branch_id: Optional[str] = None,
    query: str = "",
    prior_turns: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """Load strictly role-scoped Layer 1 analytics into a plain dict (no DB session held across I/O)."""
    role = current_user.get("role")
    uid = current_user.get("sub") or current_user.get("user_id") or current_user.get("id")
    inst_id = current_user.get("institute_id")
    eff_query = _effective_query_text(query, prior_turns)

    if role == "STUDENT":
        stu = db.scalar(select(Student).where(Student.user_id == uid))
        if not stu:
            return {"role": "STUDENT", "error": "Student profile not found"}
        return {
            "role": "STUDENT",
            "portal_routes": {
                "dashboard": "/student/portal",
                "past_exams": "/student/portal?tab=exams",
                "study_resources": "/student/resources",
                "analytics": "/student/analytics",
                "topic_intelligence": "/student/analytics/topics",
                "revaluation": "/student/revaluation",
                "help": "/help",
            },
            "analytics": analytics_service.get_student_analytics(db, stu.id),
            "student_topic_autopsy": _build_student_topic_autopsy(db, stu.id, query=eff_query),
            **_get_student_full_profile(db, stu.id, query=query, role="STUDENT", prior_turns=prior_turns),
            **_get_student_extras(db, stu.id, stu.batch_id, role="STUDENT"),
        }

    if role == "PARENT":
        links = db.scalars(
            select(ParentStudent)
            .where(ParentStudent.parent_user_id == uid)
            .where(ParentStudent.is_active == 1)
        ).all()
        target_sid = student_id or (links[0].student_id if links else None)
        if not target_sid:
            return {"role": "PARENT", "error": "No linked student found"}
        target_stu = db.scalar(select(Student).where(Student.id == target_sid))
        linked_children = [
            {"student_id": s.id, "name": s.full_name, "roll_number": s.roll_number}
            for s in db.scalars(select(Student).where(Student.id.in_([l.student_id for l in links]))).all()
        ] if links else []
        return {
            "role": "PARENT",
            "portal_routes": {
                "dashboard": "/parent/portal",
                "past_exams": "/parent/portal?tab=exams",
                "analytics": "/parent/analytics",
                "topic_intelligence": "/parent/analytics/topics",
                "revaluation": "/parent/revaluation",
                "help": "/help",
            },
            "linked_children": linked_children,
            "analytics": analytics_service.get_parent_analytics(db, uid, target_sid),
            "student_topic_autopsy": _build_student_topic_autopsy(db, target_sid, query=eff_query),
            **_get_student_full_profile(db, target_sid, query=query, role="PARENT", prior_turns=prior_turns),
            **_get_student_extras(db, target_sid, target_stu.batch_id if target_stu else None, role="PARENT"),
        }

    if role == "BRANCH_MANAGER":
        target_br = current_user.get("branch_id") or branch_id or ""
        if not target_br and uid:
            target_br = db.scalar(select(User.branch_id).where(User.id == uid)) or ""
        extra = _get_scoped_entity_lookup(
            db, query=query, institute_id=inst_id, branch_id=target_br, prior_turns=prior_turns
        )
        analytics = analytics_service.get_branch_analytics(db, inst_id or "", target_br, include_weak_topics=True)
        matched_exams = extra.get("matched_exam_rankings") or []
        # Item analysis must be answerable for "which question was most wrong":
        # attach the matched exam, or the latest published exam when none matched.
        item_exam = matched_exams[0] if matched_exams else (analytics.get("latest_exam") or {})
        item = _get_item_analysis_summary(
            db, item_exam.get("exam_id"), item_exam.get("title")
        ) if item_exam.get("exam_id") else None
        if item:
            extra["item_analysis"] = item
        extra["cohort_topic_intelligence"] = _build_cohort_topic_digest(
            db,
            institute_id=inst_id,
            branch_id=target_br,
            query=eff_query,
            matched_exams=matched_exams,
            include_students=not bool(extra.get("matched_students")),
        )
        return {
            "role": "BRANCH_MANAGER",
            "portal_routes": _staff_portal_routes("BRANCH_MANAGER"),
            "analytics": analytics,
            "revaluation_summary": _get_staff_revaluation_summary(
                db, inst_id, branch_id=target_br
            ),
            **extra,
        }

    if role == "INSTITUTE_DIRECTOR":
        extra = _get_scoped_entity_lookup(
            db, query=query, institute_id=inst_id, branch_id=branch_id, prior_turns=prior_turns
        )
        matched_exams = extra.get("matched_exam_rankings") or []
        if matched_exams:
            item = _get_item_analysis_summary(db, matched_exams[0]["exam_id"], matched_exams[0]["title"])
            if item:
                extra["item_analysis"] = item
        extra["cohort_topic_intelligence"] = _build_cohort_topic_digest(
            db,
            institute_id=inst_id,
            branch_id=branch_id,
            query=eff_query,
            matched_exams=matched_exams,
            include_students=bool(branch_id) and not bool(extra.get("matched_students")),
        )
        if branch_id:
            analytics = analytics_service.get_branch_analytics(db, inst_id or "", branch_id, include_weak_topics=True)
            item_exam = matched_exams[0] if matched_exams else (analytics.get("latest_exam") or {})
            item = _get_item_analysis_summary(
                db, item_exam.get("exam_id"), item_exam.get("title")
            ) if (not extra.get("item_analysis") and item_exam.get("exam_id")) else None
            if item:
                extra["item_analysis"] = item
            return {
                "role": role,
                "portal_routes": _staff_portal_routes(role),
                "analytics": analytics,
                "revaluation_summary": _get_staff_revaluation_summary(
                    db, inst_id, branch_id=branch_id
                ),
                **extra,
            }
        return {
            "role": role,
            "portal_routes": _staff_portal_routes(role),
            "analytics": analytics_service.get_executive_analytics(db, inst_id, include_weak_topics=True),
            "revaluation_summary": _get_staff_revaluation_summary(db, inst_id),
            **extra,
        }

    return {"role": role, "error": "Unsupported role"}
