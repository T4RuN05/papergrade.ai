import uuid
import json
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any, Tuple
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import select, func, or_

from backend.app.config import settings
from backend.app.db.session import get_db
from backend.app.db.base import get_iso_now
from backend.app.db.models import (
    RevaluationRequest,
    Submission,
    Exam,
    Student,
    Answer,
    Batch,
    User,
    AuditLog,
    RubricVersion,
)
from backend.app.services.auth import (
    forbid_parent_mutation,
    get_current_user,
    require_branch_manager,
)
from backend.app.services.notification_service import (
    send_notification,
    notify_branch_managers,
    notify_institute_directors,
    notify_root_admins,
    get_branch_name,
)
from backend.app.services.portal_cache import PortalStateEpochManager

router = APIRouter(prefix="/api/revaluation", tags=["Manual Revaluation (Strictly Human)"])


class SubmitRevaluationRequest(BaseModel):
    question_ids: List[str]
    student_reason: str


class RevisedAnswerItem(BaseModel):
    question_id: str
    # Rubric identity is (question_id, subquestion_id): MCQ sub-questions repeat
    # question_id, so the sub-question token is required to target one answer.
    subquestion_id: Optional[str] = None
    revised_marks: float
    comment: str


class ResolveRevaluationRequest(BaseModel):
    decision: str  # "MARKS_REVISED" or "MARKS_UPHELD"
    reviewer_notes: str
    revised_answers: Optional[List[RevisedAnswerItem]] = None


@router.post("/{submission_id}/request")
def request_revaluation(
    submission_id: str,
    req: SubmitRevaluationRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Student submits a revaluation request within the 7-calendar-day window from publication.
    Enforces time bounds, student ownership, and single-open-request invariants via ORM.
    """
    forbid_parent_mutation(current_user)
    clean_reason = req.student_reason.strip()
    if not clean_reason:
        raise HTTPException(status_code=400, detail="A justification reason is required for revaluation.")
    if not req.question_ids:
        raise HTTPException(status_code=400, detail="At least one question must be selected for revaluation.")

    result = db.execute(
        select(Submission, Exam)
        .join(Exam, Submission.exam_id == Exam.id)
        .where(Submission.id == submission_id)
    ).first()

    if not result:
        raise HTTPException(status_code=404, detail="Submission not found.")

    sub, exam = result

    # Check publication state strictly (do not allow COMPLETED status alone to bypass publication)
    is_published = (
        sub.publication_status == "PUBLISHED" or 
        bool(exam.is_published == 1)
    )
    if not is_published:
        raise HTTPException(status_code=400, detail="Cannot request revaluation before official results publication.")

    # Check 7-calendar-day window
    from backend.app.services.authorization import parse_iso_utc
    now_dt = datetime.now(timezone.utc)
    pub_dt = parse_iso_utc(exam.published_at) or parse_iso_utc(sub.created_at) or now_dt
    window_expiry_dt = pub_dt + timedelta(days=settings.REVALUATION_WINDOW_DAYS)

    if now_dt > window_expiry_dt:
        raise HTTPException(
            status_code=400,
            detail=f"Revaluation window has expired. Requests must be submitted within {settings.REVALUATION_WINDOW_DAYS} calendar days of publication."
        )

    # Check for existing open request
    existing_open = db.scalar(
        select(RevaluationRequest.id)
        .where(
            RevaluationRequest.submission_id == submission_id,
            RevaluationRequest.status.in_(['SUBMITTED', 'UNDER_REVIEW'])
        )
    )
    if existing_open:
        raise HTTPException(status_code=400, detail="A revaluation request is already pending for this submission.")

    # Student ownership enforcement (BOLA prevention)
    student_id = None
    if current_user and current_user.get("role") == "STUDENT":
        stu_rec = db.scalar(
            select(Student)
            .where(Student.user_id == current_user["sub"])
            .order_by(Student.account_claimed.desc(), Student.claimed_at.desc())
            .limit(1)
        )
        if stu_rec:
            student_id = stu_rec.id
        else:
            student_id = current_user.get("student_id") or current_user["sub"]

        user_roll = (current_user.get("roll_number") or (stu_rec.roll_number if stu_rec else "")).strip().upper()
        owns_sub = (user_roll and sub.roll_number and sub.roll_number.upper() == user_roll) or (student_id and sub.student_id == student_id)
        if not owns_sub:
            raise HTTPException(status_code=403, detail="Forbidden: You can only request revaluation for your own submission.")

    if not student_id:
        student_id = sub.student_id

    if not student_id and sub.roll_number:
        stu_rec = db.scalar(
            select(Student)
            .where(func.upper(Student.roll_number) == sub.roll_number.strip().upper())
            .order_by(Student.account_claimed.desc(), Student.claimed_at.desc())
            .limit(1)
        )
        if stu_rec:
            student_id = stu_rec.id

    if not student_id and current_user:
        student_id = current_user["sub"]

    req_id = f"rev_{uuid.uuid4().hex[:12]}"
    now_iso = now_dt.isoformat()
    expiry_iso = window_expiry_dt.isoformat()

    new_rev = RevaluationRequest(
        id=req_id,
        submission_id=submission_id,
        student_id=student_id,
        exam_id=sub.exam_id,
        status='SUBMITTED',
        question_ids_json=json.dumps(req.question_ids),
        student_reason=clean_reason,
        requested_at=now_iso,
        expires_at=expiry_iso,
    )
    db.add(new_rev)

    # Student notification
    q_str = ", ".join(req.question_ids)
    exam_title = exam.title or "Exam"
    send_notification(
        cursor=db,
        user_id=current_user["sub"],
        notif_type="REVALUATION_REQUESTED",
        title="Revaluation Appeal Lodged",
        message=f"Your appeal for '{exam_title}' on question(s) {q_str} has been received and is pending faculty review.",
        link_url="/student/revaluation"
    )

    effective_branch = exam.branch_id
    if not effective_branch and sub.batch_id:
        batch = db.scalar(select(Batch).where(Batch.id == sub.batch_id))
        if batch:
            effective_branch = batch.branch_id

    branch_name = get_branch_name(db, effective_branch)
    roll = sub.roll_number or "Student"

    notify_branch_managers(
        cursor=db,
        branch_id=effective_branch,
        notif_type="REVALUATION_REQUESTED",
        title="New Revaluation Request",
        message=f"Student {roll} requested revaluation for '{exam_title}' on question(s) {q_str}.",
        link_url="/revaluation"
    )

    notify_institute_directors(
        cursor=db,
        institute_id=exam.institute_id,
        notif_type="REVALUATION_REQUESTED",
        title="New Revaluation Request",
        message=f"{branch_name} • Student {roll} requested revaluation for '{exam_title}' on question(s) {q_str}.",
        link_url="/revaluation",
    )

    notify_root_admins(
        cursor=db,
        notif_type="REVALUATION_REQUESTED",
        title="Revaluation Appeal Submitted",
        message=f"{branch_name} • Student {roll} submitted an appeal for '{exam_title}' (Questions: {q_str}).",
        link_url="/revaluation"
    )

    db.add(AuditLog(
        id=f"aud_{uuid.uuid4().hex[:12]}",
        user_id=current_user["sub"],
        action="SUBMIT_REVALUATION_REQUEST",
        resource_type="SUBMISSION",
        resource_id=submission_id,
        details_json=json.dumps({"request_id": req_id, "question_ids": req.question_ids}),
        created_at=now_iso
    ))

    db.commit()

    if student_id:
        PortalStateEpochManager.bump_user(student_id)
    if effective_branch:
        PortalStateEpochManager.bump_branch(effective_branch)

    return {
        "status": "success",
        "request_id": req_id,
        "submission_id": submission_id,
        "questions_selected": req.question_ids,
        "expires_at": expiry_iso,
        "message": "Revaluation request submitted successfully. It will be reviewed manually by an evaluator."
    }


@router.get("/my-requests")
def get_my_revaluation_requests(
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Returns all revaluation requests submitted by the logged-in student via ORM.
    """
    st = db.scalar(
        select(Student).where(Student.user_id == current_user["sub"]).limit(1)
    )
    stu_id = st.id if st else (current_user.get("student_id") or "")
    stu_roll = (st.roll_number if st else (current_user.get("roll_number") or "")).strip().upper()

    inst_id = current_user.get("institute_id")
    identity_clauses = [
        RevaluationRequest.student_id == stu_id,
        Submission.student_id == stu_id,
    ]
    if stu_roll:
        identity_clauses.append(func.upper(Submission.roll_number) == stu_roll)

    where_clauses = [or_(*identity_clauses)]
    if inst_id:
        where_clauses.append(Exam.institute_id == inst_id)

    stmt = (
        select(RevaluationRequest, Submission, Exam)
        .join(Submission, RevaluationRequest.submission_id == Submission.id)
        .join(Exam, Submission.exam_id == Exam.id)
        .where(*where_clauses)
        .order_by(RevaluationRequest.requested_at.desc())
    )

    rows = db.execute(stmt).all()
    output = []
    for r, s, e in rows:
        output.append({
            "id": r.id,
            "submission_id": r.submission_id,
            "student_id": r.student_id,
            "question_ids_json": r.question_ids_json,
            "student_reason": r.student_reason,
            "status": r.status,
            "decision": r.decision,
            "reviewer_notes": r.reviewer_notes,
            "resolution_notes": r.reviewer_notes,
            "delta_marks": getattr(r, "delta_marks", None),
            "resolved_by": r.resolved_by,
            "requested_at": r.requested_at,
            "resolved_at": r.resolved_at,
            "student_name": s.student_name,
            "roll_number": s.roll_number,
            "total_awarded_marks": s.total_awarded_marks,
            "max_marks": s.max_marks,
            "exam_title": e.title,
            "exam_subject": e.subject,
        })
    return output


@router.get("/requests")
def list_revaluation_requests(
    exam_id: Optional[str] = None,
    branch_id: Optional[str] = None,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db)
):
    """
    Review desk: lists pending student revaluation requests.
    Multi-tenant scoped by branch and institute for Branch Managers and Directors.
    """
    stmt = (
        select(RevaluationRequest, Submission, Exam)
        .join(Submission, RevaluationRequest.submission_id == Submission.id)
        .join(Exam, Submission.exam_id == Exam.id)
    )

    user_role = current_user.get("role")
    if user_role == "BRANCH_MANAGER":
        u_branch = current_user.get("branch_id")
        u_inst = current_user.get("institute_id")
        if not u_branch:
            raise HTTPException(status_code=403, detail="Forbidden: Branch assignment missing.")
        stmt = stmt.where(Exam.branch_id == u_branch)
        if u_inst:
            stmt = stmt.where(Exam.institute_id == u_inst)
    elif user_role == "TEACHER":
        u_branch = current_user.get("branch_id")
        u_inst = current_user.get("institute_id")
        if not u_inst and not u_branch:
            raise HTTPException(status_code=403, detail="Forbidden: Institute or branch assignment missing.")
        if u_branch:
            stmt = stmt.where(Exam.branch_id == u_branch)
        if u_inst:
            stmt = stmt.where(Exam.institute_id == u_inst)
    elif user_role == "INSTITUTE_DIRECTOR":
        u_inst = current_user.get("institute_id")
        if not u_inst:
            raise HTTPException(status_code=403, detail="Forbidden: Institute assignment missing.")
        stmt = stmt.where(Exam.institute_id == u_inst)

    if exam_id:
        stmt = stmt.where(Submission.exam_id == exam_id)
    if branch_id:
        stmt = stmt.where(Exam.branch_id == branch_id)

    stmt = stmt.order_by(RevaluationRequest.requested_at.asc())
    rows = db.execute(stmt).all()

    output = []
    for r, s, e in rows:
        output.append({
            "id": r.id,
            "submission_id": r.submission_id,
            "student_id": r.student_id,
            "question_ids_json": r.question_ids_json,
            "student_reason": r.student_reason,
            "status": r.status,
            "decision": r.decision,
            "reviewer_notes": r.reviewer_notes,
            "resolution_notes": r.reviewer_notes,
            "delta_marks": getattr(r, "delta_marks", None),
            "resolved_by": r.resolved_by,
            "requested_at": r.requested_at,
            "resolved_at": r.resolved_at,
            "student_name": s.student_name,
            "roll_number": s.roll_number,
            "total_awarded_marks": s.total_awarded_marks,
            "max_marks": s.max_marks,
            "exam_title": e.title,
        })
    return output


@router.post("/{request_id}/resolve")
def resolve_revaluation_request(
    request_id: str,
    req: ResolveRevaluationRequest,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db)
):
    """
    Manually resolves a revaluation request.
    CRITICAL INVARIANT: NEVER INVOKES AI. 100% human-verified marks update.
    Recalculates totals using Best-of-N and section constraints, updates audit logs, and notifies student via ORM.
    """
    if req.decision not in ["MARKS_REVISED", "MARKS_UPHELD"]:
        raise HTTPException(status_code=400, detail="Decision must be MARKS_REVISED or MARKS_UPHELD.")

    reval = db.scalar(
        select(RevaluationRequest)
        .where(RevaluationRequest.id == request_id)
        .with_for_update()
    )
    if not reval:
        raise HTTPException(status_code=404, detail="Revaluation request not found.")
    if reval.status not in ("SUBMITTED", "UNDER_REVIEW"):
        raise HTTPException(status_code=400, detail=f"Revaluation request has already been resolved (status={reval.status}).")

    sub_id = reval.submission_id
    now = get_iso_now()

    sub = db.scalar(select(Submission).where(Submission.id == sub_id))
    if not sub:
        raise HTTPException(status_code=404, detail="Submission not found.")

    exam = db.scalar(select(Exam).where(Exam.id == sub.exam_id))
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found.")

    from backend.app.services.authorization import verify_staff_exam_scope
    verify_staff_exam_scope(current_user, exam.institute_id, exam.branch_id, exam_id=exam.id)

    # If marks revised, apply human overrides to the answers table
    if req.decision == "MARKS_REVISED":
        if not req.revised_answers:
            raise HTTPException(
                status_code=400,
                detail="Decision MARKS_REVISED requires at least one revised answer item."
            )
        from backend.app.services.grading_service import _rubric_question_key

        ans_list = db.scalars(select(Answer).where(Answer.submission_id == sub_id)).all()
        ans_map: Dict[Tuple[str, Optional[str]], List[Answer]] = {}
        for a in ans_list:
            ans_map.setdefault(_rubric_question_key(a.question_id, a.subquestion_id), []).append(a)

        for item in req.revised_answers:
            candidates = ans_map.get(_rubric_question_key(item.question_id, item.subquestion_id)) or []
            if not candidates and item.subquestion_id is None:
                # A payload naming only the question is safe only when it is unambiguous.
                candidates = [
                    a for a in ans_list
                    if str(a.question_id or "").strip().lower() == str(item.question_id or "").strip().lower()
                ]
            if len(candidates) != 1:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Question '{item.question_id}'"
                        + (f" ({item.subquestion_id})" if item.subquestion_id else "")
                        + " does not identify exactly one answer in this submission."
                    )
                )
            target_ans = candidates[0]
            target_ans.awarded_marks = max(0.0, min(float(item.revised_marks), float(target_ans.max_marks)))
            target_ans.is_manual_override = 1
            target_ans.is_missing = 0
            target_ans.override_reason = f"[Revaluation] {item.comment}"
            target_ans.updated_at = now
        db.flush()

        # Recalculate submission total and percentage via Best-of-N rules and section limits
        rub_row = db.scalar(
            select(RubricVersion)
            .where(RubricVersion.exam_id == sub.exam_id, RubricVersion.is_approved == 1)
            .order_by(RubricVersion.version_num.desc())
            .limit(1)
        )
        rubric_data = json.loads(rub_row.rubric_data) if rub_row and rub_row.rubric_data else {}
        from backend.app.services.grading_service import GradingService
        tot_award, tot_max, percentage, overall_needs_review = GradingService.apply_best_of_n_and_compute_totals(
            db, sub_id, rubric_data, now
        )

        sub.total_awarded_marks = tot_award
        sub.max_marks = tot_max
        sub.percentage = percentage
        sub.is_manual_override = 1
        sub.reviewed_at = now
        sub.updated_at = now

    # Resolve request
    reval.status = 'RESOLVED'
    reval.decision = req.decision
    reval.reviewer_notes = req.reviewer_notes.strip() if req.reviewer_notes else None
    reval.resolved_by = current_user["sub"]
    reval.resolved_at = now

    # Notify student and management
    sub_owner = db.execute(
        select(Submission, Exam)
        .join(Exam, Submission.exam_id == Exam.id)
        .where(Submission.id == sub_id)
    ).first()

    student_user_id = None
    exam_title = exam.title or "Exam"
    exam_branch = exam.branch_id
    if sub_owner:
        s_obj, e_obj = sub_owner
        # Priority 1: Check audit_logs to identify the specific student user who submitted the appeal
        audit_submitter = db.scalar(
            select(AuditLog.user_id)
            .where(
                AuditLog.action == 'SUBMIT_REVALUATION_REQUEST',
                or_(
                    AuditLog.resource_id == sub_id,
                    AuditLog.details_json.like(f'%"{request_id}"%')
                )
            )
            .order_by(AuditLog.created_at.desc())
            .limit(1)
        )
        if audit_submitter:
            u_check = db.scalar(select(User.id).where(User.id == audit_submitter))
            if u_check:
                student_user_id = audit_submitter

        # Priority 2: Look up claimed student account by student_id or roll number
        if not student_user_id:
            stu_claim = db.scalar(
                select(Student.user_id)
                .where(
                    or_(
                        Student.id == s_obj.student_id,
                        func.upper(Student.roll_number) == (s_obj.roll_number or "").strip().upper()
                    ),
                    Student.user_id.isnot(None)
                )
                .order_by(Student.account_claimed.desc(), Student.claimed_at.desc())
                .limit(1)
            )
            if stu_claim:
                student_user_id = stu_claim

        # Priority 3: Check if student_id is user_id
        if not student_user_id and s_obj.student_id:
            u_check = db.scalar(select(User.id).where(User.id == s_obj.student_id))
            if u_check:
                student_user_id = s_obj.student_id

        exam_title = e_obj.title or "Exam"
        exam_branch = e_obj.branch_id
        roll_num = s_obj.roll_number or "Student"
        if student_user_id:
            send_notification(
                cursor=db,
                user_id=student_user_id,
                notif_type="REVALUATION_DECIDED",
                title="Revaluation Resolved",
                message=f"Your revaluation request for '{exam_title}' has been resolved: {req.decision.replace('_', ' ')}.",
                link_url="/student/revaluation"
            )

        notify_branch_managers(
            cursor=db,
            branch_id=exam_branch,
            notif_type="REVALUATION_DECIDED",
            title="Revaluation Appeal Resolved",
            message=f"Revaluation for student {roll_num} on '{exam_title}' has been resolved: {req.decision.replace('_', ' ')}.",
            link_url="/revaluation",
            exclude_user_id=current_user["sub"]
        )

        if current_user.get("role") == "BRANCH_MANAGER":
            b_name = get_branch_name(db, exam_branch)
            notify_root_admins(
                cursor=db,
                notif_type="REVALUATION_DECIDED",
                title="Branch Revaluation Resolved",
                message=f"{b_name} • Revaluation for student {roll_num} on '{exam_title}' was resolved as {req.decision.replace('_', ' ')}.",
                link_url="/revaluation",
                exclude_user_id=current_user["sub"]
            )

    db.add(AuditLog(
        id=f"aud_{uuid.uuid4().hex[:12]}",
        user_id=current_user["sub"],
        action="RESOLVE_REVALUATION",
        resource_type="REVALUATION_REQUEST",
        resource_id=request_id,
        details_json=json.dumps({"decision": req.decision, "notes": (req.reviewer_notes or "").strip()}),
        created_at=now
    ))

    if req.decision == "MARKS_REVISED" and sub.exam_id:
        from backend.app.services import analytics_service
        analytics_service.invalidate_exam_snapshot(db, sub.exam_id)

    db.commit()

    if student_user_id:
        PortalStateEpochManager.bump_user(student_user_id)
    if exam_branch:
        PortalStateEpochManager.bump_branch(exam_branch)

    # D-15: Ensure annotated PDF is re-stamped and re-synced to storage after human marks revision
    if req.decision == "MARKS_REVISED":
        from backend.app.services.grading_service import GradingService
        GradingService.trigger_background_export_pdf(sub_id)

    return {
        "status": "success",
        "request_id": request_id,
        "decision": req.decision,
        "resolved_at": now
    }
