"""Role Context Adapters for Multi-Role RAG Assistant (Consumes Layer 1 Analytics)."""

import json
import re
from typing import Any, Dict, List, Optional
from sqlalchemy import desc, select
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
            "route": f"{sub_prefix}/{sub.id}",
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

    return {
        "live_windows": live_windows,
        "pending_submissions": pending_submissions,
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
) -> Dict[str, Any]:
    """Shared exam, student, and batch roster lookup scoped by institute/branch."""
    q_lower = (query or "").lower().strip()
    if not q_lower:
        return {}

    targeted: Dict[str, Any] = {}
    q_words = [w for w in q_lower.split() if len(w) >= 3]

    # 1. Exam rankings + rubric summary
    exam_stmt = select(Exam).order_by(desc(Exam.created_at)).limit(25)
    if branch_id:
        exam_stmt = select(Exam).where(Exam.branch_id == branch_id).order_by(desc(Exam.created_at)).limit(25)
    elif institute_id:
        exam_stmt = select(Exam).where(Exam.institute_id == institute_id).order_by(desc(Exam.created_at)).limit(25)
    exams = db.scalars(exam_stmt).all()

    matched_exams = [e for e in exams if e.title and e.title.lower() in q_lower]
    if not matched_exams and q_words:
        matched_exams = [e for e in exams if e.title and any(w in e.title.lower() for w in q_words)][:2]
    if matched_exams:
        exam_rankings = []
        for ex in matched_exams[:2]:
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

    # 2. Student lookup
    if q_words:
        stu_stmt = select(Student).limit(200)
        if branch_id:
            stu_stmt = select(Student).join(Batch, Batch.id == Student.batch_id).where(Batch.branch_id == branch_id).limit(200)
        elif institute_id:
            stu_stmt = select(Student).join(Batch, Batch.id == Student.batch_id).join(Branch, Branch.id == Batch.branch_id).where(Branch.institute_id == institute_id).limit(200)
        all_students = db.scalars(stu_stmt).all()
        matched_students = [
            s for s in all_students
            if (s.full_name and any(w in s.full_name.lower() for w in q_words))
            or (s.roll_number and s.roll_number.lower() in q_lower)
        ][:3]
        if matched_students:
            profiles = [
                _get_student_full_profile(db, s.id, query=query, role="BRANCH_MANAGER", include_pii=False)
                for s in matched_students
            ]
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
    matched_batches = [b for b in batches if b.name and b.name.lower() in q_lower][:2]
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
    """Compact system-wide snapshot + targeted entity lookup for ROOT_ADMIN."""
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import func

    institutes = db.scalars(select(Institute).limit(10)).all()
    branches = db.scalars(select(Branch).limit(25)).all()
    batches = db.scalars(select(Batch).order_by(desc(Batch.created_at)).limit(25)).all()
    exams = db.scalars(select(Exam).order_by(desc(Exam.created_at)).limit(15)).all()

    cutoff_24h = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    telemetry_rows = db.execute(
        select(
            ApiUsageEvent.request_purpose,
            func.count(ApiUsageEvent.id),
            func.coalesce(func.sum(ApiUsageEvent.input_tokens), 0),
            func.coalesce(func.sum(ApiUsageEvent.output_tokens), 0),
        )
        .where(ApiUsageEvent.timestamp >= cutoff_24h)
        .group_by(ApiUsageEvent.request_purpose)
    ).all()

    queue_counts = db.execute(
        select(EvaluationQueue.status, func.count(EvaluationQueue.id))
        .group_by(EvaluationQueue.status)
    ).all()

    staff_users = db.scalars(
        select(User).where(User.role.in_(("ROOT_ADMIN", "INSTITUTE_DIRECTOR", "BRANCH_MANAGER"))).limit(25)
    ).all()

    targeted = _get_scoped_entity_lookup(db, query=query)

    return {
        "system_snapshot": {
            "institutes": [{"id": i.id, "name": i.name} for i in institutes],
            "branches": [{"id": b.id, "name": b.name, "code": b.code, "city": b.city} for b in branches],
            "batches": [
                {
                    "id": b.id,
                    "name": b.name,
                    "academic_year": b.academic_year,
                    "branch_id": b.branch_id,
                    "route": f"/batches/{b.id}",
                }
                for b in batches
            ],
            "recent_exams": [{"id": e.id, "title": e.title, "subject": e.subject, "status": e.status, "route": f"/exams/{e.id}"} for e in exams],
            "staff_directory": [{"id": u.id, "name": u.full_name, "role": u.role, "branch_id": u.branch_id} for u in staff_users],
            "telemetry_24h": [
                {"purpose": p, "calls": int(c), "input_tokens": int(it), "output_tokens": int(ot)}
                for p, c, it, ot in telemetry_rows
            ],
            "evaluation_queue": {str(st): int(cnt) for st, cnt in queue_counts},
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
    if level == "FULL" and ev_raw:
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
) -> Dict[str, Any]:
    """One graded question with the wording and the student's transcribed answer.

    Marks alone cannot answer "which question was that" or "what did he write".
    """
    from backend.app.services.grading_service import _rubric_question_key

    info = rubric_questions.get(
        _rubric_question_key(answer.question_id, answer.subquestion_id), {}
    )
    payload: Dict[str, Any] = {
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
        "rationale": (answer.grading_rationale or "")[:300],
        "lost_criteria": [
            format_criterion_verdict(cs, detail_level=detail_level)
            for cs in criteria
            if (cs.awarded_marks or 0) < (cs.max_marks or 0)
        ] if detail_level in ("CRITERIA", "FULL") else [],
    }
    question_text = str(info.get("question_text") or info.get("title") or "").strip()
    if question_text:
        payload["question_text"] = question_text[:240]
    # The raw transcription stays out of chat by directive: what the student wrote is
    # quoted only through criterion_evidence in lost_criteria.
    return payload


def _get_student_full_profile(
    db: Session,
    student_id: str,
    query: str = "",
    role: str = "STUDENT",
    include_pii: bool = True,
) -> Dict[str, Any]:
    stu = db.scalar(select(Student).where(Student.id == student_id))
    if not stu:
        return {}
    batch = db.scalar(select(Batch).where(Batch.id == stu.batch_id)) if stu.batch_id else None
    branch = db.scalar(select(Branch).where(Branch.id == batch.branch_id)) if (batch and batch.branch_id) else None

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
        )
        .join(Exam, Exam.id == Submission.exam_id)
        .where(Submission.student_id == student_id)
        .where(Submission.publication_status == "PUBLISHED")
        .order_by(desc(Submission.graded_at))
        .limit(20)
    ).all()

    q_lower = (query or "").lower().strip()
    q_words = [w for w in q_lower.split() if len(w) >= 3]
    if q_words and subs:
        matched = [
            row for row in subs
            if any(w in f"{row[1] or ''} {row[2] or ''} {row[6] or ''}".lower() for w in q_words)
        ]
        if matched:
            matched_ids = {r[0].id for r in matched}
            subs = matched + [r for r in subs if r[0].id not in matched_ids]

    selected_subs = subs[:6]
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
    if sub_ids:
        from backend.app.services.grading_service import _build_rubric_question_map

        rubric_rows = db.scalars(
            select(RubricVersion)
            .where(RubricVersion.exam_id.in_([r[0].exam_id for r in selected_subs]))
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

    sub_prefix = "/parent/submissions" if role == "PARENT" else "/student/submissions"
    wants_rank = any(w in q_lower for w in ("rank", "standing", "position", "percentile"))
    question_details: List[Dict[str, Any]] = []
    for sub, exam_title, subject, pub_at, ex_ret_exp, ex_purged, chapter_tags, ex_is_pub, ex_detail_level in selected_subs:
        ret = RetentionService.get_retention_info(
            {
                "is_document_purged": bool(sub.is_document_purged or ex_purged),
                "graded_at": sub.graded_at,
                "retention_expires_at": sub.retention_expires_at or ex_ret_exp,
                "exam_published_at": pub_at,
            }
        )
        rank_info = (
            _compute_own_batch_rank(db, sub.exam_id, stu.batch_id, stu.id)
            if (wants_rank and ex_is_pub == 1)
            else None
        )
        detail_level = normalize_detail_level(ex_detail_level)
        q_map = rubric_maps.get(sub.exam_id, {})
        questions = [
            _question_payload(a, q_map, detail_level, crit_by_ans.get(a.id, []))
            for a in ans_by_sub.get(sub.id, [])
        ]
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
            "route": f"{sub_prefix}/{sub.id}",
            "questions": questions,
        }
        if rank_info:
            entry["batch_rank"] = rank_info["batch_rank"]
            entry["batch_total_ranked"] = rank_info["batch_total_ranked"]
            entry["batch_name"] = batch.name if batch else None
        question_details.append(entry)

    profile: Dict[str, Any] = {
        "batch_name": batch.name if batch else None,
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
        "submitted_count": int(data.get("submitted_count") or 0),
        "mean_pct": data.get("mean_pct", 0.0),
        "median_pct": data.get("median_pct", 0.0),
        "question_stats": (data.get("question_stats") or [])[:12],
        "criterion_stats": (data.get("criterion_stats") or [])[:8],
        "integrity_stats": data.get("integrity_stats") or {},
    }


def build_role_context(
    db: Session,
    current_user: Dict[str, Any],
    student_id: Optional[str] = None,
    branch_id: Optional[str] = None,
    query: str = "",
) -> Dict[str, Any]:
    """Load strictly role-scoped Layer 1 analytics into a plain dict (no DB session held across I/O)."""
    role = current_user.get("role")
    uid = current_user.get("sub") or current_user.get("user_id") or current_user.get("id")
    inst_id = current_user.get("institute_id")

    if role == "STUDENT":
        stu = db.scalar(select(Student).where(Student.user_id == uid))
        if not stu:
            return {"role": "STUDENT", "error": "Student profile not found"}
        return {
            "role": "STUDENT",
            "portal_routes": {
                "dashboard": "/student/portal",
                "past_exams": "/student/portal?tab=exams",
                "analytics": "/student/analytics",
                "revaluation": "/student/revaluation",
                "help": "/help",
            },
            "analytics": analytics_service.get_student_analytics(db, stu.id),
            **_get_student_full_profile(db, stu.id, query=query, role="STUDENT"),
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
                "revaluation": "/parent/revaluation",
                "help": "/help",
            },
            "linked_children": linked_children,
            "analytics": analytics_service.get_parent_analytics(db, uid, target_sid),
            **_get_student_full_profile(db, target_sid, query=query, role="PARENT"),
            **_get_student_extras(db, target_sid, target_stu.batch_id if target_stu else None, role="PARENT"),
        }

    if role == "BRANCH_MANAGER":
        target_br = current_user.get("branch_id") or branch_id or ""
        extra = _get_scoped_entity_lookup(db, query=query, institute_id=inst_id, branch_id=target_br)
        matched_exams = extra.get("matched_exam_rankings") or []
        if matched_exams:
            item = _get_item_analysis_summary(db, matched_exams[0]["exam_id"], matched_exams[0]["title"])
            if item:
                extra["item_analysis"] = item
        return {
            "role": "BRANCH_MANAGER",
            "analytics": analytics_service.get_branch_analytics(db, inst_id or "", target_br),
            "revaluation_summary": _get_staff_revaluation_summary(
                db, inst_id, branch_id=target_br
            ),
            **extra,
        }

    if role == "INSTITUTE_DIRECTOR":
        extra = _get_scoped_entity_lookup(db, query=query, institute_id=inst_id, branch_id=branch_id)
        matched_exams = extra.get("matched_exam_rankings") or []
        if matched_exams:
            item = _get_item_analysis_summary(db, matched_exams[0]["exam_id"], matched_exams[0]["title"])
            if item:
                extra["item_analysis"] = item
        if branch_id:
            return {
                "role": role,
                "analytics": analytics_service.get_branch_analytics(db, inst_id or "", branch_id),
                "revaluation_summary": _get_staff_revaluation_summary(
                    db, inst_id, branch_id=branch_id
                ),
                **extra,
            }
        return {
            "role": role,
            "analytics": analytics_service.get_executive_analytics(db, inst_id),
            "revaluation_summary": _get_staff_revaluation_summary(db, inst_id),
            **extra,
        }

    return {"role": role, "error": "Unsupported role"}
