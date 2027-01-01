"""Multi-Role Analytics & Cached AI Overview Service (Layers 1 & 2).

Layer 1: Deterministic SQL/Python analytics (0 LLM cost) reading only permanent
         relational tables (safe after the 15-day PDF & region purge).
Layer 2: Hash-cached AI Overview briefings in `analytics_ai_summaries`.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import math
import os
import re
import statistics
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import case, desc, func, literal, or_, select
from sqlalchemy.orm import Session, defer

from backend.app.services.auth import BoundedTTLCache
from backend.app.db.base import get_iso_now
from backend.app.db.models import (
    Answer,
    Batch,
    Branch,
    CriterionScore,
    Exam,
    ExamAnalyticsSnapshot,
    ExamBatch,
    ExamQuestionTopic,
    AnalyticsAiSummary,
    GoogleStorageConnection,
    ParentStudent,
    RevaluationRequest,
    Student,
    Submission,
)

logger = logging.getLogger(__name__)

_EXAM_TOPIC_SNAP_CACHE = BoundedTTLCache(maxsize=256, ttl=1800.0)
_COHORT_TOPIC_CACHE = BoundedTTLCache(maxsize=256, ttl=600.0)
_STUDENT_TOPIC_CACHE = BoundedTTLCache(maxsize=512, ttl=600.0)


def clear_topic_caches() -> None:
    """Clear cohort and student topic caches when grade thresholds change."""
    _COHORT_TOPIC_CACHE.clear()
    _STUDENT_TOPIC_CACHE.clear()


# Column lists for the analytics read paths. Reading whole ORM rows pulled
# extracted_text, evidence and other large text the maths never uses, and every
# extra column is paid for as database egress.
_ANSWER_STATS_COLS = (
    Answer.id,
    Answer.submission_id,
    Answer.question_id,
    Answer.max_marks,
    Answer.awarded_marks,
    Answer.is_missing,
    Answer.needs_review,
)
_CRITERION_STATS_COLS = (
    CriterionScore.criterion_id,
    CriterionScore.description,
    CriterionScore.max_marks,
    CriterionScore.awarded_marks,
)
_ANSWER_PAGE_COLS = (
    Answer.id,
    Answer.submission_id,
    Answer.question_id,
    Answer.max_marks,
    Answer.awarded_marks,
    Answer.is_missing,
    Answer.is_extra_attempt,
    Answer.page_number,
)
_ANSWER_TOPIC_COLS = _ANSWER_PAGE_COLS + (
    Answer.subquestion_id,
    Answer.grading_rationale,
)
_CRITERION_PAGE_COLS = (
    CriterionScore.answer_id,
    CriterionScore.criterion_id,
    CriterionScore.description,
    CriterionScore.max_marks,
    CriterionScore.awarded_marks,
)


def invalidate_analytics_ram_caches(exam_id: Optional[str] = None) -> None:
    """Drop in-memory topic rollups after exam publish, topic tagging, override, or roster edit."""
    _COHORT_TOPIC_CACHE.clear()
    _STUDENT_TOPIC_CACHE.clear()
    if exam_id:
        _EXAM_TOPIC_SNAP_CACHE.invalidate(exam_id)
    else:
        _EXAM_TOPIC_SNAP_CACHE.clear()

CONCEPT_SKILLS = {"FORMULA_RECALL", "CONCEPT_EXPLANATION", "TERMINOLOGY", "ASSUMPTIONS_GIVEN_DATA"}
EXECUTION_SKILLS = {"SUBSTITUTION_CALC", "ALGEBRAIC_STEPS", "UNIT_HANDLING", "FINAL_ANSWER", "MCQ_SELECTION"}
PRESENTATION_SKILLS = {"DIAGRAM_LABELING", "STRUCTURE_PRESENTATION", "OTHER"}

_CONCEPT_RE = re.compile(
    r"\b(formula|law|theorem|principle|define|definition|concept|state|stating|statement|"
    r"derivation|derive|property|properties|condition|rule|relation|expression|identify|"
    r"recognition|meaning|explain|explanation|reason|why|difference|distinguish|compar)\b",
    re.I,
)
_EXEC_RE = re.compile(
    r"\b(calculat|substitut|unit|units|value|values|solve|solving|final answer|answer|"
    r"algebra|simplif|mcq|option|correct|numeric|evaluate|compute|find|ratio|magnitude|"
    r"sign|direction|integrat|differentiat)\b",
    re.I,
)
_PRES_RE = re.compile(
    r"\b(diagram|graph|label|labelling|labeling|figure|sketch|draw|plot|table|format|neat|structure)\b",
    re.I,
)


def _classify_criterion_bucket(description: Optional[str], skill_tag: Optional[str]) -> Tuple[str, str]:
    """Return (bucket_key, resolved_skill_tag) for a CriterionScore."""
    raw_tag = (skill_tag or "").strip().upper()
    if raw_tag in CONCEPT_SKILLS:
        return "concept_gaps", raw_tag
    if raw_tag in EXECUTION_SKILLS:
        return "execution_slips", raw_tag
    if raw_tag in {"DIAGRAM_LABELING", "STRUCTURE_PRESENTATION"}:
        return "presentation", raw_tag

    desc = (description or "").strip()
    if desc:
        if _PRES_RE.search(desc):
            return "presentation", "DIAGRAM_LABELING"
        if _CONCEPT_RE.search(desc):
            return "concept_gaps", "CONCEPT_EXPLANATION"
        if _EXEC_RE.search(desc):
            return "execution_slips", "SUBSTITUTION_CALC"
    return "presentation", raw_tag or "OTHER"


def _sha256_json(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return None


def _compute_stats_from_submissions(
    db: Session,
    exam: Exam,
    submissions: List[Submission],
    enrolled_count: int,
) -> Dict[str, Any]:
    n = len(submissions)
    total_marks = float(exam.total_marks or 0.0) or 1.0
    pcts = sorted(
        round(min(100.0, max(0.0, (float(s.total_awarded_marks or 0.0) / total_marks) * 100.0)), 2)
        for s in submissions
    )

    from backend.app.services.institute_settings_service import get_institute_settings

    inst_cfg = get_institute_settings(getattr(exam, "institute_id", None), db=db)
    pass_threshold = float(inst_cfg.pass_percentage)
    mean_pct = round(sum(pcts) / n, 2) if n else 0.0
    median_pct = round(statistics.median(pcts), 2) if n else 0.0
    std_dev_pct = round(statistics.pstdev(pcts), 2) if n > 1 else 0.0
    pass_pct = round((sum(1 for p in pcts if p >= pass_threshold) / n) * 100.0, 2) if n else 0.0

    bands = {"lt40": 0, "40_60": 0, "60_80": 0, "80_plus": 0}
    for p in pcts:
        if p < pass_threshold:
            bands["lt40"] += 1
        elif p < 60.0:
            bands["40_60"] += 1
        elif p < 80.0:
            bands["60_80"] += 1
        else:
            bands["80_plus"] += 1

    sub_ids = [s.id for s in submissions]

    # Per-question stats: Difficulty p_q and Discrimination D_q
    # (Kelley 27% split only once the staff cohort reaches the n >= 15 floor).
    sub_score_map = {s.id: float(s.total_awarded_marks or 0.0) for s in submissions}
    sorted_subs = sorted(submissions, key=lambda s: sub_score_map[s.id], reverse=True)
    k = max(1, math.floor(0.27 * n)) if n >= 15 else 0
    upper_ids = {s.id for s in sorted_subs[:k]} if k else set()
    lower_ids = {s.id for s in sorted_subs[-k:]} if k else set()

    question_stats: List[Dict[str, Any]] = []
    criterion_stats: List[Dict[str, Any]] = []
    needs_review_cnt = 0

    if sub_ids:
        upper_expr = (
            func.sum(case((Answer.submission_id.in_(upper_ids), func.coalesce(Answer.awarded_marks, 0.0)), else_=0.0))
            if (n >= 15 and k > 0 and upper_ids)
            else literal(0.0)
        )
        lower_expr = (
            func.sum(case((Answer.submission_id.in_(lower_ids), func.coalesce(Answer.awarded_marks, 0.0)), else_=0.0))
            if (n >= 15 and k > 0 and lower_ids)
            else literal(0.0)
        )
        q_rows = db.execute(
            select(
                Answer.question_id,
                func.max(func.coalesce(Answer.max_marks, 0.0)),
                func.sum(func.coalesce(Answer.awarded_marks, 0.0)),
                func.sum(case((func.coalesce(Answer.is_missing, 0) == 1, 1), else_=0)),
                func.sum(case((func.coalesce(Answer.needs_review, 0) == 1, 1), else_=0)),
                upper_expr,
                lower_expr,
            )
            .where(Answer.submission_id.in_(sub_ids))
            .group_by(Answer.question_id)
            .order_by(Answer.question_id)
        ).all()

        if q_rows and hasattr(q_rows[0], "submission_id"):
            # Fallback for unit-test FakeDB returning raw Answer-like objects instead of SQL GROUP BY tuples
            q_groups: Dict[str, List[Any]] = defaultdict(list)
            for a in q_rows:
                q_groups[a.question_id].append(a)
            q_rows = [
                (
                    qid,
                    max((float(a.max_marks or 0.0) for a in q_ans), default=0.0),
                    sum(float(a.awarded_marks or 0.0) for a in q_ans),
                    sum(1 for a in q_ans if int(a.is_missing or 0) == 1),
                    sum(1 for a in q_ans if int(a.needs_review or 0) == 1),
                    sum(float(a.awarded_marks or 0.0) for a in q_ans if a.submission_id in upper_ids),
                    sum(float(a.awarded_marks or 0.0) for a in q_ans if a.submission_id in lower_ids),
                )
                for qid, q_ans in sorted(q_groups.items())
            ]

        for qid, max_raw, sum_raw, skip_raw, rev_raw, u_sum, l_sum in q_rows:
            max_m = float(max_raw or 0.0) or 1.0
            sum_awarded = float(sum_raw or 0.0)
            skip_cnt = int(skip_raw or 0)
            needs_review_cnt += int(rev_raw or 0)
            p_q = round(min(1.0, max(0.0, sum_awarded / (max(1, n) * max_m))), 3)
            skip_rate = round((skip_cnt / max(1, n)) * 100.0, 1)

            d_q: Optional[float] = None
            if n >= 15 and k > 0:
                u_avg = float(u_sum or 0.0) / k
                l_avg = float(l_sum or 0.0) / k
                d_q = round(max(-1.0, min(1.0, (u_avg - l_avg) / max_m)), 3)

            question_stats.append({
                "question_id": qid,
                "max_marks": max_m,
                "difficulty_p": p_q,
                "discrimination_d": d_q,
                "skip_rate_pct": skip_rate,
                "ambiguous_flag": bool(d_q is not None and d_q < 0.15),
            })

        crit_rows = db.execute(
            select(
                CriterionScore.criterion_id,
                CriterionScore.description,
                func.count(CriterionScore.id),
                func.sum(
                    case(
                        (
                            func.coalesce(CriterionScore.awarded_marks, 0.0)
                            < 0.5 * func.coalesce(CriterionScore.max_marks, 0.0),
                            1,
                        ),
                        else_=0,
                    )
                ),
            )
            .join(Answer, Answer.id == CriterionScore.answer_id)
            .where(Answer.submission_id.in_(sub_ids))
            .group_by(CriterionScore.criterion_id, CriterionScore.description)
        ).all()

        for cid, desc_val, attempts_raw, fail_raw in crit_rows:
            fail_cnt = int(fail_raw or 0)
            fail_rate = round((fail_cnt / max(1, n)) * 100.0, 1)
            criterion_stats.append({
                "criterion_id": cid,
                "criterion_name": (desc_val or cid or ""),
                "failure_rate_pct": fail_rate,
                "attempts": int(attempts_raw or 0),
            })
        criterion_stats.sort(key=lambda x: x["failure_rate_pct"], reverse=True)

    # Integrity stats
    revals = (
        db.scalars(select(RevaluationRequest).where(RevaluationRequest.submission_id.in_(sub_ids))).all()
        if sub_ids
        else []
    )
    resolved_revals = [r for r in revals if r.status == "RESOLVED"]
    upheld_cnt = sum(
        1
        for r in resolved_revals
        if getattr(r, "revised_marks", None) is not None
        and getattr(r, "original_marks", None) is not None
        and getattr(r, "revised_marks") > getattr(r, "original_marks")
    )

    integrity_stats = {
        "needs_review_answers": needs_review_cnt,
        "revaluation_total": len(revals),
        "revaluation_resolved": len(resolved_revals),
        "revaluation_upheld_pct": round((upheld_cnt / len(resolved_revals)) * 100.0, 1) if resolved_revals else 0.0,
    }

    hash_input = {
        "exam_id": exam.id,
        "n": n,
        "scores": [(s.id, float(s.total_awarded_marks or 0.0), s.updated_at) for s in sorted_subs],
        "revals": [(r.id, r.status, getattr(r, "revised_marks", None)) for r in revals],
    }
    return {
        "enrolled_count": enrolled_count,
        "submitted_count": n,
        "mean_pct": mean_pct,
        "median_pct": median_pct,
        "std_dev_pct": std_dev_pct,
        "pass_pct": pass_pct,
        "score_bands": bands,
        "question_stats": question_stats,
        "criterion_stats": criterion_stats[:20],
        "integrity_stats": integrity_stats,
        "data_hash": _sha256_json(hash_input),
    }


def _build_exam_topic_snapshot_payload(db: Session, exam_id: str) -> Dict[str, Any]:
    """Build compact per-(topic, student) topic snapshot JSON payload for one exam."""
    from backend.app.services.topic_tagging_service import lookup_topic_for_answer

    exam = db.scalar(select(Exam).where(Exam.id == exam_id))
    if not exam:
        return {"v": 1, "exam_id": exam_id, "rows": []}

    topic_maps = _load_topic_maps_for_exams(db, [exam_id])
    if not topic_maps.get(exam_id):
        return {"v": 1, "exam_id": exam_id, "rows": []}

    subs = db.execute(
        select(Submission.id, Submission.student_id)
        .where(Submission.exam_id == exam_id)
        .where(Submission.status.in_(["COMPLETED", "GRADED_OK"]))
    ).all()
    if not subs:
        return {"v": 1, "exam_id": exam_id, "rows": []}

    sub_by_id = {s.id: s for s in subs}
    stu_ids = list({s.student_id for s in subs if s.student_id})
    students = {
        st.id: st
        for st in db.execute(
            select(Student.id, Student.full_name, Student.roll_number, Student.batch_id)
            .where(Student.id.in_(stu_ids))
        ).all()
    }
    batch_ids = list({st.batch_id for st in students.values() if st.batch_id})
    batches = (
        {
            b.id: b
            for b in db.execute(
                select(Batch.id, Batch.name, Batch.branch_id).where(Batch.id.in_(batch_ids))
            ).all()
        }
        if batch_ids
        else {}
    )
    branch_ids = list({b.branch_id for b in batches.values() if b.branch_id} | ({exam.branch_id} if exam.branch_id else set()))
    br_names = (
        {
            br.id: br.name
            for br in db.execute(select(Branch.id, Branch.name).where(Branch.id.in_(branch_ids))).all()
        }
        if branch_ids
        else {}
    )

    answers = db.execute(
        select(
            Answer.id,
            Answer.submission_id,
            Answer.question_id,
            Answer.subquestion_id,
            Answer.max_marks,
            Answer.awarded_marks,
            Answer.is_missing,
        )
        .where(Answer.submission_id.in_(list(sub_by_id.keys())))
        .where(or_(Answer.is_extra_attempt == 0, Answer.is_extra_attempt.is_(None)))
    ).all()
    lost_ans_ids = [
        a.id for a in answers
        if float(a.awarded_marks or 0.0) < float(a.max_marks or 0.0) and int(a.is_missing or 0) == 0
    ]
    crit_by_ans = _load_criteria_by_answer(db, lost_ans_ids, include_evidence=False)

    per_stu_topic: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}
    tmap = topic_maps.get(exam_id, {})
    for a in answers:
        sub_obj = sub_by_id.get(a.submission_id)
        stu_obj = students.get(sub_obj.student_id) if sub_obj else None
        if not stu_obj:
            continue
        t_row = lookup_topic_for_answer(
            tmap,
            getattr(a, "question_id", None),
            getattr(a, "subquestion_id", None),
        )
        if not t_row:
            continue

        subj = (t_row.subject or exam.subject or "General").strip()
        ch_name = (t_row.chapter_name or "").strip()
        subtopic = (t_row.subtopic or ch_name).strip()
        key = (subj, ch_name, subtopic, stu_obj.id)
        rec = per_stu_topic.get(key)
        if not rec:
            b_obj = batches.get(stu_obj.batch_id) if stu_obj.batch_id else None
            stu_branch_id = (b_obj.branch_id or "") if b_obj else ""
            disp_branch_id = stu_branch_id or (exam.branch_id or "")
            rec = {
                "s": subj,
                "c": ch_name,
                "st": subtopic,
                "bt": t_row.book_title,
                "tp": t_row.textbook_pages,
                "sid": stu_obj.id,
                "fn": stu_obj.full_name,
                "rn": stu_obj.roll_number,
                "bid": stu_obj.batch_id or "",
                "bn": b_obj.name if b_obj else "",
                "sbrid": stu_branch_id,
                "brid": disp_branch_id,
                "brn": br_names.get(disp_branch_id, ""),
                "mm": 0.0,
                "am": 0.0,
                "ml": 0.0,
                "ls": {"concept_gaps": 0.0, "execution_slips": 0.0, "unattempted": 0.0, "presentation": 0.0},
            }
            per_stu_topic[key] = rec

        max_m = max(0.0, float(a.max_marks or 0.0))
        awd_m = max(0.0, float(a.awarded_marks or 0.0))
        lost = max(0.0, max_m - awd_m)
        rec["mm"] += max_m
        rec["am"] += awd_m
        rec["ml"] += lost
        if lost > 0:
            aloss = _answer_mistake_losses(a, crit_by_ans)
            for k, v in aloss.items():
                rec["ls"][k] += v

    rows = []
    for r in per_stu_topic.values():
        r["mm"] = round(r["mm"], 4)
        r["am"] = round(r["am"], 4)
        r["ml"] = round(r["ml"], 4)
        r["ls"] = {k: round(v, 4) for k, v in r["ls"].items()}
        rows.append(r)
    return {"v": 1, "exam_id": exam_id, "rows": rows}


def compute_exam_topic_snapshot(
    db: Session,
    exam_id: str,
    snap: Optional[ExamAnalyticsSnapshot] = None,
    *,
    persist: bool = True,
) -> Dict[str, Any]:
    """Compute, optionally persist on ExamAnalyticsSnapshot.topic_snapshot_json, and cache per-exam topic rows."""
    payload = _build_exam_topic_snapshot_payload(db, exam_id)
    if persist:
        target_snap = snap
        if target_snap is None:
            target_snap = db.scalar(
                select(ExamAnalyticsSnapshot)
                .where(ExamAnalyticsSnapshot.exam_id == exam_id)
                .where(ExamAnalyticsSnapshot.scope_key == "ALL")
            )
        if target_snap is not None:
            target_snap.topic_snapshot_json = json.dumps(payload, separators=(",", ":"))
            db.flush()
    _EXAM_TOPIC_SNAP_CACHE.set(exam_id, copy.deepcopy(payload))
    return payload


def compute_exam_snapshot(db: Session, exam_id: str) -> Optional[ExamAnalyticsSnapshot]:
    """Compute and upsert the exam-wide snapshot in `exam_analytics_snapshots`."""
    exam = db.scalar(select(Exam).where(Exam.id == exam_id))
    if not exam:
        return None
    if not exam.institute_id or not exam.branch_id:
        # Legacy/incomplete exams cannot be tenant-scoped; skip rather than
        # violating the NOT NULL scope columns on the snapshot table.
        return None

    submissions = db.execute(
        select(
            Submission.id,
            Submission.total_awarded_marks,
            Submission.updated_at,
        )
        .where(Submission.exam_id == exam_id)
        .where(Submission.status.in_(["COMPLETED", "GRADED_OK", "SUBMITTED"]))
    ).all()

    eb_batches = db.scalars(select(ExamBatch.batch_id).where(ExamBatch.exam_id == exam_id)).all()
    if eb_batches:
        enrolled_count = (
            db.scalar(
                select(func.count(Student.id))
                .where(Student.batch_id.in_(eb_batches))
            )
            or 0
        )
    else:
        enrolled_count = (
            db.scalar(
                select(func.count(Student.id))
                .join(Batch, Student.batch_id == Batch.id)
                .where(Batch.branch_id == exam.branch_id)
            )
            or 0
        )

    stats = _compute_stats_from_submissions(db, exam, submissions, enrolled_count)
    now = get_iso_now()

    snap = db.scalar(
        select(ExamAnalyticsSnapshot)
        .where(ExamAnalyticsSnapshot.exam_id == exam_id)
        .where(ExamAnalyticsSnapshot.scope_key == "ALL")
    )
    if not snap:
        snap = ExamAnalyticsSnapshot(
            id=f"eas_{uuid.uuid4().hex[:12]}",
            exam_id=exam_id,
            institute_id=exam.institute_id,
            branch_id=exam.branch_id,
            batch_id=None,
            scope_key="ALL",
            computed_at=now,
            score_bands_json="{}",
            question_stats_json="[]",
            criterion_stats_json="[]",
            integrity_stats_json="{}",
            data_hash=stats["data_hash"],
        )
        db.add(snap)

    snap.enrolled_count = stats["enrolled_count"]
    snap.submitted_count = stats["submitted_count"]
    snap.mean_pct = stats["mean_pct"]
    snap.median_pct = stats["median_pct"]
    snap.std_dev_pct = stats["std_dev_pct"]
    snap.pass_pct = stats["pass_pct"]
    snap.score_bands_json = json.dumps(stats["score_bands"])
    snap.question_stats_json = json.dumps(stats["question_stats"])
    snap.criterion_stats_json = json.dumps(stats["criterion_stats"])
    snap.integrity_stats_json = json.dumps(stats["integrity_stats"])
    snap.data_hash = stats["data_hash"]
    snap.computed_at = now
    db.flush()

    # Stage 1 lazy fallback: tag exam questions once during snapshot/publish if not yet tagged
    try:
        has_topics = db.scalar(
            select(ExamQuestionTopic.id).where(ExamQuestionTopic.exam_id == exam_id).limit(1)
        )
        if not has_topics:
            from backend.app.services.topic_tagging_service import tag_exam_questions
            with db.begin_nested():
                tag_exam_questions(db, exam_id)
    except Exception as exc:
        logger.warning("Lazy topic tagging skipped for %s: %s", exam_id, exc)

    try:
        topic_payload = _build_exam_topic_snapshot_payload(db, exam_id)
        snap.topic_snapshot_json = json.dumps(topic_payload, separators=(",", ":"))
        db.flush()
        _EXAM_TOPIC_SNAP_CACHE.set(exam_id, copy.deepcopy(topic_payload))
    except Exception as exc:
        logger.warning("Failed to build topic snapshot for %s: %s", exam_id, exc)

    return snap


def invalidate_exam_snapshot(db: Session, exam_id: str) -> None:
    """Recompute exam snapshot synchronously on publish/override/revaluation."""
    invalidate_analytics_ram_caches(exam_id)
    try:
        # Isolate the snapshot upsert in a SAVEPOINT so a failure here can never
        # poison the caller's transaction (e.g. start-evaluation commit).
        with db.begin_nested():
            compute_exam_snapshot(db, exam_id)
    except Exception:
        logger.exception("Failed to recompute exam analytics snapshot for %s", exam_id)
    finally:
        invalidate_analytics_ram_caches(exam_id)


def get_student_analytics(db: Session, student_id: str) -> Dict[str, Any]:
    """Layer 1 student analytics: own published data only, zero peer/rank data."""
    subs = db.execute(
        select(
            Submission.id,
            Submission.exam_id,
            Submission.total_awarded_marks,
        )
        .where(Submission.student_id == student_id)
        .where(Submission.status.in_(["COMPLETED", "GRADED_OK"]))
        .order_by(Submission.created_at.asc())
    ).all()

    exam_ids = [s.exam_id for s in subs]
    exams = (
        {e.id: e for e in db.scalars(select(Exam).where(Exam.id.in_(exam_ids))).all()}
        if exam_ids
        else {}
    )

    trajectory: List[Dict[str, Any]] = []
    published_subs: List[Submission] = []
    for s in subs:
        ex = exams.get(s.exam_id)
        if not ex or not ex.is_published:
            continue
        published_subs.append(s)
        total = float(ex.total_marks or 0.0) or 1.0
        awarded = float(s.total_awarded_marks or 0.0)
        pct = round(min(100.0, max(0.0, (awarded / total) * 100.0)), 1)
        trajectory.append({
            "exam_id": ex.id,
            "exam_title": ex.title,
            "subject": ex.subject,
            "date": ex.published_at or ex.created_at,
            "awarded_marks": awarded,
            "total_marks": total,
            "percentage": pct,
        })

    pcts = [t["percentage"] for t in trajectory]
    avg_pct = round(sum(pcts) / len(pcts), 1) if pcts else 0.0
    consistency = round(max(0.0, 100.0 - (statistics.pstdev(pcts) if len(pcts) > 1 else 0.0)), 1) if pcts else 0.0

    pub_sub_ids = [s.id for s in published_subs]
    answers = (
        db.execute(select(*_ANSWER_PAGE_COLS).where(Answer.submission_id.in_(pub_sub_ids))).all()
        if pub_sub_ids
        else []
    )
    ans_ids = [a.id for a in answers]
    criteria = (
        db.execute(
            select(*_CRITERION_PAGE_COLS).where(CriterionScore.answer_id.in_(ans_ids))
        ).all()
        if ans_ids
        else []
    )

    # Attempt rate, Accuracy, Best-of-N waste
    total_exam_marks = sum(t["total_marks"] for t in trajectory) or 1.0
    non_extra = [a for a in answers if int(getattr(a, "is_extra_attempt", 0) or 0) == 0]
    attempted_non_extra = [a for a in non_extra if int(a.is_missing or 0) == 0]
    attempted_max = sum(float(a.max_marks or 0.0) for a in attempted_non_extra)
    attempted_awarded = sum(float(a.awarded_marks or 0.0) for a in attempted_non_extra)

    attempt_rate = round(min(100.0, (attempted_max / total_exam_marks) * 100.0), 1) if trajectory else 0.0
    accuracy = round(min(100.0, (attempted_awarded / attempted_max) * 100.0), 1) if attempted_max > 0 else 0.0

    # Lost-marks autopsy (4 buckets + granular per-category question items)
    sub_by_id = {s.id: s for s in published_subs}
    ans_by_id = {a.id: a for a in non_extra}
    buckets = {
        "unattempted": 0.0,
        "concept_gaps": 0.0,
        "execution_slips": 0.0,
        "presentation": 0.0,
    }
    bucket_items: Dict[str, List[Dict[str, Any]]] = {
        "unattempted": [],
        "concept_gaps": [],
        "execution_slips": [],
        "presentation": [],
    }
    unattempted_loss = 0.0
    for a in non_extra:
        if int(a.is_missing or 0) == 1:
            lost = max(0.0, float(a.max_marks or 0.0) - float(a.awarded_marks or 0.0))
            if lost <= 0:
                continue
            unattempted_loss += lost
            sub_obj = sub_by_id.get(a.submission_id)
            ex_obj = exams.get(sub_obj.exam_id) if sub_obj else None
            bucket_items["unattempted"].append({
                "submission_id": a.submission_id,
                "exam_title": ex_obj.title if ex_obj else "Exam",
                "subject": ex_obj.subject if ex_obj else "",
                "question_number": str(getattr(a, "question_id", None) or getattr(a, "question_number", "") or ""),
                "awarded_marks": round(float(a.awarded_marks or 0.0), 1),
                "max_marks": round(float(a.max_marks or 0.0), 1),
                "lost_marks": round(lost, 1),
                "reason": "Unattempted question",
            })
    buckets["unattempted"] = round(unattempted_loss, 1)

    non_extra_ids = {a.id for a in non_extra if int(a.is_missing or 0) == 0}
    topic_agg: Dict[tuple, Dict[str, Any]] = {}
    for c in criteria:
        if c.answer_id not in non_extra_ids:
            continue
        lost = max(0.0, float(c.max_marks or 0.0) - float(c.awarded_marks or 0.0))
        if lost <= 0:
            continue
        bucket_key, skill = _classify_criterion_bucket(
            getattr(c, "description", None),
            getattr(c, "skill_tag", None),
        )
        buckets[bucket_key] += lost
        ans_obj = ans_by_id.get(c.answer_id)
        sub_obj = sub_by_id.get(ans_obj.submission_id) if ans_obj else None
        ex_obj = exams.get(sub_obj.exam_id) if sub_obj else None
        bucket_items[bucket_key].append(1)

        subj = (ex_obj.subject if ex_obj else "") or "General"
        topic_label = (skill or bucket_key).replace("_", " ").title()
        agg_key = (subj, topic_label)
        entry = topic_agg.get(agg_key)
        if not entry:
            entry = {
                "subject": subj,
                "topic": topic_label,
                "skill_tag": skill,
                "lost_marks": 0.0,
                "question_ids": set(),
                "exam_ids": set(),
            }
            topic_agg[agg_key] = entry
        entry["lost_marks"] += lost
        if ans_obj:
            entry["question_ids"].add(ans_obj.id)
        if ex_obj:
            entry["exam_ids"].add(ex_obj.id)

    for k in buckets:
        buckets[k] = round(buckets[k], 1)

    recovery_candidates = [
        {
            "subject": v["subject"],
            "topic": v["topic"],
            "skill_tag": v["skill_tag"],
            "lost_marks": round(v["lost_marks"], 1),
            "question_count": len(v["question_ids"]),
            "exam_count": len(v["exam_ids"]),
            "criterion": f"{v['topic']} ({len(v['question_ids'])} question{'s' if len(v['question_ids']) != 1 else ''} across {len(v['exam_ids'])} exam{'s' if len(v['exam_ids']) != 1 else ''})",
        }
        for v in topic_agg.values()
    ]
    recovery_candidates.sort(key=lambda x: x["lost_marks"], reverse=True)
    top_recovery = recovery_candidates[:4]

    top_weak_topics: List[Dict[str, Any]] = []
    try:
        tr = get_student_topic_revision(db, student_id)
        top_weak_topics = [
            {
                "subject": t["subject"],
                "chapter_name": t["chapter_name"],
                "subtopic": t["subtopic"],
                "textbook_pages": t["textbook_pages"],
                "marks_lost": t["marks_lost"],
                "mastery_pct": t["mastery_pct"],
                "dominant_mistake": t["dominant_mistake"],
                "priority_tag": t["priority_tag"],
            }
            for t in (tr.get("topics") or [])[:4]
        ]
    except Exception:
        top_weak_topics = []

    payload = {
        "student_id": student_id,
        "exams_count": len(trajectory),
        "average_pct": avg_pct,
        "consistency_score": consistency,
        "attempt_rate_pct": attempt_rate,
        "accuracy_pct": accuracy,
        "trajectory": trajectory,
        "lost_marks_autopsy": [
            {"bucket": "Unattempted", "marks": buckets["unattempted"], "lost_marks": buckets["unattempted"], "count": len(bucket_items["unattempted"])},
            {"bucket": "Concept Gaps", "marks": buckets["concept_gaps"], "lost_marks": buckets["concept_gaps"], "count": len(bucket_items["concept_gaps"])},
            {"bucket": "Execution Slips", "marks": buckets["execution_slips"], "lost_marks": buckets["execution_slips"], "count": len(bucket_items["execution_slips"])},
            {"bucket": "Presentation", "marks": buckets["presentation"], "lost_marks": buckets["presentation"], "count": len(bucket_items["presentation"])},
        ],
        "top_recovery_opportunities": top_recovery,
        "top_weak_topics": top_weak_topics,
    }
    payload["data_hash"] = _sha256_json(payload)
    return payload


def get_student_autopsy_items(
    db: Session, student_id: str, bucket: str
) -> Dict[str, Any]:
    """On-demand granular lost-marks items for one autopsy bucket."""
    bucket_map = {
        "unattempted": "unattempted",
        "concept gaps": "concept_gaps",
        "concept_gaps": "concept_gaps",
        "execution slips": "execution_slips",
        "execution_slips": "execution_slips",
        "presentation": "presentation",
    }
    target_key = bucket_map.get((bucket or "").strip().lower())
    if not target_key:
        return {"bucket": bucket, "items": [], "total_lost_marks": 0.0}

    subs = db.scalars(
        select(Submission)
        .options(defer(Submission.stage1_extraction_json))
        .where(Submission.student_id == student_id)
        .where(Submission.status == "COMPLETED")
        .order_by(desc(Submission.submitted_at))
    ).all()
    if not subs:
        return {"bucket": bucket, "items": [], "total_lost_marks": 0.0}

    exam_ids = list({s.exam_id for s in subs})
    exams = {
        e.id: e
        for e in db.scalars(select(Exam).where(Exam.id.in_(exam_ids))).all()
        if e.is_published
    }
    pub_subs = [s for s in subs if s.exam_id in exams]
    if not pub_subs:
        return {"bucket": bucket, "items": [], "total_lost_marks": 0.0}

    sub_by_id = {s.id: s for s in pub_subs}
    answers = db.execute(
        select(*_ANSWER_PAGE_COLS).where(Answer.submission_id.in_(list(sub_by_id.keys())))
    ).all()
    non_extra = [a for a in answers if int(getattr(a, "is_extra_attempt", 0) or 0) == 0]
    items: List[Dict[str, Any]] = []

    if target_key == "unattempted":
        for a in non_extra:
            if int(a.is_missing or 0) != 1:
                continue
            lost = max(0.0, float(a.max_marks or 0.0) - float(a.awarded_marks or 0.0))
            if lost <= 0:
                continue
            sub_obj = sub_by_id.get(a.submission_id)
            ex_obj = exams.get(sub_obj.exam_id) if sub_obj else None
            items.append({
                "submission_id": a.submission_id,
                "answer_id": a.id,
                "page_number": a.page_number,
                "exam_title": ex_obj.title if ex_obj else "Exam",
                "subject": ex_obj.subject if ex_obj else "",
                "question_number": str(getattr(a, "question_id", None) or getattr(a, "question_number", "") or ""),
                "awarded_marks": round(float(a.awarded_marks or 0.0), 1),
                "max_marks": round(float(a.max_marks or 0.0), 1),
                "lost_marks": round(lost, 1),
                "reason": "Unattempted question",
            })
    else:
        ans_by_id = {a.id: a for a in non_extra if int(a.is_missing or 0) == 0}
        if ans_by_id:
            criteria = db.execute(
                select(*_CRITERION_PAGE_COLS).where(
                    CriterionScore.answer_id.in_(list(ans_by_id.keys()))
                )
            ).all()
            for c in criteria:
                lost = max(0.0, float(c.max_marks or 0.0) - float(c.awarded_marks or 0.0))
                if lost <= 0:
                    continue
                b_key, _skill = _classify_criterion_bucket(
                    getattr(c, "description", None),
                    getattr(c, "skill_tag", None),
                )
                if b_key != target_key:
                    continue
                ans_obj = ans_by_id.get(c.answer_id)
                sub_obj = sub_by_id.get(ans_obj.submission_id) if ans_obj else None
                ex_obj = exams.get(sub_obj.exam_id) if sub_obj else None
                items.append({
                    "submission_id": ans_obj.submission_id if ans_obj else None,
                    "answer_id": ans_obj.id if ans_obj else None,
                    "page_number": ans_obj.page_number if ans_obj else None,
                    "exam_title": ex_obj.title if ex_obj else "Exam",
                    "subject": ex_obj.subject if ex_obj else "",
                    "question_number": str(getattr(ans_obj, "question_id", None) or getattr(ans_obj, "question_number", "") or "") if ans_obj else "",
                    "awarded_marks": round(float(c.awarded_marks or 0.0), 1),
                    "max_marks": round(float(c.max_marks or 0.0), 1),
                    "lost_marks": round(lost, 1),
                    "reason": c.description or getattr(c, "feedback", None) or c.criterion_id or "Criterion deduction",
                })

    items.sort(key=lambda x: x["lost_marks"], reverse=True)
    return {
        "bucket": bucket,
        "count": len(items),
        "total_lost_marks": round(sum(i["lost_marks"] for i in items), 1),
        "items": items,
    }


def get_parent_analytics(db: Session, parent_user_id: str, student_id: str) -> Dict[str, Any]:
    """Layer 1 parent analytics: verified link, anonymized batch avg only when n >= 10."""
    link = db.scalar(
        select(ParentStudent)
        .where(ParentStudent.parent_user_id == parent_user_id)
        .where(ParentStudent.student_id == student_id)
        .where(ParentStudent.is_active == 1)
    )
    if not link:
        raise PermissionError("Parent is not linked to this student")

    student_data = get_student_analytics(db, student_id)
    trajectory = student_data["trajectory"]

    # Enrich trajectory with anonymized batch average ONLY when submitted_count >= 10 (single batched query)
    traj_exam_ids = list({item["exam_id"] for item in trajectory if item.get("exam_id")})
    snap_by_exam = (
        {
            row.exam_id: row
            for row in db.execute(
                select(
                    ExamAnalyticsSnapshot.exam_id,
                    ExamAnalyticsSnapshot.submitted_count,
                    ExamAnalyticsSnapshot.mean_pct,
                    ExamAnalyticsSnapshot.median_pct,
                )
                .where(ExamAnalyticsSnapshot.exam_id.in_(traj_exam_ids))
                .where(ExamAnalyticsSnapshot.scope_key == "ALL")
            ).all()
        }
        if traj_exam_ids
        else {}
    )
    for item in trajectory:
        snap = snap_by_exam.get(item["exam_id"])
        if snap and snap.submitted_count >= 10:
            item["batch_average_pct"] = round(snap.mean_pct, 1)
            median_pct = getattr(snap, "median_pct", None)
            item["batch_median_pct"] = round(float(median_pct), 1) if median_pct is not None else None
            item["batch_sample_n"] = int(snap.submitted_count)
        else:
            item["batch_average_pct"] = None
            item["batch_median_pct"] = None
            item["batch_sample_n"] = int(snap.submitted_count) if snap else 0

    # Traffic-light pulse
    from backend.app.services.institute_settings_service import get_institute_settings

    pass_threshold = float(get_institute_settings(link.institute_id, db=db).pass_percentage)
    last3 = [t["percentage"] for t in trajectory[-3:]]
    slope = (last3[-1] - last3[0]) if len(last3) >= 2 else 0.0
    latest_pct = last3[-1] if last3 else 0.0
    if len(last3) >= 2 and slope >= 5.0:
        pulse = "IMPROVING"
    elif (len(last3) >= 2 and slope <= -5.0) or (last3 and latest_pct < pass_threshold):
        pulse = "NEEDS_ATTENTION"
    else:
        pulse = "STEADY"

    payload = {
        "student_id": student_id,
        "pulse": pulse,
        "average_pct": student_data["average_pct"],
        # Child's own effort/accuracy metrics; contain no peer data, so parents may see them.
        "consistency_score": float(student_data.get("consistency_score") or 0.0),
        "attempt_rate_pct": float(student_data.get("attempt_rate_pct") or 0.0),
        "accuracy_pct": float(student_data.get("accuracy_pct") or 0.0),
        "trajectory": trajectory,
        "root_cause_bars": student_data["lost_marks_autopsy"],
        "lost_marks_autopsy": student_data["lost_marks_autopsy"],
        "top_recovery_opportunities": student_data.get("top_recovery_opportunities", []),
        "top_weak_topics": student_data.get("top_weak_topics", []),
    }
    payload["data_hash"] = _sha256_json(payload)
    return payload


def _submission_pct(sub: Submission, exam_total: Optional[float]) -> Optional[float]:
    """Percentage for one paper, tolerating a corrupt exam total.

    The stored submission percentage is authoritative; the exam row is only a
    fallback. One test-institute exam carries total_marks=2 while its submissions
    were out of 50, which made a CET-2 batch mean 2008.9% and hid every at-risk
    student in that batch.
    """
    stored = getattr(sub, "percentage", None)
    if stored is not None:
        try:
            value = float(stored)
        except (TypeError, ValueError):
            value = None
        if value is not None and 0.0 <= value <= 100.0:
            return round(value, 1)
    awarded = float(getattr(sub, "total_awarded_marks", 0) or 0.0)
    max_marks = float(getattr(sub, "max_marks", 0) or 0.0)
    if max_marks > 0:
        return round(min(100.0, max(0.0, awarded / max_marks * 100.0)), 1)
    if exam_total:
        return round(min(100.0, max(0.0, awarded / float(exam_total) * 100.0)), 1)
    return None


def get_branch_analytics(
    db: Session,
    institute_id: str,
    branch_id: str,
    batch_id: Optional[str] = None,
    include_weak_topics: bool = False,
) -> Dict[str, Any]:
    """Layer 1 branch manager analytics: score bands, at-risk radar, integrity KPIs."""
    # The display list stays capped, but the count must be the true number of
    # published exams: counting a .limit(10) list reported 10 for a branch with 14.
    published_exams_count = db.scalar(
        select(func.count(Exam.id))
        .where(Exam.institute_id == institute_id)
        .where(Exam.branch_id == branch_id)
        .where(Exam.is_published == 1)
    ) or 0
    exams = db.scalars(
        select(Exam)
        .where(Exam.institute_id == institute_id)
        .where(Exam.branch_id == branch_id)
        .where(Exam.is_published == 1)
        .order_by(desc(Exam.created_at))
        .limit(10)
    ).all()

    exam_ids = [e.id for e in exams]

    # Aggregate score bands from latest published exam snapshot (compute on-demand if missing)
    # Only read needed scalar/band columns for exams[0]; never pull topic_snapshot_json across 10 exams.
    latest_snap = (
        db.execute(
            select(
                ExamAnalyticsSnapshot.score_bands_json,
                ExamAnalyticsSnapshot.mean_pct,
                ExamAnalyticsSnapshot.pass_pct,
                ExamAnalyticsSnapshot.submitted_count,
            )
            .where(ExamAnalyticsSnapshot.exam_id == exams[0].id)
            .where(ExamAnalyticsSnapshot.scope_key == "ALL")
        ).first()
        if exams
        else None
    )
    if exams and not latest_snap:
        latest_snap = compute_exam_snapshot(db, exams[0].id)
        db.commit()
    bands_json = latest_snap.score_bands_json if latest_snap else None
    bands = json.loads(bands_json) if bands_json else {"lt40": 0, "40_60": 0, "60_80": 0, "80_plus": 0}

    # At-risk student radar (rolling avg < 40%)
    stu_query = (
        select(Student)
        .join(Batch, Student.batch_id == Batch.id)
        .where(Batch.branch_id == branch_id)
    )
    if batch_id:
        stu_query = stu_query.where(Student.batch_id == batch_id)
    students = db.scalars(stu_query).all()
    stu_ids = [s.id for s in students]

    subs = (
        db.execute(
            select(
                Submission.student_id,
                Submission.exam_id,
                Submission.percentage,
                Submission.total_awarded_marks,
                Submission.max_marks,
            )
            .where(Submission.student_id.in_(stu_ids))
            .where(Submission.exam_id.in_(exam_ids))
            .where(Submission.status.in_(["COMPLETED", "GRADED_OK"]))
        ).all()
        if stu_ids and exam_ids
        else []
    )
    exam_map = {e.id: e for e in exams}
    # Chronological key per exam: a drop is only meaningful in exam order, and the
    # submissions query has no ORDER BY, so [0] and [-1] were arbitrary papers.
    exam_order = {
        e.id: str(e.published_at or e.created_at or "") for e in exams
    }
    stu_pcts: Dict[str, List[Tuple[str, float]]] = defaultdict(list)
    for s in subs:
        ex = exam_map.get(s.exam_id)
        if not ex:
            continue
        pct = _submission_pct(s, ex.total_marks)
        if pct is not None:
            stu_pcts[s.student_id].append((exam_order.get(s.exam_id, ""), pct))

    from backend.app.services.institute_settings_service import get_institute_settings

    inst_cfg = get_institute_settings(institute_id, db=db)
    pass_threshold = float(inst_cfg.pass_percentage)
    distinction_threshold = float(inst_cfg.distinction_percentage)

    at_risk: List[Dict[str, Any]] = []
    for st in students:
        series = sorted(stu_pcts.get(st.id, []), key=lambda row: row[0])
        if not series:
            continue
        plist = [pct for _, pct in series]
        avg_p = round(sum(plist) / len(plist), 1)
        delta = round(plist[-1] - plist[0], 1) if len(plist) >= 2 else 0.0
        low_average = avg_p < pass_threshold
        dropped = len(plist) >= 2 and delta <= -10.0
        if not (low_average or dropped):
            continue
        at_risk.append({
            "student_id": st.id,
            "full_name": st.full_name,
            "roll_number": st.roll_number,
            "average_pct": avg_p,
            "exams_count": len(plist),
            "trend_delta_pp": delta,
            "reason": (
                f"rolling average below {pass_threshold:g}%"
                if low_average
                else "10-point drop across exams"
            ),
            "parent_registered": bool(getattr(st, "parent_phone", None)),
        })
    at_risk.sort(key=lambda row: (row["average_pct"], str(row["full_name"] or "")))

    # "Who is consistently doing well" had no list at all, only the at-risk radar.
    performers: List[Dict[str, Any]] = []
    for st in students:
        series = sorted(stu_pcts.get(st.id, []), key=lambda row: row[0])
        if len(series) < 2:
            continue
        plist = [pct for _, pct in series]
        avg_p = round(sum(plist) / len(plist), 1)
        if avg_p < 60.0:
            continue
        performers.append(
            {
                "student_id": st.id,
                "full_name": st.full_name,
                "roll_number": st.roll_number,
                "average_pct": avg_p,
                "lowest_pct": round(min(plist), 1),
                "exams_count": len(plist),
                "trend_delta_pp": round(plist[-1] - plist[0], 1),
                "consistent": bool(min(plist) >= 50.0),
            }
        )
    performers.sort(key=lambda row: row["average_pct"], reverse=True)

    parent_adopted = sum(1 for st in students if getattr(st, "parent_phone", None))
    adoption_pct = round((parent_adopted / len(students)) * 100.0, 1) if students else 0.0

    student_ids = [st.id for st in students]
    user_ids = [st.user_id for st in students if getattr(st, "user_id", None)]
    # "How many in my branch connected Google Drive / linked a parent account" had no
    # field at all, so Mark answered "not in context" to two everyday questions.
    drive_connected = (
        db.scalar(
            select(func.count(func.distinct(GoogleStorageConnection.user_id)))
            .where(GoogleStorageConnection.user_id.in_(user_ids))
            .where(GoogleStorageConnection.is_active == 1)
        )
        or 0
        if user_ids
        else 0
    )
    parent_linked = (
        db.scalar(
            select(func.count(func.distinct(ParentStudent.student_id)))
            .where(ParentStudent.student_id.in_(student_ids))
            .where(ParentStudent.is_active == 1)
        )
        or 0
        if student_ids
        else 0
    )

    # Per-batch performance, so "CET 2 batch ka performance" is answerable without
    # guessing which batch the manager means.
    batch_rows = db.scalars(select(Batch).where(Batch.branch_id == branch_id)).all()
    batch_stats: List[Dict[str, Any]] = []
    for batch in batch_rows:
        members = [st for st in students if st.batch_id == batch.id]
        averages: List[float] = []
        for st in members:
            series = stu_pcts.get(st.id) or []
            if series:
                averages.append(round(sum(pct for _, pct in series) / len(series), 1))
        batch_stats.append(
            {
                "batch_id": batch.id,
                "batch_name": batch.name,
                "students": len(members),
                "students_with_results": len(averages),
                "mean_pct": round(sum(averages) / len(averages), 1) if averages else None,
                "pass_pct": round(
                    100.0 * sum(1 for value in averages if value >= pass_threshold) / len(averages), 1
                )
                if averages
                else None,
                "at_risk_count": sum(1 for row in at_risk if row["student_id"] in {m.id for m in members}),
            }
        )
    batch_stats.sort(key=lambda row: str(row["batch_name"] or ""))

    top_weak_topics: List[Dict[str, Any]] = []
    if include_weak_topics:
        try:
            ct = get_cohort_topic_attention(
                db, institute_id=institute_id, branch_id=branch_id, batch_id=batch_id
            )
            top_weak_topics = [
                {
                    "subject": t["subject"],
                    "chapter_name": t["chapter_name"],
                    "subtopic": t["subtopic"],
                    "textbook_pages": t["textbook_pages"],
                    "struggling_pct": t["struggling_pct"],
                    "students_struggling": t["students_struggling"],
                    "students_tested": t["students_tested"],
                    "dominant_mistake": t["dominant_mistake"],
                    "recommended_action": t["recommended_action"],
                }
                for t in (ct.get("topics") or [])[:4]
            ]
        except Exception:
            top_weak_topics = []

    payload = {
        "branch_id": branch_id,
        "published_exams_count": int(published_exams_count),
        "pass_percentage": pass_threshold,
        "distinction_percentage": distinction_threshold,
        "latest_exam": {
            "exam_id": exams[0].id,
            "title": exams[0].title,
            "mean_pct": latest_snap.mean_pct if latest_snap else 0.0,
            "pass_pct": latest_snap.pass_pct if latest_snap else 0.0,
            "submitted_count": latest_snap.submitted_count if latest_snap else 0,
        }
        if exams
        else None,
        "score_bands": [
            {"band": f"<{pass_threshold:g}%", "count": bands.get("lt40", 0)},
            {"band": f"{pass_threshold:g}-60%", "count": bands.get("40_60", 0)},
            {"band": "60-80%", "count": bands.get("60_80", 0)},
            {"band": "80%+", "count": bands.get("80_plus", 0)},
        ],
        "at_risk_students": at_risk[:25],
        "top_performers": performers[:5],
        "parent_adoption_pct": adoption_pct,
        "parent_linked_students": int(parent_linked),
        "drive_connected_students": int(drive_connected),
        "batches": batch_stats,
        "top_weak_topics": top_weak_topics,
        "window_basis": "last 10 published exams",
        "total_students": len(students),
    }
    payload["data_hash"] = _sha256_json(payload)
    return payload


def get_exam_item_analysis(db: Session, exam_id: str) -> Optional[Dict[str, Any]]:
    snap = db.scalar(
        select(ExamAnalyticsSnapshot)
        .where(ExamAnalyticsSnapshot.exam_id == exam_id)
        .where(ExamAnalyticsSnapshot.scope_key == "ALL")
    )
    if not snap:
        snap = compute_exam_snapshot(db, exam_id)
    if not snap:
        return None
    return {
        "exam_id": exam_id,
        "submitted_count": snap.submitted_count,
        "mean_pct": snap.mean_pct,
        "median_pct": snap.median_pct,
        "std_dev_pct": snap.std_dev_pct,
        "pass_pct": snap.pass_pct,
        "question_stats": json.loads(snap.question_stats_json),
        "criterion_stats": json.loads(snap.criterion_stats_json),
        "integrity_stats": json.loads(snap.integrity_stats_json),
    }


def get_executive_analytics(
    db: Session,
    institute_id: Optional[str] = None,
    include_weak_topics: bool = False,
) -> Dict[str, Any]:
    """Layer 1 Director-only cross-branch executive rollup."""
    br_query = select(Branch)
    if institute_id:
        br_query = br_query.where(Branch.institute_id == institute_id)
    branches = db.scalars(br_query).all()
    matrix: List[Dict[str, Any]] = []
    for br in branches:
        snaps = db.execute(
            select(
                ExamAnalyticsSnapshot.mean_pct,
                ExamAnalyticsSnapshot.pass_pct,
                ExamAnalyticsSnapshot.computed_at,
            )
            .where(ExamAnalyticsSnapshot.branch_id == br.id)
            .where(ExamAnalyticsSnapshot.scope_key == "ALL")
            .order_by(desc(ExamAnalyticsSnapshot.computed_at))
            .limit(10)
        ).all()
        if not snaps:
            pub_exams = db.scalars(
                select(Exam)
                .where(Exam.branch_id == br.id)
                .where(Exam.is_published == 1)
                .order_by(desc(Exam.created_at))
                .limit(5)
            ).all()
            for pe in pub_exams:
                s = compute_exam_snapshot(db, pe.id)
                if s:
                    snaps.append(s)
        mean_avg = round(sum(s.mean_pct for s in snaps) / len(snaps), 1) if snaps else 0.0
        pass_avg = round(sum(s.pass_pct for s in snaps) / len(snaps), 1) if snaps else 0.0
        value_add = 0.0
        if len(snaps) >= 4:
            first2 = sum(s.mean_pct for s in snaps[-2:]) / 2.0
            last2 = sum(s.mean_pct for s in snaps[:2]) / 2.0
            value_add = round(last2 - first2, 1)
        matrix.append({
            "branch_id": br.id,
            "branch_name": br.name,
            "exams_count": len(snaps),
            "mean_pct": mean_avg,
            "pass_pct": pass_avg,
            "value_add_pct": value_add,
        })
    top_weak_topics: List[Dict[str, Any]] = []
    if include_weak_topics:
        try:
            em = get_executive_topic_matrix(db, institute_id=institute_id)
            top_weak_topics = [
                {
                    "subject": t["subject"],
                    "chapter_name": t["chapter_name"],
                    "textbook_pages": t["textbook_pages"],
                    "overall_struggling_pct": t["overall_struggling_pct"],
                    "overall_mastery_pct": t["overall_mastery_pct"],
                    "dominant_mistake": t["dominant_mistake"],
                    "scope_signal": t["scope_signal"],
                }
                for t in (em.get("topics") or [])[:4]
            ]
        except Exception:
            top_weak_topics = []

    payload = {"institute_id": institute_id, "branches": matrix, "top_weak_topics": top_weak_topics}
    payload["data_hash"] = _sha256_json(payload)
    return payload


def get_or_generate_ai_overview(
    db: Optional[Session],
    *,
    institute_id: str,
    scope_type: str,
    scope_id: str,
    exam_id: Optional[str],
    lang: str,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """Layer 2 hash-cached AI Overview briefing using gemini-3.5-flash-lite (with deterministic fallback)."""
    from backend.app.config import settings
    from backend.app.db.models import ApiUsageEvent
    from backend.app.db.session import get_session

    from backend.app.chat.key_pool import get_ordered_chat_keys, mark_key_unhealthy

    exam_key = exam_id or "ALL"
    base_hash = payload.get("data_hash") or _sha256_json(payload)
    data_hash = _sha256_json({"v": 4, "scope_type": scope_type, "base": base_hash})
    keys = get_ordered_chat_keys()
    has_keys = bool(keys)

    def _read_cache(sess: Session):
        return sess.scalar(
            select(AnalyticsAiSummary)
            .where(AnalyticsAiSummary.scope_type == scope_type)
            .where(AnalyticsAiSummary.scope_id == scope_id)
            .where(AnalyticsAiSummary.exam_key == exam_key)
            .where(AnalyticsAiSummary.lang == lang)
        )

    if db is not None:
        cached = _read_cache(db)
    else:
        with get_session() as read_db:
            cached = _read_cache(read_db)

    if cached and cached.data_hash == data_hash and (
        cached.model_name != "deterministic-v1" or not has_keys
    ):
        return {
            "cached": True,
            "lang": lang,
            "model_name": cached.model_name,
            "generated_at": cached.generated_at,
            **json.loads(cached.summary_json),
        }

    # Try live Gemini 3.5 Flash Lite generation with multi-key failover (no DB session held)
    model_used = "deterministic-v1"
    summary: Optional[Dict[str, Any]] = None
    in_tokens = 0
    out_tokens = 0

    if keys:
        from google import genai
        from google.genai import types

        model_name = os.getenv("CHAT_MODEL", "gemini-3.5-flash-lite")
        lang_name = {"en": "English", "hi": "Hindi (Devanagari)", "mr": "Marathi (Devanagari)"}.get(
            lang, "English"
        )
        audience_rule = (
            "Audience: The student themselves. Speak like a friendly, encouraging study mentor—address the student directly as 'you' / 'your' (NEVER say 'your child' or 'the student') and use plain, everyday language instead of dry grading jargon."
            if scope_type == "STUDENT_EXAM"
            else (
                "Audience: The student's parent/guardian. Speak in warm, plain, supportive language without technical grading jargon, referring to student_name or 'your child' naturally."
                if scope_type == "PARENT_EXAM"
                else "Audience: Academic administrator/director. Refer to branch_name and exam titles concisely."
            )
        )
        prompt = (
            f"Generate a concise academic analytics briefing in {lang_name} for scope={scope_type}.\n"
            f"{audience_rule}\n"
            f"Never cite raw database IDs like stu_test_001 or br_....\n"
            f"Return ONLY valid JSON with keys:\n"
            f'- "headline": short 1-sentence summary citing exact % or marks from the data\n'
            f'- "status_badge": one of IMPROVING | STEADY | ATTENTION_NEEDED\n'
            f'- "bullets": array of 2-3 short, factual bullet strings strictly from the JSON numbers (include top lost-marks autopsy bucket, recovery topic, and Cohort/Student Topic Attention Radar chapters when present)\n'
            f'- "action_items": array of 1-2 actionable next steps\n\n'
            f"ANALYTICS_DATA:\n{json.dumps(payload, default=str)[:5500]}"
        )
        for api_key in keys:
            try:
                client = genai.Client(api_key=api_key)
                resp = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        temperature=0.2,
                        max_output_tokens=600,
                        response_mime_type="application/json",
                    ),
                )
                parsed = json.loads((resp.text or "{}").strip())
                if isinstance(parsed, dict) and parsed.get("headline") and isinstance(parsed.get("bullets"), list):
                    summary = {
                        "headline": str(parsed["headline"]),
                        "status_badge": str(parsed.get("status_badge") or "STEADY"),
                        "bullets": [str(b) for b in parsed["bullets"][:4]],
                        "action_items": [str(a) for a in (parsed.get("action_items") or [])[:3]],
                    }
                    model_used = model_name
                    usage = getattr(resp, "usage_metadata", None)
                    if usage is not None:
                        in_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
                        out_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
                    break
            except Exception as exc:
                mark_key_unhealthy(api_key)
                logging.getLogger(__name__).warning("AI Overview key ...%s failed (%s): %s", api_key[-4:], scope_type, exc)

    if summary is None:
        # Deterministic fallback if API unavailable or invalid JSON
        avg = (
            payload.get("average_pct")
            or (payload.get("latest_exam") or {}).get("mean_pct")
            or (
                round(
                    sum(b.get("mean_pct", 0) for b in (payload.get("branches") or []))
                    / max(1, len(payload.get("branches") or [])),
                    1,
                )
                if payload.get("branches")
                else 0.0
            )
            or 0.0
        )
        cnt = (
            payload.get("exams_count")
            or payload.get("published_exams_count")
            or sum(b.get("exams_count", 0) for b in (payload.get("branches") or []))
            or 0
        )
        if lang == "hi":
            summary = {
                "headline": f"प्रदर्शन सारांश: {avg}% औसत",
                "status_badge": payload.get("pulse", "STEADY"),
                "bullets": [
                    f"{cnt} प्रकाशित परीक्षाओं के स्थायी रिकॉर्ड के आधार पर गणना।",
                    "सभी अंक और विश्लेषण सत्यापित मूल्यांकन डेटा से लिए गए हैं।",
                ],
                "action_items": [
                    "अगली परीक्षा में सुधार के लिए सबसे अधिक अंक कटने वाले विषयों की समीक्षा करें।",
                ],
            }
        elif lang == "mr":
            summary = {
                "headline": f"कामगिरीचा सारांश: {avg}% सरासरी",
                "status_badge": payload.get("pulse", "STEADY"),
                "bullets": [
                    f"{cnt} प्रकाशित परीक्षांच्या कायमस्वरूपी नोंदींवर आधारित गणना.",
                    "सर्व गुण आणि विश्लेषण प्रमाणित मूल्यांकन डेटावरून घेतले आहेत.",
                ],
                "action_items": [
                    "पुढील परीक्षेत गुण वाढवण्यासाठी सर्वाधिक गुण कमी झालेल्या भागांची उजळणी करा.",
                ],
            }
        else:
            autopsy = payload.get("lost_marks_autopsy") or payload.get("root_cause_bars") or []
            top_bucket = max(autopsy, key=lambda b: float(b.get("lost_marks", b.get("marks", 0)) or 0), default=None)
            top_opp = (payload.get("top_recovery_opportunities") or [None])[0]
            topic_radar = (
                payload.get("topic_revision_radar")
                or payload.get("cohort_topic_radar")
                or payload.get("executive_topic_radar")
                or []
            )
            top_radar = topic_radar[0] if topic_radar else None
            bullets = [
                f"Across {cnt} published exam(s), attempt rate is {payload.get('attempt_rate_pct', 0)}% with {payload.get('accuracy_pct', 0)}% accuracy."
                if payload.get("attempt_rate_pct") is not None
                else f"Computed deterministically from {cnt} published exam(s).",
            ]
            if top_bucket and float(top_bucket.get("lost_marks", top_bucket.get("marks", 0)) or 0) > 0:
                bullets.append(
                    f"Largest lost-marks driver: {top_bucket['bucket']} (−{top_bucket.get('lost_marks', top_bucket.get('marks'))} marks)."
                )
            if top_radar:
                radar_ch = top_radar.get("chapter_name") or "key topic"
                radar_subj = top_radar.get("subject") or ""
                if top_radar.get("students_struggling") is not None:
                    bullets.append(
                        f"Topic Radar priority: {radar_subj} {radar_ch} ({top_radar['students_struggling']}/{top_radar.get('students_tested', 0)} struggled, {top_radar.get('avg_mastery_pct', 0)}% avg mastery)."
                    )
                else:
                    bullets.append(
                        f"Topic Radar priority: {radar_subj} {radar_ch} ({top_radar.get('mastery_pct', 0)}% mastery, −{top_radar.get('marks_lost', 0)}m)."
                    )
            elif top_opp:
                bullets.append(
                    f"Top recovery opportunity: {top_opp.get('subject', '')} {top_opp.get('topic', top_opp.get('criterion', ''))} (−{top_opp.get('lost_marks')} marks)."
                )
            summary = {
                "headline": f"Performance snapshot: {avg}% average across {cnt} exam(s)",
                "status_badge": payload.get("pulse", "STEADY"),
                "bullets": bullets[:3],
                "action_items": [
                    f"Prioritize {top_radar.get('subject', '')} — {top_radar.get('chapter_name', 'top attention topic')}."
                    if top_radar
                    else (
                        f"Focus first on {top_opp.get('subject', '')} — {top_opp.get('topic', 'key weak topics')} to recover up to {top_opp.get('lost_marks')} marks."
                        if top_opp
                        else "Review top lost-marks categories to target next-exam recovery."
                    ),
                ],
            }

    now = get_iso_now()

    def _write_cache(sess: Session) -> AnalyticsAiSummary:
        row = _read_cache(sess)
        if not row:
            row = AnalyticsAiSummary(
                id=f"ais_{uuid.uuid4().hex[:12]}",
                institute_id=institute_id,
                scope_type=scope_type,
                scope_id=scope_id,
                exam_id=exam_id,
                exam_key=exam_key,
                lang=lang,
                data_hash=data_hash,
                summary_json=json.dumps(summary),
                model_name=model_used,
                generated_at=now,
            )
            sess.add(row)
        else:
            row.data_hash = data_hash
            row.summary_json = json.dumps(summary)
            row.model_name = model_used
            row.generated_at = now
        if model_used != "deterministic-v1":
            from backend.app.chat.guardrails import compute_chat_cost_usd

            sess.add(
                ApiUsageEvent(
                    id=f"use_{uuid.uuid4().hex[:12]}",
                    timestamp=now,
                    exam_id=exam_id,
                    batch_id=None,
                    submission_id=None,
                    request_purpose="AI_OVERVIEW",
                    model_name=model_used,
                    input_tokens=in_tokens,
                    output_tokens=out_tokens,
                    duration_ms=0,
                    success=1,
                    estimated_cost_usd=compute_chat_cost_usd(model_used, in_tokens, out_tokens),
                    pricing_version="2027-01-01",
                )
            )
        sess.commit()
        return row

    if db is not None:
        cached = _write_cache(db)
    else:
        with get_session() as write_db:
            cached = _write_cache(write_db)

    return {
        "cached": False,
        "lang": lang,
        "model_name": cached.model_name,
        "generated_at": cached.generated_at,
        **summary,
    }


# ---------------------------------------------------------------------------
# Stage 2 Pattern Mining: Topics to Revise & Cohort Topic Attention
# ---------------------------------------------------------------------------

_MISTAKE_WEIGHT = {
    "concept_gaps": 1.35,
    "unattempted": 1.25,
    "execution_slips": 1.0,
    "presentation": 0.85,
}
_MISTAKE_DISPLAY = {
    "concept_gaps": "CONCEPT_GAP",
    "execution_slips": "EXECUTION_SLIP",
    "unattempted": "UNATTEMPTED",
    "presentation": "PRESENTATION",
}


def _answer_mistake_losses(
    ans: Answer,
    crit_by_ans: Dict[str, List[CriterionScore]],
) -> Dict[str, float]:
    """Attribute lost marks on a single non-extra Answer across the 4 autopsy buckets."""
    losses = {"concept_gaps": 0.0, "execution_slips": 0.0, "unattempted": 0.0, "presentation": 0.0}
    max_m = max(0.0, float(ans.max_marks or 0.0))
    awarded = max(0.0, float(ans.awarded_marks or 0.0))
    total_lost = max(0.0, max_m - awarded)
    if total_lost <= 0:
        return losses

    if int(ans.is_missing or 0) == 1:
        losses["unattempted"] = total_lost
        return losses

    crits = crit_by_ans.get(ans.id) or []
    crit_sum = 0.0
    for c in crits:
        clost = max(0.0, float(c.max_marks or 0.0) - float(c.awarded_marks or 0.0))
        if clost <= 0:
            continue
        bkey, _ = _classify_criterion_bucket(getattr(c, "description", None), None)
        losses[bkey] += clost
        crit_sum += clost

    remainder = total_lost - crit_sum
    if remainder > 0.05:
        fb_key, _ = _classify_criterion_bucket(getattr(ans, "grading_rationale", None), None)
        losses[fb_key] += remainder
    return losses


def _dominant_bucket(losses: Dict[str, float]) -> str:
    best = max(("concept_gaps", "execution_slips", "unattempted", "presentation"), key=lambda k: losses.get(k, 0.0))
    return best if losses.get(best, 0.0) > 0 else "concept_gaps"


def _recommended_teacher_action(losses: Dict[str, float], total_lost: float) -> str:
    if total_lost <= 0:
        return "Maintain Practice"
    dom = _dominant_bucket(losses)
    share = losses.get(dom, 0.0) / max(0.01, total_lost)
    if dom == "concept_gaps" or (dom == "execution_slips" and share < 0.45):
        return "Re-teach Concept"
    if dom == "execution_slips":
        return "Timed Numerical Drill"
    if dom == "unattempted":
        return "Pacing & Coverage Check"
    return "Structure & Diagram Practice"


def _load_topic_maps_for_exams(
    db: Session, exam_ids: List[str], chapter_filter: Optional[str] = None
) -> Dict[str, Dict[str, ExamQuestionTopic]]:
    if not exam_ids:
        return {}
    q = select(ExamQuestionTopic).where(ExamQuestionTopic.exam_id.in_(exam_ids))
    if chapter_filter:
        q = q.where(func.lower(ExamQuestionTopic.chapter_name) == chapter_filter.strip().lower())
    rows = db.scalars(q).all()
    by_exam: Dict[str, Dict[str, ExamQuestionTopic]] = defaultdict(dict)
    for r in rows:
        by_exam[r.exam_id][r.question_id] = r
    return by_exam


def _load_criteria_by_answer(
    db: Session, ans_ids: List[str], include_evidence: bool = True
) -> Dict[str, List[Any]]:
    if not ans_ids:
        return {}
    crit_map: Dict[str, List[Any]] = defaultdict(list)
    cols = [
        CriterionScore.answer_id,
        CriterionScore.description,
        CriterionScore.max_marks,
        CriterionScore.awarded_marks,
    ]
    if include_evidence:
        cols.append(CriterionScore.evidence)
    q = (
        select(*cols)
        .where(CriterionScore.answer_id.in_(ans_ids))
        .where(CriterionScore.awarded_marks < CriterionScore.max_marks)
    )
    for c in db.execute(q).all():
        crit_map[c.answer_id].append(c)
    return crit_map


def get_student_topic_revision(
    db: Session,
    student_id: str,
    exam_id: Optional[str] = None,
    subject: Optional[str] = None,
) -> Dict[str, Any]:
    """Stage 2 personalized exam-wise or longitudinal topic revision list for Student / Parent."""
    cache_key = f"stu|{student_id}|{exam_id or ''}|{(subject or '').strip().lower()}"
    cached = _STUDENT_TOPIC_CACHE.get(cache_key)
    if cached is not None:
        return copy.deepcopy(cached)

    from backend.app.services.topic_tagging_service import format_question_label, lookup_topic_for_answer

    subs = db.scalars(
        select(Submission)
        .options(defer(Submission.stage1_extraction_json))
        .where(Submission.student_id == student_id)
        .where(Submission.status.in_(["COMPLETED", "GRADED_OK"]))
        .order_by(desc(Submission.submitted_at), desc(Submission.created_at))
    ).all()
    if not subs:
        return {
            "topics": [],
            "mastered_topics": [],
            "available_exams": [],
            "available_subjects": [],
            "summary": {"total_topics": 0, "revise_first_count": 0, "quick_win_count": 0, "mastered_count": 0, "total_marks_lost": 0.0},
        }

    all_exam_ids = list({s.exam_id for s in subs})
    exams = {
        e.id: e
        for e in db.scalars(select(Exam).where(Exam.id.in_(all_exam_ids))).all()
        if e.is_published
    }
    pub_subs = [s for s in subs if s.exam_id in exams]
    if not pub_subs:
        return {
            "topics": [],
            "mastered_topics": [],
            "available_exams": [],
            "available_subjects": [],
            "summary": {"total_topics": 0, "revise_first_count": 0, "quick_win_count": 0, "mastered_count": 0, "total_marks_lost": 0.0},
        }

    all_pub_exams = [
        {"exam_id": exams[s.exam_id].id, "title": exams[s.exam_id].title, "subject": exams[s.exam_id].subject}
        for s in pub_subs
    ]
    seen_ex: set[str] = set()
    all_pub_exams = [e for e in all_pub_exams if not (e["exam_id"] in seen_ex or seen_ex.add(e["exam_id"]))]
    available_subjects = sorted({(e.get("subject") or "").strip() for e in all_pub_exams if (e.get("subject") or "").strip()})
    available_exams = [
        e for e in all_pub_exams
        if not subject or (e.get("subject") or "").strip().lower() == subject.strip().lower()
    ]

    filtered_subs = [
        s for s in pub_subs
        if (not exam_id or s.exam_id == exam_id)
        and (not subject or (exams[s.exam_id].subject or "").strip().lower() == subject.strip().lower())
    ]
    if not filtered_subs:
        return {
            "topics": [],
            "mastered_topics": [],
            "available_exams": available_exams,
            "available_subjects": available_subjects,
            "summary": {"total_topics": 0, "revise_first_count": 0, "quick_win_count": 0, "mastered_count": 0, "total_marks_lost": 0.0},
        }

    sub_by_id = {s.id: s for s in filtered_subs}
    f_exam_ids = list({s.exam_id for s in filtered_subs})
    topic_maps = _load_topic_maps_for_exams(db, f_exam_ids)

    answers = [
        a for a in db.execute(
            select(*_ANSWER_TOPIC_COLS).where(Answer.submission_id.in_(list(sub_by_id.keys())))
        ).all()
        if int(getattr(a, "is_extra_attempt", 0) or 0) == 0
    ]
    crit_by_ans = _load_criteria_by_answer(db, [a.id for a in answers])

    grouped: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for a in answers:
        sub_obj = sub_by_id.get(a.submission_id)
        ex_obj = exams.get(sub_obj.exam_id) if sub_obj else None
        if not ex_obj:
            continue
        t_row = lookup_topic_for_answer(
            topic_maps.get(ex_obj.id, {}),
            getattr(a, "question_id", None),
            getattr(a, "subquestion_id", None),
        )
        if not t_row:
            continue

        subj = (t_row.subject or ex_obj.subject or "General").strip()
        ch_name = (t_row.chapter_name or "").strip()
        subtopic = (t_row.subtopic or ch_name).strip()
        g_key = (subj, ch_name, subtopic)
        entry = grouped.get(g_key)
        if not entry:
            entry = {
                "subject": subj,
                "chapter_name": ch_name,
                "subtopic": subtopic,
                "book_title": t_row.book_title,
                "textbook_pages": t_row.textbook_pages,
                "max_marks": 0.0,
                "awarded_marks": 0.0,
                "marks_lost": 0.0,
                "questions_count": 0,
                "missed_questions_count": 0,
                "losses": {"concept_gaps": 0.0, "execution_slips": 0.0, "unattempted": 0.0, "presentation": 0.0},
                "items": [],
            }
            grouped[g_key] = entry

        max_m = max(0.0, float(a.max_marks or 0.0))
        awd_m = max(0.0, float(a.awarded_marks or 0.0))
        lost = max(0.0, max_m - awd_m)
        entry["max_marks"] += max_m
        entry["awarded_marks"] += awd_m
        entry["marks_lost"] += lost
        entry["questions_count"] += 1

        if lost > 0:
            entry["missed_questions_count"] += 1
            aloss = _answer_mistake_losses(a, crit_by_ans)
            for k, v in aloss.items():
                entry["losses"][k] += v
            dom_item = _dominant_bucket(aloss)
            q_label = format_question_label(t_row.question_id)
            entry["items"].append({
                "submission_id": a.submission_id,
                "answer_id": a.id,
                "exam_id": ex_obj.id,
                "exam_title": ex_obj.title,
                "question_id": a.question_id,
                "question_label": q_label,
                "page_number": a.page_number,
                "awarded_marks": round(awd_m, 1),
                "max_marks": round(max_m, 1),
                "lost_marks": round(lost, 1),
                "mistake_type": _MISTAKE_DISPLAY[dom_item],
                "rationale": (a.grading_rationale or ("Unattempted question" if int(a.is_missing or 0) == 1 else "")).strip()[:240],
            })
        elif max_m > 0:
            q_label = format_question_label(t_row.question_id)
            entry["items"].append({
                "submission_id": a.submission_id,
                "answer_id": a.id,
                "exam_id": ex_obj.id,
                "exam_title": ex_obj.title,
                "question_id": a.question_id,
                "question_label": q_label,
                "page_number": a.page_number,
                "awarded_marks": round(awd_m, 1),
                "max_marks": round(max_m, 1),
                "lost_marks": 0.0,
                "mistake_type": "MASTERED",
                "rationale": (a.grading_rationale or "Full marks awarded on this question.").strip()[:240],
            })

    topics: List[Dict[str, Any]] = []
    mastered_topics: List[Dict[str, Any]] = []
    for entry in grouped.values():
        if entry["max_marks"] <= 0:
            continue
        max_m = max(0.01, entry["max_marks"])
        mastery_pct = round(min(100.0, max(0.0, (entry["awarded_marks"] / max_m) * 100.0)), 1)
        dom = _dominant_bucket(entry["losses"])
        dom_display = _MISTAKE_DISPLAY[dom]
        is_mastered = mastery_pct >= 80.0

        if is_mastered:
            mastery_tag = "FULL_MASTERY" if mastery_pct >= 99.9 else "SOLID_GRASP"
            entry["items"].sort(key=lambda x: (-x["awarded_marks"], x["lost_marks"]))
            mastered_topics.append({
                "subject": entry["subject"],
                "chapter_name": entry["chapter_name"],
                "subtopic": entry["subtopic"],
                "book_title": entry["book_title"],
                "textbook_pages": entry["textbook_pages"],
                "max_marks_tested": round(entry["max_marks"], 1),
                "awarded_marks": round(entry["awarded_marks"], 1),
                "marks_lost": round(entry["marks_lost"], 1),
                "mastery_pct": mastery_pct,
                "questions_count": entry["questions_count"],
                "missed_questions_count": entry["missed_questions_count"],
                "priority_tag": mastery_tag,
                "dominant_mistake": "MASTERED",
                "items": entry["items"],
            })
            continue

        if entry["marks_lost"] <= 0:
            continue
        if dom in ("concept_gaps", "unattempted") or mastery_pct < 45.0:
            priority_tag = "REVISE_FIRST"
        elif dom == "execution_slips" and mastery_pct >= 45.0:
            priority_tag = "QUICK_WIN"
        else:
            priority_tag = "REVIEW"

        priority_score = round(
            entry["marks_lost"] * (1.0 + (100.0 - mastery_pct) / 100.0) * _MISTAKE_WEIGHT.get(dom, 1.0),
            2,
        )
        entry["items"].sort(key=lambda x: x["lost_marks"], reverse=True)
        topics.append({
            "subject": entry["subject"],
            "chapter_name": entry["chapter_name"],
            "subtopic": entry["subtopic"],
            "book_title": entry["book_title"],
            "textbook_pages": entry["textbook_pages"],
            "max_marks_tested": round(entry["max_marks"], 1),
            "awarded_marks": round(entry["awarded_marks"], 1),
            "marks_lost": round(entry["marks_lost"], 1),
            "mastery_pct": mastery_pct,
            "questions_count": entry["questions_count"],
            "missed_questions_count": entry["missed_questions_count"],
            "concept_gaps_lost": round(entry["losses"]["concept_gaps"], 1),
            "execution_slips_lost": round(entry["losses"]["execution_slips"], 1),
            "unattempted_lost": round(entry["losses"]["unattempted"], 1),
            "presentation_lost": round(entry["losses"]["presentation"], 1),
            "dominant_mistake": dom_display,
            "priority_tag": priority_tag,
            "priority_score": priority_score,
            "items": entry["items"],
        })

    topics.sort(key=lambda t: (t["priority_score"], t["marks_lost"]), reverse=True)
    mastered_topics.sort(key=lambda t: (t["mastery_pct"], t["max_marks_tested"]), reverse=True)
    out = {
        "topics": topics,
        "mastered_topics": mastered_topics,
        "available_exams": available_exams,
        "available_subjects": available_subjects,
        "summary": {
            "total_topics": len(topics),
            "mastered_count": len(mastered_topics),
            "full_mastery_count": sum(1 for t in mastered_topics if t["priority_tag"] == "FULL_MASTERY"),
            "revise_first_count": sum(1 for t in topics if t["priority_tag"] == "REVISE_FIRST"),
            "quick_win_count": sum(1 for t in topics if t["priority_tag"] == "QUICK_WIN"),
            "total_marks_lost": round(sum(t["marks_lost"] for t in topics), 1),
        },
    }
    _STUDENT_TOPIC_CACHE.set(cache_key, copy.deepcopy(out))
    return out


def _collect_cohort_topic_student_rows(
    db: Session,
    institute_id: Optional[str],
    branch_id: Optional[str] = None,
    batch_id: Optional[str] = None,
    subject: Optional[str] = None,
    exam_id: Optional[str] = None,
    include_attempts: bool = False,
    chapter_filter: Optional[str] = None,
    include_all_attempts: bool = False,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]], List[str], List[Dict[str, str]]]:
    """Shared deterministic Stage 2 builder yielding per-(topic, student) rows + filter options."""
    from backend.app.services.topic_tagging_service import format_question_label, lookup_topic_for_answer

    ex_q = select(
        Exam.id, Exam.title, Exam.subject, Exam.branch_id, Exam.batch_scope, Exam.batch_ids, Exam.created_at
    ).where(Exam.is_published == 1)
    if institute_id:
        ex_q = ex_q.where(Exam.institute_id == institute_id)
    if branch_id:
        ex_q = ex_q.where(Exam.branch_id == branch_id)
    all_pub_exams = db.execute(ex_q.order_by(desc(Exam.created_at))).all()

    if batch_id and all_pub_exams:
        pub_ids = [e.id for e in all_pub_exams]
        eb_map: Dict[str, set[str]] = defaultdict(set)
        for eid, bid in db.execute(
            select(ExamBatch.exam_id, ExamBatch.batch_id).where(ExamBatch.exam_id.in_(pub_ids))
        ).all():
            if bid:
                eb_map[eid].add(bid)

        batch_sub_exam_ids = set(
            db.scalars(
                select(Submission.exam_id)
                .join(Student, Student.id == Submission.student_id)
                .where(Student.batch_id == batch_id)
                .where(Submission.exam_id.in_(pub_ids))
            ).all()
        )

        def _exam_matches_batch(ex_row: Any) -> bool:
            explicit = set(eb_map.get(ex_row.id, set()))
            raw_b = getattr(ex_row, "batch_ids", None)
            if raw_b:
                try:
                    parsed = json.loads(raw_b)
                    if isinstance(parsed, list):
                        explicit.update(str(b).strip() for b in parsed if str(b).strip())
                except Exception:
                    explicit.update(b.strip() for b in str(raw_b).split(",") if b.strip())
            scope_str = (getattr(ex_row, "batch_scope", None) or "ALL").upper()
            return (
                (batch_id in explicit)
                or (ex_row.id in batch_sub_exam_ids)
                or (scope_str == "ALL" and not explicit)
            )

        batch_scoped_exams = [e for e in all_pub_exams if _exam_matches_batch(e)]
    else:
        batch_scoped_exams = list(all_pub_exams)

    available_subjects = sorted(
        {(e.subject or "").strip() for e in batch_scoped_exams if (e.subject or "").strip()}
    )
    available_exams = [
        {"exam_id": e.id, "title": e.title, "subject": e.subject}
        for e in batch_scoped_exams
        if not subject or (e.subject or "").strip().lower() == subject.strip().lower()
    ]

    br_q = select(Batch.id, Batch.name, Batch.branch_id)
    if branch_id:
        br_q = br_q.where(Batch.branch_id == branch_id)
    batches = db.execute(br_q.order_by(Batch.name)).all()
    batch_map = {b.id: b for b in batches}
    available_batches = [{"batch_id": b.id, "name": b.name, "branch_id": b.branch_id} for b in batches]

    br_names = {
        br.id: br.name
        for br in db.execute(
            select(Branch.id, Branch.name).where(Branch.institute_id == institute_id)
            if institute_id
            else select(Branch.id, Branch.name)
        ).all()
    }

    target_exams = [
        e for e in batch_scoped_exams
        if (not exam_id or e.id == exam_id)
        and (not subject or (e.subject or "").strip().lower() == subject.strip().lower())
    ]
    if not target_exams:
        return [], available_batches, available_subjects, available_exams

    target_exam_ids = [e.id for e in target_exams]
    exam_map = {e.id: e for e in target_exams}

    if not include_attempts and not chapter_filter:
        snap_payloads: Dict[str, Dict[str, Any]] = {}
        missing_ram: List[str] = []
        for eid in target_exam_ids:
            hit = _EXAM_TOPIC_SNAP_CACHE.get(eid)
            if hit is not None:
                snap_payloads[eid] = hit
            else:
                missing_ram.append(eid)
        if missing_ram:
            db_snaps = db.execute(
                select(ExamAnalyticsSnapshot.exam_id, ExamAnalyticsSnapshot.topic_snapshot_json)
                .where(ExamAnalyticsSnapshot.exam_id.in_(missing_ram))
                .where(ExamAnalyticsSnapshot.scope_key == "ALL")
            ).all()
            raw_by_eid = {r[0]: r[1] for r in db_snaps}
            to_persist: List[Tuple[str, str]] = []
            for eid in missing_ram:
                raw_json = raw_by_eid.get(eid)
                if raw_json:
                    try:
                        parsed = json.loads(raw_json)
                        if isinstance(parsed, dict) and isinstance(parsed.get("rows"), list):
                            snap_payloads[eid] = parsed
                            _EXAM_TOPIC_SNAP_CACHE.set(eid, copy.deepcopy(parsed))
                            continue
                    except Exception:
                        pass
                # Never flush/lock exam_analytics_snapshots on outer read session `db`
                snap_payloads[eid] = compute_exam_topic_snapshot(db, eid, persist=False)
                if eid in raw_by_eid:
                    to_persist.append((eid, json.dumps(snap_payloads[eid], separators=(",", ":"))))

            # Persist newly computed snapshots once in a separate short transaction (no self-deadlock)
            if to_persist:
                try:
                    from sqlalchemy import text as sa_text, update as sa_update
                    from backend.app.db.session import get_session

                    with get_session() as wdb:
                        if wdb.bind is not None and wdb.bind.dialect.name == "postgresql":
                            wdb.execute(sa_text("SET LOCAL lock_timeout = '3s'"))
                        for eid, raw_str in to_persist:
                            wdb.execute(
                                sa_update(ExamAnalyticsSnapshot)
                                .where(ExamAnalyticsSnapshot.exam_id == eid)
                                .where(ExamAnalyticsSnapshot.scope_key == "ALL")
                                .values(topic_snapshot_json=raw_str)
                            )
                        wdb.commit()
                except Exception:
                    pass

        merged: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}
        for eid in target_exam_ids:
            ex_obj = exam_map.get(eid)
            payload = snap_payloads.get(eid) or {}
            for sr in payload.get("rows") or []:
                if batch_id and sr.get("bid") != batch_id:
                    continue
                elif not batch_id and branch_id and sr.get("sbrid") != branch_id:
                    continue
                key = (sr["s"], sr["c"], sr["st"], sr["sid"])
                rec = merged.get(key)
                if not rec:
                    rec = {
                        "subject": sr["s"],
                        "chapter_name": sr["c"],
                        "subtopic": sr["st"],
                        "book_title": sr.get("bt"),
                        "textbook_pages": sr.get("tp"),
                        "student_id": sr["sid"],
                        "full_name": sr["fn"],
                        "roll_number": sr["rn"],
                        "batch_name": sr.get("bn", ""),
                        "branch_id": sr.get("brid", ""),
                        "branch_name": sr.get("brn", ""),
                        "max_marks": 0.0,
                        "awarded_marks": 0.0,
                        "marks_lost": 0.0,
                        "losses": {"concept_gaps": 0.0, "execution_slips": 0.0, "unattempted": 0.0, "presentation": 0.0},
                        "exam_titles": set(),
                        "attempts": [],
                    }
                    merged[key] = rec
                rec["max_marks"] += float(sr.get("mm") or 0.0)
                rec["awarded_marks"] += float(sr.get("am") or 0.0)
                rec["marks_lost"] += float(sr.get("ml") or 0.0)
                for k, v in (sr.get("ls") or {}).items():
                    if k in rec["losses"]:
                        rec["losses"][k] += float(v or 0.0)
                if ex_obj:
                    rec["exam_titles"].add(ex_obj.title)
        return list(merged.values()), available_batches, available_subjects, available_exams

    topic_maps = _load_topic_maps_for_exams(db, target_exam_ids, chapter_filter=chapter_filter)
    # Keep only exams that have Stage 1 question topics
    tagged_exam_ids = [eid for eid, tmap in topic_maps.items() if tmap]
    if not tagged_exam_ids:
        return [], available_batches, available_subjects, available_exams

    stu_q = select(Student.id, Student.full_name, Student.roll_number, Student.batch_id)
    if batch_id:
        stu_q = stu_q.where(Student.batch_id == batch_id)
    elif branch_id:
        stu_q = stu_q.join(Batch, Student.batch_id == Batch.id).where(Batch.branch_id == branch_id)
    elif institute_id:
        stu_q = stu_q.join(Batch, Student.batch_id == Batch.id).join(Branch, Batch.branch_id == Branch.id).where(Branch.institute_id == institute_id)
    students = {s.id: s for s in db.execute(stu_q).all()}
    if not students:
        return [], available_batches, available_subjects, available_exams

    subs = db.execute(
        select(Submission.id, Submission.exam_id, Submission.student_id)
        .where(Submission.exam_id.in_(tagged_exam_ids))
        .where(Submission.student_id.in_(list(students.keys())))
        .where(Submission.status.in_(["COMPLETED", "GRADED_OK"]))
    ).all()
    if not subs:
        return [], available_batches, available_subjects, available_exams

    sub_by_id = {s.id: s for s in subs}
    ans_cols = [
        Answer.id,
        Answer.submission_id,
        Answer.question_id,
        Answer.subquestion_id,
        Answer.max_marks,
        Answer.awarded_marks,
        Answer.is_missing,
    ]
    if include_attempts:
        ans_cols.extend([Answer.page_number, Answer.grading_rationale, Answer.extracted_text])

    allowed_qids: set[str] = set()
    for tmap in topic_maps.values():
        for t_key in tmap.keys():
            allowed_qids.add(t_key)
            base_q = t_key.split("::", 1)[0].strip()
            if base_q:
                allowed_qids.add(base_q)
                stripped_q = base_q.lstrip("Qq")
                if stripped_q:
                    allowed_qids.add(stripped_q)
                    allowed_qids.add(f"Q{stripped_q}")
                    allowed_qids.add(f"q{stripped_q}")

    ans_query = (
        select(*ans_cols)
        .where(Answer.submission_id.in_(list(sub_by_id.keys())))
        .where(or_(Answer.is_extra_attempt == 0, Answer.is_extra_attempt.is_(None)))
    )
    if allowed_qids:
        ans_query = ans_query.where(Answer.question_id.in_(list(allowed_qids)))
    answers = db.execute(ans_query).all()
    lost_ans_ids = [
        a.id for a in answers
        if float(a.awarded_marks or 0.0) < float(a.max_marks or 0.0) and int(a.is_missing or 0) == 0
    ]
    crit_by_ans = _load_criteria_by_answer(db, lost_ans_ids, include_evidence=include_attempts)

    # Aggregate per (topic_key, student_id)
    per_stu_topic: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}
    for a in answers:
        sub_obj = sub_by_id.get(a.submission_id)
        ex_obj = exam_map.get(sub_obj.exam_id) if sub_obj else None
        stu_obj = students.get(sub_obj.student_id) if sub_obj else None
        if not ex_obj or not stu_obj:
            continue
        t_row = lookup_topic_for_answer(
            topic_maps.get(ex_obj.id, {}),
            getattr(a, "question_id", None),
            getattr(a, "subquestion_id", None),
        )
        if not t_row:
            continue

        subj = (t_row.subject or ex_obj.subject or "General").strip()
        ch_name = (t_row.chapter_name or "").strip()
        subtopic = (t_row.subtopic or ch_name).strip()
        key = (subj, ch_name, subtopic, stu_obj.id)
        rec = per_stu_topic.get(key)
        if not rec:
            b_obj = batch_map.get(stu_obj.batch_id) if stu_obj.batch_id else None
            st_branch_id = b_obj.branch_id if b_obj else ex_obj.branch_id
            rec = {
                "subject": subj,
                "chapter_name": ch_name,
                "subtopic": subtopic,
                "book_title": t_row.book_title,
                "textbook_pages": t_row.textbook_pages,
                "student_id": stu_obj.id,
                "full_name": stu_obj.full_name,
                "roll_number": stu_obj.roll_number,
                "batch_name": b_obj.name if b_obj else "",
                "branch_id": st_branch_id or "",
                "branch_name": br_names.get(st_branch_id or "", ""),
                "max_marks": 0.0,
                "awarded_marks": 0.0,
                "marks_lost": 0.0,
                "losses": {"concept_gaps": 0.0, "execution_slips": 0.0, "unattempted": 0.0, "presentation": 0.0},
                "exam_titles": set(),
                "attempts": [],
            }
            per_stu_topic[key] = rec

        max_m = max(0.0, float(a.max_marks or 0.0))
        awd_m = max(0.0, float(a.awarded_marks or 0.0))
        lost = max(0.0, max_m - awd_m)
        rec["max_marks"] += max_m
        rec["awarded_marks"] += awd_m
        rec["marks_lost"] += lost
        rec["exam_titles"].add(ex_obj.title)
        if lost > 0 or include_all_attempts:
            if lost > 0:
                aloss = _answer_mistake_losses(a, crit_by_ans)
                for k, v in aloss.items():
                    rec["losses"][k] += v
                dom_attempt = _MISTAKE_DISPLAY[_dominant_bucket(aloss)]
            else:
                dom_attempt = "MASTERED"
            if include_attempts:
                is_miss = int(a.is_missing or 0) == 1
                failed_criteria = (
                    [
                        {
                            "description": (c.description or "").strip()[:140],
                            "evidence": (getattr(c, "evidence", None) or "").strip()[:160],
                        }
                        for c in (crit_by_ans.get(a.id) or [])
                        if float(c.awarded_marks or 0.0) < float(c.max_marks or 0.0)
                    ][:3]
                    if lost > 0
                    else []
                )
                rec["attempts"].append({
                    "submission_id": a.submission_id,
                    "answer_id": a.id,
                    "exam_title": ex_obj.title,
                    "question_id": a.question_id,
                    "question_label": format_question_label(t_row.question_id),
                    "page_number": getattr(a, "page_number", None),
                    "awarded_marks": round(awd_m, 1),
                    "max_marks": round(max_m, 1),
                    "lost_marks": round(lost, 1),
                    "is_missing": is_miss,
                    "mistake_type": dom_attempt,
                    "grading_rationale": (
                        (getattr(a, "grading_rationale", None) or "").strip()
                        or ("Unattempted question" if is_miss else ("Full marks awarded." if lost == 0 else ""))
                    )[:320],
                    "extracted_text": "" if is_miss else (getattr(a, "extracted_text", None) or "").strip()[:220],
                    "failed_criteria": failed_criteria,
                })

    return list(per_stu_topic.values()), available_batches, available_subjects, available_exams


def get_cohort_topic_attention(
    db: Session,
    institute_id: str,
    branch_id: Optional[str] = None,
    batch_id: Optional[str] = None,
    subject: Optional[str] = None,
    exam_id: Optional[str] = None,
    mistake_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Stage 2 cohort/batch/branch topic attention radar for staff."""
    cache_key = (
        f"cohort|{institute_id}|{branch_id or ''}|{batch_id or ''}|"
        f"{(subject or '').strip().lower()}|{exam_id or ''}|{(mistake_type or '').strip().lower()}"
    )
    cached = _COHORT_TOPIC_CACHE.get(cache_key)
    if cached is not None:
        return copy.deepcopy(cached)

    rows, avail_batches, avail_subjects, avail_exams = _collect_cohort_topic_student_rows(
        db, institute_id=institute_id, branch_id=branch_id, batch_id=batch_id, subject=subject, exam_id=exam_id
    )
    if not rows:
        out = {
            "topics": [],
            "mastered_topics": [],
            "available_batches": avail_batches,
            "available_subjects": avail_subjects,
            "available_exams": avail_exams,
            "summary": {"topics_flagged": 0, "critical_topics": 0, "topics_mastered": 0},
        }
        _COHORT_TOPIC_CACHE.set(cache_key, copy.deepcopy(out))
        return out

    from backend.app.services.institute_settings_service import get_institute_settings

    distinction_threshold = (
        float(get_institute_settings(institute_id, db=db).distinction_percentage)
        if institute_id
        else 75.0
    )
    grouped: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for r in rows:
        if r["max_marks"] <= 0:
            continue
        tkey = (r["subject"], r["chapter_name"], r["subtopic"])
        g = grouped.get(tkey)
        if not g:
            g = {
                "subject": r["subject"],
                "chapter_name": r["chapter_name"],
                "subtopic": r["subtopic"],
                "book_title": r["book_title"],
                "textbook_pages": r["textbook_pages"],
                "students_tested": 0,
                "students_struggling": 0,
                "students_mastered": 0,
                "mastery_sum": 0.0,
                "total_marks_lost": 0.0,
                "total_max_marks": 0.0,
                "losses": {"concept_gaps": 0.0, "execution_slips": 0.0, "unattempted": 0.0, "presentation": 0.0},
            }
            grouped[tkey] = g

        stu_mastery = (r["awarded_marks"] / r["max_marks"]) * 100.0
        g["students_tested"] += 1
        if stu_mastery < 50.0:
            g["students_struggling"] += 1
        if stu_mastery >= distinction_threshold:
            g["students_mastered"] += 1
        g["mastery_sum"] += stu_mastery
        g["total_marks_lost"] += r["marks_lost"]
        g["total_max_marks"] += r["max_marks"]
        for k, v in r["losses"].items():
            g["losses"][k] += v

    norm_filter = (mistake_type or "").strip().lower()
    topics: List[Dict[str, Any]] = []
    mastered_topics: List[Dict[str, Any]] = []
    for g in grouped.values():
        if g["students_tested"] == 0 or g["total_max_marks"] <= 0:
            continue
        struggling_pct = round((g["students_struggling"] / g["students_tested"]) * 100.0, 1)
        mastered_pct = round((g["students_mastered"] / g["students_tested"]) * 100.0, 1)
        avg_mastery = round(g["mastery_sum"] / g["students_tested"], 1)

        if avg_mastery >= distinction_threshold and struggling_pct < 25.0:
            mastered_topics.append({
                "subject": g["subject"],
                "chapter_name": g["chapter_name"],
                "subtopic": g["subtopic"],
                "book_title": g["book_title"],
                "textbook_pages": g["textbook_pages"],
                "students_tested": g["students_tested"],
                "students_struggling": g["students_struggling"],
                "students_mastered": g["students_mastered"],
                "struggling_pct": struggling_pct,
                "mastered_pct": mastered_pct,
                "avg_mastery_pct": avg_mastery,
                "total_marks_lost": round(g["total_marks_lost"], 1),
                "mastery_tag": "COHORT_MASTERED" if avg_mastery >= 90.0 else "STRONG_GRASP",
            })
            continue

        if g["total_marks_lost"] <= 0:
            continue
        tot_lost = max(0.01, g["total_marks_lost"])
        dom = _dominant_bucket(g["losses"])
        if norm_filter and norm_filter != "all":
            if norm_filter in ("concept", "concept_gaps", "concept_gap") and dom != "concept_gaps":
                continue
            if norm_filter in ("execution", "execution_slips", "execution_slip", "silly", "silly_slips") and dom != "execution_slips":
                continue
            if norm_filter in ("unattempted", "skipped") and dom != "unattempted":
                continue

        impact_score = round(g["total_marks_lost"] * (1.0 + struggling_pct / 100.0), 2)
        topics.append({
            "subject": g["subject"],
            "chapter_name": g["chapter_name"],
            "subtopic": g["subtopic"],
            "book_title": g["book_title"],
            "textbook_pages": g["textbook_pages"],
            "students_tested": g["students_tested"],
            "students_struggling": g["students_struggling"],
            "students_mastered": g["students_mastered"],
            "struggling_pct": struggling_pct,
            "mastered_pct": mastered_pct,
            "avg_mastery_pct": avg_mastery,
            "total_marks_lost": round(g["total_marks_lost"], 1),
            "mistake_split": {
                "concept_pct": round((g["losses"]["concept_gaps"] / tot_lost) * 100.0, 1),
                "execution_pct": round((g["losses"]["execution_slips"] / tot_lost) * 100.0, 1),
                "unattempted_pct": round((g["losses"]["unattempted"] / tot_lost) * 100.0, 1),
                "presentation_pct": round((g["losses"]["presentation"] / tot_lost) * 100.0, 1),
            },
            "dominant_mistake": _MISTAKE_DISPLAY[dom],
            "recommended_action": _recommended_teacher_action(g["losses"], tot_lost),
            "impact_score": impact_score,
        })

    topics.sort(key=lambda t: (t["struggling_pct"], t["total_marks_lost"]), reverse=True)
    mastered_topics.sort(key=lambda t: (t["avg_mastery_pct"], t["students_tested"]), reverse=True)
    out = {
        "topics": topics,
        "mastered_topics": mastered_topics,
        "available_batches": avail_batches,
        "available_subjects": avail_subjects,
        "available_exams": avail_exams,
        "summary": {
            "topics_flagged": len(topics),
            "critical_topics": sum(1 for t in topics if t["struggling_pct"] >= 50.0),
            "topics_mastered": len(mastered_topics),
        },
    }
    _COHORT_TOPIC_CACHE.set(cache_key, copy.deepcopy(out))
    return out


def get_cohort_topic_students(
    db: Session,
    institute_id: Optional[str],
    chapter_name: str,
    subtopic: Optional[str] = None,
    subject: Optional[str] = None,
    branch_id: Optional[str] = None,
    batch_id: Optional[str] = None,
    exam_id: Optional[str] = None,
    mode: str = "attention",
) -> Dict[str, Any]:
    """On-demand Teacher Revision Drawer: student list for one topic (attention or mastered mode)."""
    is_mastered_mode = (mode or "").strip().lower() == "mastered"
    rows, _, _, _ = _collect_cohort_topic_student_rows(
        db,
        institute_id=institute_id,
        branch_id=branch_id,
        batch_id=batch_id,
        subject=subject,
        exam_id=exam_id,
        include_attempts=True,
        chapter_filter=chapter_name,
        include_all_attempts=is_mastered_mode,
    )
    ch_norm = chapter_name.strip().lower()
    subt_norm = (subtopic or "").strip().lower()

    from backend.app.services.institute_settings_service import get_institute_settings

    distinction_threshold = (
        float(get_institute_settings(institute_id, db=db).distinction_percentage)
        if institute_id
        else 75.0
    )
    matched: List[Dict[str, Any]] = []
    book_title = None
    textbook_pages = None
    topic_losses = {"concept_gaps": 0.0, "execution_slips": 0.0, "unattempted": 0.0, "presentation": 0.0}

    for r in rows:
        if r["chapter_name"].strip().lower() != ch_norm:
            continue
        if subt_norm and r["subtopic"].strip().lower() != subt_norm:
            continue
        if r["max_marks"] <= 0:
            continue
        if not is_mastered_mode and r["marks_lost"] <= 0:
            continue
        book_title = book_title or r["book_title"]
        textbook_pages = textbook_pages or r["textbook_pages"]
        for k, v in r["losses"].items():
            topic_losses[k] += v
        mastery = round((r["awarded_marks"] / r["max_marks"]) * 100.0, 1)
        dom = _dominant_bucket(r["losses"]) if r["marks_lost"] > 0 else "MASTERED"
        attempts = sorted(
            r.get("attempts") or [],
            key=lambda x: (-x["awarded_marks"], x["lost_marks"]) if is_mastered_mode else (-x["lost_marks"], x["awarded_marks"]),
        )
        matched.append({
            "student_id": r["student_id"],
            "full_name": r["full_name"],
            "roll_number": r["roll_number"],
            "batch_name": r["batch_name"],
            "branch_name": r["branch_name"],
            "marks_lost": round(r["marks_lost"], 1),
            "max_marks": round(r["max_marks"], 1),
            "mastery_pct": mastery,
            "struggling": mastery < 50.0,
            "mastered": mastery >= distinction_threshold,
            "dominant_mistake": "MASTERED" if dom == "MASTERED" else _MISTAKE_DISPLAY[dom],
            "exams": sorted(r["exam_titles"]),
            "attempts": attempts,
        })

    if is_mastered_mode:
        matched.sort(key=lambda x: (-x["mastery_pct"], -x["max_marks"]))
    else:
        matched.sort(key=lambda x: (x["mastery_pct"], -x["marks_lost"]))
    tot_lost = sum(topic_losses.values())
    return {
        "mode": "mastered" if is_mastered_mode else "attention",
        "chapter_name": chapter_name,
        "subtopic": subtopic or "",
        "subject": subject or "",
        "book_title": book_title,
        "textbook_pages": textbook_pages,
        "recommended_action": (
            "Cohort Mastered — Ready for Advanced Problems"
            if is_mastered_mode
            else _recommended_teacher_action(topic_losses, tot_lost)
        ),
        "students_count": len(matched),
        "struggling_count": sum(1 for m in matched if m["struggling"]),
        "mastered_count": sum(1 for m in matched if m["mastered"]),
        "students": matched,
    }


def get_executive_topic_matrix(
    db: Session,
    institute_id: Optional[str] = None,
    subject: Optional[str] = None,
) -> Dict[str, Any]:
    """Director & Root Admin cross-branch chapter mastery matrix."""
    cache_key = f"exec|{institute_id or ''}|{(subject or '').strip().lower()}"
    cached = _COHORT_TOPIC_CACHE.get(cache_key)
    if cached is not None:
        return copy.deepcopy(cached)

    rows, _, avail_subjects, _ = _collect_cohort_topic_student_rows(
        db, institute_id=institute_id, subject=subject
    )
    br_q = select(Branch)
    if institute_id:
        br_q = br_q.where(Branch.institute_id == institute_id)
    branches = [{"branch_id": b.id, "branch_name": b.name} for b in db.scalars(br_q.order_by(Branch.name)).all()]

    if not rows:
        out = {"branches": branches, "available_subjects": avail_subjects, "topics": [], "mastered_topics": []}
        _COHORT_TOPIC_CACHE.set(cache_key, copy.deepcopy(out))
        return out

    from backend.app.services.institute_settings_service import get_institute_settings

    distinction_threshold = (
        float(get_institute_settings(institute_id, db=db).distinction_percentage)
        if institute_id
        else 75.0
    )
    # Group by (subject, chapter_name) across branches
    by_ch: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for r in rows:
        if r["max_marks"] <= 0:
            continue
        key = (r["subject"], r["chapter_name"])
        g = by_ch.get(key)
        if not g:
            g = {
                "subject": r["subject"],
                "chapter_name": r["chapter_name"],
                "book_title": r["book_title"],
                "textbook_pages": r["textbook_pages"],
                "total_lost": 0.0,
                "losses": {"concept_gaps": 0.0, "execution_slips": 0.0, "unattempted": 0.0, "presentation": 0.0},
                "tested": 0,
                "struggling": 0,
                "mastery_sum": 0.0,
                "per_branch": defaultdict(lambda: {"tested": 0, "struggling": 0, "mastery_sum": 0.0}),
            }
            by_ch[key] = g

        stu_mastery = (r["awarded_marks"] / r["max_marks"]) * 100.0
        g["tested"] += 1
        g["mastery_sum"] += stu_mastery
        g["total_lost"] += r["marks_lost"]
        if stu_mastery < 50.0:
            g["struggling"] += 1
        for k, v in r["losses"].items():
            g["losses"][k] += v

        pb = g["per_branch"][r["branch_id"]]
        pb["tested"] += 1
        pb["mastery_sum"] += stu_mastery
        if stu_mastery < 50.0:
            pb["struggling"] += 1

    topics: List[Dict[str, Any]] = []
    mastered_topics: List[Dict[str, Any]] = []
    for g in by_ch.values():
        if g["tested"] == 0:
            continue
        branch_cells: Dict[str, Dict[str, Any]] = {}
        high_struggle_branches = 0
        for b in branches:
            bid = b["branch_id"]
            pb = g["per_branch"].get(bid)
            if pb and pb["tested"] > 0:
                sp = round((pb["struggling"] / pb["tested"]) * 100.0, 1)
                if sp >= 35.0:
                    high_struggle_branches += 1
                branch_cells[bid] = {
                    "mastery_pct": round(pb["mastery_sum"] / pb["tested"], 1),
                    "struggling_pct": sp,
                    "students_struggling": pb["struggling"],
                    "students_tested": pb["tested"],
                }
        dom = _dominant_bucket(g["losses"]) if g["total_lost"] > 0 else "MASTERED"
        overall_sp = round((g["struggling"] / g["tested"]) * 100.0, 1)
        overall_mastery = round(g["mastery_sum"] / g["tested"], 1)
        scope_signal = "INSTITUTE_WIDE" if high_struggle_branches >= 2 else "BRANCH_LOCALIZED"
        item_dict = {
            "subject": g["subject"],
            "chapter_name": g["chapter_name"],
            "book_title": g["book_title"],
            "textbook_pages": g["textbook_pages"],
            "overall_struggling_pct": overall_sp,
            "overall_mastery_pct": overall_mastery,
            "dominant_mistake": "MASTERED" if dom == "MASTERED" else _MISTAKE_DISPLAY[dom],
            "recommended_action": (
                "Cohort Mastered"
                if overall_mastery >= distinction_threshold and overall_sp < 25.0
                else _recommended_teacher_action(g["losses"], g["total_lost"])
            ),
            "scope_signal": scope_signal,
            "branch_cells": branch_cells,
        }
        if overall_mastery >= distinction_threshold and overall_sp < 25.0:
            mastered_topics.append(item_dict)
        elif g["total_lost"] > 0:
            topics.append(item_dict)

    topics.sort(key=lambda t: (t["overall_struggling_pct"], -t["overall_mastery_pct"]), reverse=True)
    mastered_topics.sort(key=lambda t: (t["overall_mastery_pct"], -t["overall_struggling_pct"]), reverse=True)
    out = {
        "branches": branches,
        "available_subjects": avail_subjects,
        "topics": topics,
        "mastered_topics": mastered_topics,
    }
    _COHORT_TOPIC_CACHE.set(cache_key, copy.deepcopy(out))
    return out

