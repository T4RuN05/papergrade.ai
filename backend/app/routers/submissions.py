import uuid
import json
import shutil
import hashlib
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Optional, List, Dict, Any, Tuple
from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Depends, status, Query, BackgroundTasks
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel
import fitz
import logging
import threading
from sqlalchemy.orm import Session, defer
from sqlalchemy import select, delete, update, func, or_

from backend.app.config import settings
from backend.app.db.session import get_db, get_session
from backend.app.db.base import get_iso_now
from backend.app.db.models import (
    Submission,
    Answer,
    AnswerRegion,
    CriterionScore,
    EvaluationQueue,
    RevaluationRequest,
    RevaluationQuestionDecision,
    Exam,
    ExamBatch,
    SubmissionWindow,
    Batch,
    Student,
    User,
    AuditLog,
)
from backend.app.db.models.byos import PublishedDocumentArchive
from backend.app.services.storage import get_storage_service
from backend.app.services.portal_cache import PortalStateEpochManager
from backend.app.services.grading_service import grading_service
from backend.app.services.auth import (
    forbid_parent_mutation,
    get_current_user,
    require_root_admin,
    require_branch_manager,
    BoundedTTLCache,
)
from backend.app.services.authorization import (
    is_exam_published,
    parse_iso_utc,
    verify_exam_tenancy,
    verify_parent_submission_access,
    verify_staff_exam_scope,
    verify_submission_tenancy,
)
from backend.app.services.notification_service import (
    send_notification,
    notify_branch_managers,
)
from backend.app.services.retention_service import RetentionService
from backend.app.services.revaluation_service import (
    question_progress,
    request_question_tokens,
    select_preferred_revaluation_requests,
    serialize_decision,
)

logger = logging.getLogger(__name__)

# Double-submit debounce and idempotency guard (15s sliding TTL)
_submission_confirm_cache = BoundedTTLCache(maxsize=2000, ttl=15.0)
_submission_in_flight: set[str] = set()
_submission_lock = threading.Lock()

router = APIRouter(tags=["Submissions & Uploads"])


def _purge_and_replace_previous_submissions(
    cursor,
    exam_id: str,
    clean_roll: str,
    student_id: Optional[str] = None,
    new_sub_id: Optional[str] = None,
    current_user_id: Optional[str] = None,
    deferred_delete_keys: Optional[List[str]] = None,
) -> int:
    """
    Purges any previous active or superseded submissions for the same student & exam.
    Cancels evaluation queue entries, deletes DB rows, and collects/deletes cloud/local files.
    """
    now = get_iso_now()

    if isinstance(cursor, Session):
        norm_roll = (clean_roll or "").strip().upper()
        stmt = select(
            Submission.id,
            Submission.original_file_path,
            Submission.canonical_pdf_path,
            Submission.annotated_pdf_path,
        ).where(Submission.exam_id == exam_id)
        if student_id:
            stmt = stmt.where(or_(func.upper(Submission.roll_number) == norm_roll, Submission.student_id == student_id))
        else:
            stmt = stmt.where(func.upper(Submission.roll_number) == norm_roll)

        if new_sub_id:
            stmt = stmt.where(Submission.id != new_sub_id)

        prev_rows = cursor.execute(stmt).all()
        if not prev_rows:
            return 0

        prev_ids = [r[0] for r in prev_rows]
        keys_to_delete: List[str] = list(dict.fromkeys(
            k for r in prev_rows for k in r[1:] if k
        ))

        for pid in prev_ids:
            try:
                for local_dir in (settings.RENDERS_DIR / pid, settings.RENDERS_DIR / f"sub_{pid}", settings.UPLOADS_DIR / "submissions" / pid):
                    if local_dir.exists():
                        shutil.rmtree(local_dir, ignore_errors=True)
                local_annotated = settings.EXPORTS_DIR / f"{pid}_annotated.pdf"
                if local_annotated.exists():
                    local_annotated.unlink(missing_ok=True)
            except Exception as e:
                logger.warning(f"Could not delete local submission files for {pid}: {e}")

        ans_ids_stmt = select(Answer.id).where(Answer.submission_id.in_(prev_ids))
        cursor.execute(delete(EvaluationQueue).where(EvaluationQueue.submission_id.in_(prev_ids)))
        cursor.execute(delete(CriterionScore).where(CriterionScore.answer_id.in_(ans_ids_stmt)))
        cursor.execute(delete(AnswerRegion).where(AnswerRegion.answer_id.in_(ans_ids_stmt)))
        cursor.execute(delete(Answer).where(Answer.submission_id.in_(prev_ids)))
        cursor.execute(delete(RevaluationRequest).where(RevaluationRequest.submission_id.in_(prev_ids)))
        cursor.execute(delete(Submission).where(Submission.id.in_(prev_ids)))

        cursor.add_all([
            AuditLog(
                id=f"aud_{uuid.uuid4().hex[:12]}",
                user_id=current_user_id or "system",
                action="REPLACE_SUBMISSION",
                resource_type="SUBMISSION",
                resource_id=pid,
                details_json=json.dumps({"replaced_by": new_sub_id, "exam_id": exam_id, "roll_number": clean_roll}),
                created_at=now,
            )
            for pid in prev_ids
        ])

        if deferred_delete_keys is not None:
            deferred_delete_keys.extend(keys_to_delete)
        elif keys_to_delete:
            storage = get_storage_service()
            for file_key in keys_to_delete:
                try:
                    storage.delete_file(file_key)
                except Exception as e:
                    logger.warning(f"Could not delete replaced submission storage file {file_key}: {e}")

        return len(prev_ids)

    with get_session() as session:
        return _purge_and_replace_previous_submissions(
            cursor=session,
            exam_id=exam_id,
            clean_roll=clean_roll,
            student_id=student_id,
            new_sub_id=new_sub_id,
            current_user_id=current_user_id,
            deferred_delete_keys=deferred_delete_keys,
        )


def parse_iso(iso_str: str) -> datetime:
    return parse_iso_utc(iso_str) or datetime.now(timezone.utc)


def _get_first_window_submission_at(
    db: Session,
    exam_id: str,
    clean_roll: str,
    student_id: Optional[str],
    window_opened_at: Optional[str],
) -> Optional[str]:
    """Return the earliest submitted_at in the current window across SUBMITTED and SUPERSEDED rows."""
    rows = db.scalars(
        select(Submission.submitted_at).where(
            Submission.exam_id == exam_id,
            or_(
                func.upper(Submission.roll_number) == clean_roll,
                Submission.student_id == (student_id or ""),
            ),
            Submission.submission_status.in_(["SUBMITTED", "SUPERSEDED"]),
            Submission.submitted_at.isnot(None),
        )
    ).all()

    opened_dt: Optional[datetime] = None
    if window_opened_at:
        try:
            opened_dt = parse_iso_utc(window_opened_at)
        except Exception:
            opened_dt = None

    earliest_dt: Optional[datetime] = None
    earliest_iso: Optional[str] = None
    for submitted_at in rows:
        if not submitted_at:
            continue
        try:
            sub_dt = parse_iso_utc(submitted_at)
        except Exception:
            continue
        if opened_dt is not None and sub_dt < opened_dt:
            continue
        if earliest_dt is None or sub_dt < earliest_dt:
            earliest_dt = sub_dt
            earliest_iso = submitted_at
    return earliest_iso


def _verify_student_exam_eligibility(
    exam: Exam,
    window_reopen_scope: Optional[str],
    clean_roll: str,
    student_id: Optional[str],
    batch_id: Optional[str],
    current_user_id: Optional[str],
    db: Session,
    window_number: int = 1,
    window_reopen_reason: Optional[str] = None,
    window_opened_at: Optional[str] = None,
    current_user_role: Optional[str] = None,
    allow_confirm_buffer: bool = False,
) -> None:
    """Shared eligibility validator across request-upload, confirm-upload, and direct multipart upload."""
    is_reopened_window = (window_number or 1) > 1 or bool(window_reopen_reason)
    if is_reopened_window and window_reopen_scope == "UNSUBMITTED_ONLY":
        filters = [
            Submission.exam_id == exam.id,
            or_(
                func.upper(Submission.roll_number) == clean_roll,
                Submission.student_id == (student_id or ""),
            ),
            Submission.submission_status == "SUBMITTED",
        ]
        if window_opened_at:
            filters.append(Submission.submitted_at < window_opened_at)
        prior_sub = db.scalar(select(Submission.id).where(*filters).limit(1))
        if prior_sub:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This submission window was reopened for unsubmitted students only. Re-submissions are not permitted.",
            )

    # Enforce per-student 7-minute replacement grace window anchored to the FIRST submission in this window
    # (prevents infinite timer-reset chaining while exempting staff/admin seeding & replacements).
    if (current_user_role or "").upper() == "STUDENT":
        first_submitted_at = _get_first_window_submission_at(
            db=db,
            exam_id=exam.id,
            clean_roll=clean_roll,
            student_id=student_id,
            window_opened_at=window_opened_at,
        )
        if first_submitted_at:
            try:
                first_dt = parse_iso_utc(first_submitted_at)
            except Exception:
                first_dt = None
            if first_dt is not None:
                from backend.app.services.institute_settings_service import (
                    get_institute_settings,
                    resolve_institute_id_for_branch,
                )

                exam_inst_id = exam.institute_id or resolve_institute_id_for_branch(
                    db, getattr(exam, "branch_id", None)
                )
                grace_minutes = max(
                    0,
                    int(get_institute_settings(exam_inst_id, db=db).student_replacement_grace_minutes),
                )
                if grace_minutes == 0:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=(
                            "Answer sheet replacement is disabled by your institute. "
                            "Please contact your branch invigilator if you need to update your answer sheet."
                        ),
                    )
                buffer_sec = (
                    max(0, int(settings.STUDENT_REPLACEMENT_CONFIRM_BUFFER_SECONDS))
                    if allow_confirm_buffer
                    else 0
                )
                replace_deadline = first_dt + timedelta(minutes=grace_minutes, seconds=buffer_sec)
                if datetime.now(timezone.utc) > replace_deadline:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=(
                            f"Your {grace_minutes}-minute replacement window has ended. "
                            "Please contact your branch invigilator if you need to update your answer sheet."
                        ),
                    )

    # Enforce strict branch/institute isolation regardless of batch_scope="ALL"
    exam_branch_id = getattr(exam, "branch_id", None)
    if exam_branch_id:
        student_branch_row = db.execute(
            select(Batch.branch_id)
            .join(Student, Student.batch_id == Batch.id)
            .where(
                or_(
                    Student.id == (student_id or ""),
                    Student.user_id == (current_user_id or ""),
                    func.upper(Student.roll_number) == clean_roll,
                )
            )
            .limit(1)
        ).first()
        if student_branch_row and student_branch_row[0] and student_branch_row[0] != exam_branch_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This examination belongs to a different branch. You are not eligible to submit.",
            )

    if exam.batch_scope in ("SPECIFIC", "BATCHES"):
        student_batch = batch_id
        if not student_batch:
            st_row = db.scalar(
                select(Student.batch_id).where(
                    or_(
                        func.upper(Student.roll_number) == clean_roll,
                        Student.id == (student_id or ""),
                        Student.user_id == (current_user_id or ""),
                    )
                ).limit(1)
            )
            if st_row:
                student_batch = st_row

        allowed_bids = set()
        if exam.batch_ids:
            try:
                p = json.loads(exam.batch_ids)
                if isinstance(p, list):
                    allowed_bids = {str(x).strip() for x in p if str(x).strip()}
            except Exception:
                allowed_bids = {b.strip() for b in exam.batch_ids.split(",") if b.strip()}
        if not allowed_bids:
            allowed_bids = set(
                db.scalars(select(ExamBatch.batch_id).where(ExamBatch.exam_id == exam.id)).all()
            )

        if not student_batch or str(student_batch) not in allowed_bids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This examination is restricted to specific batches. Your batch is not eligible to submit.",
            )


def get_exam_and_active_window(
    exam_id: str,
    db: Session,
    allow_grace: bool = False
) -> Tuple[Any, Any]:
    """
    Consolidated single-query column-projected fetch for Exam metadata and its latest SubmissionWindow.
    Avoids transferring large Exam TEXT/JSON columns (rubric_data) over Supavisor WAN.
    """
    stmt = (
        select(
            Exam.id,
            Exam.title,
            Exam.institute_id,
            Exam.branch_id,
            Exam.total_marks,
            Exam.batch_scope,
            Exam.batch_ids,
            SubmissionWindow.window_number,
            SubmissionWindow.status,
            SubmissionWindow.opened_at,
            SubmissionWindow.deadline_at,
            SubmissionWindow.grace_deadline_at,
            SubmissionWindow.reopen_scope,
            SubmissionWindow.reopen_reason,
        )
        .outerjoin(SubmissionWindow, SubmissionWindow.exam_id == Exam.id)
        .where(Exam.id == exam_id)
        .order_by(SubmissionWindow.created_at.desc())
        .limit(1)
    )
    row = db.execute(stmt).first()
    if not row or not row.id:
        raise HTTPException(status_code=404, detail="Exam not found.")

    exam = SimpleNamespace(
        id=row.id,
        title=row.title,
        institute_id=row.institute_id,
        branch_id=row.branch_id,
        total_marks=row.total_marks,
        batch_scope=row.batch_scope,
        batch_ids=row.batch_ids,
    )
    window = (
        SimpleNamespace(
            window_number=row.window_number,
            status=row.status,
            opened_at=row.opened_at,
            deadline_at=row.deadline_at,
            grace_deadline_at=row.grace_deadline_at,
            reopen_scope=row.reopen_scope,
            reopen_reason=row.reopen_reason,
        )
        if row.status is not None
        else None
    )

    if not window or window.status != "OPEN":
        raise HTTPException(status_code=400, detail="Submission window is not currently open for this examination.")

    now = datetime.now(timezone.utc)
    target_deadline = parse_iso(window.grace_deadline_at if allow_grace else window.deadline_at)
    if now > target_deadline:
        if allow_grace:
            raise HTTPException(status_code=400, detail="Grace period has expired. Upload rejected.")
        else:
            raise HTTPException(status_code=400, detail="Submission window has closed.")

    return exam, window


def verify_active_submission_window(exam_id: str, session: Session, allow_grace: bool = False):
    """Verify via SQLAlchemy ORM that the exam has an active submission window."""
    window = session.scalar(
        select(SubmissionWindow)
        .where(SubmissionWindow.exam_id == exam_id)
        .order_by(SubmissionWindow.created_at.desc())
        .limit(1)
    )
    if not window or window.status != "OPEN":
        raise HTTPException(status_code=400, detail="Submission window is not currently open for this examination.")
    now = datetime.now(timezone.utc)
    target_deadline = parse_iso(window.grace_deadline_at if allow_grace else window.deadline_at)
    if now > target_deadline:
        if allow_grace:
            raise HTTPException(status_code=400, detail="Grace period has expired. Upload rejected.")
        raise HTTPException(status_code=400, detail="Submission window has closed.")
    return window


@router.get("")
def list_submissions(
    exam_id: Optional[str] = None,
    batch_id: Optional[str] = None,
    include_answers: bool = False,
    limit: int = Query(500, ge=1, le=2000),
    offset: int = Query(0, ge=0),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    stmt = (
        select(Submission, Exam)
        .options(defer(Submission.stage1_extraction_json))
        .outerjoin(Exam, Submission.exam_id == Exam.id)
        .where(Submission.submission_status == 'SUBMITTED')
    )

    if exam_id:
        stmt = stmt.where(Submission.exam_id == exam_id)
    if batch_id:
        stmt = stmt.where(Submission.batch_id == batch_id)

    user_role = current_user.get("role")
    user_branch = current_user.get("branch_id")
    user_inst = current_user.get("institute_id")

    # Fail-closed multi-tenant scoping for non-root staff
    if user_role == "BRANCH_MANAGER":
        if not user_branch:
            raise HTTPException(status_code=403, detail="Forbidden: Branch assignment missing.")
        stmt = stmt.where(Exam.branch_id == user_branch)
        if user_inst:
            stmt = stmt.where(Exam.institute_id == user_inst)
    elif user_role == "TEACHER":
        if not user_inst and not user_branch:
            raise HTTPException(status_code=403, detail="Forbidden: Institute or branch assignment missing.")
        if user_inst:
            stmt = stmt.where(Exam.institute_id == user_inst)
        if user_branch:
            stmt = stmt.where(Exam.branch_id == user_branch)
    elif user_role == "INSTITUTE_DIRECTOR":
        if not user_inst:
            raise HTTPException(status_code=403, detail="Forbidden: Institute assignment missing.")
        stmt = stmt.where(Exam.institute_id == user_inst)
    elif user_role == "STUDENT":
        stu_records = db.scalars(
            select(Student).where(Student.user_id == current_user["sub"])
        ).all()
        student_ids = [r.id for r in stu_records]
        roll_numbers = [r.roll_number.strip().upper() for r in stu_records if r.roll_number]

        if current_user.get("student_id"):
            student_ids.append(current_user["student_id"])
        if current_user.get("roll_number"):
            roll_numbers.append(current_user["roll_number"].strip().upper())

        student_ids = list(set(filter(None, student_ids)))
        roll_numbers = list(set(filter(None, roll_numbers)))

        conditions = []
        if student_ids:
            conditions.append(Submission.student_id.in_(student_ids))
        if roll_numbers:
            conditions.append(func.upper(Submission.roll_number).in_(roll_numbers))

        if conditions:
            stmt = stmt.where(or_(*conditions))
        else:
            stmt = stmt.where(Submission.student_id == current_user["sub"])

        if user_inst:
            stmt = stmt.where(or_(Exam.institute_id == user_inst, Exam.institute_id.is_(None)))
        if user_branch:
            stmt = stmt.where(or_(Exam.branch_id == user_branch, Exam.branch_id.is_(None)))
    elif user_role != "ROOT_ADMIN":
        raise HTTPException(status_code=403, detail="Forbidden: Role not permitted to list submissions.")

    stmt = stmt.order_by(Submission.roll_number.asc(), Submission.created_at.asc()).offset(offset).limit(limit)
    results = db.execute(stmt).all()

    if not results:
        return []

    submissions = []
    sub_ids = []
    is_staff_user = bool(current_user and current_user.get("role") not in ("STUDENT", "PARENT"))
    for s_sub, s_exam in results:
        s_dict = {
            "id": s_sub.id,
            "exam_id": s_sub.exam_id,
            "batch_id": s_sub.batch_id,
            "student_id": s_sub.student_id,
            "student_name": s_sub.student_name,
            "roll_number": s_sub.roll_number,
            "page_count": s_sub.page_count,
            "file_size_bytes": s_sub.file_size_bytes,
            "original_file_path": s_sub.original_file_path,
            "canonical_pdf_path": s_sub.canonical_pdf_path,
            "annotated_pdf_path": s_sub.annotated_pdf_path,
            "total_awarded_marks": s_sub.total_awarded_marks,
            "max_marks": s_sub.max_marks,
            "percentage": s_sub.percentage,
            "status": s_sub.status,
            "submission_status": s_sub.submission_status,
            "publication_status": s_sub.publication_status,
            "created_at": s_sub.created_at,
            "updated_at": s_sub.updated_at,
            "submitted_at": s_sub.submitted_at,
            "graded_at": s_sub.graded_at,
            "reviewed_at": s_sub.reviewed_at,
            "is_document_purged": bool(s_sub.is_document_purged),
            "purged_at": s_sub.purged_at,
            "ttl_days": s_sub.ttl_days,
            "retention_expires_at": s_sub.retention_expires_at,
            "exam_title": s_exam.title if s_exam else None,
            "exam_subject": s_exam.subject if s_exam else None,
            "exam_total_marks": s_exam.total_marks if s_exam else None,
            "exam_is_published": s_exam.is_published if s_exam else 0,
            "exam_institute_id": s_exam.institute_id if s_exam else None,
            "exam_published_at": s_exam.published_at if s_exam else None,
            "exam_revaluation_window_until": s_exam.revaluation_window_until if s_exam else None,
            "capture_source": getattr(s_sub, "capture_source", None) if is_staff_user else None,
            "integrity_flags": _parse_json_list(getattr(s_sub, "integrity_flags_json", None)) if is_staff_user else [],
        }
        submissions.append(s_dict)
        sub_ids.append(s_sub.id)

    # Batch load answers & revaluations
    answers_by_sub: Dict[str, List[Dict[str, Any]]] = {}
    reval_by_sub: Dict[str, Dict[str, Any]] = {}

    if include_answers and sub_ids:
        ans_rows = db.scalars(
            select(Answer).where(Answer.submission_id.in_(sub_ids)).order_by(Answer.question_id.asc())
        ).all()
        for a in ans_rows:
            answers_by_sub.setdefault(a.submission_id, []).append({
                "id": a.id,
                "submission_id": a.submission_id,
                "question_id": a.question_id,
                "awarded_marks": a.awarded_marks,
                "max_marks": a.max_marks,
                "needs_review": bool(a.needs_review),
                "is_extra_attempt": bool(a.is_extra_attempt),
            })

    if sub_ids:
        rev_rows = db.scalars(
            select(RevaluationRequest)
            .where(RevaluationRequest.submission_id.in_(sub_ids))
            .order_by(RevaluationRequest.requested_at.desc())
        ).all()
        rev_ids = [r.id for r in rev_rows]
        dec_by_req: Dict[str, List[Any]] = {}
        if rev_ids:
            for d in db.scalars(
                select(RevaluationQuestionDecision)
                .where(RevaluationQuestionDecision.request_id.in_(rev_ids))
                .order_by(RevaluationQuestionDecision.resolved_at.asc())
            ).all():
                dec_by_req.setdefault(d.request_id, []).append(d)
            for r in select_preferred_revaluation_requests(rev_rows, dec_by_req):
                if r.submission_id not in reval_by_sub:
                    decisions = dec_by_req.get(r.id, [])
                    progress = question_progress(request_question_tokens(r), decisions)
                    reval_by_sub[r.submission_id] = {
                        "id": r.id,
                        "submission_id": r.submission_id,
                        "student_id": r.student_id,
                        "status": r.status,
                        "student_reason": r.student_reason,
                        "requested_at": r.requested_at,
                        "resolved_at": r.resolved_at,
                        "question_decisions": [serialize_decision(d) for d in decisions],
                        "resolved_question_count": progress["resolved_questions"],
                        "total_question_count": progress["total_questions"],
                        "fully_resolved": progress["fully_resolved"],
                    }

    # Attach answers, revaluation, and retention lifecycle info
    is_student_user = bool(current_user and current_user.get("role") == "STUDENT")
    for s in submissions:
        is_pub = bool(s.get("publication_status") == "PUBLISHED" or s.get("exam_is_published") == 1)
        s["is_published"] = is_pub

        if is_student_user and not is_pub:
            s["total_awarded_marks"] = None
            s["percentage"] = None
            s["answers"] = []
            s["revaluation"] = None
            s["publication_status"] = "UNPUBLISHED"
            s["student_status"] = (
                "Under Evaluation"
                if s.get("status") in ["QUEUED", "PROCESSING", "GRADED", "COMPLETED", "NEEDS_REVIEW", "PAUSED_QUOTA"]
                else "Submitted"
            )
            s["days_remaining"] = None
            s["seconds_remaining"] = None
            s["retention_expires_at"] = None
        else:
            from backend.app.services.institute_settings_service import get_institute_settings

            ex_cfg = get_institute_settings(s.get("exam_institute_id"), db=db)
            s["answers"] = answers_by_sub.get(s["id"], [])
            s["revaluation"] = reval_by_sub.get(s["id"])
            retention_info = RetentionService.get_retention_info(
                s,
                revaluation_window_days=ex_cfg.revaluation_window_days,
                revaluation_enabled=ex_cfg.revaluation_enabled,
            )
            s.update(retention_info)
            s["student_status"] = "Results Published" if is_pub else "Under Evaluation"

    return submissions


@router.get("/{submission_id}/pdf")
def get_submission_pdf_stream(
    submission_id: str,
    download: bool = Query(False),
    format: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Direct zero-RAM PDF delivery endpoint (Zero-Hold DB session boundary).
    Redirects (307) directly to R2 pre-signed CDN URL (or returns it as JSON when
    `?format=json` is passed so browser PDF.js fetches R2 without a cross-origin
    307 redirect tainting `Origin` to `null`).
    """
    with get_session() as db:
        result = db.execute(
            select(Submission, Exam)
            .outerjoin(Exam, Submission.exam_id == Exam.id)
            .where(Submission.id == submission_id)
        ).first()

        if not result:
            raise HTTPException(status_code=404, detail="Submission not found")

        sub, exam = result
        if sub.is_document_purged:
            raise HTTPException(
                status_code=410,
                detail="Document unavailable: Graded answer sheets are permanently purged in accordance with the 360-day storage retention policy."
            )

        user_role = current_user.get("role")
        if user_role == "PARENT":
            from backend.app.services.institute_settings_service import (
                assert_parent_portal_enabled,
            )

            assert_parent_portal_enabled(db, current_user)
            verify_parent_submission_access(db, current_user, sub.student_id, sub.roll_number, exam)
        elif user_role == "STUDENT":
            user_roll = (current_user.get("roll_number") or "").strip().upper()
            user_stu_id = current_user.get("student_id")
            user_sub_id = current_user.get("sub")
            allowed_rolls = [user_roll] if user_roll else []
            allowed_ids = [user_stu_id] if user_stu_id else []
            if user_sub_id:
                stu_rows = db.scalars(select(Student).where(Student.user_id == user_sub_id)).all()
                for r in stu_rows:
                    if r.roll_number:
                        allowed_rolls.append(r.roll_number.strip().upper())
                    if r.id:
                        allowed_ids.append(r.id)
            sub_roll = (sub.roll_number or "").strip().upper() if sub else ""
            sub_stu_id = sub.student_id if sub else ""
            owns_sub = (sub_roll and sub_roll in allowed_rolls) or (sub_stu_id and sub_stu_id in allowed_ids)
            if not owns_sub:
                raise HTTPException(status_code=403, detail="Forbidden: You cannot access another student's submission.")
        elif user_role != "ROOT_ADMIN":
            verify_staff_exam_scope(
                current_user,
                exam.institute_id if exam else None,
                exam.branch_id if exam else None,
                exam_id=sub.exam_id,
            )

        key = sub.canonical_pdf_path or sub.original_file_path
        if not key:
            raise HTTPException(status_code=404, detail="PDF path not found for submission.")
        safe_roll = (sub.roll_number or submission_id).strip().replace(" ", "_")

    out_filename = f"{safe_roll}_Original.pdf"
    storage = get_storage_service()
    if hasattr(storage, "generate_presigned_download_url"):
        try:
            try:
                download_url = storage.generate_presigned_download_url(
                    key,
                    filename=out_filename if download else None,
                    attachment=download,
                )
            except TypeError:
                download_url = storage.generate_presigned_download_url(key)
            if download_url and (download_url.startswith("http://") or download_url.startswith("https://")):
                if format == "json":
                    return {"url": download_url, "direct": True}
                return RedirectResponse(url=download_url, status_code=307)
        except Exception:
            pass

    if format == "json":
        return {"url": None, "direct": False}

    local_path = storage.get_local_path_or_download(key)
    if not local_path or not local_path.exists():
        raise HTTPException(status_code=404, detail="PDF file not found in storage.")

    disp = "attachment" if download else "inline"
    return FileResponse(
        str(local_path),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'{disp}; filename="{out_filename}"',
            "Cache-Control": "private, no-cache",
        },
    )


def _parse_json_list(raw: Optional[str]) -> List[Any]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def _bit_count64(val: int) -> int:
    return val.bit_count() if hasattr(int, "bit_count") else bin(val).count("1")


def _hamming_hex64(h1: str, h2: str) -> Optional[int]:
    try:
        v1 = int(h1, 16)
        v2 = int(h2, 16)
        # Skip low-entropy / near-blank white pages (too few 0->1 or 1->0 edges)
        if not (10 <= _bit_count64(v1) <= 54 and 10 <= _bit_count64(v2) <= 54):
            return None
        return _bit_count64(v1 ^ v2)
    except Exception:
        return None


def _detect_submission_integrity_flags(
    db: Session,
    *,
    exam_id: str,
    current_roll: str,
    sha256_hash: Optional[str],
    page_hashes: List[str],
) -> List[Dict[str, Any]]:
    """Pure-Python <5ms same-exam cross-check for full-PDF duplicates or shared pages."""
    if not sha256_hash and not page_hashes:
        return []

    others = db.execute(
        select(
            Submission.id,
            Submission.roll_number,
            Submission.student_name,
            Submission.sha256_hash,
            Submission.page_hashes_json,
        )
        .where(Submission.exam_id == exam_id)
        .where(Submission.submission_status == "SUBMITTED")
        .where(func.upper(Submission.roll_number) != current_roll)
    ).all()

    flags: List[Dict[str, Any]] = []
    for o_id, o_roll, o_name, o_sha, o_pages_raw in others:
        if sha256_hash and o_sha and sha256_hash == o_sha:
            flags.append({
                "code": "DUPLICATE_PDF_MATCH",
                "matched_submission_id": o_id,
                "matched_roll": o_roll,
                "matched_student_name": o_name,
                "detail": f"Same answer sheet as {o_name} ({o_roll})",
            })
            continue

        other_hashes = _parse_json_list(o_pages_raw)
        if not page_hashes or not other_hashes:
            continue

        matched_pairs: List[List[int]] = []
        for idx_a, h_a in enumerate(page_hashes):
            if not isinstance(h_a, str) or len(h_a) < 8:
                continue
            for idx_b, h_b in enumerate(other_hashes):
                if not isinstance(h_b, str) or len(h_b) < 8:
                    continue
                dist = _hamming_hex64(h_a, h_b)
                if dist is not None and dist <= 3:
                    matched_pairs.append([idx_a + 1, idx_b + 1])
                    break
        if matched_pairs:
            page_word = "page matches" if len(matched_pairs) == 1 else "pages match"
            flags.append({
                "code": "SHARED_PAGE_MATCH",
                "matched_submission_id": o_id,
                "matched_roll": o_roll,
                "matched_student_name": o_name,
                "matched_pages": matched_pairs[:10],
                "detail": f"{len(matched_pairs)} {page_word} {o_name} ({o_roll})",
            })

    return flags


@router.get("/exam/{exam_id}")
def get_submissions_for_exam(
    exam_id: str,
    include_answers: bool = Query(True, description="Whether to include full nested answers for each submission"),
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db)
):
    """Return all active submissions for an exam with their nested answer breakdown for the marks ledger."""
    exam = verify_exam_tenancy(exam_id, current_user, db)

    subs = db.scalars(
        select(Submission)
        # Legacy oversized column; the ledger never reads it.
        .options(defer(Submission.stage1_extraction_json))
        .where(Submission.exam_id == exam_id, Submission.submission_status == 'SUBMITTED')
        .order_by(Submission.roll_number.asc())
    ).all()

    sub_ids = [s.id for s in subs]
    answers_by_sub: Dict[str, List[Dict[str, Any]]] = {}
    if include_answers and sub_ids:
        # Read only the columns the ledger renders. Selecting whole Answer rows
        # pulled extracted_text/grading_rationale for every answer in the exam
        # and every extra byte is billed database egress.
        all_ans = db.execute(
            select(
                Answer.id,
                Answer.submission_id,
                Answer.question_id,
                Answer.awarded_marks,
                Answer.max_marks,
                Answer.needs_review,
                Answer.is_extra_attempt,
            )
            .where(Answer.submission_id.in_(sub_ids))
            .order_by(Answer.question_id.asc())
        ).all()
        for a in all_ans:
            answers_by_sub.setdefault(a.submission_id, []).append({
                "id": a.id,
                "question_id": a.question_id,
                "awarded_marks": a.awarded_marks,
                "max_marks": a.max_marks,
                "needs_review": bool(a.needs_review),
                "is_extra_attempt": bool(a.is_extra_attempt),
            })

    output = []
    for s in subs:
        s_dict = {
            "id": s.id,
            "exam_id": s.exam_id,
            "batch_id": s.batch_id,
            "student_id": s.student_id,
            "student_name": s.student_name,
            "roll_number": s.roll_number,
            "page_count": s.page_count,
            "file_size_bytes": s.file_size_bytes,
            "original_file_path": s.original_file_path,
            "canonical_pdf_path": s.canonical_pdf_path,
            "annotated_pdf_path": s.annotated_pdf_path,
            "total_awarded_marks": s.total_awarded_marks,
            "max_marks": s.max_marks,
            "percentage": s.percentage,
            "status": s.status,
            "submission_status": s.submission_status,
            "publication_status": s.publication_status,
            "created_at": s.created_at,
            "updated_at": s.updated_at,
            "submitted_at": s.submitted_at,
            "capture_source": getattr(s, "capture_source", None),
            "graded_rubric_version_id": getattr(s, "graded_rubric_version_id", None),
            "graded_rubric_version_num": getattr(s, "graded_rubric_version_num", None),
            "needs_republish_notification": bool(getattr(s, "needs_republish_notification", 0)),
            "integrity_flags": _parse_json_list(getattr(s, "integrity_flags_json", None)),
            "answers": answers_by_sub.get(s.id, []),
            "is_absent": False,
        }
        output.append(s_dict)

    # Roster reconciliation: identify enrolled students who did not submit and flag as ABSENT
    exam = db.scalar(select(Exam).where(Exam.id == exam_id))
    batch_ids = set()
    if exam:
        if exam.batch_ids:
            try:
                parsed = json.loads(exam.batch_ids)
                if isinstance(parsed, list):
                    batch_ids.update(str(b).strip() for b in parsed if str(b).strip())
            except Exception:
                batch_ids.update(b.strip() for b in exam.batch_ids.split(",") if b.strip())
        ex_batches = db.scalars(select(ExamBatch.batch_id).where(ExamBatch.exam_id == exam_id)).all()
        batch_ids.update(b for b in ex_batches if b)

        if not batch_ids and exam.branch_id:
            branch_batches = db.scalars(select(Batch.id).where(Batch.branch_id == exam.branch_id)).all()
            batch_ids.update(branch_batches)

    if batch_ids:
        enrolled_students = db.scalars(
            select(Student).where(Student.batch_id.in_(list(batch_ids))).order_by(Student.roll_number.asc())
        ).all()
        submitted_rolls = {s.roll_number.strip().upper() for s in subs if s.roll_number}
        submitted_stu_ids = {s.student_id for s in subs if s.student_id}

        for st in enrolled_students:
            clean_roll = (st.roll_number or "").strip().upper()
            is_submitted = (st.id in submitted_stu_ids) or (clean_roll and clean_roll in submitted_rolls)
            if not is_submitted:
                output.append({
                    "id": f"absent_{st.id}",
                    "exam_id": exam_id,
                    "batch_id": st.batch_id,
                    "student_id": st.id,
                    "student_name": st.full_name,
                    "roll_number": st.roll_number,
                    "page_count": 0,
                    "file_size_bytes": 0,
                    "original_file_path": "",
                    "canonical_pdf_path": "",
                    "annotated_pdf_path": None,
                    "total_awarded_marks": 0.0,
                    "max_marks": exam.total_marks if exam else 0.0,
                    "percentage": 0.0,
                    "status": "ABSENT",
                    "submission_status": "ABSENT",
                    "publication_status": "PUBLISHED" if (exam and exam.is_published) else "UNPUBLISHED",
                    "created_at": exam.created_at if exam else "",
                    "updated_at": exam.created_at if exam else "",
                    "submitted_at": "",
                    "answers": [],
                    "is_absent": True,
                })

    output.sort(key=lambda x: x.get("roll_number", ""))
    return output


class RequestUploadBody(BaseModel):
    roll_number: str
    student_id: Optional[str] = None
    batch_id: Optional[str] = None


class ConfirmUploadBody(BaseModel):
    upload_session_id: str
    storage_key: str
    roll_number: str
    student_name: Optional[str] = None
    student_id: Optional[str] = None
    batch_id: Optional[str] = None
    page_count: Optional[int] = None
    file_size_bytes: Optional[int] = None
    sha256_hash: Optional[str] = None
    capture_source: Optional[str] = None
    page_hashes: Optional[List[str]] = None


@router.post("/{exam_id}/request-upload")
def request_presigned_upload(
    exam_id: str,
    req: RequestUploadBody,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Step 1 of Direct-to-Storage Upload:
    Validates submission window, creates upload session, and generates pre-signed S3/R2 PUT URL.
    """
    forbid_parent_mutation(current_user)
    clean_roll = req.roll_number.strip().upper()

    # BOLA / Student ownership enforcement
    if current_user.get("role") == "STUDENT":
        user_roll = (current_user.get("roll_number") or "").strip().upper()
        if user_roll and clean_roll != user_roll:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Forbidden: You are logged in as {user_roll}. You cannot submit for {clean_roll}."
            )

    exam, window = get_exam_and_active_window(exam_id, db, allow_grace=True)
    _verify_student_exam_eligibility(
        exam=exam,
        window_reopen_scope=getattr(window, "reopen_scope", None),
        clean_roll=clean_roll,
        student_id=req.student_id,
        batch_id=req.batch_id or (current_user or {}).get("batch_id"),
        current_user_id=(current_user or {}).get("sub"),
        db=db,
        window_number=getattr(window, "window_number", 1) or 1,
        window_reopen_reason=getattr(window, "reopen_reason", None),
        window_opened_at=getattr(window, "opened_at", None),
        current_user_role=(current_user or {}).get("role"),
        allow_confirm_buffer=False,
    )

    upload_session_id = f"upsess_{uuid.uuid4().hex}"
    student_tag = req.student_id or clean_roll
    destination_key = f"submissions/{exam_id}/{student_tag}/original_{upload_session_id}.pdf"

    storage = get_storage_service()
    presigned = storage.generate_presigned_upload_url(
        key=destination_key,
        content_type="application/pdf",
        expires_in=300
    )

    return {
        "status": "authorized",
        "upload_session_id": upload_session_id,
        "destination_key": destination_key,
        "upload_url": presigned["url"],
        "method": presigned["method"],
        "fields": presigned.get("fields", {}),
        "headers": presigned.get("headers", {}),
        "is_direct_cloud": presigned.get("is_direct_cloud", False)
    }


def _delete_storage_keys_bg(keys: List[str]) -> None:
    """Delete superseded remote storage keys off the request thread after HTTP confirmation."""
    if not keys:
        return
    storage = get_storage_service()
    for old_key in dict.fromkeys(keys):
        try:
            storage.delete_file(old_key)
        except Exception as exc:
            logger.warning("Failed deferred storage cleanup for %s: %s", old_key, exc)


@router.post("/{exam_id}/confirm-upload")
def confirm_presigned_upload(
    exam_id: str,
    req: ConfirmUploadBody,
    background_tasks: BackgroundTasks,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    forbid_parent_mutation(current_user)
    clean_roll = req.roll_number.strip().upper()

    # Double-submit debounce & idempotency fast path (15s sliding TTL)
    idempotency_key = f"{exam_id}:{clean_roll}:{req.upload_session_id or req.storage_key}"
    cached_res = _submission_confirm_cache.get(idempotency_key)
    if cached_res:
        return cached_res

    in_flight_key = f"{exam_id}:{clean_roll}"
    with _submission_lock:
        if in_flight_key in _submission_in_flight:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A submission confirmation for this student is currently in progress. Please wait a moment."
            )
        _submission_in_flight.add(in_flight_key)

    try:
        res = _do_confirm_presigned_upload(
            exam_id, req, current_user, clean_roll, background_tasks=background_tasks
        )
        _submission_confirm_cache.set(idempotency_key, res)
        return res
    finally:
        with _submission_lock:
            _submission_in_flight.discard(in_flight_key)


def _resolve_capture_source(role: Optional[str], capture_source: Optional[str]) -> str:
    """Enforce camera-only capture provenance for students while tagging staff uploads."""
    norm_source = (capture_source or "").strip().upper()
    if role == "STUDENT":
        if norm_source not in ("NATIVE_CAMERA", "IN_APP_CAMERA"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Direct file or gallery PDF uploads are disabled. Please scan pages using your phone camera.",
            )
        return norm_source
    return norm_source or "STAFF_UPLOAD"


def _do_confirm_presigned_upload(
    exam_id: str,
    req: ConfirmUploadBody,
    current_user: Dict[str, Any],
    clean_roll: str,
    background_tasks: Optional[BackgroundTasks] = None,
) -> Dict[str, Any]:
    """
    Step 2 of Direct-to-Storage Upload (Zero-Hold DB isolation):
    All storage checks/deletes execute strictly outside DB sessions.
    """
    if current_user.get("role") == "STUDENT":
        user_roll = (current_user.get("roll_number") or "").strip().upper()
        if user_roll and clean_roll != user_roll:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Forbidden: You are logged in as {user_roll}. You cannot confirm uploads for {clean_roll}."
            )
    norm_source = _resolve_capture_source(current_user.get("role"), req.capture_source)

    if not req.storage_key.startswith(f"submissions/{exam_id}/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid storage key for this examination."
        )

    # P0-5: Verify ownership of storage_key BEFORE any DB check or delete_file()
    if current_user.get("role") == "STUDENT":
        # Key layout: submissions/{exam_id}/{student_tag}/original_{session}.pdf
        # The owner tag is the DIRECTORY segment (index 2), never the filename leaf.
        key_parts = req.storage_key.split("/")
        key_owner_tag = (key_parts[2] if len(key_parts) >= 4 else "").strip().upper()
        roll_token = clean_roll.strip().upper()
        allowed_tags = {
            roll_token,
            roll_token.replace("/", "_").replace(" ", "_"),
            (current_user.get("student_id") or "").strip().upper(),
        }
        allowed_tags.discard("")
        if key_owner_tag and key_owner_tag not in allowed_tags:
            # Fallback: resolve the caller's own Student row by user id (never trust client fields alone)
            with get_session() as _own_db:
                own_row = _own_db.execute(
                    select(Student.id, Student.roll_number).where(
                        Student.user_id == current_user.get("sub")
                    ).limit(1)
                ).first()
            if own_row:
                allowed_tags.add((own_row[0] or "").strip().upper())
                allowed_tags.add((own_row[1] or "").strip().upper())
        owns_key = bool(key_owner_tag) and key_owner_tag in allowed_tags
        if not owns_key:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Storage key does not belong to the authenticated student.",
            )

    if req.page_count and req.page_count > settings.MAX_PAGE_COUNT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"PDF exceeds maximum page limit of {settings.MAX_PAGE_COUNT} pages (claimed {req.page_count})."
        )
    if req.file_size_bytes and req.file_size_bytes > settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File exceeds maximum upload limit of {settings.MAX_UPLOAD_SIZE_MB} MB."
        )

    storage = get_storage_service()

    # Step A: Short bounded read-only DB check for active window, reopen scope & batch eligibility
    try:
        with get_session() as db:
            exam, window = get_exam_and_active_window(exam_id, db, allow_grace=True)
            exam_total = exam.total_marks if exam else 0.0
            exam_title = (exam.title if exam and exam.title else None) or "Exam"
            exam_branch = exam.branch_id if exam else None
            window_reopen_scope = getattr(window, "reopen_scope", None)
            _verify_student_exam_eligibility(
                exam=exam,
                window_reopen_scope=window_reopen_scope,
                clean_roll=clean_roll,
                student_id=req.student_id,
                batch_id=req.batch_id,
                current_user_id=current_user.get("sub"),
                db=db,
                window_number=getattr(window, "window_number", 1) or 1,
                window_reopen_reason=getattr(window, "reopen_reason", None),
                window_opened_at=getattr(window, "opened_at", None),
                current_user_role=current_user.get("role"),
                allow_confirm_buffer=True,
            )
    except Exception:
        try:
            storage.delete_file(req.storage_key)
        except Exception:
            pass
        raise

    # Step B: WAN storage validation with ZERO DB connections held
    if not storage.file_exists(req.storage_key):
        raise HTTPException(status_code=400, detail="Uploaded file was not found in storage. Please re-upload.")

    file_size = req.file_size_bytes or 0
    page_count = req.page_count or 1

    local_path = None
    if hasattr(storage, "_resolve_path"):
        try:
            candidate_path = storage._resolve_path(req.storage_key)
            if candidate_path.exists():
                local_path = candidate_path
        except Exception:
            pass

    if local_path and local_path.exists():
        file_size = local_path.stat().st_size
        try:
            with open(local_path, "rb") as f:
                local_magic = f.read(5)
        except Exception:
            local_magic = b""
        if file_size <= 0 or not local_magic.startswith(b"%PDF-"):
            storage.delete_file(req.storage_key)
            raise HTTPException(status_code=400, detail="Uploaded file is not a valid PDF document.")
        try:
            doc = fitz.open(str(local_path))
            try:
                page_count = len(doc)
            finally:
                doc.close()
        except Exception:
            storage.delete_file(req.storage_key)
            raise HTTPException(status_code=400, detail="Uploaded PDF is corrupted or unreadable.")
    elif hasattr(storage, "get_object_size_and_magic"):
        try:
            file_size, remote_magic = storage.get_object_size_and_magic(req.storage_key, magic_bytes=5)
        except Exception:
            raise HTTPException(status_code=400, detail="Uploaded file could not be verified in storage. Please re-upload.")
        if file_size <= 0 or not remote_magic.startswith(b"%PDF-"):
            storage.delete_file(req.storage_key)
            raise HTTPException(status_code=400, detail="Uploaded file is not a valid PDF document.")
        if hasattr(storage, "verify_pdf_trailer"):
            try:
                has_eof = storage.verify_pdf_trailer(req.storage_key, file_size)
            except Exception:
                has_eof = True
            if not has_eof:
                storage.delete_file(req.storage_key)
                raise HTTPException(
                    status_code=400,
                    detail="Uploaded PDF is truncated or corrupted (missing PDF trailer). Please re-submit."
                )

    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if file_size > max_bytes:
        storage.delete_file(req.storage_key)
        raise HTTPException(
            status_code=400,
            detail=f"File exceeds maximum size limit of {settings.MAX_UPLOAD_SIZE_MB} MB."
        )

    if page_count > settings.MAX_PAGE_COUNT:
        storage.delete_file(req.storage_key)
        raise HTTPException(
            status_code=400,
            detail=f"PDF exceeds maximum page limit of {settings.MAX_PAGE_COUNT} pages (received {page_count} pages)."
        )

    # Step C: Short bounded DB transaction for atomic replacement + submission insert
    now = get_iso_now()
    sub_id = f"sub_{uuid.uuid4().hex[:12]}"
    deferred_delete_keys: List[str] = []

    with get_session() as db:
        s_name = req.student_name or f"Student {clean_roll}"
        if current_user and current_user.get("role") == "STUDENT":
            # Never trust client-supplied student_id for authenticated students (prevents BOLA/IDOR)
            student_id = current_user.get("student_id")
            if not req.student_name and current_user.get("full_name"):
                s_name = current_user["full_name"]
            if not student_id:
                stu_rec = db.scalar(
                    select(Student).where(
                        or_(
                            Student.user_id == current_user.get("sub"),
                            func.upper(Student.roll_number) == clean_roll,
                        )
                    ).limit(1)
                )
                if stu_rec:
                    student_id = stu_rec.id
                    if not req.student_name:
                        s_name = stu_rec.full_name
        else:
            student_id = req.student_id
            if not student_id:
                stu_rec = db.scalar(select(Student).where(func.upper(Student.roll_number) == clean_roll))
                if stu_rec:
                    student_id = stu_rec.id
                    if not req.student_name:
                        s_name = stu_rec.full_name
            elif not req.student_name and current_user and current_user.get("full_name"):
                s_name = current_user["full_name"]

        # DB-level idempotency check: if a retry arrives after the 15s RAM cache expires
        # (or after a server restart), return the already-committed submission instead of
        # deleting its live storage_key during replacement cleanup.
        idem_clauses = [Submission.original_file_path == req.storage_key]
        if req.upload_session_id:
            idem_clauses.append(Submission.upload_session_id == req.upload_session_id)
        existing_idem = db.scalar(
            select(Submission)
            .where(
                Submission.exam_id == exam_id,
                Submission.submission_status == 'SUBMITTED',
                func.upper(Submission.roll_number) == clean_roll,
                or_(*idem_clauses),
            )
            .order_by(Submission.created_at.desc())
            .limit(1)
        )
        if existing_idem:
            return {
                "status": "success",
                "submission_id": existing_idem.id,
                "student_name": existing_idem.student_name,
                "roll_number": existing_idem.roll_number,
                "page_count": existing_idem.page_count,
                "file_size_bytes": existing_idem.file_size_bytes,
                "is_replacement": False,
                "submitted_at": existing_idem.submitted_at,
                "student_status": "Submitted",
            }

        replaced_count = _purge_and_replace_previous_submissions(
            cursor=db,
            exam_id=exam_id,
            clean_roll=clean_roll,
            student_id=student_id,
            new_sub_id=sub_id,
            current_user_id=current_user["sub"] if current_user else None,
            deferred_delete_keys=deferred_delete_keys,
        )

        clean_page_hashes = [
            str(h).strip().lower()
            for h in (req.page_hashes or [])[: settings.MAX_PAGE_COUNT]
            if str(h).strip()
        ]
        integrity_flags = _detect_submission_integrity_flags(
            db,
            exam_id=exam_id,
            current_roll=clean_roll,
            sha256_hash=req.sha256_hash,
            page_hashes=clean_page_hashes,
        )

        new_sub = Submission(
            id=sub_id,
            batch_id=req.batch_id,
            exam_id=exam_id,
            student_id=student_id,
            student_name=s_name,
            roll_number=clean_roll,
            original_file_path=req.storage_key,
            canonical_pdf_path=req.storage_key,
            page_count=page_count,
            file_size_bytes=file_size,
            sha256_hash=req.sha256_hash,
            upload_session_id=req.upload_session_id,
            capture_source=norm_source,
            page_hashes_json=json.dumps(clean_page_hashes) if clean_page_hashes else None,
            integrity_flags_json=json.dumps(integrity_flags) if integrity_flags else None,
            submission_status='SUBMITTED',
            status='UPLOADED',
            publication_status='UNPUBLISHED',
            max_marks=exam_total,
            submitted_at=now,
            created_at=now,
            updated_at=now,
        )
        db.add(new_sub)

        if req.batch_id:
            db.execute(update(Batch).where(Batch.id == req.batch_id).values(updated_at=now))

        target_user_id = current_user.get("sub") if current_user and current_user.get("role") == "STUDENT" else None
        if not target_user_id and student_id:
            stu = db.scalar(select(Student).where(Student.id == student_id))
            if stu and stu.user_id:
                target_user_id = stu.user_id

        current_sub = current_user.get("sub") if current_user else None
        if target_user_id:
            send_notification(
                cursor=db,
                user_id=target_user_id,
                notif_type="SUBMISSION_CONFIRMED",
                title="Answer Sheet Submitted",
                message=f"Your answer sheet for '{exam_title}' has been received. Status: Submitted.",
                link_url="/student/portal",
                dispatch_push=(current_sub != target_user_id),
            )

        notify_branch_managers(
            cursor=db,
            branch_id=exam_branch,
            notif_type="SUBMISSION_RECEIVED",
            title="New Student Submission",
            message=f"Student {clean_roll} submitted their answer script for '{exam_title}'.",
            link_url=f"/exams/{exam_id}",
            exclude_user_id=current_sub,
        )

        db.commit()

    # Step D: Delete superseded cloud files strictly after DB session has closed (and off HTTP response when queued).
    # Never delete the storage_key we just committed on this request.
    deferred_delete_keys = [k for k in deferred_delete_keys if k and k != req.storage_key]
    if deferred_delete_keys:
        if background_tasks is not None:
            background_tasks.add_task(_delete_storage_keys_bg, deferred_delete_keys)
        else:
            _delete_storage_keys_bg(deferred_delete_keys)

    if target_user_id:
        PortalStateEpochManager.bump_user(target_user_id)
    if exam_branch:
        PortalStateEpochManager.bump_branch(exam_branch)

    return {
        "status": "success",
        "submission_id": sub_id,
        "student_name": s_name,
        "roll_number": clean_roll,
        "page_count": page_count,
        "file_size_bytes": file_size,
        "is_replacement": bool(replaced_count > 0),
        "submitted_at": now,
        "student_status": "Submitted"
    }


def _process_submission_sync(
    exam_id: str,
    clean_roll: str,
    student_name: Optional[str],
    batch_id: Optional[str],
    content: bytes,
    current_sub: Optional[str],
    current_role: Optional[str],
    capture_source: Optional[str] = None,
    page_hashes: Optional[List[str]] = None,
) -> Dict[str, Any]:
    # Validate PDF structure and page count strictly in-memory BEFORE storage or DB writes
    try:
        doc = fitz.open(stream=content, filetype="pdf")
        try:
            page_count = len(doc)
        finally:
            doc.close()
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Corrupted or invalid PDF: {str(e)}")

    if page_count > settings.MAX_PAGE_COUNT:
        raise HTTPException(status_code=400, detail=f"File exceeds {settings.MAX_PAGE_COUNT} page limit.")

    with get_session() as session:
        exam, window = get_exam_and_active_window(exam_id, session, allow_grace=True)
        exam_total = exam.total_marks if exam else 0.0
        exam_title = (exam.title if exam and exam.title else None) or "Exam"
        exam_branch = exam.branch_id if exam else None
        _verify_student_exam_eligibility(
            exam=exam,
            window_reopen_scope=getattr(window, "reopen_scope", None),
            clean_roll=clean_roll,
            student_id=None,
            batch_id=batch_id,
            current_user_id=current_sub,
            db=session,
            window_number=getattr(window, "window_number", 1) or 1,
            window_reopen_reason=getattr(window, "reopen_reason", None),
            window_opened_at=getattr(window, "opened_at", None),
            current_user_role=current_role,
            allow_confirm_buffer=False,
        )

    sub_id = f"sub_{uuid.uuid4().hex[:12]}"
    dest_key = f"submissions/{exam_id}/{clean_roll}/original_{sub_id}.pdf"
    file_size = len(content)
    sha256 = hashlib.sha256(content).hexdigest()
    now = get_iso_now()
    s_name = (student_name or "").strip() or f"Student {clean_roll}"

    storage = get_storage_service()
    storage.upload_file(content, dest_key, content_type="application/pdf")

    deferred_delete_keys: List[str] = []
    with get_session() as session:
        student_id = None
        stu_rec = session.scalar(select(Student).where(func.upper(Student.roll_number) == clean_roll))
        if stu_rec:
            student_id = stu_rec.id
            if not student_name:
                s_name = stu_rec.full_name
            if not batch_id and stu_rec.batch_id:
                batch_id = stu_rec.batch_id
        elif current_role == "STUDENT" and current_sub:
            stu_rec = session.scalar(select(Student).where(Student.user_id == current_sub))
            if stu_rec:
                student_id = stu_rec.id
                if not student_name:
                    s_name = stu_rec.full_name
                if not batch_id and stu_rec.batch_id:
                    batch_id = stu_rec.batch_id

        replaced_count = _purge_and_replace_previous_submissions(
            cursor=session,
            exam_id=exam_id,
            clean_roll=clean_roll,
            student_id=student_id,
            new_sub_id=sub_id,
            current_user_id=current_sub,
            deferred_delete_keys=deferred_delete_keys,
        )

        clean_page_hashes = [
            str(h).strip().lower()
            for h in (page_hashes or [])[: settings.MAX_PAGE_COUNT]
            if str(h).strip()
        ]
        integrity_flags = _detect_submission_integrity_flags(
            session,
            exam_id=exam_id,
            current_roll=clean_roll,
            sha256_hash=sha256,
            page_hashes=clean_page_hashes,
        )

        new_sub = Submission(
            id=sub_id,
            batch_id=batch_id,
            exam_id=exam_id,
            student_id=student_id,
            student_name=s_name,
            roll_number=clean_roll,
            original_file_path=dest_key,
            canonical_pdf_path=dest_key,
            page_count=page_count,
            file_size_bytes=file_size,
            sha256_hash=sha256,
            capture_source=capture_source or "STAFF_UPLOAD",
            page_hashes_json=json.dumps(clean_page_hashes) if clean_page_hashes else None,
            integrity_flags_json=json.dumps(integrity_flags) if integrity_flags else None,
            submission_status='SUBMITTED',
            status='UPLOADED',
            publication_status='UNPUBLISHED',
            max_marks=exam_total,
            submitted_at=now,
            created_at=now,
            updated_at=now,
        )
        session.add(new_sub)

        target_user_id = current_sub if current_role == "STUDENT" else None
        if not target_user_id and student_id:
            stu = session.scalar(select(Student).where(Student.id == student_id))
            if stu and stu.user_id:
                target_user_id = stu.user_id

        if target_user_id:
            send_notification(
                cursor=session,
                user_id=target_user_id,
                notif_type="SUBMISSION_CONFIRMED",
                title="Answer Sheet Submitted",
                message=f"Your answer sheet for '{exam_title}' has been received. Status: Submitted.",
                link_url="/student/portal",
                dispatch_push=(current_sub != target_user_id),
            )

        notify_branch_managers(
            cursor=session,
            branch_id=exam_branch,
            notif_type="SUBMISSION_RECEIVED",
            title="New Student Submission",
            message=f"Student {clean_roll} submitted their answer script for '{exam_title}'.",
            link_url=f"/exams/{exam_id}",
            exclude_user_id=current_sub,
        )

        session.commit()

    for old_key in deferred_delete_keys:
        try:
            storage.delete_file(old_key)
        except Exception as exc:
            logger.warning("Failed deferred storage cleanup for %s: %s", old_key, exc)

    payload = {
        "status": "success",
        "submission_id": sub_id,
        "roll_number": clean_roll,
        "page_count": page_count,
        "file_size_bytes": file_size,
        "is_replacement": bool(replaced_count > 0),
        "student_status": "Submitted"
    }
    return payload, dest_key, sub_id


@router.post("/{exam_id}/upload-single")
async def upload_single_multipart(
    exam_id: str,
    roll_number: str = Form(...),
    student_name: Optional[str] = Form(""),
    batch_id: Optional[str] = Form(None),
    capture_source: Optional[str] = Form(None),
    page_hashes: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    files: Optional[List[UploadFile]] = File(None),
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    forbid_parent_mutation(current_user)
    clean_roll = roll_number.strip().upper()
    current_role = current_user.get("role") if current_user else None

    # BOLA / Student ownership & capture provenance enforcement
    if current_role == "STUDENT":
        user_roll = (current_user.get("roll_number") or "").strip().upper()
        if user_roll and clean_roll != user_roll:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Forbidden: You are logged in as {user_roll}. You cannot upload for {clean_roll}."
            )
    norm_source = _resolve_capture_source(current_role, capture_source)
    parsed_page_hashes = _parse_json_list(page_hashes)

    all_files: List[UploadFile] = []
    seen_filenames = set()

    if file and file.filename:
        all_files.append(file)
        seen_filenames.add(file.filename)

    if files:
        for f in files:
            if f and f.filename and f.filename not in seen_filenames:
                all_files.append(f)
                seen_filenames.add(f.filename)

    if not all_files:
        raise HTTPException(status_code=400, detail="No answer sheet file provided for upload.")

    if len(all_files) != 1 or Path(all_files[0].filename).suffix.lower() != ".pdf":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Submissions must be a single canonical PDF. Multi-image captures must be assembled client-side before upload."
        )

    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    upload_file = all_files[0]
    buf = bytearray()
    chunk_size = 1024 * 1024
    try:
        while True:
            chunk = await upload_file.read(chunk_size)
            if not chunk:
                break
            if len(buf) + len(chunk) > max_bytes:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"File exceeds maximum size of {settings.MAX_UPLOAD_SIZE_MB} MB."
                )
            buf.extend(chunk)
            if len(buf) >= 5 and not buf[:5] == b"%PDF-":
                raise HTTPException(status_code=400, detail="Invalid PDF file: Missing %PDF- header.")
    finally:
        await upload_file.close()

    if not buf:
        raise HTTPException(status_code=400, detail="Empty PDF file.")
    content = bytes(buf)

    current_sub = current_user.get("sub") if current_user else None
    current_role = current_user.get("role") if current_user else None

    debounce_key = f"{exam_id}:{clean_roll}"
    with _submission_lock:
        if debounce_key in _submission_in_flight:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An upload for this student is currently being processed. Please wait a moment."
            )
        _submission_in_flight.add(debounce_key)

    try:
        res_payload, local_path, sub_id = await asyncio.to_thread(
            _process_submission_sync,
            exam_id,
            clean_roll,
            student_name,
            batch_id,
            content,
            current_sub,
            current_role,
            norm_source,
            parsed_page_hashes,
        )

        if current_sub:
            PortalStateEpochManager.bump_user(current_sub)

        return res_payload
    finally:
        with _submission_lock:
            _submission_in_flight.discard(debounce_key)


@router.get("/{submission_id}")
def get_submission_details(
    submission_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    with get_session() as db:
        user_role = current_user.get("role")
        is_student = user_role == "STUDENT"

        if user_role == "PARENT":
            from backend.app.services.institute_settings_service import (
                assert_parent_portal_enabled,
            )

            assert_parent_portal_enabled(db, current_user)
            row = db.execute(
                select(Submission.student_id, Submission.roll_number, Exam)
                .outerjoin(Exam, Submission.exam_id == Exam.id)
                .where(Submission.id == submission_id)
            ).first()
            if not row:
                raise HTTPException(status_code=404, detail="Submission not found")
            verify_parent_submission_access(db, current_user, row[0], row[1], row[2])
        elif not is_student:
            verify_submission_tenancy(submission_id, current_user, db)
        else:
            row = db.execute(
                select(Submission.student_id, Submission.roll_number)
                .where(Submission.id == submission_id)
            ).first()
            if not row:
                raise HTTPException(status_code=404, detail="Submission not found")
            sub_stu_id, sub_roll = row
            stu_rows = db.scalars(select(Student).where(Student.user_id == current_user["sub"])).all()
            allowed_rolls = [r.roll_number.strip().upper() for r in stu_rows if r.roll_number]
            allowed_ids = [r.id for r in stu_rows]
            if current_user.get("roll_number"):
                allowed_rolls.append(current_user["roll_number"].strip().upper())
            if current_user.get("student_id"):
                allowed_ids.append(current_user["student_id"])

            norm_roll = (sub_roll or "").strip().upper()
            if (norm_roll not in allowed_rolls) and ((sub_stu_id or "") not in allowed_ids):
                raise HTTPException(status_code=403, detail="Forbidden: You can only view your own submission.")

        drive_archive_data = None
        arc = db.scalar(
            select(PublishedDocumentArchive)
            .where(PublishedDocumentArchive.submission_id == submission_id)
        )
        if arc:
            drive_archive_data = {
                "id": arc.id,
                "submission_id": arc.submission_id,
                "archive_status": arc.archive_status,
                "drive_file_id": arc.drive_file_id,
                "drive_web_view_link": arc.drive_web_view_link,
                "exported_at": arc.exported_at,
            }

    sub = grading_service.get_submission_details(submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Submission not found")

    is_published = sub.get("publication_status") == "PUBLISHED"

    # The revaluation window is measured from the exam's publication timestamp,
    # so resolve it here before computing the retention/revaluation payload.
    if is_published and sub.get("exam_id") and not sub.get("exam_published_at"):
        with get_session() as db:
            sub["exam_published_at"] = db.scalar(
                select(Exam.published_at).where(Exam.id == sub["exam_id"])
            )

    from backend.app.services.institute_settings_service import get_institute_settings

    exam_inst_id = (sub.get("exam") or {}).get("institute_id")
    inst_cfg = get_institute_settings(exam_inst_id)
    retention_info = RetentionService.get_retention_info(
        sub,
        revaluation_window_days=inst_cfg.revaluation_window_days,
        revaluation_enabled=inst_cfg.revaluation_enabled,
    )

    if current_user.get("role") == "STUDENT":

        if not is_published:
            student_status = (
                "Under Evaluation"
                if sub.get("status") in ["QUEUED", "PROCESSING", "GRADED", "COMPLETED", "NEEDS_REVIEW", "PAUSED_QUOTA"]
                else "Submitted"
            )
            return {
                "id": sub["id"],
                "exam_id": sub["exam_id"],
                "exam": sub.get("exam", {}),
                "exam_date": sub.get("exam_date"),
                "student_name": sub["student_name"],
                "roll_number": sub["roll_number"],
                "page_count": sub["page_count"],
                "submission_status": sub["submission_status"],
                "student_status": student_status,
                "is_published": False,
                "pdf_url": f"/api/submissions/{sub['id']}/pdf",
                "submitted_at": sub.get("submitted_at") or sub.get("created_at")
            }
        else:
            is_purged = bool(sub.get("is_document_purged"))
            return {
                "id": sub["id"],
                "exam_id": sub["exam_id"],
                "exam": sub.get("exam", {}),
                "exam_date": sub.get("exam_date"),
                "student_name": sub["student_name"],
                "roll_number": sub["roll_number"],
                "page_count": sub["page_count"],
                "student_status": "Results Published",
                "is_published": True,
                "publication_status": "PUBLISHED",
                "total_awarded_marks": sub["total_awarded_marks"],
                "max_marks": sub["max_marks"],
                "percentage": sub["percentage"],
                "answers": sub.get("answers", []),
                "revaluation_requests": sub.get("revaluation_requests", []),
                "annotated_pdf_url": (
                    None if is_purged
                    else (f"/api/storage/download?key={sub.get('annotated_pdf_path')}" if sub.get("annotated_pdf_path") else None)
                ),
                "is_document_purged": is_purged,
                "purged_at": sub.get("purged_at"),
                "graded_at": sub.get("graded_at"),
                "ttl_days": sub.get("ttl_days") or inst_cfg.submission_retention_days,
                "retention_expires_at": retention_info.get("retention_expires_at") or sub.get("retention_expires_at"),
                "days_remaining": retention_info.get("days_remaining"),
                "seconds_remaining": retention_info.get("seconds_remaining"),
                "is_expired": retention_info.get("is_expired"),
                "revaluation_days_remaining": retention_info.get("revaluation_days_remaining"),
                "revaluation_seconds_remaining": retention_info.get("revaluation_seconds_remaining"),
                "revaluation_closes_at": retention_info.get("revaluation_closes_at"),
                "revaluation_window_open": retention_info.get("revaluation_window_open"),
                "storage_notice": retention_info.get("storage_notice"),
                "drive_archive": drive_archive_data,
                "pdf_url": f"/api/submissions/{sub['id']}/pdf",
                "submitted_at": sub.get("submitted_at") or sub.get("created_at")
            }

    if current_user.get("role") == "PARENT":
        # Parents read the same detail payload as staff, plus retention/revaluation window facts.
        sub.update(
            {
                "retention_expires_at": retention_info.get("retention_expires_at") or sub.get("retention_expires_at"),
                "days_remaining": retention_info.get("days_remaining"),
                "seconds_remaining": retention_info.get("seconds_remaining"),
                "is_expired": retention_info.get("is_expired"),
                "revaluation_closes_at": retention_info.get("revaluation_closes_at"),
                "revaluation_seconds_remaining": retention_info.get("revaluation_seconds_remaining"),
                "revaluation_window_open": retention_info.get("revaluation_window_open"),
                "is_published": is_published,
                "is_document_purged": bool(sub.get("is_document_purged")),
            }
        )

    sub["pdf_url"] = f"/api/submissions/{sub['id']}/pdf"
    if is_published:
        sub["drive_archive"] = drive_archive_data
    return sub


@router.post("/purge-expired")
def purge_expired_documents(current_user: Dict[str, Any] = Depends(require_root_admin)):
    """
    Root Admin maintenance task:
    Scans and purges all student submissions that have exceeded the 15-day TTL post-grading.
    """
    res = RetentionService.check_and_purge_expired_submissions()
    return res


# ====================================================================
# Staff Answer Sheet Upload (ROOT_ADMIN, INSTITUTE_DIRECTOR, BRANCH_MANAGER)
# ====================================================================

_STAFF_CAPTURE_SOURCES = {
    "ROOT_ADMIN": "ROOT_ADMIN_SEED",
    "INSTITUTE_DIRECTOR": "DIRECTOR_UPLOAD",
    "BRANCH_MANAGER": "BRANCH_MANAGER_UPLOAD",
}


class AdminSeedRequestUploadBody(BaseModel):
    student_id: str
    roll_number: str
    batch_id: Optional[str] = None
    replace_existing: bool = False


class AdminSeedConfirmUploadBody(BaseModel):
    student_id: str
    roll_number: str
    student_name: str
    batch_id: Optional[str] = None
    storage_key: str
    upload_session_id: Optional[str] = None
    file_size_bytes: Optional[int] = None
    page_count: Optional[int] = None
    sha256_hash: Optional[str] = None
    page_hashes: Optional[List[str]] = None
    replace_existing: bool = False


def _resolve_exam_scoped_batch_ids(db: Session, exam: Exam) -> set[str]:
    batch_ids: set[str] = set()
    if exam.batch_ids:
        try:
            parsed = json.loads(exam.batch_ids)
            if isinstance(parsed, list):
                batch_ids.update(str(b).strip() for b in parsed if str(b).strip())
        except Exception:
            batch_ids.update(b.strip() for b in exam.batch_ids.split(",") if b.strip())
    ex_batches = db.scalars(select(ExamBatch.batch_id).where(ExamBatch.exam_id == exam.id)).all()
    batch_ids.update(b for b in ex_batches if b)
    if not batch_ids and exam.branch_id:
        branch_batches = db.scalars(select(Batch.id).where(Batch.branch_id == exam.branch_id)).all()
        batch_ids.update(branch_batches)
    return batch_ids


@router.get("/{exam_id}/admin-seed/candidates")
def get_admin_seed_candidates(
    exam_id: str,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db),
):
    """Staff (Root Admin / Director / Branch Manager): lists enrolled students for paper upload (unsubmitted first)."""
    exam = verify_exam_tenancy(exam_id, current_user, db)

    batch_ids = _resolve_exam_scoped_batch_ids(db, exam)
    if not batch_ids:
        return {"exam_id": exam_id, "candidates": []}

    batches_map = {
        b.id: b.name
        for b in db.scalars(select(Batch).where(Batch.id.in_(list(batch_ids)))).all()
    }
    enrolled = db.scalars(
        select(Student)
        .where(Student.batch_id.in_(list(batch_ids)))
        .order_by(Student.roll_number.asc(), Student.full_name.asc())
    ).all()

    user_ids = list({s.user_id for s in enrolled if s.user_id})
    user_pictures: Dict[str, Optional[str]] = {}
    if user_ids:
        for uid, pic in db.execute(
            select(User.id, User.google_picture).where(User.id.in_(user_ids))
        ).all():
            user_pictures[uid] = pic

    existing_subs = db.scalars(
        select(Submission).where(
            Submission.exam_id == exam_id,
            Submission.submission_status == "SUBMITTED",
        )
    ).all()
    by_student_id = {s.student_id: s for s in existing_subs if s.student_id}
    by_roll = {s.roll_number.strip().upper(): s for s in existing_subs if s.roll_number}

    candidates = []
    for stu in enrolled:
        clean_roll = (stu.roll_number or "").strip().upper()
        matched_sub = by_student_id.get(stu.id) or (by_roll.get(clean_roll) if clean_roll else None)
        candidates.append({
            "student_id": stu.id,
            "roll_number": stu.roll_number,
            "full_name": stu.full_name,
            "batch_id": stu.batch_id,
            "batch_name": batches_map.get(stu.batch_id, ""),
            "google_picture": user_pictures.get(stu.user_id) if stu.user_id else None,
            "has_submission": matched_sub is not None,
            "existing_submission_id": matched_sub.id if matched_sub else None,
            "existing_status": matched_sub.status if matched_sub else None,
        })

    candidates.sort(key=lambda c: (1 if c["has_submission"] else 0, (c["roll_number"] or "").upper()))
    return {"exam_id": exam_id, "candidates": candidates}


@router.post("/{exam_id}/admin-seed/request-upload")
def request_admin_seed_upload(
    exam_id: str,
    req: AdminSeedRequestUploadBody,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db),
):
    """Staff (Root Admin / Director / Branch Manager): issues HMAC-signed direct-to-R2 PUT URL bypassing student window checks."""
    exam = verify_exam_tenancy(exam_id, current_user, db)

    clean_roll = req.roll_number.strip().upper()
    stu = db.scalar(select(Student).where(Student.id == req.student_id))
    if not stu:
        raise HTTPException(status_code=404, detail="Selected student not found")
    scoped_batches = _resolve_exam_scoped_batch_ids(db, exam)
    if stu.batch_id not in scoped_batches:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Selected student is not enrolled in this exam's batches.",
        )

    existing = db.scalar(
        select(Submission).where(
            Submission.exam_id == exam_id,
            Submission.submission_status == "SUBMITTED",
            or_(
                Submission.student_id == stu.id,
                func.upper(Submission.roll_number) == clean_roll,
            ),
        ).limit(1)
    )
    if existing and not req.replace_existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{stu.full_name} ({clean_roll}) already has a submission. Enable replace confirmation to overwrite it.",
        )

    upload_session_id = f"upsess_{uuid.uuid4().hex}"
    destination_key = f"submissions/{exam_id}/{stu.id}/original_{upload_session_id}.pdf"
    storage = get_storage_service()
    presigned = storage.generate_presigned_upload_url(
        key=destination_key,
        content_type="application/pdf",
        expires_in=300,
    )

    return {
        "status": "authorized",
        "upload_session_id": upload_session_id,
        "destination_key": destination_key,
        "upload_url": presigned["url"],
        "method": presigned["method"],
        "fields": presigned.get("fields", {}),
        "headers": presigned.get("headers", {}),
        "is_direct_cloud": presigned.get("is_direct_cloud", False),
    }


@router.post("/{exam_id}/admin-seed/confirm-upload")
def confirm_admin_seed_upload(
    exam_id: str,
    req: AdminSeedConfirmUploadBody,
    background_tasks: BackgroundTasks,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
):
    """Staff (Root Admin / Director / Branch Manager): verifies uploaded PDF in storage and persists Submission silently."""
    clean_roll = req.roll_number.strip().upper()
    in_flight_key = f"{exam_id}:{clean_roll}"
    with _submission_lock:
        if in_flight_key in _submission_in_flight:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A submission confirmation for this student is currently in progress. Please wait a moment.",
            )
        _submission_in_flight.add(in_flight_key)

    try:
        return _do_confirm_admin_seed_upload(
            exam_id=exam_id,
            req=req,
            background_tasks=background_tasks,
            current_user=current_user,
            clean_roll=clean_roll,
        )
    finally:
        with _submission_lock:
            _submission_in_flight.discard(in_flight_key)


def _do_confirm_admin_seed_upload(
    exam_id: str,
    req: AdminSeedConfirmUploadBody,
    background_tasks: BackgroundTasks,
    current_user: Dict[str, Any],
    clean_roll: str,
) -> Dict[str, Any]:
    if not req.storage_key.startswith(f"submissions/{exam_id}/"):
        raise HTTPException(status_code=400, detail="Invalid storage key for this examination.")

    if req.page_count and req.page_count > settings.MAX_PAGE_COUNT:
        raise HTTPException(
            status_code=400,
            detail=f"PDF exceeds maximum page limit of {settings.MAX_PAGE_COUNT} pages (claimed {req.page_count}).",
        )
    if req.file_size_bytes and req.file_size_bytes > settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024:
        raise HTTPException(
            status_code=400,
            detail=f"File exceeds maximum upload limit of {settings.MAX_UPLOAD_SIZE_MB} MB.",
        )

    storage = get_storage_service()
    if not storage.file_exists(req.storage_key):
        raise HTTPException(status_code=400, detail="Uploaded PDF was not found in storage. Please retry upload.")

    file_size = req.file_size_bytes or 0
    page_count = req.page_count or 1
    if hasattr(storage, "_resolve_path"):
        try:
            candidate_path = storage._resolve_path(req.storage_key)
            if candidate_path.exists():
                file_size = candidate_path.stat().st_size
                doc = fitz.open(str(candidate_path))
                try:
                    page_count = len(doc)
                finally:
                    doc.close()
        except Exception:
            pass

    now = get_iso_now()
    sub_id = f"sub_{uuid.uuid4().hex[:12]}"
    deferred_delete_keys: List[str] = []
    replaced_count = 0
    exam_branch = None

    with get_session() as db:
        exam = verify_exam_tenancy(exam_id, current_user, db)
        exam_total = exam.total_marks or 0.0
        exam_branch = exam.branch_id

        stu = db.scalar(select(Student).where(Student.id == req.student_id))
        if not stu:
            raise HTTPException(status_code=404, detail="Selected student not found")
        scoped_batches = _resolve_exam_scoped_batch_ids(db, exam)
        if stu.batch_id not in scoped_batches:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Selected student is not enrolled in this exam's batches.",
            )

        existing = db.scalar(
            select(Submission).where(
                Submission.exam_id == exam_id,
                Submission.submission_status == "SUBMITTED",
                or_(
                    Submission.student_id == stu.id,
                    func.upper(Submission.roll_number) == clean_roll,
                ),
            ).limit(1)
        )
        if existing and not req.replace_existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"{stu.full_name} ({clean_roll}) already has a submission.",
            )

        if existing:
            replaced_count = _purge_and_replace_previous_submissions(
                cursor=db,
                exam_id=exam_id,
                clean_roll=clean_roll,
                student_id=stu.id,
                new_sub_id=sub_id,
                current_user_id=current_user["sub"],
                deferred_delete_keys=deferred_delete_keys,
            )

        clean_page_hashes = [
            str(h).strip().lower()
            for h in (req.page_hashes or [])[: settings.MAX_PAGE_COUNT]
            if str(h).strip()
        ]
        integrity_flags = _detect_submission_integrity_flags(
            db,
            exam_id=exam_id,
            current_roll=clean_roll,
            sha256_hash=req.sha256_hash,
            page_hashes=clean_page_hashes,
        )

        actor_role = str(current_user.get("role") or "ROOT_ADMIN").upper()
        capture_source = _STAFF_CAPTURE_SOURCES.get(actor_role, "ROOT_ADMIN_SEED")

        new_sub = Submission(
            id=sub_id,
            batch_id=req.batch_id or stu.batch_id,
            exam_id=exam_id,
            student_id=stu.id,
            student_name=req.student_name or stu.full_name,
            roll_number=clean_roll,
            original_file_path=req.storage_key,
            canonical_pdf_path=req.storage_key,
            page_count=page_count,
            file_size_bytes=file_size,
            sha256_hash=req.sha256_hash,
            upload_session_id=req.upload_session_id,
            capture_source=capture_source,
            page_hashes_json=json.dumps(clean_page_hashes) if clean_page_hashes else None,
            integrity_flags_json=json.dumps(integrity_flags) if integrity_flags else None,
            submission_status="SUBMITTED",
            status="UPLOADED",
            publication_status="UNPUBLISHED",
            max_marks=exam_total,
            submitted_at=now,
            created_at=now,
            updated_at=now,
        )
        db.add(new_sub)

        db.add(AuditLog(
            id=f"aud_{uuid.uuid4().hex[:12]}",
            user_id=current_user["sub"],
            action="ADMIN_SEED_SUBMISSION",
            resource_type="SUBMISSION",
            resource_id=sub_id,
            details_json=json.dumps({
                "exam_id": exam_id,
                "student_id": stu.id,
                "roll_number": clean_roll,
                "page_count": page_count,
                "is_replacement": bool(replaced_count > 0),
                "capture_source": capture_source,
                "uploaded_by_role": actor_role,
            }),
            created_at=now,
        ))
        from backend.app.services import analytics_service
        analytics_service.invalidate_exam_snapshot(db, exam_id)
        db.commit()

    if deferred_delete_keys:
        background_tasks.add_task(_delete_storage_keys_bg, deferred_delete_keys)

    if exam_branch:
        PortalStateEpochManager.bump_branch(exam_branch)

    return {
        "status": "success",
        "submission_id": sub_id,
        "student_name": req.student_name or stu.full_name,
        "roll_number": clean_roll,
        "page_count": page_count,
        "file_size_bytes": file_size,
        "is_replacement": bool(replaced_count > 0),
        "submitted_at": now,
    }
