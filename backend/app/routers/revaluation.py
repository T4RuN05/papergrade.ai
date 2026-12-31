import uuid
import json
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any, Tuple
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session, defer
from sqlalchemy import select, func, or_

from backend.app.config import settings
from backend.app.db.session import get_db
from backend.app.db.base import get_iso_now
from backend.app.db.models import (
    RevaluationRequest,
    RevaluationQuestionDecision,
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
from backend.app.services.revaluation_service import (
    canonical_token,
    request_question_tokens,
    token_for_answer,
    token_matches_answer,
    decision_for_token,
    is_fully_resolved,
    aggregate_decision,
    serialize_decision,
    question_progress,
    overlapping_tokens,
    resolved_question_tokens,
    tokens_overlap,
)

router = APIRouter(prefix="/api/revaluation", tags=["Manual Revaluation (Strictly Human)"])

MAX_REVAL_QUESTIONS_PER_REQUEST = 5
MAX_REVAL_QUESTIONS_PER_SUBMISSION = 8
DEFAULT_BULK_UPHELD_NOTE = "No change — original evaluation upheld."


class UpholdRemainingRequest(BaseModel):
    reviewer_notes: Optional[str] = None


class SubmitRevaluationRequest(BaseModel):
    question_ids: List[str]
    student_reason: str


class CriterionScoreOverride(BaseModel):
    criterion_id: str
    awarded_marks: float
    evidence: Optional[str] = None


class RevisedAnswerItem(BaseModel):
    question_id: str
    # Rubric identity is (question_id, subquestion_id): MCQ sub-questions repeat
    # question_id, so the sub-question token is required to target one answer.
    subquestion_id: Optional[str] = None
    revised_marks: float
    comment: str
    criterion_scores: Optional[List[CriterionScoreOverride]] = None


class ResolveRevaluationRequest(BaseModel):
    decision: str  # "MARKS_REVISED" or "MARKS_UPHELD"
    reviewer_notes: str
    # The requested token being decided (e.g. "Q4" or "Q4.1"). Required for
    # multi-question requests; inferred when unambiguous for older clients.
    question_id: Optional[str] = None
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
    Enforces time bounds and student ownership via ORM. Multiple requests
    for the same submission are allowed while an earlier request is open.
    """
    forbid_parent_mutation(current_user)
    clean_reason = req.student_reason.strip()
    if not clean_reason:
        raise HTTPException(status_code=400, detail="A justification reason is required for revaluation.")
    if not req.question_ids:
        raise HTTPException(status_code=400, detail="At least one question must be selected for revaluation.")

    unique_q_ids = list(dict.fromkeys(q.strip() for q in req.question_ids if q and q.strip()))
    if not unique_q_ids:
        raise HTTPException(status_code=400, detail="At least one valid question must be selected for revaluation.")
    if len(unique_q_ids) > MAX_REVAL_QUESTIONS_PER_REQUEST:
        raise HTTPException(
            status_code=400,
            detail=f"You can challenge at most {MAX_REVAL_QUESTIONS_PER_REQUEST} questions per request."
        )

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

    # Check per-institute revaluation policy & window (honours operational reopen/extension).
    from backend.app.services.authorization import parse_iso_utc
    from backend.app.services.institute_settings_service import get_institute_settings
    from backend.app.services.revaluation_service import revaluation_window_closes_at

    inst_cfg = get_institute_settings(getattr(exam, "institute_id", None), db=db)
    if not inst_cfg.revaluation_enabled:
        raise HTTPException(
            status_code=403,
            detail="Online revaluation requests are disabled by your institute.",
        )

    now_dt = datetime.now(timezone.utc)
    window_expiry_dt = (
        revaluation_window_closes_at(
            exam, sub.created_at, window_days=inst_cfg.revaluation_window_days
        )
        or now_dt
    )

    if now_dt > window_expiry_dt:
        raise HTTPException(
            status_code=400,
            detail=(
                "Revaluation window has expired. Requests must be submitted within "
                f"{inst_cfg.revaluation_window_days} calendar days of publication."
            ),
        )

    # Each question may only be revaluated once. Questions already finalized
    # by faculty (including legacy RESOLVED requests without decision rows) are
    # permanently locked; remaining open requests only lock their own questions.
    submission_requests = db.scalars(
        select(RevaluationRequest).where(
            RevaluationRequest.submission_id == submission_id,
        )
    ).all()
    request_ids = [r.id for r in submission_requests]
    decisions_by_request: Dict[str, List[RevaluationQuestionDecision]] = {}
    if request_ids:
        for decision in db.scalars(
            select(RevaluationQuestionDecision).where(
                RevaluationQuestionDecision.request_id.in_(request_ids)
            )
        ).all():
            decisions_by_request.setdefault(decision.request_id, []).append(decision)

    resolved_tokens = resolved_question_tokens(
        submission_requests, decisions_by_request
    )
    resolved_conflicts = overlapping_tokens(req.question_ids, resolved_tokens)
    if resolved_conflicts:
        raise HTTPException(
            status_code=400,
            detail=(
                "Question(s) already resolved after revaluation and cannot be "
                "challenged again: "
                + ", ".join(resolved_conflicts)
                + "."
            ),
        )

    open_requests = [
        r for r in submission_requests
        if r.status in ("SUBMITTED", "UNDER_REVIEW")
    ]
    if open_requests:
        pending_tokens: List[str] = []
        for pending in open_requests:
            pending_tokens.extend(request_question_tokens(pending))
        conflicting = overlapping_tokens(req.question_ids, pending_tokens)
        if conflicting:
            raise HTTPException(
                status_code=400,
                detail=(
                    "A revaluation request is already pending for question(s): "
                    + ", ".join(conflicting)
                    + "."
                ),
            )

    existing_challenged_canonical = {
        canonical_token(tok) for tok in resolved_tokens if canonical_token(tok)
    }
    for r_existing in open_requests:
        for tok in request_question_tokens(r_existing):
            key = canonical_token(tok)
            if key:
                existing_challenged_canonical.add(key)
    new_unique_canonical = {
        canonical_token(t) for t in unique_q_ids if canonical_token(t)
    }
    if len(existing_challenged_canonical) + len(new_unique_canonical) > MAX_REVAL_QUESTIONS_PER_SUBMISSION:
        remaining_quota = max(
            0, MAX_REVAL_QUESTIONS_PER_SUBMISSION - len(existing_challenged_canonical)
        )
        raise HTTPException(
            status_code=400,
            detail=(
                f"You can challenge at most {MAX_REVAL_QUESTIONS_PER_SUBMISSION} questions per exam "
                f"(remaining: {remaining_quota})."
            ),
        )

    # Reject unknown or malformed tokens and store deduplicated normalized ones.
    # Lock checks run first so a token pointing at an already-finalized question
    # still returns the permanent-lock message even if its answer row was purged.
    submission_answers = db.scalars(
        select(Answer).where(Answer.submission_id == submission_id)
    ).all()
    normalized_tokens: List[str] = []
    seen_canonical: set = set()
    for raw_token in req.question_ids:
        token = str(raw_token or "").strip()
        key = canonical_token(token)
        if not token or not key:
            raise HTTPException(
                status_code=400,
                detail="A valid question identifier is required for revaluation.",
            )
        if key in seen_canonical:
            continue
        if not any(
            token_matches_answer(token, ans.question_id, ans.subquestion_id)
            for ans in submission_answers
        ):
            raise HTTPException(
                status_code=400,
                detail=f"Question '{token}' does not belong to this submission.",
            )
        seen_canonical.add(key)
        normalized_tokens.append(token)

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
        question_ids_json=json.dumps(normalized_tokens),
        student_reason=clean_reason,
        requested_at=now_iso,
        expires_at=expiry_iso,
    )
    db.add(new_rev)

    # Student notification
    q_str = ", ".join(normalized_tokens)
    exam_title = exam.title or "Exam"
    send_notification(
        cursor=db,
        user_id=current_user["sub"],
        notif_type="REVALUATION_REQUESTED",
        title="Revaluation Appeal Lodged",
        message=f"Your appeal for '{exam_title}' on question(s) {q_str} has been received and is pending faculty review.",
        link_url="/student/revaluation",
        dispatch_push=False,
    )

    effective_branch = exam.branch_id
    if not effective_branch and sub.batch_id:
        batch = db.scalar(select(Batch).where(Batch.id == sub.batch_id))
        if batch:
            effective_branch = batch.branch_id

    branch_name = get_branch_name(db, effective_branch)
    roll = sub.roll_number or "Student"

    reval_params = []
    if effective_branch:
        reval_params.append(f"branch_id={effective_branch}")
    if exam.institute_id:
        reval_params.append(f"institute_id={exam.institute_id}")
    if submission_id:
        reval_params.append(f"submission_id={submission_id}")
    if req_id:
        reval_params.append(f"request_id={req_id}")
    reval_link = f"/revaluation?{'&'.join(reval_params)}" if reval_params else "/revaluation"

    notify_branch_managers(
        cursor=db,
        branch_id=effective_branch,
        notif_type="REVALUATION_REQUESTED",
        title="New Revaluation Request",
        message=f"Student {roll} requested revaluation for '{exam_title}' on question(s) {q_str}.",
        link_url=reval_link,
    )

    notify_institute_directors(
        cursor=db,
        institute_id=exam.institute_id,
        notif_type="REVALUATION_REQUESTED",
        title="New Revaluation Request",
        message=f"{branch_name} • Student {roll} requested revaluation for '{exam_title}' on question(s) {q_str}.",
        link_url=reval_link,
    )

    notify_root_admins(
        cursor=db,
        notif_type="REVALUATION_REQUESTED",
        title="Revaluation Appeal Submitted",
        message=f"{branch_name} • Student {roll} submitted an appeal for '{exam_title}' (Questions: {q_str}).",
        link_url=reval_link,
    )

    db.add(AuditLog(
        id=f"aud_{uuid.uuid4().hex[:12]}",
        user_id=current_user["sub"],
        action="SUBMIT_REVALUATION_REQUEST",
        resource_type="SUBMISSION",
        resource_id=submission_id,
        details_json=json.dumps({"request_id": req_id, "question_ids": normalized_tokens}),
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
        "questions_selected": normalized_tokens,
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
        .options(defer(Submission.stage1_extraction_json))
        .join(Submission, RevaluationRequest.submission_id == Submission.id)
        .join(Exam, Submission.exam_id == Exam.id)
        .where(*where_clauses)
        .order_by(RevaluationRequest.requested_at.desc())
    )

    rows = db.execute(stmt).all()
    req_ids = [r.id for r, _s, _e in rows]
    decisions_by_req: Dict[str, List[RevaluationQuestionDecision]] = {}
    if req_ids:
        for d in db.scalars(
            select(RevaluationQuestionDecision)
            .where(RevaluationQuestionDecision.request_id.in_(req_ids))
            .order_by(RevaluationQuestionDecision.resolved_at.asc())
        ).all():
            decisions_by_req.setdefault(d.request_id, []).append(d)

    output = []
    for r, s, e in rows:
        decisions = decisions_by_req.get(r.id, [])
        tokens = request_question_tokens(r)
        progress = question_progress(tokens, decisions)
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
            "question_decisions": [serialize_decision(d) for d in decisions],
            "resolved_question_count": progress["resolved_questions"],
            "total_question_count": progress["total_questions"],
            "fully_resolved": progress["fully_resolved"],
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
        .options(defer(Submission.stage1_extraction_json))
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
    req_ids = [r.id for r, _s, _e in rows]
    decisions_by_req: Dict[str, List[RevaluationQuestionDecision]] = {}
    if req_ids:
        for d in db.scalars(
            select(RevaluationQuestionDecision)
            .where(RevaluationQuestionDecision.request_id.in_(req_ids))
            .order_by(RevaluationQuestionDecision.resolved_at.asc())
        ).all():
            decisions_by_req.setdefault(d.request_id, []).append(d)

    output = []
    for r, s, e in rows:
        decisions = decisions_by_req.get(r.id, [])
        tokens = request_question_tokens(r)
        progress = question_progress(tokens, decisions)
        output.append({
            "id": r.id,
            "submission_id": r.submission_id,
            "student_id": r.student_id,
            "exam_id": e.id,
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
            "question_decisions": [serialize_decision(d) for d in decisions],
            "resolved_question_count": progress["resolved_questions"],
            "total_question_count": progress["total_questions"],
            "fully_resolved": progress["fully_resolved"],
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

    notes = (req.reviewer_notes or "").strip()
    if not notes:
        raise HTTPException(status_code=400, detail="A per-question evaluator reason is required.")

    reval = db.scalar(
        select(RevaluationRequest)
        .where(RevaluationRequest.id == request_id)
        .with_for_update()
    )
    if not reval:
        raise HTTPException(status_code=404, detail="Revaluation request not found.")
    if reval.status not in ("SUBMITTED", "UNDER_REVIEW"):
        raise HTTPException(
            status_code=400,
            detail=f"Revaluation request cannot be resolved in status={reval.status}.",
        )

    tokens = request_question_tokens(reval)
    if not tokens:
        raise HTTPException(status_code=400, detail="Revaluation request has no challenged questions.")

    existing_decisions = db.scalars(
        select(RevaluationQuestionDecision)
        .where(RevaluationQuestionDecision.request_id == reval.id)
        .order_by(RevaluationQuestionDecision.resolved_at.asc())
    ).all()

    # Identify the requested question this verdict applies to. Older clients
    # omit question_id; infer it only when that is unambiguous.
    target_token = (req.question_id or "").strip() or None
    if not target_token and req.revised_answers:
        for item in req.revised_answers:
            inferred = token_for_answer(
                tokens, item.question_id, item.subquestion_id
            )
            if inferred:
                target_token = inferred
                break
    if not target_token and len(tokens) == 1:
        target_token = tokens[0]
    if not target_token:
        raise HTTPException(
            status_code=400,
            detail="question_id is required to resolve one question of a multi-question request.",
        )

    target_key = canonical_token(target_token)
    matched_token = next(
        (t for t in tokens if canonical_token(t) == target_key),
        None,
    )
    if not matched_token:
        raise HTTPException(
            status_code=400,
            detail=f"Question '{target_token}' is not part of this revaluation request.",
        )
    if decision_for_token(existing_decisions, matched_token):
        raise HTTPException(
            status_code=400,
            detail=f"Question '{matched_token}' has already been resolved for this request.",
        )

    # Cross-request guard: a question finalized on another request (including
    # legacy RESOLVED requests without decision rows) cannot be re-decided.
    other_requests = db.scalars(
        select(RevaluationRequest).where(
            RevaluationRequest.submission_id == reval.submission_id,
            RevaluationRequest.id != reval.id,
        )
    ).all()
    other_request_ids = [r.id for r in other_requests]
    other_decisions_by_req: Dict[str, List[RevaluationQuestionDecision]] = {}
    if other_request_ids:
        for decision in db.scalars(
            select(RevaluationQuestionDecision).where(
                RevaluationQuestionDecision.request_id.in_(other_request_ids)
            )
        ).all():
            other_decisions_by_req.setdefault(decision.request_id, []).append(decision)
    other_locked_tokens = resolved_question_tokens(
        other_requests, other_decisions_by_req
    )
    if any(tokens_overlap(matched_token, locked) for locked in other_locked_tokens):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Question '{matched_token}' has already been resolved by an "
                "earlier revaluation decision and cannot be changed again."
            ),
        )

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

    delta_total = 0.0
    revised_marks_value: Optional[float] = None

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
            if token_for_answer(
                [matched_token], item.question_id, item.subquestion_id
            ) is None:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Revised answer '{item.question_id}' does not belong to "
                        f"challenged question '{matched_token}'."
                    ),
                )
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
            previous_marks = float(target_ans.awarded_marks or 0.0)
            new_marks = max(0.0, min(float(item.revised_marks), float(target_ans.max_marks)))
            delta_total += new_marks - previous_marks
            target_ans.awarded_marks = new_marks
            target_ans.is_manual_override = 1
            target_ans.is_missing = 0
            target_ans.override_reason = f"[Revaluation] {item.comment}"
            target_ans.updated_at = now
            from backend.app.services.grading_service import GradingService
            GradingService.sync_criterion_scores_for_override(
                db,
                target_ans.id,
                new_marks,
                float(target_ans.max_marks),
                explicit_criteria=item.criterion_scores,
            )
            revised_marks_value = new_marks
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

    decision_row = RevaluationQuestionDecision(
        id=f"rqd_{uuid.uuid4().hex[:12]}",
        request_id=reval.id,
        question_id=matched_token,
        decision=req.decision,
        revised_marks=revised_marks_value,
        reviewer_notes=notes,
        delta_marks=delta_total if req.decision == "MARKS_REVISED" else 0.0,
        resolved_by=current_user["sub"],
        resolved_at=now,
        created_at=now,
    )
    db.add(decision_row)
    db.flush()

    all_decisions = list(existing_decisions) + [decision_row]
    fully_resolved = is_fully_resolved(tokens, all_decisions)

    if fully_resolved:
        reval.status = "RESOLVED"
        reval.decision = aggregate_decision(all_decisions)
        reval.reviewer_notes = " | ".join(
            f"{d.question_id}: {d.reviewer_notes}" for d in all_decisions if d.reviewer_notes
        ) or notes
        reval.resolved_by = current_user["sub"]
        reval.resolved_at = now
    else:
        # The request stays open until every challenged question is decided.
        reval.status = "UNDER_REVIEW"
        reval.decision = None
        reval.reviewer_notes = None
        reval.resolved_by = None
        reval.resolved_at = None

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
        outcome_text = req.decision.replace("_", " ").title()
        if req.decision == "MARKS_REVISED":
            delta_str = f"{delta_total:+g}"
            student_outcome = (
                f"Marks Revised ({delta_str} marks)" if delta_total != 0 else "Marks Revised"
            )
        else:
            student_outcome = "Marks Upheld (no change)"

        if student_user_id:
            send_notification(
                cursor=db,
                user_id=student_user_id,
                notif_type="REVALUATION_DECIDED",
                title=f"Revaluation Update: {matched_token}",
                message=(
                    f"Your revaluation request for '{exam_title}', question {matched_token}, "
                    f"was reviewed: {student_outcome}. Tap to view details."
                ),
                link_url="/student/revaluation"
            )

        resolve_params = []
        if exam_branch:
            resolve_params.append(f"branch_id={exam_branch}")
        if e_obj and e_obj.institute_id:
            resolve_params.append(f"institute_id={e_obj.institute_id}")
        if reval.submission_id:
            resolve_params.append(f"submission_id={reval.submission_id}")
        if request_id:
            resolve_params.append(f"request_id={request_id}")
        resolve_link = f"/revaluation?{'&'.join(resolve_params)}" if resolve_params else "/revaluation"

        notify_branch_managers(
            cursor=db,
            branch_id=exam_branch,
            notif_type="REVALUATION_DECIDED",
            title=f"Revaluation Question Decided: {matched_token}",
            message=(
                f"Revaluation for student {roll_num} on '{exam_title}', question {matched_token}, "
                f"was decided: {outcome_text}."
            ),
            link_url=resolve_link,
            exclude_user_id=current_user["sub"]
        )

        if fully_resolved and current_user.get("role") == "BRANCH_MANAGER":
            b_name = get_branch_name(db, exam_branch)
            notify_root_admins(
                cursor=db,
                notif_type="REVALUATION_DECIDED",
                title="Branch Revaluation Resolved",
                message=(
                    f"{b_name} • Revaluation for student {roll_num} on '{exam_title}' was fully resolved "
                    f"as {reval.decision.replace('_', ' ')}."
                ),
                link_url=resolve_link,
                exclude_user_id=current_user["sub"]
            )

    db.add(AuditLog(
        id=f"aud_{uuid.uuid4().hex[:12]}",
        user_id=current_user["sub"],
        action="RESOLVE_REVALUATION",
        resource_type="REVALUATION_REQUEST",
        resource_id=request_id,
        details_json=json.dumps({
            "decision": req.decision,
            "question_id": matched_token,
            "notes": notes,
            "fully_resolved": fully_resolved,
        }),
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

    progress = question_progress(tokens, all_decisions)
    return {
        "status": "success",
        "request_id": request_id,
        "question_id": matched_token,
        "decision": req.decision,
        "request_status": reval.status,
        "fully_resolved": fully_resolved,
        "resolved_question_count": progress["resolved_questions"],
        "total_question_count": progress["total_questions"],
        "resolved_at": now,
    }


@router.post("/{request_id}/uphold-remaining")
def uphold_remaining_revaluation(
    request_id: str,
    body: UpholdRemainingRequest = UpholdRemainingRequest(),
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db),
):
    """
    Bulk-uphold all remaining undecided questions on an open revaluation request
    and resolve the request in one click with a single summary notification.
    """
    result = db.execute(
        select(RevaluationRequest, Submission, Exam)
        .join(Submission, RevaluationRequest.submission_id == Submission.id)
        .join(Exam, Submission.exam_id == Exam.id)
        .where(RevaluationRequest.id == request_id)
    ).first()

    if not result:
        raise HTTPException(status_code=404, detail="Revaluation request not found.")

    reval, sub, exam = result

    user_role = current_user.get("role")
    if user_role == "BRANCH_MANAGER":
        if exam.branch_id != current_user.get("branch_id") or (
            current_user.get("institute_id") and exam.institute_id != current_user.get("institute_id")
        ):
            raise HTTPException(status_code=403, detail="Forbidden: Request belongs to another branch/institute.")
    elif user_role == "INSTITUTE_DIRECTOR":
        if current_user.get("institute_id") and exam.institute_id != current_user.get("institute_id"):
            raise HTTPException(status_code=403, detail="Forbidden: Request belongs to another institute.")

    if reval.status == "RESOLVED":
        raise HTTPException(status_code=400, detail="Revaluation request is already resolved.")

    tokens = request_question_tokens(reval)
    existing_decisions = db.scalars(
        select(RevaluationQuestionDecision).where(
            RevaluationQuestionDecision.request_id == request_id
        )
    ).all()
    decided_set = {canonical_token(d.question_id) for d in existing_decisions if d.question_id}
    remaining = [t for t in tokens if canonical_token(t) not in decided_set]

    if not remaining:
        raise HTTPException(status_code=400, detail="No remaining undecided questions on this request.")

    now = get_iso_now()
    note_text = (body.reviewer_notes or "").strip() or DEFAULT_BULK_UPHELD_NOTE

    new_decisions = []
    for tok in remaining:
        d = RevaluationQuestionDecision(
            id=f"rqd_{uuid.uuid4().hex[:12]}",
            request_id=request_id,
            question_id=tok,
            decision="MARKS_UPHELD",
            revised_marks=None,
            reviewer_notes=note_text,
            delta_marks=0.0,
            resolved_by=current_user["sub"],
            resolved_at=now,
            created_at=now,
        )
        db.add(d)
        new_decisions.append(d)

    all_decisions = list(existing_decisions) + new_decisions
    has_revised = any(d.decision == "MARKS_REVISED" for d in all_decisions)
    agg_decision = "MARKS_REVISED" if has_revised else "MARKS_UPHELD"
    summary_note = (
        f"Revised question(s) updated; original marks upheld for the remaining {len(remaining)} question(s)."
        if has_revised
        else note_text
    )

    reval.status = "RESOLVED"
    reval.decision = agg_decision
    reval.reviewer_notes = summary_note
    reval.resolved_by = current_user["sub"]
    reval.resolved_at = now

    student_user_id = None
    audit_submitter = db.scalar(
        select(AuditLog.user_id)
        .where(
            AuditLog.action == "SUBMIT_REVALUATION_REQUEST",
            or_(
                AuditLog.resource_id == sub.id,
                AuditLog.details_json.like(f'%"{request_id}"%'),
            ),
        )
        .order_by(AuditLog.created_at.desc())
        .limit(1)
    )
    if audit_submitter and db.scalar(select(User.id).where(User.id == audit_submitter)):
        student_user_id = audit_submitter
    if not student_user_id:
        stu_claim = db.scalar(
            select(Student.user_id)
            .where(
                or_(
                    Student.id == sub.student_id,
                    func.upper(Student.roll_number) == (sub.roll_number or "").strip().upper(),
                ),
                Student.user_id.isnot(None),
            )
            .order_by(Student.account_claimed.desc(), Student.claimed_at.desc())
            .limit(1)
        )
        if stu_claim:
            student_user_id = stu_claim

    if student_user_id:
        outcome_label = "Marks Revised" if has_revised else "Evaluation Upheld"
        send_notification(
            cursor=db,
            user_id=student_user_id,
            notif_type="REVALUATION_DECIDED",
            title=f"Revaluation Completed: {exam.title or 'Exam'}",
            message=f"{outcome_label}. {summary_note}",
            link_url="/student/revaluation",
        )

    db.add(
        AuditLog(
            id=f"aud_{uuid.uuid4().hex[:12]}",
            user_id=current_user["sub"],
            action="UPHOLD_REMAINING_REVALUATION",
            resource_type="REVALUATION_REQUEST",
            resource_id=request_id,
            details_json=json.dumps({
                "upheld_count": len(remaining),
                "decision": agg_decision,
                "notes": note_text,
            }),
            created_at=now,
        )
    )

    db.commit()

    if student_user_id:
        PortalStateEpochManager.bump_user(student_user_id)
    if exam.branch_id:
        PortalStateEpochManager.bump_branch(exam.branch_id)

    return {
        "status": "RESOLVED",
        "decision": agg_decision,
        "upheld_count": len(remaining),
        "request_id": request_id,
        "resolved_at": now,
    }
