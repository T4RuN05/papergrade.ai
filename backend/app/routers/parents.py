"""Read-only Parent Portal API.

A PARENT user is linked to one or more students through `parent_students` and
may only read published results for those children. No endpoint here mutates
academic data.
"""

import asyncio
from typing import Any, Dict, List, Optional, Set

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from backend.app.db.models import (
    Batch,
    Branch,
    Exam,
    ExamBatch,
    ParentStudent,
    RevaluationRequest,
    RevaluationQuestionDecision,
    Student,
    Submission,
    SubmissionWindow,
    User,
)
from backend.app.db.session import get_db, get_session
from backend.app.services.auth import require_parent
from backend.app.services.authorization import is_exam_published
from backend.app.services.portal_cache import PortalStateEpochManager
from backend.app.services.retention_service import RetentionService
from backend.app.services.revaluation_service import (
    question_progress,
    request_question_tokens,
    select_preferred_revaluation_requests,
    serialize_decision,
)

router = APIRouter(prefix="/api/parent", tags=["Parent Portal"])


def _linked_students(db: Session, parent_user: Dict[str, Any]) -> List[Student]:
    rows = db.scalars(
        select(Student)
        .join(ParentStudent, ParentStudent.student_id == Student.id)
        .where(
            ParentStudent.parent_user_id == parent_user["sub"],
            ParentStudent.is_active == 1,
            ParentStudent.institute_id == parent_user.get("institute_id"),
        )
        .order_by(Student.full_name.asc())
    ).all()
    return list(rows)


def get_authorized_student(
    db: Session,
    parent_user: Dict[str, Any],
    student_id: Optional[str] = None,
) -> Student:
    from backend.app.services.institute_settings_service import get_institute_settings

    if not get_institute_settings(parent_user.get("institute_id"), db=db).parent_portal_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The Parent Portal is currently disabled for your institute.",
        )
    students = _linked_students(db, parent_user)
    if not students:
        raise HTTPException(status_code=403, detail="Forbidden: No student is linked to this parent account.")
    if student_id:
        match = next((s for s in students if s.id == student_id), None)
        if not match:
            raise HTTPException(status_code=403, detail="Forbidden: This student is not linked to your account.")
        return match
    return students[0]


def _parse_allowed_batch_ids(raw_bids: Optional[str]) -> Set[str]:
    import json

    if not raw_bids:
        return set()
    s = str(raw_bids).strip()
    if not s:
        return set()
    try:
        parsed = json.loads(s)
        if isinstance(parsed, list):
            return {str(b).strip().strip("'\"") for b in parsed if str(b).strip()}
    except Exception:
        pass
    cleaned = s.strip("{}[]()").replace("'", "").replace('"', "")
    return {b.strip() for b in cleaned.split(",") if b.strip()}


def _student_cards(db: Session, students: List[Student]) -> List[Dict[str, Any]]:
    user_ids = [s.user_id for s in students if s.user_id]
    users = {
        u.id: u for u in db.scalars(select(User).where(User.id.in_(user_ids))).all()
    } if user_ids else {}
    batch_ids = [s.batch_id for s in students if s.batch_id]
    batches = {
        b.id: b for b in db.scalars(select(Batch).where(Batch.id.in_(batch_ids))).all()
    } if batch_ids else {}
    branch_ids = list({b.branch_id for b in batches.values() if b.branch_id})
    branches = {
        br.id: br for br in db.scalars(select(Branch).where(Branch.id.in_(branch_ids))).all()
    } if branch_ids else {}

    cards = []
    for st in students:
        batch = batches.get(st.batch_id)
        branch = branches.get(batch.branch_id) if batch and batch.branch_id else None
        cards.append(
            {
                "id": st.id,
                "student_id": st.id,
                "full_name": st.full_name,
                "roll_number": st.roll_number,
                "batch_id": st.batch_id,
                "batch_name": batch.name if batch else None,
                "branch_id": branch.id if branch else (batch.branch_id if batch else None),
                "branch_name": branch.name if branch else None,
                "avatar_url": (
                    users[st.user_id].google_picture
                    if st.user_id and st.user_id in users
                    else None
                ),
            }
        )
    return cards


def _visible_published_exams(db: Session, student: Student, branch: Optional[Branch]) -> List[Exam]:
    if branch is None:
        return []
    stmt = select(Exam)
    if branch and branch.institute_id:
        stmt = stmt.where(Exam.institute_id == branch.institute_id)
    if branch:
        stmt = stmt.where(Exam.branch_id == branch.id)
    exams = db.scalars(stmt.order_by(Exam.created_at.desc())).all()

    scoped_ex_ids = [
        ex.id
        for ex in exams
        if (ex.batch_scope or "ALL").upper() not in ("ALL", "") and not _parse_allowed_batch_ids(ex.batch_ids)
    ]
    batch_ids_by_exam: Dict[str, Set[str]] = {}
    if scoped_ex_ids:
        for eid, bid in db.execute(
            select(ExamBatch.exam_id, ExamBatch.batch_id).where(ExamBatch.exam_id.in_(scoped_ex_ids))
        ).all():
            if bid:
                batch_ids_by_exam.setdefault(eid, set()).add(bid)

    visible: List[Exam] = []
    for ex in exams:
        if not is_exam_published(ex):
            continue
        scope = (ex.batch_scope or "ALL").upper()
        if scope in ("ALL", ""):
            visible.append(ex)
            continue
        allowed = _parse_allowed_batch_ids(ex.batch_ids) or batch_ids_by_exam.get(ex.id, set())
        if student.batch_id and str(student.batch_id) in allowed:
            visible.append(ex)
    return visible


def _submission_map(db: Session, student: Student, exam_ids: List[str]) -> Dict[str, Submission]:
    if not exam_ids:
        return {}
    ownership = [Submission.student_id == student.id]
    if student.roll_number:
        ownership.append(func.upper(Submission.roll_number) == student.roll_number.strip().upper())
    rows = db.scalars(
        select(Submission)
        .where(
            Submission.exam_id.in_(exam_ids),
            Submission.submission_status == "SUBMITTED",
            or_(*ownership),
        )
        .order_by(Submission.created_at.desc())
    ).all()
    result: Dict[str, Submission] = {}
    for sub in rows:
        result.setdefault(sub.exam_id, sub)
    return result


def _batch_averages(db: Session, exam_ids: List[str]) -> Dict[str, float]:
    if not exam_ids:
        return {}
    rows = db.execute(
        select(Submission.exam_id, func.avg(Submission.percentage))
        .where(
            Submission.exam_id.in_(exam_ids),
            Submission.submission_status == "SUBMITTED",
            Submission.publication_status == "PUBLISHED",
            Submission.percentage.isnot(None),
        )
        .group_by(Submission.exam_id)
    ).all()
    return {eid: round(float(avg), 2) for eid, avg in rows if avg is not None}


def _revaluation_map(db: Session, submission_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    if not submission_ids:
        return {}
    rows = db.scalars(
        select(RevaluationRequest)
        .where(RevaluationRequest.submission_id.in_(submission_ids))
        .order_by(RevaluationRequest.requested_at.desc())
    ).all()
    all_ids = [r.id for r in rows]
    decisions_by_req: Dict[str, List[RevaluationQuestionDecision]] = {}
    if all_ids:
        for d in db.scalars(
            select(RevaluationQuestionDecision)
            .where(RevaluationQuestionDecision.request_id.in_(all_ids))
            .order_by(RevaluationQuestionDecision.resolved_at.asc())
        ).all():
            decisions_by_req.setdefault(d.request_id, []).append(d)
    selected = select_preferred_revaluation_requests(rows, decisions_by_req)
    result: Dict[str, Dict[str, Any]] = {}
    for r in selected:
        decisions = decisions_by_req.get(r.id, [])
        progress = question_progress(request_question_tokens(r), decisions)
        result[r.submission_id] = {
            "id": r.id,
            "status": r.status,
            "student_reason": r.student_reason,
            "decision": r.decision,
            "reviewer_notes": r.reviewer_notes,
            "requested_at": r.requested_at,
            "resolved_at": r.resolved_at,
            "question_decisions": [serialize_decision(d) for d in decisions],
            "resolved_question_count": progress["resolved_questions"],
            "total_question_count": progress["total_questions"],
            "fully_resolved": progress["fully_resolved"],
        }
    return result


def _build_portal_state(db: Session, parent_user: Dict[str, Any], student_id: Optional[str]) -> Dict[str, Any]:
    students = _linked_students(db, parent_user)
    student = get_authorized_student(db, parent_user, student_id)
    cards = _student_cards(db, students)

    batch = db.scalar(select(Batch).where(Batch.id == student.batch_id)) if student.batch_id else None
    branch = db.scalar(select(Branch).where(Branch.id == batch.branch_id)) if batch and batch.branch_id else None

    exams = _visible_published_exams(db, student, branch)
    exam_ids = [ex.id for ex in exams]
    submissions = _submission_map(db, student, exam_ids)
    averages = _batch_averages(db, exam_ids)
    revaluations = _revaluation_map(db, [s.id for s in submissions.values()])

    window_rows = db.execute(
        select(SubmissionWindow.exam_id, func.min(SubmissionWindow.opened_at))
        .where(SubmissionWindow.exam_id.in_(exam_ids))
        .group_by(SubmissionWindow.exam_id)
    ).all() if exam_ids else []
    first_opened = {eid: op for eid, op in window_rows if op}

    recent_exams: List[Dict[str, Any]] = []
    subject_buckets: Dict[str, List[Dict[str, Any]]] = {}
    student_pcts: List[float] = []
    batch_pcts: List[float] = []
    submitted_count = 0

    from backend.app.services.institute_settings_service import get_institute_settings

    inst_cfg = get_institute_settings(parent_user.get("institute_id"), db=db)
    for ex in exams:
        sub = submissions.get(ex.id)
        pct = None
        awarded = None
        if sub and sub.percentage is not None:
            pct = round(float(sub.percentage), 2)
            awarded = sub.total_awarded_marks
            submitted_count += 1
            student_pcts.append(pct)
            if averages.get(ex.id) is not None:
                batch_pcts.append(averages[ex.id])
        status_label = "MISSED" if not sub else ("GRADED" if is_exam_published(ex) else "PENDING_EVALUATION")

        retention = RetentionService.get_retention_info(
            {
                "is_document_purged": bool(sub.is_document_purged) if sub else False,
                "graded_at": sub.graded_at if sub else None,
                "retention_expires_at": sub.retention_expires_at if sub else None,
                "exam_published_at": ex.published_at,
                "exam_revaluation_window_until": ex.revaluation_window_until,
            },
            revaluation_window_days=inst_cfg.revaluation_window_days,
            revaluation_enabled=inst_cfg.revaluation_enabled,
        ) if sub else {}

        row = {
            "exam_id": ex.id,
            "title": ex.title,
            "subject": ex.subject,
            "exam_date": first_opened.get(ex.id) or ex.created_at,
            "total_marks": ex.total_marks,
            "status": status_label,
            "submission_id": sub.id if sub else None,
            "awarded_marks": awarded,
            "percentage": pct,
            "batch_average_pct": averages.get(ex.id),
            "is_document_purged": bool(sub.is_document_purged) if sub else False,
            "retention_expires_at": retention.get("retention_expires_at") if sub else None,
            "revaluation_status": (revaluations.get(sub.id) or {}).get("status") if sub else None,
            "revaluation_fully_resolved": bool((revaluations.get(sub.id) or {}).get("fully_resolved")) if sub else False,
            "revaluation_resolved_count": (revaluations.get(sub.id) or {}).get("resolved_question_count") if sub else None,
            "revaluation_total_count": (revaluations.get(sub.id) or {}).get("total_question_count") if sub else None,
        }
        recent_exams.append(row)

        subject_buckets.setdefault(ex.subject or "General", []).append(
            {
                "exam_id": ex.id,
                "exam_title": ex.title,
                "date": first_opened.get(ex.id) or ex.created_at,
                "student_pct": pct,
                "batch_avg_pct": averages.get(ex.id),
            }
        )

    subject_trends = [
        {"subject": subject, "points": list(reversed(points))}
        for subject, points in sorted(subject_buckets.items())
    ]

    exams_conducted = len(exams)
    parent_row = db.scalar(select(User).where(User.id == parent_user.get("sub")))
    return {
        "parent": {
            "full_name": parent_row.full_name if parent_row else parent_user.get("full_name"),
            "phone_number": parent_row.phone_number if parent_row else None,
            "email": parent_row.email if parent_row else None,
        },
        "linked_students": cards,
        "active_student": next((c for c in cards if c["id"] == student.id), None),
        "summary_kpis": {
            "exams_conducted": exams_conducted,
            "exams_submitted": submitted_count,
            "exams_missed": max(0, exams_conducted - submitted_count),
            "overall_average_pct": round(sum(student_pcts) / len(student_pcts), 2) if student_pcts else None,
            "batch_average_pct": round(sum(batch_pcts) / len(batch_pcts), 2) if batch_pcts else None,
        },
        "recent_exams": recent_exams[:10],
        "subject_trends": subject_trends,
    }


def _portal_state_with_etag_sync(
    parent_user: Dict[str, Any],
    student_id: Optional[str],
    if_none_match: str,
) -> tuple[str, Optional[Dict[str, Any]]]:
    with get_session() as db:
        student = get_authorized_student(db, parent_user, student_id)
        batch = db.scalar(select(Batch).where(Batch.id == student.batch_id)) if student.batch_id else None
        branch_id = batch.branch_id if batch else None
        current_etag = PortalStateEpochManager.get_etag(
            branch_id=branch_id, user_id=parent_user["sub"], scope_suffix=student.id
        )
        if if_none_match == current_etag:
            return current_etag, None
        return current_etag, _build_portal_state(db, parent_user, student_id)


@router.get("/portal-state")
async def parent_portal_state(
    request: Request,
    response: Response,
    student_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(require_parent),
):
    """Consolidated read-only portal payload for the parent dashboard (ETag 304 fast-path)."""
    if_none_match = request.headers.get("if-none-match", "").strip()
    current_etag, data = await asyncio.to_thread(
        _portal_state_with_etag_sync, current_user, student_id, if_none_match
    )
    if data is None:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED)

    response.headers["ETag"] = current_etag
    response.headers["Cache-Control"] = "private, no-cache, must-revalidate"
    return data


@router.get("/past-submissions")
async def parent_past_submissions(
    student_id: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=50),
    search: Optional[str] = Query(None),
    subject: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(require_parent),
):
    """Paginated published exam history for a linked child."""
    return await asyncio.to_thread(
        _past_submissions_sync, current_user, student_id, page, limit, search, subject, status
    )


def _past_submissions_sync(
    parent_user: Dict[str, Any],
    student_id: Optional[str],
    page: int,
    limit: int,
    search: Optional[str] = None,
    subject: Optional[str] = None,
    status_filter: Optional[str] = None,
) -> Dict[str, Any]:
    with get_session() as db:
        student = get_authorized_student(db, parent_user, student_id)
        batch = db.scalar(select(Batch).where(Batch.id == student.batch_id)) if student.batch_id else None
        branch = db.scalar(select(Branch).where(Branch.id == batch.branch_id)) if batch and batch.branch_id else None

        exams = _visible_published_exams(db, student, branch)
        exam_ids = [ex.id for ex in exams]
        submissions = _submission_map(db, student, exam_ids)
        averages = _batch_averages(db, exam_ids)
        revaluations = _revaluation_map(db, [s.id for s in submissions.values()])

        q_lower = (search or "").strip().lower()
        subj_lower = (subject or "").strip().lower()
        status_upper = (status_filter or "").strip().upper()

        from backend.app.services.institute_settings_service import get_institute_settings

        inst_cfg = get_institute_settings(parent_user.get("institute_id"), db=db)
        items: List[Dict[str, Any]] = []
        for ex in exams:
            sub = submissions.get(ex.id)
            if not sub:
                continue
            if q_lower and q_lower not in (ex.title or "").lower() and q_lower not in (ex.subject or "").lower():
                continue
            if subj_lower and subj_lower != "all" and (ex.subject or "").lower() != subj_lower:
                continue
            if status_upper and status_upper not in ("ALL", "PUBLISHED"):
                continue

            retention = RetentionService.get_retention_info(
                {
                    "is_document_purged": bool(sub.is_document_purged),
                    "graded_at": sub.graded_at,
                    "retention_expires_at": sub.retention_expires_at,
                    "exam_published_at": ex.published_at,
                    "exam_revaluation_window_until": ex.revaluation_window_until,
                },
                revaluation_window_days=inst_cfg.revaluation_window_days,
                revaluation_enabled=inst_cfg.revaluation_enabled,
            )
            items.append(
                {
                    "id": sub.id,
                    "exam_id": ex.id,
                    "exam_title": ex.title,
                    "exam_subject": ex.subject,
                    "exam_date": ex.published_at or ex.created_at,
                    "exam_total_marks": ex.total_marks,
                    "exam_is_published": 1,
                    "exam_lifecycle_status": "PUBLISHED",
                    "exam_status": "PUBLISHED",
                    "is_published": True,
                    "status": "GRADED",
                    "submission_status": "SUBMITTED",
                    "has_question_paper": bool(getattr(ex, "question_paper_pdf_path", None)),
                    "has_answer_key": bool(getattr(ex, "answer_key_pdf_path", None)),
                    "student_name": student.full_name,
                    "roll_number": student.roll_number,
                    "total_awarded_marks": sub.total_awarded_marks,
                    "max_marks": sub.max_marks,
                    "percentage": sub.percentage,
                    "batch_average_pct": averages.get(ex.id),
                    "publication_status": "PUBLISHED",
                    "is_document_purged": bool(sub.is_document_purged),
                    "retention_expires_at": retention.get("retention_expires_at"),
                    "days_remaining": retention.get("days_remaining"),
                    "revaluation": revaluations.get(sub.id),
                }
            )

        total = len(items)
        offset = (page - 1) * limit
        return {
            "items": items[offset : offset + limit],
            "total": total,
            "page": page,
            "limit": limit,
            "has_more": offset + limit < total,
        }


@router.get("/revaluations")
async def parent_revaluations(
    student_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(require_parent),
):
    """Read-only list of revaluation requests submitted for a linked child."""
    return await asyncio.to_thread(_parent_revaluations_sync, current_user, student_id)


def _parent_revaluations_sync(
    parent_user: Dict[str, Any], student_id: Optional[str]
) -> List[Dict[str, Any]]:
    with get_session() as db:
        student = get_authorized_student(db, parent_user, student_id)
        rows = db.execute(
            select(RevaluationRequest, Submission, Exam)
            .join(Submission, Submission.id == RevaluationRequest.submission_id)
            .join(Exam, Exam.id == Submission.exam_id)
            .where(Submission.student_id == student.id)
            .order_by(RevaluationRequest.requested_at.desc())
        ).all()
        req_ids = [req.id for req, _sub, _ex in rows]
        decisions_by_req: Dict[str, List[RevaluationQuestionDecision]] = {}
        if req_ids:
            for d in db.scalars(
                select(RevaluationQuestionDecision)
                .where(RevaluationQuestionDecision.request_id.in_(req_ids))
                .order_by(RevaluationQuestionDecision.resolved_at.asc())
            ).all():
                decisions_by_req.setdefault(d.request_id, []).append(d)

        output: List[Dict[str, Any]] = []
        for req, sub, ex in rows:
            decisions = decisions_by_req.get(req.id, [])
            progress = question_progress(request_question_tokens(req), decisions)
            output.append({
                "id": req.id,
                "submission_id": req.submission_id,
                "student_id": student.id,
                "question_ids_json": req.question_ids_json,
                "student_reason": req.student_reason,
                "status": req.status,
                "decision": req.decision,
                "reviewer_notes": req.reviewer_notes,
                "resolution_notes": req.reviewer_notes,
                "delta_marks": getattr(req, "delta_marks", None),
                "resolved_by": getattr(req, "resolved_by", None),
                "requested_at": req.requested_at,
                "resolved_at": req.resolved_at,
                "student_name": student.full_name,
                "roll_number": student.roll_number,
                "total_awarded_marks": sub.total_awarded_marks,
                "max_marks": sub.max_marks,
                "exam_title": ex.title,
                "exam_subject": ex.subject,
                "question_decisions": [serialize_decision(d) for d in decisions],
                "resolved_question_count": progress["resolved_questions"],
                "total_question_count": progress["total_questions"],
                "fully_resolved": progress["fully_resolved"],
            })
        return output
