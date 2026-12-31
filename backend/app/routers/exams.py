import uuid
import json
import shutil
import logging
import asyncio
import threading
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Depends, status, BackgroundTasks, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from sqlalchemy import select, func, update, delete, or_, and_
import fitz

logger = logging.getLogger(__name__)

from backend.app.config import (
    REALTIME_ENGINE_AI_GATEWAY,
    REALTIME_ENGINE_GEMINI_POOL,
    settings,
)
from backend.app.db.session import get_db, get_session
from backend.app.db.base import get_iso_now
from backend.app.services.portal_cache import PortalStateEpochManager
from backend.app.db.models import (
    Exam,
    ExamBatch,
    Batch,
    Branch,
    Institute,
    Student,
    User,
    RubricVersion,
    SubmissionWindow,
    Submission,
    Answer,
    AnswerRegion,
    CriterionScore,
    EvaluationQueue,
    RevaluationRequest,
    VertexBatchRun,
    AuditLog,
    Notification,
    ApiUsageEvent,
    ExperimentBenchmark,
)
from backend.app.schemas import (
    EvaluationModeUpdateRequest,
    RealtimeEngineUpdateRequest,
    VertexBatchModelUpdateRequest,
    ReevaluateSubmissionsRequest,
    RubricApproveRequest,
)
from backend.app.services.exam_service import exam_service
from backend.app.services.pdf_service import pdf_service
from backend.app.services.storage import (
    get_storage_service,
    is_remote_storage,
    build_remote_redirect_response,
    sync_file_to_remote_storage,
)
from backend.app.services.auth import (
    get_current_user,
    get_current_user_optional,
    require_root_admin,
    require_branch_manager,
    require_staff,
)
from backend.app.services.authorization import (
    derive_effective_lifecycle,
    is_exam_published,
    verify_exam_tenancy,
    verify_staff_exam_scope,
)
from backend.app.services.notification_service import (
    background_dispatch_exam_created,
    background_dispatch_results_published,
)
from backend.app.services.retention_service import RetentionService
from backend.app.services.batch_pilot import (
    TEST_INSTITUTE_ID,
    unknown_run_has_expired,
    vertex_batch_allowed_for_institute,
)
from backend.app.routers.windows import calculate_window_dict, _window_to_dict

router = APIRouter(tags=["Exams, Rubrics & Publication"])


def _effective_exam_institute_id(db: Session, exam: Exam) -> Optional[str]:
    if exam.institute_id:
        return exam.institute_id
    if exam.branch_id:
        return db.scalar(select(Branch.institute_id).where(Branch.id == exam.branch_id))
    return None


def _assert_vertex_batch_allowed(db: Session, exam: Exam):
    institute_id = _effective_exam_institute_id(db, exam)
    if not vertex_batch_allowed_for_institute(institute_id):
        if institute_id and institute_id != TEST_INSTITUTE_ID:
            raise HTTPException(
                status_code=403,
                detail="Vertex Batch evaluation is forbidden for this institute.",
            )
        raise HTTPException(
            status_code=503,
            detail="Vertex Batch is not enabled or fully configured on this server.",
        )


def _release_expired_unknown_batch_runs(db: Session, exam_id: str) -> None:
    now_iso = get_iso_now()
    unknown_runs = db.scalars(
        select(VertexBatchRun).where(
            VertexBatchRun.exam_id == exam_id,
            VertexBatchRun.status == "SUBMISSION_UNKNOWN",
        )
    ).all()
    for batch_run in unknown_runs:
        if not unknown_run_has_expired(batch_run.updated_at or batch_run.completed_at):
            continue
        batch_run.status = "FAILED"
        batch_run.last_error = (
            (batch_run.last_error or "Vertex Batch submission outcome was unknown.")
            + " Hold expired; the exam may be retried."
        )[:1000]
        batch_run.updated_at = now_iso


@router.get("")
def list_exams(
    branch_id: Optional[str] = None,
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    user_role = current_user.get("role")
    user_branch = current_user.get("branch_id")

    stmt = (
        select(
            Exam,
            Branch.name.label("branch_name"),
            Branch.code.label("branch_code"),
            Branch.city.label("branch_city"),
            Branch.institute_id.label("branch_inst_id"),
            Institute.name.label("inst_name"),
            Institute.code.label("inst_code"),
        )
        .outerjoin(Branch, Exam.branch_id == Branch.id)
        .outerjoin(Institute, Exam.institute_id == Institute.id)
    )

    user_inst = current_user.get("institute_id")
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
        if branch_id:
            stmt = stmt.where(Exam.institute_id == user_inst, Exam.branch_id == branch_id)
        else:
            stmt = stmt.where(Exam.institute_id == user_inst)
    elif user_role == "STUDENT":
        if user_inst and user_branch:
            stmt = stmt.where(Exam.institute_id == user_inst, Exam.branch_id == user_branch)
        elif user_inst:
            stmt = stmt.where(Exam.institute_id == user_inst)
        elif user_branch:
            stmt = stmt.where(Exam.branch_id == user_branch)
    elif user_role == "ROOT_ADMIN":
        if branch_id:
            if user_inst:
                stmt = stmt.where(Exam.institute_id == user_inst, Exam.branch_id == branch_id)
            else:
                stmt = stmt.where(Exam.branch_id == branch_id)
    else:
        raise HTTPException(status_code=403, detail="Forbidden: Role not permitted to list exams.")

    stmt = stmt.order_by(Exam.created_at.desc()).offset(offset).limit(limit)
    rows = db.execute(stmt).all()

    exam_ids = [r[0].id for r in rows]

    # Pre-fetch latest submission windows & earliest conduct dates for all returned exams
    windows_by_exam: Dict[str, Dict[str, Any]] = {}
    first_opened_by_exam: Dict[str, str] = {}
    if exam_ids:
        first_open_rows = db.execute(
            select(SubmissionWindow.exam_id, func.min(SubmissionWindow.opened_at))
            .where(SubmissionWindow.exam_id.in_(exam_ids))
            .group_by(SubmissionWindow.exam_id)
        ).all()
        first_opened_by_exam = {eid: opened for eid, opened in first_open_rows if opened}

        now_dt = datetime.now(timezone.utc)
        subq = (
            select(
                SubmissionWindow.exam_id,
                func.max(SubmissionWindow.created_at).label("max_created")
            )
            .where(SubmissionWindow.exam_id.in_(exam_ids))
            .group_by(SubmissionWindow.exam_id)
            .subquery()
        )
        win_rows = db.scalars(
            select(SubmissionWindow)
            .join(
                subq,
                and_(
                    SubmissionWindow.exam_id == subq.c.exam_id,
                    SubmissionWindow.created_at == subq.c.max_created
                )
            )
        ).all()
        for w in win_rows:
            windows_by_exam[w.exam_id] = calculate_window_dict(_window_to_dict(w), now_dt)

    # D-02: Pre-fetch scoped batches strictly restricted to current tenant exam_ids
    eb_rows = []
    if exam_ids:
        eb_rows = db.execute(
            select(ExamBatch.exam_id, Batch.id, Batch.name, Batch.academic_year)
            .join(Batch, ExamBatch.batch_id == Batch.id)
            .where(ExamBatch.exam_id.in_(exam_ids))
            .order_by(Batch.name.asc())
        ).all()
    scoped_map: Dict[str, List[Dict[str, Any]]] = {}
    for ex_id, b_id, b_name, b_year in eb_rows:
        if ex_id not in scoped_map:
            scoped_map[ex_id] = []
        scoped_map[ex_id].append({
            "id": b_id,
            "name": b_name,
            "academic_year": b_year,
        })

    # Pre-fetch latest approved rubric flag via light column projection (no rubric_data JSON blob)
    rubric_approved_rows = db.execute(
        select(RubricVersion.exam_id, RubricVersion.is_approved)
        .where(RubricVersion.exam_id.in_(exam_ids))
        .order_by(RubricVersion.is_approved.desc(), RubricVersion.version_num.desc())
    ).all() if exam_ids else []
    rubric_map: Dict[str, bool] = {}
    for rv_exam_id, rv_is_approved in rubric_approved_rows:
        if rv_exam_id not in rubric_map:
            rubric_map[rv_exam_id] = bool(rv_is_approved)

    exams = []
    for exam, b_name, b_code, b_city, b_inst_id, i_name, i_code in rows:
        eff_inst_id = exam.institute_id or b_inst_id
        is_approved = rubric_map.get(exam.id, False)
        window_status = windows_by_exam.get(exam.id, {
            "has_window": False,
            "status": "NOT_OPENED",
            "is_active": False,
            "seconds_remaining": 0,
            "is_in_grace": False,
            "is_expired": True,
            "should_display": False,
        })

        exams.append({
            "id": exam.id,
            "institute_id": eff_inst_id,
            "institute_name": i_name,
            "institute_code": i_code,
            "branch_id": exam.branch_id,
            "branch_name": b_name,
            "branch_code": b_code,
            "branch_city": b_city,
            "title": exam.title,
            "subject": exam.subject,
            "total_marks": exam.total_marks,
            "question_paper_path": exam.question_paper_path,
            "answer_key_path": exam.answer_key_path,
            "current_rubric_version_id": exam.current_rubric_version_id,
            "lifecycle_status": derive_effective_lifecycle(
                raw_lifecycle=exam.lifecycle_status,
                is_published=bool(exam.is_published == 1 or exam.status == "PUBLISHED"),
                window_is_open=bool(window_status.get("is_active")),
                has_closed_window=bool(window_status.get("has_window") and not window_status.get("is_active")),
            ),
            "is_published": exam.is_published,
            "published_at": exam.published_at,
            "retention_expires_at": exam.retention_expires_at,
            "is_document_purged": exam.is_document_purged,
            "purged_at": exam.purged_at,
            "created_by": exam.created_by,
            "batch_scope": exam.batch_scope,
            "batch_ids": exam.batch_ids,
            "status": exam.status,
            "created_at": exam.created_at,
            "updated_at": exam.updated_at,
            "exam_date": first_opened_by_exam.get(exam.id) or exam.created_at,
            "is_rubric_approved": is_approved,
            "has_approved_rubric": is_approved,
            "window_status": window_status,
            "scoped_batches": scoped_map.get(exam.id, []),
        })

    return exams


@router.get("/{exam_id}/evaluation-status")
def get_exam_evaluation_status(
    exam_id: str,
    include_submissions: bool = Query(False, description="Whether to include detailed submissions array (staff only)"),
    current_user: Dict[str, Any] = Depends(require_staff),
    db: Session = Depends(get_db)
):
    """
    Lightweight, single-query endpoint for real-time evaluation polling.
    Returns exam status and aggregated counts in one fast DB call (<5ms).
    Restricted to authorized academic staff (ROOT_ADMIN, INSTITUTE_DIRECTOR, BRANCH_MANAGER, TEACHER).
    """
    exam = db.scalar(select(Exam).where(Exam.id == exam_id))
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")

    # Enforce strict tenancy boundaries
    user_role = current_user.get("role")
    if user_role == "BRANCH_MANAGER":
        if exam.branch_id != current_user.get("branch_id") or (current_user.get("institute_id") and exam.institute_id != current_user.get("institute_id")):
            raise HTTPException(status_code=403, detail="Forbidden: Exam belongs to another branch/institute.")
    elif user_role in ("INSTITUTE_DIRECTOR", "TEACHER"):
        if current_user.get("institute_id") and exam.institute_id != current_user.get("institute_id"):
            raise HTTPException(status_code=403, detail="Forbidden: Exam belongs to another institute.")

    counts = {"QUEUED": 0, "PROCESSING": 0, "COMPLETED": 0, "NEEDS_REVIEW": 0, "FAILED": 0, "PAUSED_QUOTA": 0}
    submissions_list = []
    if include_submissions:
        subs = db.execute(
            select(
                Submission.id,
                Submission.roll_number,
                Submission.student_name,
                Submission.status,
                Submission.total_awarded_marks,
                Submission.max_marks,
                Submission.percentage,
                Submission.error_message,
                Submission.retry_count,
                Submission.updated_at,
            )
            .where(Submission.exam_id == exam_id, Submission.submission_status == "SUBMITTED")
            .order_by(Submission.roll_number.asc(), Submission.created_at.asc())
        ).all()
        for s in subs:
            st = s.status or "QUEUED"
            counts[st] = counts.get(st, 0) + 1
            submissions_list.append({
                "id": s.id,
                "roll_number": s.roll_number,
                "student_name": s.student_name,
                "status": s.status,
                "total_awarded_marks": s.total_awarded_marks,
                "max_marks": s.max_marks,
                "percentage": s.percentage,
                "error_message": s.error_message,
                "retry_count": s.retry_count,
                "updated_at": s.updated_at,
            })
        total = len(subs)
    else:
        status_rows = db.execute(
            select(Submission.status, func.count(Submission.id))
            .where(Submission.exam_id == exam_id, Submission.submission_status == "SUBMITTED")
            .group_by(Submission.status)
        ).all()
        total = 0
        for raw_st, cnt in status_rows:
            st = raw_st or "QUEUED"
            counts[st] = counts.get(st, 0) + int(cnt or 0)
            total += int(cnt or 0)

    finished = counts["COMPLETED"] + counts["NEEDS_REVIEW"] + counts["FAILED"]
    active = counts["QUEUED"] + counts["PROCESSING"]
    progress_pct = round((finished / total * 100), 1) if total > 0 else 0.0

    batch_run = db.scalar(
        select(VertexBatchRun)
        .where(VertexBatchRun.exam_id == exam_id)
        .order_by(VertexBatchRun.created_at.desc())
        .limit(1)
    )
    vertex_batch = None
    if batch_run:
        vertex_batch = {
            "id": batch_run.id,
            "status": batch_run.status,
            "provider_job_name": batch_run.provider_job_name,
            "model_name": batch_run.model_name,
            "submitted_at": batch_run.submitted_at,
            "completed_at": batch_run.completed_at,
            "last_error": batch_run.last_error,
        }

    return {
        "exam_id": exam.id,
        "title": exam.title,
        "status": exam.status,
        "lifecycle_status": exam.lifecycle_status or exam.status,
        "is_active": active > 0,
        "summary": {
            "total": total,
            "queued": counts["QUEUED"],
            "processing": counts["PROCESSING"],
            "completed": counts["COMPLETED"],
            "needs_review": counts["NEEDS_REVIEW"],
            "failed": counts["FAILED"],
            "paused_quota": counts["PAUSED_QUOTA"],
            "finished": finished,
            "progress_percent": progress_pct,
        },
        "submissions": submissions_list,
        "vertex_batch": vertex_batch,
    }


@router.get("/{exam_id}")
def get_exam(
    exam_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    exam = exam_service.get_exam(exam_id)
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")

    user_role = current_user.get("role")
    if user_role == "STUDENT":
        u_inst = current_user.get("institute_id")
        u_branch = current_user.get("branch_id")
        if u_inst and exam.get("institute_id") and exam.get("institute_id") != u_inst:
            raise HTTPException(status_code=403, detail="Forbidden: Exam belongs to another institute.")
        if u_branch and exam.get("branch_id") and exam.get("branch_id") != u_branch:
            raise HTTPException(status_code=403, detail="Forbidden: Exam belongs to another branch.")
        if not exam.get("is_published"):
            exam["answer_key_path"] = None
            exam["rubric_version"] = None
    else:
        verify_staff_exam_scope(
            current_user,
            exam.get("institute_id"),
            exam.get("branch_id"),
            exam_id=exam_id,
            allow_sample_read=True,
        )

    # Attach latest window status & earliest conducted date in short closed session
    with get_session() as db:
        window = db.scalar(
            select(SubmissionWindow)
            .where(SubmissionWindow.exam_id == exam_id)
            .order_by(SubmissionWindow.created_at.desc())
            .limit(1)
        )
        first_opened_at = db.scalar(
            select(func.min(SubmissionWindow.opened_at))
            .where(SubmissionWindow.exam_id == exam_id)
        )
        win_dict = _window_to_dict(window) if window else None
    win_status = calculate_window_dict(win_dict)
    exam["window_status"] = win_status
    exam["lifecycle_status"] = derive_effective_lifecycle(
        raw_lifecycle=exam.get("lifecycle_status"),
        is_published=bool(exam.get("is_published") == 1 or exam.get("status") == "PUBLISHED"),
        window_is_open=bool(win_status.get("is_active")),
        has_closed_window=bool(win_status.get("has_window") and not win_status.get("is_active")),
    )
    exam["exam_date"] = first_opened_at or exam.get("created_at")

    return exam


@router.post("")
async def create_exam(
    background_tasks: BackgroundTasks,
    title: str = Form(...),
    subject: str = Form(...),
    branch_id: Optional[str] = Form(None),
    batch_scope: Optional[str] = Form("ALL"),
    batch_ids: Optional[str] = Form(None),
    question_paper: Optional[List[UploadFile]] = File(None),
    current_user: Dict[str, Any] = Depends(require_branch_manager),
):
    """
    Create exam (Root Admin, Institute Director, or Branch Manager) with Zero-Hold DB boundaries.
    """
    exam_id = f"exam_{uuid.uuid4().hex[:12]}"
    user_role = current_user.get("role")
    effective_branch = current_user.get("branch_id") if user_role == "BRANCH_MANAGER" else branch_id
    institute_id = None

    with get_session() as db:
        if user_role == "INSTITUTE_DIRECTOR":
            if not effective_branch:
                raise HTTPException(status_code=400, detail="Branch must be selected when creating an examination.")
            br = db.scalar(select(Branch).where(Branch.id == effective_branch))
            if not br or br.institute_id != current_user.get("institute_id"):
                raise HTTPException(status_code=403, detail="Forbidden: Selected branch does not belong to your institute.")
            institute_id = br.institute_id
        elif effective_branch:
            br = db.scalar(select(Branch).where(Branch.id == effective_branch))
            if br:
                institute_id = br.institute_id

    # Process batch scope and batch IDs
    clean_batch_ids = []
    if batch_ids:
        try:
            parsed = json.loads(batch_ids)
            if isinstance(parsed, list):
                clean_batch_ids = [str(b).strip() for b in parsed if str(b).strip()]
            elif isinstance(parsed, str):
                clean_batch_ids = [b.strip() for b in parsed.split(",") if b.strip()]
        except Exception:
            clean_batch_ids = [b.strip() for b in batch_ids.split(",") if b.strip()]

    clean_scope = "SPECIFIC" if (batch_scope and batch_scope.upper() in ["SPECIFIC", "BATCHES"] and clean_batch_ids) else "ALL"
    saved_batch_ids_json = json.dumps(clean_batch_ids) if clean_scope == "SPECIFIC" else None

    qp_path = None
    raw_qp_files = [f for f in (question_paper or []) if f and f.filename]

    if raw_qp_files:
        exam_uploads_dir = settings.UPLOADS_DIR / f"exam_{exam_id}"
        exam_uploads_dir.mkdir(parents=True, exist_ok=True)
        saved_qp_paths = []
        def _save_and_validate_qp(src_file, dest_path):
            with open(dest_path, "wb") as f_out:
                shutil.copyfileobj(src_file, f_out)
            return pdf_service.validate_file(dest_path)

        for idx, qpf in enumerate(raw_qp_files):
            ext = Path(qpf.filename).suffix or ".jpg"
            saved_part = exam_uploads_dir / f"qp_part_{idx+1}{ext}"
            valid, msg = await asyncio.to_thread(_save_and_validate_qp, qpf.file, saved_part)
            if not valid:
                raise HTTPException(status_code=400, detail=f"Question paper ({qpf.filename}) error: {msg}")
            saved_qp_paths.append(saved_part)

        qp_pdf = exam_uploads_dir / "question_paper.pdf"
        qp_path = str(await asyncio.to_thread(pdf_service.files_to_canonical_pdf, saved_qp_paths, qp_pdf))
        storage_key = f"exams/{exam_id}/question_paper.pdf"
        try:
            storage = get_storage_service()
            await asyncio.to_thread(storage.upload_file, qp_pdf, storage_key)
            qp_path = storage_key
        except Exception as e:
            logger.warning(f"Failed to sync QP to storage: {e}")

    now = get_iso_now()
    with get_session() as db:
        from backend.app.services.institute_settings_service import get_institute_settings

        inst_cfg = get_institute_settings(institute_id, db=db)
        initial_eval_mode = inst_cfg.default_evaluation_mode
        if initial_eval_mode == "VERTEX_BATCH" and not vertex_batch_allowed_for_institute(institute_id):
            initial_eval_mode = "REALTIME"
        new_exam = Exam(
            id=exam_id,
            institute_id=institute_id,
            branch_id=effective_branch,
            title=title.strip(),
            subject=subject.strip(),
            total_marks=0.0,
            question_paper_path=qp_path,
            answer_key_path=None,
            lifecycle_status="DRAFT",
            is_published=0,
            status="DRAFT",
            evaluation_mode=initial_eval_mode,
            vertex_batch_model=inst_cfg.default_vertex_batch_model,
            chat_detail_level=inst_cfg.mark_ai_default_detail_level,
            created_by=current_user["sub"],
            batch_scope=clean_scope,
            batch_ids=saved_batch_ids_json,
            created_at=now,
            updated_at=now,
        )
        db.add(new_exam)

        if clean_scope == "SPECIFIC" and clean_batch_ids:
            for b_id in clean_batch_ids:
                eb_id = f"eb_{uuid.uuid4().hex[:12]}"
                db.add(ExamBatch(id=eb_id, exam_id=exam_id, batch_id=b_id, created_at=now))

        db.commit()

    background_tasks.add_task(
        background_dispatch_exam_created,
        exam_id=exam_id,
        title=title.strip(),
        subject=subject.strip(),
        branch_id=effective_branch,
        batch_scope=clean_scope,
        batch_ids=clean_batch_ids if clean_scope == "SPECIFIC" else None,
        creator_id=current_user["sub"],
        creator_role=current_user.get("role", "BRANCH_MANAGER"),
    )

    return exam_service.get_exam(exam_id)


@router.post("/{exam_id}/answer-key")
async def upload_answer_key(
    exam_id: str,
    answer_key: List[UploadFile] = File(...),
    auto_generate_rubric: bool = Form(True),
    current_user: Dict[str, Any] = Depends(require_root_admin),
):
    """
    Root Admin alone uploads answer key (Zero-Hold DB session boundary around PDF/WAN/Gemini I/O).
    When auto_generate_rubric=True (default), triggers draft rubric generation via Gemini immediately.
    When auto_generate_rubric=False, persists the Answer Key PDF and returns so the UI can run
    POST /api/exams/{exam_id}/generate-rubric as a visible two-stage workflow.
    """
    with get_session() as db:
        exam = db.scalar(select(Exam).where(Exam.id == exam_id))
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")
        qp_raw = exam.question_paper_path
        exam_subject = exam.subject or ""

    exam_uploads_dir = settings.UPLOADS_DIR / f"exam_{exam_id}"
    exam_uploads_dir.mkdir(parents=True, exist_ok=True)

    def _save_and_validate_ak(src_file, dest_path):
        with open(dest_path, "wb") as f_out:
            shutil.copyfileobj(src_file, f_out)
        return pdf_service.validate_file(dest_path)

    saved_ak_paths = []
    for idx, akf in enumerate(answer_key):
        ext = Path(akf.filename).suffix or ".jpg"
        saved_part = exam_uploads_dir / f"ak_part_{idx+1}{ext}"
        valid, msg = await asyncio.to_thread(_save_and_validate_ak, akf.file, saved_part)
        if not valid:
            raise HTTPException(status_code=400, detail=f"Answer key error: {msg}")
        saved_ak_paths.append(saved_part)

    ak_pdf = exam_uploads_dir / "answer_key.pdf"
    await asyncio.to_thread(pdf_service.files_to_canonical_pdf, saved_ak_paths, ak_pdf)
    storage_key = f"exams/{exam_id}/answer_key.pdf"
    try:
        storage = get_storage_service()
        await asyncio.to_thread(storage.upload_file, ak_pdf, storage_key)
    except Exception as e:
        logger.warning(f"Failed to sync answer key to storage: {e}")

    now = get_iso_now()
    if not auto_generate_rubric:
        with get_session() as db:
            exam = db.scalar(select(Exam).where(Exam.id == exam_id))
            if not exam:
                raise HTTPException(status_code=404, detail="Exam not found")
            exam.answer_key_path = storage_key
            exam.updated_at = now
            db.commit()
        return {
            "status": "answer_key_uploaded",
            "exam_id": exam_id,
            "answer_key_path": storage_key,
        }

    # Resolve QP locally or download remote QP if present before running Gemini
    qp_path = Path(qp_raw) if qp_raw and Path(qp_raw).exists() else None
    if qp_path is None and qp_raw:
        qp_path = await asyncio.to_thread(_resolve_exam_artifact_pdf, exam_id, "question-paper")
    if qp_path is None:
        qp_path = ak_pdf

    from backend.app.gemini.client import gemini_client
    draft_rubric, _ = await asyncio.to_thread(
        gemini_client.extract_exam_rubric,
        exam_id=exam_id,
        question_paper_path=qp_path,
        answer_key_path=ak_pdf,
        extra_notes=f"Subject: {exam_subject}"
    )

    version_id = f"rub_{uuid.uuid4().hex[:12]}"
    rubric_total = getattr(draft_rubric, "total_marks", getattr(draft_rubric, "total_exam_marks", None))
    if rubric_total is None or rubric_total == 0.0:
        rubric_total = sum(getattr(q, "max_marks", 0.0) for q in getattr(draft_rubric, "questions", [])) or 0.0
    total_marks = float(rubric_total)

    with get_session() as db:
        exam = db.scalar(select(Exam).where(Exam.id == exam_id))
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")

        v_count = db.scalar(select(func.count(RubricVersion.id)).where(RubricVersion.exam_id == exam_id)) or 0
        v_num = v_count + 1

        rubric_row = RubricVersion(
            id=version_id,
            exam_id=exam_id,
            version_num=v_num,
            is_approved=0,
            rubric_data=draft_rubric.model_dump_json(),
            created_at=now,
        )
        db.add(rubric_row)

        exam.answer_key_path = storage_key
        exam.total_marks = total_marks
        exam.current_rubric_version_id = version_id
        # Draft rubric (is_approved=0) must never stamp EVALUATION_READY or clobber live/terminal states
        exam.updated_at = now
        db.commit()

    return {
        "status": "draft_rubric_generated",
        "exam_id": exam_id,
        "rubric_version_id": version_id,
        "is_approved": False,
        "rubric_data": draft_rubric.model_dump(),
    }


@router.post("/{exam_id}/question-paper")
async def upload_question_paper(
    exam_id: str,
    question_paper: List[UploadFile] = File(...),
    current_user: Dict[str, Any] = Depends(require_branch_manager),
):
    """
    Branch Manager or Root Admin uploads or replaces Question Paper post-creation (Zero-Hold).
    """
    with get_session() as db:
        verify_exam_tenancy(exam_id, current_user, db)

    exam_uploads_dir = settings.UPLOADS_DIR / f"exam_{exam_id}"
    exam_uploads_dir.mkdir(parents=True, exist_ok=True)

    def _save_and_validate_qp_part(src_file, dest_path):
        with open(dest_path, "wb") as f_out:
            shutil.copyfileobj(src_file, f_out)
        return pdf_service.validate_file(dest_path)

    saved_qp_paths = []
    for idx, qpf in enumerate(question_paper):
        ext = Path(qpf.filename).suffix or ".jpg"
        saved_part = exam_uploads_dir / f"qp_part_{idx+1}{ext}"
        valid, msg = await asyncio.to_thread(_save_and_validate_qp_part, qpf.file, saved_part)
        if not valid:
            raise HTTPException(status_code=400, detail=f"Question paper error: {msg}")
        saved_qp_paths.append(saved_part)

    qp_pdf = exam_uploads_dir / "question_paper.pdf"
    await asyncio.to_thread(pdf_service.files_to_canonical_pdf, saved_qp_paths, qp_pdf)
    now = get_iso_now()
    storage_key = f"exams/{exam_id}/question_paper.pdf"
    try:
        storage = get_storage_service()
        await asyncio.to_thread(storage.upload_file, qp_pdf, storage_key)
    except Exception as e:
        logger.warning(f"Failed to sync question paper to storage: {e}")

    with get_session() as db:
        exam = db.scalar(select(Exam).where(Exam.id == exam_id))
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")
        exam.question_paper_path = storage_key
        exam.updated_at = now
        db.commit()

    return {
        "status": "question_paper_uploaded",
        "exam_id": exam_id,
        "question_paper_path": storage_key,
    }


_RUBRIC_GENERATION_JOBS: Dict[str, Dict[str, Any]] = {}
_RUBRIC_GENERATION_LOCK = threading.Lock()


def _run_rubric_generation_sync(
    exam_id: str,
    ak_path: Path,
    qp_path: Path,
    exam_subject: str,
) -> Dict[str, Any]:
    from backend.app.gemini.client import gemini_client

    draft_rubric, _ = gemini_client.extract_exam_rubric(
        exam_id=exam_id,
        question_paper_path=qp_path,
        answer_key_path=ak_path,
        extra_notes=f"Subject: {exam_subject}",
    )

    version_id = f"rub_{uuid.uuid4().hex[:12]}"
    now = get_iso_now()
    rubric_total = getattr(draft_rubric, "total_marks", getattr(draft_rubric, "total_exam_marks", None))
    if rubric_total is None or rubric_total == 0.0:
        rubric_total = sum(getattr(q, "max_marks", 0.0) for q in getattr(draft_rubric, "questions", [])) or 0.0
    total_marks = float(rubric_total)

    with get_session() as db:
        exam = db.scalar(select(Exam).where(Exam.id == exam_id))
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")
        v_count = db.scalar(select(func.count(RubricVersion.id)).where(RubricVersion.exam_id == exam_id)) or 0
        v_num = v_count + 1

        rubric_row = RubricVersion(
            id=version_id,
            exam_id=exam_id,
            version_num=v_num,
            is_approved=0,
            rubric_data=draft_rubric.model_dump_json(),
            created_at=now,
        )
        db.add(rubric_row)

        exam.total_marks = total_marks
        exam.current_rubric_version_id = version_id
        # Draft rubric (is_approved=0) must never stamp EVALUATION_READY or clobber live/terminal states
        exam.updated_at = now
        db.commit()

    return {
        "status": "draft_rubric_generated",
        "exam_id": exam_id,
        "rubric_version_id": version_id,
        "is_approved": False,
        "rubric_data": draft_rubric.model_dump(),
    }


def _run_rubric_generation_bg(
    exam_id: str,
    ak_path: Path,
    qp_path: Path,
    exam_subject: str,
) -> None:
    try:
        result = _run_rubric_generation_sync(exam_id, ak_path, qp_path, exam_subject)
        with _RUBRIC_GENERATION_LOCK:
            _RUBRIC_GENERATION_JOBS[exam_id] = {
                "status": "completed",
                "result": result,
                "error": None,
            }
    except Exception as exc:
        logger.exception("Background rubric generation failed for exam %s", exam_id)
        detail = getattr(exc, "detail", None) or str(exc) or "Rubric generation failed"
        with _RUBRIC_GENERATION_LOCK:
            _RUBRIC_GENERATION_JOBS[exam_id] = {
                "status": "failed",
                "result": None,
                "error": detail,
            }


@router.get("/{exam_id}/generate-rubric/status")
def get_rubric_generation_status(
    exam_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
):
    """
    Poll status of asynchronous draft rubric generation so long-running Gemini calls
    do not hit reverse-proxy HTTP timeouts.
    """
    with _RUBRIC_GENERATION_LOCK:
        job = _RUBRIC_GENERATION_JOBS.get(exam_id)
        if job:
            if job["status"] == "completed":
                return {**(job["result"] or {}), "status": "completed"}
            if job["status"] == "failed":
                return {"status": "failed", "detail": job["error"] or "Rubric generation failed"}
            return {"status": "running", "exam_id": exam_id}

    with get_session() as db:
        exam = db.scalar(select(Exam).where(Exam.id == exam_id))
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")
        if exam.current_rubric_version_id:
            return {
                "status": "completed",
                "exam_id": exam_id,
                "rubric_version_id": exam.current_rubric_version_id,
            }
    return {"status": "idle", "exam_id": exam_id}


@router.post("/{exam_id}/generate-rubric")
def generate_rubric(
    exam_id: str,
    async_mode: bool = Query(False),
    current_user: Dict[str, Any] = Depends(require_root_admin),
):
    """
    Root Admin triggers draft rubric generation via Gemini Multimodal AI (Zero-Hold).
    When async_mode=True, returns immediately and runs generation in a background thread
    so reverse-proxy HTTP timeouts cannot cause false Network Error toasts.
    """
    with get_session() as db:
        exam = db.scalar(select(Exam).where(Exam.id == exam_id))
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")
        ak_raw = exam.answer_key_path
        qp_raw = exam.question_paper_path
        exam_subject = exam.subject or ""
        if not ak_raw:
            raise HTTPException(status_code=400, detail="Cannot generate rubric: Answer Key has not been uploaded yet.")

    storage = get_storage_service()
    ak_path = None
    if Path(ak_raw).exists() and Path(ak_raw).is_file():
        ak_path = Path(ak_raw)
    else:
        for k in [ak_raw, f"exams/{exam_id}/answer_key.pdf", f"exam_{exam_id}/answer_key.pdf"]:
            try:
                if storage.file_exists(k):
                    ak_path = storage.get_local_path_or_download(k)
                    break
            except Exception:
                continue

    if not ak_path or not ak_path.exists():
        raise HTTPException(status_code=400, detail="Cannot generate rubric: Answer Key could not be accessed.")

    qp_path = ak_path
    if qp_raw:
        if Path(qp_raw).exists() and Path(qp_raw).is_file():
            qp_path = Path(qp_raw)
        else:
            for k in [qp_raw, f"exams/{exam_id}/question_paper.pdf", f"exam_{exam_id}/question_paper.pdf"]:
                try:
                    if storage.file_exists(k):
                        qp_path = storage.get_local_path_or_download(k)
                        break
                except Exception:
                    continue

    if async_mode:
        with _RUBRIC_GENERATION_LOCK:
            existing = _RUBRIC_GENERATION_JOBS.get(exam_id)
            if existing and existing.get("status") == "running":
                return {"status": "generating", "exam_id": exam_id}
            _RUBRIC_GENERATION_JOBS[exam_id] = {
                "status": "running",
                "result": None,
                "error": None,
            }
        worker = threading.Thread(
            target=_run_rubric_generation_bg,
            args=(exam_id, ak_path, qp_path, exam_subject),
            daemon=True,
        )
        worker.start()
        return {"status": "generating", "exam_id": exam_id}

    return _run_rubric_generation_sync(exam_id, ak_path, qp_path, exam_subject)


@router.post("/{exam_id}/rubric/approve")
def approve_rubric(
    exam_id: str,
    req: RubricApproveRequest,
    current_user: Dict[str, Any] = Depends(require_root_admin),
):
    """
    Root Admin locks the examination rubric version.
    Creates an immutable approved rubric record.
    """
    with get_session() as db:
        exam = db.scalar(select(Exam).where(Exam.id == exam_id))
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")

        now = get_iso_now()
        version_id = f"rub_{uuid.uuid4().hex[:12]}"

        v_count = db.scalar(select(func.count(RubricVersion.id)).where(RubricVersion.exam_id == exam_id)) or 0
        v_num = v_count + 1

        rubric_row = RubricVersion(
            id=version_id,
            exam_id=exam_id,
            version_num=v_num,
            is_approved=1,
            approved_by=current_user["sub"],
            approved_at=now,
            rubric_data=req.rubric_data.model_dump_json(),
            created_at=now,
        )
        db.add(rubric_row)

        exam.current_rubric_version_id = version_id
        exam.total_marks = req.rubric_data.total_exam_marks
        if (exam.lifecycle_status or "").upper() not in (
            "SUBMISSION_OPEN",
            "EVALUATING",
            "EVALUATED",
            "PUBLISHED",
            "ARCHIVED",
        ):
            exam.status = "RUBRIC_APPROVED"
            exam.lifecycle_status = "EVALUATION_READY"
        exam.updated_at = now
        exam_branch = exam.branch_id

        audit = AuditLog(
            id=f"aud_{uuid.uuid4().hex[:12]}",
            user_id=current_user["sub"],
            action="APPROVE_RUBRIC",
            resource_type="EXAM",
            resource_id=exam_id,
            details_json=json.dumps({"version_num": v_num, "total_marks": req.rubric_data.total_exam_marks}),
            created_at=now,
        )
        db.add(audit)
        db.commit()

    PortalStateEpochManager.bump_branch(exam_branch)
    # Stage 1 question-to-topic grounding: 1 batch embed + 1 micro-LLM call per exam (non-blocking)
    try:
        def _bg_tag_topics(target_exam_id: str) -> None:
            try:
                from backend.app.services.topic_tagging_service import tag_exam_questions
                with get_session() as bg_db:
                    tag_exam_questions(bg_db, target_exam_id)
                    bg_db.commit()
            except Exception as exc:
                logger.warning("Background topic tagging failed for %s: %s", target_exam_id, exc)

        threading.Thread(
            target=_bg_tag_topics,
            args=(exam_id,),
            daemon=True,
            name=f"topic-tag-{exam_id[:8]}",
        ).start()
    except Exception as exc:
        logger.warning("Failed to spawn topic tagging thread for %s: %s", exam_id, exc)
    return exam_service.get_exam(exam_id)


@router.post("/{exam_id}/start-evaluation")
def start_evaluation(
    exam_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db)
):
    """
    Root Admin alone triggers evaluation queue.
    Strictly verifies all 4 invariants:
    1. Submission window is closed.
    2. Answer key is uploaded.
    3. Rubric is approved.
    4. Explicit Root Admin action.
    """
    exam = db.scalar(select(Exam).where(Exam.id == exam_id))
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")

    evaluation_mode = exam.evaluation_mode or "REALTIME"
    if evaluation_mode not in {"REALTIME", "VERTEX_BATCH"}:
        raise HTTPException(status_code=409, detail="Exam has an unsupported evaluation mode.")
    if evaluation_mode == "VERTEX_BATCH":
        _assert_vertex_batch_allowed(db, exam)

    # 1. Window closed check
    window = db.scalar(
        select(SubmissionWindow)
        .where(SubmissionWindow.exam_id == exam_id)
        .order_by(SubmissionWindow.created_at.desc())
        .limit(1)
    )
    now = datetime.now(timezone.utc)
    if window and window.status == "OPEN":
        grace_deadline = datetime.fromisoformat(window.grace_deadline_at.replace("Z", "+00:00"))
        if now <= grace_deadline:
            raise HTTPException(
                status_code=400,
                detail="Cannot start evaluation: submission window is still active."
            )

    # 2. Answer key check
    if not exam.answer_key_path:
        raise HTTPException(status_code=400, detail="Cannot start evaluation: answer key has not been uploaded.")

    # 3. Approved rubric check
    rubric = None
    if exam.current_rubric_version_id:
        rubric = db.scalar(
            select(RubricVersion)
            .where(RubricVersion.id == exam.current_rubric_version_id, RubricVersion.is_approved == 1)
        )
    if not rubric:
        raise HTTPException(status_code=400, detail="Cannot start evaluation: no approved rubric exists for this exam.")

    # 4. Enqueue all active submissions (including previously failed ones)
    subs_to_grade = db.scalars(
        select(Submission)
        .where(
            Submission.exam_id == exam_id,
            Submission.submission_status == "SUBMITTED",
            Submission.status.in_(["UPLOADED", "AWAITING_KEY", "AWAITING_RUBRIC", "QUEUED", "PAUSED_QUOTA", "FAILED"])
        )
        .order_by(Submission.roll_number.asc(), Submission.created_at.asc())
    ).all()

    _release_expired_unknown_batch_runs(db, exam_id)
    unknown_batch_submission_ids = set()
    for batch_run in db.scalars(
        select(VertexBatchRun).where(
            VertexBatchRun.exam_id == exam_id,
            VertexBatchRun.status == "SUBMISSION_UNKNOWN",
        )
    ).all():
        try:
            unknown_batch_submission_ids.update(
                json.loads(batch_run.request_keys_json).values()
            )
        except (json.JSONDecodeError, AttributeError, TypeError):
            raise HTTPException(
                status_code=409,
                detail=(
                    "A Vertex Batch submission has an unreadable persisted mapping. "
                    "Resolve it before retrying evaluation."
                ),
            )
    blocked_unknown_ids = {
        sub.id for sub in subs_to_grade if sub.id in unknown_batch_submission_ids
    }
    if blocked_unknown_ids:
        raise HTTPException(
            status_code=409,
            detail=(
                f"{len(blocked_unknown_ids)} submission(s) have an unknown Vertex Batch "
                "submission outcome. Reconcile the provider job before retrying to avoid duplicate grading."
            ),
        )

    # Avoid duplicate queue rows if submission is already QUEUED or PROCESSING
    active_q_sub_ids = set(
        db.scalars(
            select(EvaluationQueue.submission_id).where(
                EvaluationQueue.exam_id == exam_id,
                EvaluationQueue.status.in_(["QUEUED", "PROCESSING"]),
            )
        ).all()
    )

    from backend.app.services.institute_settings_service import get_institute_settings

    now_iso = get_iso_now()
    inst_cfg = get_institute_settings(_effective_exam_institute_id(db, exam), db=db)
    vertex_batch_model = (
        (exam.vertex_batch_model or inst_cfg.default_vertex_batch_model or settings.VERTEX_BATCH_MODEL)
        if evaluation_mode == "VERTEX_BATCH"
        else None
    )
    enqueued_count = 0
    for sub in subs_to_grade:
        if sub.id not in active_q_sub_ids:
            queue_id = f"q_{uuid.uuid4().hex[:12]}"
            db.add(EvaluationQueue(
                id=queue_id,
                submission_id=sub.id,
                exam_id=exam_id,
                priority=100,
                status="QUEUED",
                evaluation_mode=evaluation_mode,
                vertex_batch_model=vertex_batch_model,
                created_at=now_iso,
                updated_at=now_iso,
            ))
        sub.status = "QUEUED"
        sub.error_message = None
        sub.retry_count = 0
        sub.updated_at = now_iso
        enqueued_count += 1

    if enqueued_count > 0:
        exam.lifecycle_status = "EVALUATING"
        exam.status = "EVALUATING"
        exam.updated_at = now_iso

    audit = AuditLog(
        id=f"aud_{uuid.uuid4().hex[:12]}",
        user_id=current_user["sub"],
        action="START_EVALUATION",
        resource_type="EXAM",
        resource_id=exam_id,
        details_json=json.dumps({
            "enqueued_papers": enqueued_count,
            "evaluation_mode": evaluation_mode,
            "vertex_batch_model": vertex_batch_model,
        }),
        created_at=now_iso,
    )
    db.add(audit)
    from backend.app.services import analytics_service
    analytics_service.invalidate_exam_snapshot(db, exam_id)
    db.commit()

    PortalStateEpochManager.bump_branch(exam.branch_id)

    # Wake up the evaluation worker on-demand only when jobs were actually queued
    if enqueued_count > 0 or active_q_sub_ids:
        if evaluation_mode == "VERTEX_BATCH":
            from backend.app.worker.vertex_batch_worker import vertex_batch_worker
            vertex_batch_worker.wake_up()
        else:
            from backend.app.worker.queue_worker import queue_worker
            queue_worker.wake_up()

    return {
        "status": "evaluation_started" if enqueued_count > 0 else "no_pending_submissions",
        "exam_id": exam_id,
        "enqueued_papers": enqueued_count,
        "evaluation_mode": evaluation_mode,
        "vertex_batch_model": vertex_batch_model,
    }


@router.post("/{exam_id}/reevaluate")
def reevaluate_submissions(
    exam_id: str,
    req: ReevaluateSubmissionsRequest,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    """
    Root Admin triggers re-evaluation of single, selected, stale-rubric, or all papers
    using any supported evaluation mode (Gemini Free Pool, Qwen AI Gateway, or Vertex Batch).
    Previously published papers are unpublished and forced into NEEDS_REVIEW until manually
    verified and republished, and students receive a before/after marks notification on republish.
    """
    exam = db.scalar(select(Exam).where(Exam.id == exam_id))
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")

    from backend.app.services.institute_settings_service import get_institute_settings

    evaluation_mode = req.evaluation_mode
    realtime_engine = req.realtime_engine or REALTIME_ENGINE_GEMINI_POOL
    inst_cfg = get_institute_settings(_effective_exam_institute_id(db, exam), db=db)
    vertex_batch_model = (
        (
            req.vertex_batch_model
            or exam.vertex_batch_model
            or inst_cfg.default_vertex_batch_model
            or settings.VERTEX_BATCH_MODEL
        )
        if evaluation_mode == "VERTEX_BATCH"
        else None
    )
    if evaluation_mode == "VERTEX_BATCH":
        _assert_vertex_batch_allowed(db, exam)
    elif realtime_engine == REALTIME_ENGINE_AI_GATEWAY and not settings.is_ai_gateway_configured:
        raise HTTPException(
            status_code=503,
            detail="The AI Gateway engine is not configured on this server.",
        )

    # 1. Submission window closed check
    window = db.scalar(
        select(SubmissionWindow)
        .where(SubmissionWindow.exam_id == exam_id)
        .order_by(SubmissionWindow.created_at.desc())
        .limit(1)
    )
    now = datetime.now(timezone.utc)
    if window and window.status == "OPEN":
        grace_deadline = datetime.fromisoformat(window.grace_deadline_at.replace("Z", "+00:00"))
        if now <= grace_deadline:
            raise HTTPException(
                status_code=400,
                detail="Cannot start re-evaluation: submission window is still active.",
            )

    # 2. Answer key check
    if not exam.answer_key_path:
        raise HTTPException(status_code=400, detail="Cannot start re-evaluation: answer key has not been uploaded.")

    # 3. Approved rubric check
    rubric = None
    if exam.current_rubric_version_id:
        rubric = db.scalar(
            select(RubricVersion)
            .where(RubricVersion.id == exam.current_rubric_version_id, RubricVersion.is_approved == 1)
        )
    if not rubric:
        raise HTTPException(status_code=400, detail="Cannot start re-evaluation: no approved rubric exists for this exam.")

    # 4. Resolve targeted submissions
    stmt = (
        select(Submission)
        .where(
            Submission.exam_id == exam_id,
            Submission.submission_status == "SUBMITTED",
        )
        .order_by(Submission.roll_number.asc(), Submission.created_at.asc())
    )
    if req.scope == "selected":
        clean_ids = [sid for sid in (req.submission_ids or []) if sid]
        if not clean_ids:
            raise HTTPException(status_code=400, detail="Select at least one submission to re-evaluate.")
        stmt = stmt.where(Submission.id.in_(clean_ids))
    elif req.scope == "stale_rubric":
        stmt = stmt.where(
            Submission.graded_rubric_version_id.isnot(None),
            Submission.graded_rubric_version_id != rubric.id,
        )

    subs_to_grade = db.scalars(stmt).all()
    if not subs_to_grade:
        return {
            "status": "no_matching_submissions",
            "exam_id": exam_id,
            "enqueued_papers": 0,
            "evaluation_mode": evaluation_mode,
            "realtime_engine": realtime_engine if evaluation_mode == "REALTIME" else None,
            "vertex_batch_model": vertex_batch_model,
        }

    in_flight = [s for s in subs_to_grade if s.status in ("QUEUED", "PROCESSING")]
    if in_flight:
        raise HTTPException(
            status_code=409,
            detail=f"{len(in_flight)} selected submission(s) are already queued or processing.",
        )

    _release_expired_unknown_batch_runs(db, exam_id)
    unknown_batch_submission_ids = set()
    for batch_run in db.scalars(
        select(VertexBatchRun).where(
            VertexBatchRun.exam_id == exam_id,
            VertexBatchRun.status == "SUBMISSION_UNKNOWN",
        )
    ).all():
        try:
            unknown_batch_submission_ids.update(
                json.loads(batch_run.request_keys_json).values()
            )
        except (json.JSONDecodeError, AttributeError, TypeError):
            raise HTTPException(
                status_code=409,
                detail="A Vertex Batch submission has an unreadable persisted mapping. Resolve it before retrying.",
            )
    blocked_unknown_ids = {s.id for s in subs_to_grade if s.id in unknown_batch_submission_ids}
    if blocked_unknown_ids:
        raise HTTPException(
            status_code=409,
            detail=f"{len(blocked_unknown_ids)} submission(s) have an unknown Vertex Batch outcome. Reconcile before retrying.",
        )

    existing_queues = {
        q.submission_id: q
        for q in db.scalars(
            select(EvaluationQueue).where(
                EvaluationQueue.submission_id.in_([s.id for s in subs_to_grade])
            )
        ).all()
    }

    now_iso = get_iso_now()
    enqueued_count = 0
    had_published = False
    preserve_int = 1 if req.preserve_manual_overrides else 0

    for sub in subs_to_grade:
        was_published = sub.publication_status == "PUBLISHED"
        if was_published:
            had_published = True
            # Snapshot previously published marks only if not already snapshotted from an un-republished run
            if not sub.needs_republish_notification:
                sub.previous_published_marks = sub.total_awarded_marks
                sub.previous_published_max_marks = sub.max_marks
                sub.needs_republish_notification = 1
            sub.publication_status = "UNPUBLISHED"

        force_review_int = 1 if (was_published or bool(sub.needs_republish_notification)) else 0
        q_row = existing_queues.get(sub.id)
        if q_row:
            q_row.status = "QUEUED"
            q_row.attempt_count = 0
            q_row.claimed_by_worker = None
            q_row.claimed_at = None
            q_row.last_error = None
            q_row.evaluation_mode = evaluation_mode
            q_row.realtime_engine = realtime_engine if evaluation_mode == "REALTIME" else None
            q_row.vertex_batch_model = vertex_batch_model
            q_row.preserve_manual_overrides = preserve_int
            q_row.force_needs_review = force_review_int
            q_row.updated_at = now_iso
        else:
            db.add(EvaluationQueue(
                id=f"q_{uuid.uuid4().hex[:12]}",
                submission_id=sub.id,
                exam_id=exam_id,
                priority=100,
                status="QUEUED",
                evaluation_mode=evaluation_mode,
                realtime_engine=realtime_engine if evaluation_mode == "REALTIME" else None,
                vertex_batch_model=vertex_batch_model,
                preserve_manual_overrides=preserve_int,
                force_needs_review=force_review_int,
                created_at=now_iso,
                updated_at=now_iso,
            ))

        sub.status = "QUEUED"
        sub.error_message = None
        sub.retry_count = 0
        sub.updated_at = now_iso
        enqueued_count += 1

    if enqueued_count > 0:
        if had_published:
            exam.is_published = 0
        exam.lifecycle_status = "EVALUATING"
        exam.status = "EVALUATING"
        exam.evaluation_mode = evaluation_mode
        if evaluation_mode == "REALTIME":
            exam.realtime_engine = realtime_engine
        elif evaluation_mode == "VERTEX_BATCH" and vertex_batch_model:
            exam.vertex_batch_model = vertex_batch_model
        exam.updated_at = now_iso

    db.add(AuditLog(
        id=f"aud_{uuid.uuid4().hex[:12]}",
        user_id=current_user["sub"],
        action="REEVALUATE_SUBMISSIONS",
        resource_type="EXAM",
        resource_id=exam_id,
        details_json=json.dumps({
            "scope": req.scope,
            "enqueued_papers": enqueued_count,
            "evaluation_mode": evaluation_mode,
            "realtime_engine": realtime_engine if evaluation_mode == "REALTIME" else None,
            "vertex_batch_model": vertex_batch_model,
            "preserve_manual_overrides": req.preserve_manual_overrides,
            "had_published_papers": had_published,
        }),
        created_at=now_iso,
    ))
    from backend.app.services import analytics_service
    analytics_service.invalidate_exam_snapshot(db, exam_id)
    db.commit()

    PortalStateEpochManager.bump_branch(exam.branch_id)

    if enqueued_count > 0:
        if evaluation_mode == "VERTEX_BATCH":
            from backend.app.worker.vertex_batch_worker import vertex_batch_worker
            vertex_batch_worker.wake_up()
        else:
            from backend.app.worker.queue_worker import queue_worker
            queue_worker.wake_up()

    return {
        "status": "reevaluation_started",
        "exam_id": exam_id,
        "enqueued_papers": enqueued_count,
        "evaluation_mode": evaluation_mode,
        "realtime_engine": realtime_engine if evaluation_mode == "REALTIME" else None,
        "vertex_batch_model": vertex_batch_model,
        "had_published_papers": had_published,
    }


@router.patch("/{exam_id}/evaluation-mode")
def update_evaluation_mode(
    exam_id: str,
    req: EvaluationModeUpdateRequest,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    exam = db.scalar(select(Exam).where(Exam.id == exam_id))
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")

    requested_mode = req.evaluation_mode
    current_mode = exam.evaluation_mode or "REALTIME"
    if requested_mode == current_mode:
        return {"exam_id": exam_id, "evaluation_mode": current_mode}

    if bool(exam.is_published) or exam.status == "EVALUATING" or exam.lifecycle_status == "EVALUATING":
        raise HTTPException(
            status_code=409,
            detail="Evaluation mode cannot be changed while evaluation is active or after results are published.",
        )

    active_states = ("QUEUED", "PROCESSING", "PAUSED_QUOTA")
    active_submission_id = db.scalar(
        select(Submission.id)
        .where(
            Submission.exam_id == exam_id,
            Submission.status.in_(active_states),
        )
        .limit(1)
    )
    active_queue_id = db.scalar(
        select(EvaluationQueue.id)
        .where(
            EvaluationQueue.exam_id == exam_id,
            EvaluationQueue.status.in_(active_states),
        )
        .limit(1)
    )
    active_batch_run_id = db.scalar(
        select(VertexBatchRun.id)
        .where(
            VertexBatchRun.exam_id == exam_id,
            VertexBatchRun.status.in_(
                (
                    "STAGING",
                    "SUBMITTED",
                    "JOB_STATE_QUEUED",
                    "JOB_STATE_PENDING",
                    "JOB_STATE_RUNNING",
                    "JOB_STATE_PAUSED",
                    "JOB_STATE_CANCELLING",
                    "RECONCILING",
                    "SUBMISSION_UNKNOWN",
                )
            ),
        )
        .limit(1)
    )
    if active_submission_id or active_queue_id or active_batch_run_id:
        raise HTTPException(
            status_code=409,
            detail="Evaluation mode cannot be changed while this exam has active evaluation work.",
        )

    if requested_mode == "VERTEX_BATCH":
        _assert_vertex_batch_allowed(db, exam)

    now_iso = get_iso_now()
    exam.evaluation_mode = requested_mode
    exam.updated_at = now_iso
    db.add(AuditLog(
        id=f"aud_{uuid.uuid4().hex[:12]}",
        user_id=current_user["sub"],
        action="UPDATE_EVALUATION_MODE",
        resource_type="EXAM",
        resource_id=exam_id,
        details_json=json.dumps({
            "previous_mode": current_mode,
            "evaluation_mode": requested_mode,
        }),
        created_at=now_iso,
    ))
    db.commit()
    PortalStateEpochManager.bump_branch(exam.branch_id)

    return {"exam_id": exam_id, "evaluation_mode": requested_mode}


@router.patch("/{exam_id}/realtime-engine")
def update_realtime_engine(
    exam_id: str,
    req: RealtimeEngineUpdateRequest,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    """Switch an exam between the multi-key Gemini free pool and the AI Gateway (Qwen)."""
    exam = db.scalar(select(Exam).where(Exam.id == exam_id))
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")

    requested_engine = req.realtime_engine
    current_engine = exam.realtime_engine or REALTIME_ENGINE_GEMINI_POOL
    if requested_engine == current_engine:
        return {"exam_id": exam_id, "realtime_engine": current_engine}

    if (exam.evaluation_mode or "REALTIME") != "REALTIME":
        raise HTTPException(
            status_code=409,
            detail="The realtime engine only applies to exams using realtime evaluation.",
        )

    if bool(exam.is_published) or exam.status == "EVALUATING" or exam.lifecycle_status == "EVALUATING":
        raise HTTPException(
            status_code=409,
            detail="The realtime engine cannot be changed while evaluation is active or after results are published.",
        )

    active_states = ("QUEUED", "PROCESSING", "PAUSED_QUOTA")
    active_submission_id = db.scalar(
        select(Submission.id)
        .where(
            Submission.exam_id == exam_id,
            Submission.status.in_(active_states),
        )
        .limit(1)
    )
    active_queue_id = db.scalar(
        select(EvaluationQueue.id)
        .where(
            EvaluationQueue.exam_id == exam_id,
            EvaluationQueue.status.in_(active_states),
        )
        .limit(1)
    )
    if active_submission_id or active_queue_id:
        raise HTTPException(
            status_code=409,
            detail="The realtime engine cannot be changed while this exam has active evaluation work.",
        )

    if requested_engine == REALTIME_ENGINE_AI_GATEWAY and not settings.is_ai_gateway_configured:
        raise HTTPException(
            status_code=503,
            detail="The AI Gateway engine is not configured on this server.",
        )

    now_iso = get_iso_now()
    exam.realtime_engine = requested_engine
    exam.updated_at = now_iso
    db.add(AuditLog(
        id=f"aud_{uuid.uuid4().hex[:12]}",
        user_id=current_user["sub"],
        action="UPDATE_REALTIME_ENGINE",
        resource_type="EXAM",
        resource_id=exam_id,
        details_json=json.dumps({
            "previous_engine": current_engine,
            "realtime_engine": requested_engine,
            "model": settings.AI_GATEWAY_MODEL if requested_engine == REALTIME_ENGINE_AI_GATEWAY else settings.GEMINI_MODEL,
        }),
        created_at=now_iso,
    ))
    db.commit()
    PortalStateEpochManager.bump_branch(exam.branch_id)

    return {"exam_id": exam_id, "realtime_engine": requested_engine}


@router.patch("/{exam_id}/vertex-batch-model")
def update_vertex_batch_model(
    exam_id: str,
    req: VertexBatchModelUpdateRequest,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    """Switch an exam's Vertex Batch model between gemini-3.8-flash and gemini-3-flash-preview."""
    exam = db.scalar(select(Exam).where(Exam.id == exam_id))
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")

    from backend.app.services.institute_settings_service import get_institute_settings

    requested_model = req.vertex_batch_model
    inst_cfg = get_institute_settings(_effective_exam_institute_id(db, exam), db=db)
    current_model = (
        exam.vertex_batch_model
        or inst_cfg.default_vertex_batch_model
        or settings.VERTEX_BATCH_MODEL
    )
    if requested_model == current_model:
        return {"exam_id": exam_id, "vertex_batch_model": current_model}

    if (exam.evaluation_mode or "REALTIME") != "VERTEX_BATCH":
        raise HTTPException(
            status_code=409,
            detail="The Vertex Batch model only applies to exams using Vertex Batch evaluation.",
        )

    if bool(exam.is_published) or exam.status == "EVALUATING" or exam.lifecycle_status == "EVALUATING":
        raise HTTPException(
            status_code=409,
            detail="The Vertex Batch model cannot be changed while evaluation is active or after results are published.",
        )

    active_states = ("QUEUED", "PROCESSING", "PAUSED_QUOTA")
    active_submission_id = db.scalar(
        select(Submission.id)
        .where(
            Submission.exam_id == exam_id,
            Submission.status.in_(active_states),
        )
        .limit(1)
    )
    active_queue_id = db.scalar(
        select(EvaluationQueue.id)
        .where(
            EvaluationQueue.exam_id == exam_id,
            EvaluationQueue.status.in_(active_states),
        )
        .limit(1)
    )
    active_batch_run_id = db.scalar(
        select(VertexBatchRun.id)
        .where(
            VertexBatchRun.exam_id == exam_id,
            VertexBatchRun.status.in_(
                (
                    "STAGING",
                    "SUBMITTING",
                    "SUBMITTED",
                    "JOB_STATE_QUEUED",
                    "JOB_STATE_PENDING",
                    "JOB_STATE_RUNNING",
                    "JOB_STATE_PAUSED",
                    "JOB_STATE_CANCELLING",
                    "CANCELLING",
                    "RECONCILING",
                    "SUBMISSION_UNKNOWN",
                )
            ),
        )
        .limit(1)
    )
    if active_submission_id or active_queue_id or active_batch_run_id:
        raise HTTPException(
            status_code=409,
            detail="The Vertex Batch model cannot be changed while this exam has active evaluation work.",
        )

    _assert_vertex_batch_allowed(db, exam)

    now_iso = get_iso_now()
    exam.vertex_batch_model = requested_model
    exam.updated_at = now_iso
    db.add(AuditLog(
        id=f"aud_{uuid.uuid4().hex[:12]}",
        user_id=current_user["sub"],
        action="UPDATE_VERTEX_BATCH_MODEL",
        resource_type="EXAM",
        resource_id=exam_id,
        details_json=json.dumps({
            "previous_model": current_model,
            "vertex_batch_model": requested_model,
        }),
        created_at=now_iso,
    ))
    db.commit()
    PortalStateEpochManager.bump_branch(exam.branch_id)

    return {"exam_id": exam_id, "vertex_batch_model": requested_model}


@router.post("/{exam_id}/vertex-batch/release-unknown")
def release_unknown_vertex_batch_run(
    exam_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    """Mark stuck SUBMISSION_UNKNOWN runs as FAILED so evaluation can be retried."""
    exam = db.scalar(select(Exam).where(Exam.id == exam_id))
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")

    now_iso = get_iso_now()
    unknown_runs = db.scalars(
        select(VertexBatchRun).where(
            VertexBatchRun.exam_id == exam_id,
            VertexBatchRun.status == "SUBMISSION_UNKNOWN",
        )
    ).all()
    if not unknown_runs:
        raise HTTPException(status_code=404, detail="No unknown Vertex Batch runs for this exam.")

    released = 0
    for batch_run in unknown_runs:
        batch_run.status = "FAILED"
        batch_run.last_error = (
            (batch_run.last_error or "Vertex Batch submission outcome was unknown.")
            + " Released by Root Admin for retry."
        )[:1000]
        batch_run.updated_at = now_iso
        released += 1

    db.add(AuditLog(
        id=f"aud_{uuid.uuid4().hex[:12]}",
        user_id=current_user["sub"],
        action="RELEASE_UNKNOWN_VERTEX_BATCH",
        resource_type="EXAM",
        resource_id=exam_id,
        details_json=json.dumps({"released_runs": released}),
        created_at=now_iso,
    ))
    db.commit()
    return {"exam_id": exam_id, "released_runs": released}


@router.post("/{exam_id}/vertex-batch/cancel")
def cancel_vertex_batch_runs(
    exam_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db),
):
    """Request cancellation of every active Vertex Batch job for this exam."""
    exam = db.scalar(select(Exam).where(Exam.id == exam_id))
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")

    active_states = (
        "STAGING",
        "SUBMITTED",
        "JOB_STATE_QUEUED",
        "JOB_STATE_PENDING",
        "JOB_STATE_RUNNING",
        "JOB_STATE_PAUSED",
        "JOB_STATE_CANCELLING",
        "CANCELLING",
    )
    runs = db.scalars(
        select(VertexBatchRun).where(
            VertexBatchRun.exam_id == exam_id,
            VertexBatchRun.status.in_(active_states),
        )
    ).all()
    if not runs:
        reconciling = db.scalar(
            select(VertexBatchRun.id).where(
                VertexBatchRun.exam_id == exam_id,
                VertexBatchRun.status == "RECONCILING",
            )
        )
        if reconciling:
            raise HTTPException(
                status_code=409,
                detail="Vertex Batch output is already being reconciled and cannot be cancelled.",
            )
        raise HTTPException(status_code=404, detail="No active Vertex Batch runs for this exam.")

    now_iso = get_iso_now()
    for batch_run in runs:
        batch_run.status = "CANCELLING"
        batch_run.last_error = "Cancellation requested by Root Admin."
        batch_run.updated_at = now_iso

    db.add(AuditLog(
        id=f"aud_{uuid.uuid4().hex[:12]}",
        user_id=current_user["sub"],
        action="CANCEL_VERTEX_BATCH",
        resource_type="EXAM",
        resource_id=exam_id,
        details_json=json.dumps({"cancelled_runs": len(runs)}),
        created_at=now_iso,
    ))
    db.commit()

    try:
        from backend.app.worker.vertex_batch_worker import vertex_batch_worker
        vertex_batch_worker.wake_up()
    except Exception:
        logger.exception("Could not wake the Vertex Batch worker for cancellation.")

    return {"exam_id": exam_id, "cancelling_runs": len(runs)}


@router.post("/{exam_id}/publish")
@router.post("/{exam_id}/publish-results")
def publish_results(
    exam_id: str,
    background_tasks: BackgroundTasks,
    current_user: Dict[str, Any] = Depends(require_root_admin),
    db: Session = Depends(get_db)
):
    """
    Root Admin explicitly publishes results.
    Decoupled state: marks, breakdowns, and graded PDFs become visible to students.
    Triggers in-app inbox notification delivery via FastAPI BackgroundTasks.
    """
    exam = db.scalar(select(Exam).where(Exam.id == exam_id))
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")

    now = get_iso_now()
    from backend.app.services.institute_settings_service import get_institute_settings

    retention_days = get_institute_settings(
        _effective_exam_institute_id(db, exam), db=db
    ).submission_retention_days
    retention_expiry = RetentionService.calculate_retention_expiry(now, retention_days)

    # D-17: Strict Pedagogical Gate — Hard block publication if any submissions require faculty review
    needs_review_count = db.scalar(
        select(func.count(Submission.id))
        .where(
            Submission.exam_id == exam_id,
            Submission.submission_status == "SUBMITTED",
            Submission.status == "NEEDS_REVIEW"
        )
    ) or 0

    if needs_review_count > 0:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot publish results: {needs_review_count} submission(s) are flagged as 'NEEDS_REVIEW' and require faculty verification before publication."
        )

    # Publish all verified submissions and set retention expiry
    subs = db.scalars(
        select(Submission)
        .where(
            Submission.exam_id == exam_id,
            Submission.submission_status == "SUBMITTED",
            Submission.status.in_(["GRADED", "REVIEWED", "COMPLETED"])
        )
    ).all()

    newly_published_sub_ids = [s.id for s in subs if s.publication_status != "PUBLISHED"]
    for s in subs:
        s.publication_status = "PUBLISHED"
        s.graded_at = s.graded_at or now
        s.ttl_days = s.ttl_days or retention_days
        s.retention_expires_at = s.retention_expires_at or retention_expiry
        s.updated_at = now

    published_subs_count = len(subs)

    exam.is_published = 1
    exam.published_at = now
    exam.lifecycle_status = "PUBLISHED"
    exam.status = "PUBLISHED"
    exam.retention_expires_at = exam.retention_expires_at or retention_expiry
    exam.is_document_purged = 0
    exam.updated_at = now

    audit = AuditLog(
        id=f"aud_{uuid.uuid4().hex[:12]}",
        user_id=current_user["sub"],
        action="PUBLISH_RESULTS",
        resource_type="EXAM",
        resource_id=exam_id,
        details_json=f'{{"published_papers": {published_subs_count}}}',
        created_at=now,
    )
    db.add(audit)
    from backend.app.services import analytics_service
    analytics_service.invalidate_exam_snapshot(db, exam_id)
    db.commit()

    PortalStateEpochManager.bump_branch(exam.branch_id)

    background_tasks.add_task(
        background_dispatch_results_published,
        exam_id=exam_id,
        exam_title=exam.title,
        branch_id=exam.branch_id,
        published_subs_count=published_subs_count,
        publisher_role=current_user.get("role", "ROOT_ADMIN"),
        publisher_id=current_user["sub"],
        target_submission_ids=newly_published_sub_ids,
    )

    return {
        "status": "success",
        "exam_id": exam_id,
        "is_published": True,
        "published_at": now,
        "published_submissions_count": published_subs_count,
    }


@router.post("/{exam_id}/rubric/unlock")
def unlock_rubric(
    exam_id: str,
    current_user: Dict[str, Any] = Depends(require_root_admin),
):
    """Root Admin unlocks rubric to draft status."""
    with get_session() as db:
        exam = db.scalar(select(Exam).where(Exam.id == exam_id))
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")

        now = get_iso_now()
        db.execute(
            update(RubricVersion).where(RubricVersion.exam_id == exam_id).values(is_approved=0)
        )
        has_graded = db.scalar(
            select(Submission.id)
            .where(
                Submission.exam_id == exam_id,
                Submission.submission_status == "SUBMITTED",
                Submission.status.in_(["COMPLETED", "GRADED", "REVIEWED", "NEEDS_REVIEW"]),
            )
            .limit(1)
        )
        exam.status = "RUBRIC_DRAFT"
        if not has_graded and not exam.is_published:
            exam.lifecycle_status = "SETUP"
        exam.updated_at = now
        exam_branch = exam.branch_id

        audit = AuditLog(
            id=f"aud_{uuid.uuid4().hex[:12]}",
            user_id=current_user["sub"],
            action="UNLOCK_RUBRIC",
            resource_type="EXAM",
            resource_id=exam_id,
            details_json='{"action": "unlocked_to_draft"}',
            created_at=now,
        )
        db.add(audit)
        db.commit()

    PortalStateEpochManager.bump_branch(exam_branch)
    return exam_service.get_exam(exam_id)


@router.post("/load-sample")
def load_sample_exam(
    current_user: Optional[Dict[str, Any]] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    """Creates or seeds a sample Physics exam for demo/pilot preview."""
    now = get_iso_now()
    sample_id = "exam_sample_physics"
    existing = db.scalar(select(Exam.id).where(Exam.id == sample_id))
    if not existing:
        sample_exam = Exam(
            id=sample_id,
            title="Physics Mid-Term Exam (Sample)",
            subject="Physics",
            total_marks=50.0,
            status="RUBRIC_APPROVED",
            lifecycle_status="PUBLISHED",
            is_published=1,
            created_at=now,
            updated_at=now,
        )
        db.add(sample_exam)
        db.commit()

    return {
        "exam_id": sample_id,
        "batch_id": "batch_sample",
        "message": "Sample Physics exam loaded successfully.",
    }


def _build_exam_artifact_storage_keys(exam_id: str, raw_path: Optional[str], is_qp: bool) -> List[str]:
    """Build ordered candidate object storage keys for an exam question paper or answer key."""
    if not raw_path:
        return []
    filename = "question_paper.pdf" if is_qp else "answer_key.pdf"
    artifact_dir = "question_paper" if is_qp else "answer_key"
    clean_raw = str(raw_path).replace("\\", "/").strip().lstrip("/")
    storage_keys = [clean_raw]
    for marker in ["/exams/", "/submissions/", "/uploads/", "/data/"]:
        if marker in clean_raw:
            storage_keys.append(clean_raw[clean_raw.index(marker) + len(marker):])
    storage_keys.extend([
        f"exams/{exam_id}/{filename}",
        f"exams/{exam_id}/{artifact_dir}",
        f"exam_{exam_id}/{filename}",
        f"uploads/exam_{exam_id}/{filename}",
    ])
    return list(dict.fromkeys(k for k in storage_keys if k))


def _resolve_exam_artifact_pdf(exam_id: str, artifact_type: str) -> Optional[Path]:
    """Resolves local Path for question-paper or answer-key."""
    exam = exam_service.get_exam(exam_id)
    if not exam:
        return None

    is_qp = "question" in artifact_type.lower()
    raw_path = exam.get("question_paper_path") if is_qp else exam.get("answer_key_path")
    filename = "question_paper.pdf" if is_qp else "answer_key.pdf"

    # Only fall back to sample bundled documents if this exam is explicitly the seeded sample exam
    is_sample_exam = str(exam_id).startswith("exam_sample") or str(exam_id) == "sample_exam"

    # If the exam does not have a question paper / answer key path, and is NOT the sample exam, return None immediately
    if not raw_path and not is_sample_exam:
        return None

    candidates = []
    if raw_path:
        candidates.append(raw_path)
        candidates.append(str(settings.UPLOADS_DIR / f"exam_{exam_id}" / filename))

    for cand in candidates:
        cand_path = Path(cand)
        if cand_path.exists() and cand_path.is_file():
            return cand_path

    storage = get_storage_service()
    storage_keys = _build_exam_artifact_storage_keys(exam_id, raw_path, is_qp)

    # First attempt direct local resolution or download if raw_path is known
    if raw_path:
        try:
            clean_raw = str(raw_path).replace("\\", "/").strip().lstrip("/")
            local_path = storage.get_local_path_or_download(clean_raw)
            if local_path and local_path.exists() and local_path.is_file() and local_path.stat().st_size > 0:
                return local_path
        except Exception as e:
            logger.debug(f"Direct download attempt for {raw_path} failed: {e}")

    for key in storage_keys:
        try:
            if storage.file_exists(key):
                local_path = storage.get_local_path_or_download(key)
                if local_path and local_path.exists():
                    return local_path
        except Exception as e:
            logger.warning(f"Failed fetching key {key}: {e}")
            continue

    if is_sample_exam:
        pkg_dir = Path(__file__).resolve().parent.parent.parent
        sample_sub = "question_paper.pdf" if is_qp else "answer_key.pdf"
        sample_candidates = [
            Path(f"backend/sample_data/sample_exam/{sample_sub}"),
            pkg_dir / "sample_data" / "sample_exam" / sample_sub,
            pkg_dir / "backend" / "sample_data" / "sample_exam" / sample_sub,
            Path.cwd() / "backend" / "sample_data" / "sample_exam" / sample_sub,
            Path.cwd() / "sample_data" / "sample_exam" / sample_sub,
        ]
        for s_path in sample_candidates:
            if s_path.exists() and s_path.is_file():
                return s_path

    return None


def _serve_exam_artifact_pdf(
    exam_id: str,
    artifact_type: str,
    current_user: Dict[str, Any],
    download: bool = False,
    as_json: bool = False,
):
    """Shared handler to validate permissions and serve or CDN-redirect exam PDF artifacts."""
    exam = exam_service.get_exam(exam_id)
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")

    is_qp = artifact_type == "question-paper"
    label = "Question paper" if is_qp else "Official answer key"

    if exam.get("is_document_purged"):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail=f"Document unavailable: {label} was permanently purged in accordance with the 15-day storage retention policy."
        )

    user_role = current_user.get("role")
    if user_role == "STUDENT":
        if current_user.get("institute_id") and exam.get("institute_id") and exam.get("institute_id") != current_user.get("institute_id"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden: Exam belongs to another institute.")
        if not exam.get("is_published"):
            forbidden_msg = (
                "Question paper is available to students once exam results are published."
                if is_qp
                else "Official answer key is confidential until exam results are published."
            )
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=forbidden_msg)
    else:
        verify_staff_exam_scope(
            current_user,
            exam.get("institute_id"),
            exam.get("branch_id"),
            exam_id=exam_id,
            allow_sample_read=True,
        )

    out_filename = f"{'question_paper' if is_qp else 'answer_key'}_{exam_id}.pdf"
    storage = get_storage_service()

    def _remote_response(storage_key: str):
        if as_json:
            try:
                try:
                    direct_url = storage.generate_presigned_download_url(
                        storage_key, filename=out_filename, attachment=download
                    )
                except TypeError:
                    direct_url = storage.generate_presigned_download_url(storage_key)
                if direct_url and (direct_url.startswith("http://") or direct_url.startswith("https://")):
                    return {"url": direct_url, "direct": True}
            except Exception as exc:
                logger.warning("Failed remote presigned JSON lookup for key %s: %s", storage_key, exc)
            return None
        return build_remote_redirect_response(
            storage, storage_key, filename=out_filename, attachment=download
        )

    if is_remote_storage(storage):
        raw_path = exam.get("question_paper_path") if is_qp else exam.get("answer_key_path")
        for key in _build_exam_artifact_storage_keys(exam_id, raw_path, is_qp):
            try:
                if storage.file_exists(key):
                    resp = _remote_response(key)
                    if resp is not None:
                        return resp
            except Exception as exc:
                logger.warning("Failed remote redirect lookup for key %s: %s", key, exc)

    pdf_path = _resolve_exam_artifact_pdf(exam_id, artifact_type)
    if not pdf_path or not pdf_path.exists():
        not_found_msg = "Question paper document not found." if is_qp else "Answer key document not found."
        raise HTTPException(status_code=404, detail=not_found_msg)

    if is_remote_storage(storage):
        fallback_key = f"exams/{exam_id}/{'question_paper' if is_qp else 'answer_key'}.pdf"
        if sync_file_to_remote_storage(pdf_path, fallback_key, content_type="application/pdf", storage=storage):
            resp = _remote_response(fallback_key)
            if resp is not None:
                return resp

    if as_json:
        return {"url": None, "direct": False}

    disp = "attachment" if download else "inline"
    return FileResponse(
        str(pdf_path),
        media_type="application/pdf",
        headers={"Content-Disposition": f'{disp}; filename="{out_filename}"'}
    )


@router.get("/{exam_id}/question-paper")
def get_exam_question_paper(
    exam_id: str,
    download: bool = False,
    format: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    return _serve_exam_artifact_pdf(
        exam_id, "question-paper", current_user, download=download, as_json=(format == "json")
    )


@router.get("/{exam_id}/answer-key")
def get_exam_answer_key(
    exam_id: str,
    download: bool = False,
    format: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    return _serve_exam_artifact_pdf(
        exam_id, "answer-key", current_user, download=download, as_json=(format == "json")
    )


@router.get("/{exam_id}/{artifact_type}/meta")
def get_exam_artifact_meta(
    exam_id: str,
    artifact_type: str,
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    clean_art = artifact_type.lower().replace("_", "-")
    if clean_art not in ["question-paper", "answer-key"]:
        raise HTTPException(status_code=400, detail="Invalid artifact type. Must be question-paper or answer-key.")

    exam = exam_service.get_exam(exam_id)
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")

    if current_user.get("role") != "STUDENT":
        verify_staff_exam_scope(
            current_user,
            exam.get("institute_id"),
            exam.get("branch_id"),
            exam_id=exam_id,
            allow_sample_read=True,
        )

    if exam.get("is_document_purged"):
        return {
            "exam_id": exam_id,
            "artifact_type": clean_art,
            "has_document": False,
            "is_purged": True,
            "page_count": 0,
            "title": exam.get("title", ""),
            "notice": "Document permanently purged in accordance with the 15-day retention policy."
        }

    if current_user.get("role") == "STUDENT" and not exam.get("is_published"):
        raise HTTPException(status_code=403, detail="Official examination documents are confidential until results are published.")

    pdf_path = _resolve_exam_artifact_pdf(exam_id, clean_art)
    if not pdf_path or not pdf_path.exists():
        art_label = "Question paper" if clean_art == "question-paper" else "Official answer key"
        is_qp = clean_art == "question-paper"
        raw_path = exam.get("question_paper_path") if is_qp else exam.get("answer_key_path")

        if raw_path:
            return {
                "exam_id": exam_id,
                "artifact_type": clean_art,
                "has_document": False,
                "is_purged": False,
                "page_count": 0,
                "title": exam.get("title", ""),
                "notice": f"{art_label} is synchronizing. Please retry in a moment."
            }

        return {
            "exam_id": exam_id,
            "artifact_type": clean_art,
            "has_document": False,
            "is_purged": False,
            "page_count": 0,
            "title": exam.get("title", ""),
            "notice": f"{art_label} not uploaded."
        }

    doc = fitz.open(str(pdf_path))
    try:
        page_count = len(doc)
    finally:
        doc.close()

    return {
        "exam_id": exam_id,
        "artifact_type": clean_art,
        "has_document": True,
        "is_purged": False,
        "page_count": page_count,
        "title": exam.get("title", ""),
        "subject": exam.get("subject", "")
    }


def _cleanup_deleted_exam_artifacts(
    exam_id: str,
    keys_to_delete: List[str],
    prefixes_to_delete: List[str],
    sub_ids: List[str],
) -> None:
    """Background cleanup of R2 and local disk artifacts after exam deletion commit."""
    storage = get_storage_service()
    for path_key in dict.fromkeys(keys_to_delete):
        try:
            storage.delete_file(path_key)
        except Exception as e:
            logger.warning(f"Failed to delete storage file {path_key}: {e}")

    for prefix in dict.fromkeys(prefixes_to_delete):
        try:
            storage.delete_prefix(prefix)
        except Exception:
            pass

    for sub_id in sub_ids:
        local_sub_dir = settings.DATA_DIR / "uploads" / "submissions" / sub_id
        if local_sub_dir.exists():
            shutil.rmtree(local_sub_dir, ignore_errors=True)
        for render_sub_dir in (settings.RENDERS_DIR / sub_id, settings.RENDERS_DIR / f"sub_{sub_id}"):
            if render_sub_dir.exists():
                shutil.rmtree(render_sub_dir, ignore_errors=True)
        annotated_pdf = settings.EXPORTS_DIR / f"{sub_id}_annotated.pdf"
        if annotated_pdf.exists():
            annotated_pdf.unlink(missing_ok=True)

    local_exam_dir = settings.UPLOADS_DIR / f"exam_{exam_id}"
    if local_exam_dir.exists():
        shutil.rmtree(local_exam_dir, ignore_errors=True)
    for clean_art in ["question-paper", "answer-key"]:
        r_dir = settings.RENDERS_DIR / f"exam_{exam_id}_{clean_art}"
        if r_dir.exists():
            shutil.rmtree(r_dir, ignore_errors=True)


@router.delete("/{exam_id}")
def delete_exam(
    exam_id: str,
    background_tasks: BackgroundTasks,
    confirm_delete_title: Optional[str] = Query(None, description="Mandatory confirmation matching exam title if exam is published"),
    current_user: Dict[str, Any] = Depends(require_branch_manager),
):
    """
    Permanently delete an examination and cascade DB rows BEFORE cleaning up storage assets (Zero-Hold).
    """
    keys_to_delete: List[str] = []
    prefixes_to_delete: List[str] = []
    sub_ids: List[str] = []
    deleted_submissions_count = 0

    with get_session() as db:
        exam = verify_exam_tenancy(exam_id, current_user, db)

        is_published_exam = bool(exam.lifecycle_status in ["PUBLISHED", "EVALUATED"] or exam.is_published == 1)
        if is_published_exam:
            if current_user.get("role") != "ROOT_ADMIN":
                raise HTTPException(
                    status_code=400,
                    detail="Cannot delete an examination with published results. Published academic records are protected. Archive the exam instead."
                )
            if not confirm_delete_title or confirm_delete_title.strip() != exam.title.strip():
                raise HTTPException(
                    status_code=400,
                    detail=f"Destruction of published academic records requires confirmation. Provide confirm_delete_title='{exam.title}'."
                )

        exam_title = exam.title
        exam_branch = exam.branch_id

        subs = db.scalars(select(Submission).where(Submission.exam_id == exam_id)).all()
        deleted_submissions_count = len(subs)
        sub_ids = [s.id for s in subs]

        for sub in subs:
            for path_key in [
                sub.original_file_path,
                sub.canonical_pdf_path,
                sub.annotated_pdf_path,
                f"exports/{sub.id}_annotated.pdf",
            ]:
                if path_key:
                    keys_to_delete.append(path_key)
            prefixes_to_delete.append(f"renders/{sub.id}/")

        for art_key in [
            exam.question_paper_path,
            exam.answer_key_path,
            f"exams/{exam_id}/question_paper.pdf",
            f"exams/{exam_id}/answer_key.pdf",
        ]:
            if art_key:
                keys_to_delete.append(art_key)
        prefixes_to_delete.append(f"submissions/{exam_id}/")
        prefixes_to_delete.append(f"exams/{exam_id}/")
        prefixes_to_delete.append(f"renders/exam_{exam_id}_")

        # Atomic DB cleanup via ORM
        if sub_ids:
            ans_ids = db.scalars(select(Answer.id).where(Answer.submission_id.in_(sub_ids))).all()
            if ans_ids:
                db.execute(delete(CriterionScore).where(CriterionScore.answer_id.in_(ans_ids)))
                db.execute(delete(AnswerRegion).where(AnswerRegion.answer_id.in_(ans_ids)))
            db.execute(delete(Answer).where(Answer.submission_id.in_(sub_ids)))

        db.execute(delete(EvaluationQueue).where(EvaluationQueue.exam_id == exam_id))
        db.execute(delete(RevaluationRequest).where(RevaluationRequest.exam_id == exam_id))
        db.execute(
            update(ApiUsageEvent)
            .where(ApiUsageEvent.exam_id == exam_id)
            .values(request_purpose=ApiUsageEvent.request_purpose.concat(" [EXAM_PURGED]"))
        )
        db.execute(delete(ExperimentBenchmark).where(ExperimentBenchmark.exam_id == exam_id))
        db.execute(delete(SubmissionWindow).where(SubmissionWindow.exam_id == exam_id))
        db.execute(delete(RubricVersion).where(RubricVersion.exam_id == exam_id))
        db.execute(delete(ExamBatch).where(ExamBatch.exam_id == exam_id))
        db.execute(delete(Submission).where(Submission.exam_id == exam_id))

        db.execute(
            update(Batch)
            .where(Batch.exam_id == exam_id)
            .values(exam_id=None, total_submissions=0, completed_submissions=0, failed_submissions=0)
        )

        db.execute(delete(Notification).where(Notification.link_url.like(f"%{exam_id}%")))
        db.execute(
            update(AuditLog)
            .where(AuditLog.resource_id == exam_id)
            .values(resource_type="PURGED_EXAM")
        )

        db.delete(exam)
        db.commit()

    # Execute cloud & local artifact cleanup asynchronously off the HTTP thread
    deleted_files_count = len(dict.fromkeys(keys_to_delete))
    background_tasks.add_task(
        _cleanup_deleted_exam_artifacts,
        exam_id,
        list(keys_to_delete),
        list(prefixes_to_delete),
        list(sub_ids),
    )

    PortalStateEpochManager.bump_branch(exam_branch)
    logger.info(f"Exam '{exam_title}' ({exam_id}) completely purged by {current_user.get('email')}.")

    return {
        "success": True,
        "message": f"Exam '{exam_title}' and all associated submissions, scores, and cloud files have been permanently deleted.",
        "exam_id": exam_id,
        "deleted_submissions_count": deleted_submissions_count,
        "deleted_files_count": deleted_files_count,
    }


@router.post("/{exam_id}/archive")
def archive_exam(
    exam_id: str,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db)
):
    """
    Archive an examination. Hides it from active views while permanently preserving
    all historical student grades, report cards, answer sheets, and revaluation logs.
    """
    exam = verify_exam_tenancy(exam_id, current_user, db)

    now = get_iso_now()
    exam.lifecycle_status = "ARCHIVED"
    exam.status = "ARCHIVED"
    exam.updated_at = now

    audit = AuditLog(
        id=f"aud_{uuid.uuid4().hex[:12]}",
        user_id=current_user["sub"],
        action="ARCHIVE_EXAM",
        resource_type="EXAM",
        resource_id=exam_id,
        details_json=json.dumps({"title": exam.title}),
        created_at=now,
    )
    db.add(audit)
    from backend.app.services import analytics_service
    analytics_service.invalidate_exam_snapshot(db, exam_id)
    db.commit()

    PortalStateEpochManager.bump_branch(exam.branch_id)

    return {
        "success": True,
        "message": f"Exam '{exam.title}' has been successfully archived.",
        "exam_id": exam_id,
        "lifecycle_status": "ARCHIVED"
    }


@router.post("/{exam_id}/restore")
def restore_exam(
    exam_id: str,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db)
):
    """
    Restore an archived examination back to its active operational status.
    """
    exam = verify_exam_tenancy(exam_id, current_user, db)

    now = get_iso_now()
    target_status = "PUBLISHED" if exam.is_published == 1 else "COMPLETED"
    exam.lifecycle_status = target_status
    exam.status = target_status
    exam.updated_at = now

    audit = AuditLog(
        id=f"aud_{uuid.uuid4().hex[:12]}",
        user_id=current_user["sub"],
        action="RESTORE_EXAM",
        resource_type="EXAM",
        resource_id=exam_id,
        details_json=json.dumps({"title": exam.title, "restored_to": target_status}),
        created_at=now,
    )
    db.add(audit)
    from backend.app.services import analytics_service
    analytics_service.invalidate_exam_snapshot(db, exam_id)
    db.commit()

    PortalStateEpochManager.bump_branch(exam.branch_id)

    return {
        "success": True,
        "message": f"Exam '{exam.title}' has been restored to {target_status}.",
        "exam_id": exam_id,
        "lifecycle_status": target_status
    }


@router.get("/{exam_id}/rankings")
def get_exam_rankings(
    exam_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Return dense-ranked student leaderboard for an exam.
    Supports both student PWA access and faculty marks inspection.
    
    Privacy Rules for Students:
    - Only returns submissions once results are published.
    - Excludes roll numbers (privacy protected).
    - Uses dense ranking (1, 1, 2, 3...) to avoid skipping places on ties.
    - Flags is_current_student for the requesting student.
    """
    exam = db.scalar(select(Exam).where(Exam.id == exam_id))
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")

    user_role = current_user.get("role", "STUDENT")
    is_student = user_role == "STUDENT"
    caller_user_id = current_user.get("sub") or current_user.get("id")

    # Multi-tenancy check (fail-closed)
    if user_role == "BRANCH_MANAGER":
        if exam.branch_id != current_user.get("branch_id") or (current_user.get("institute_id") and exam.institute_id != current_user.get("institute_id")):
            raise HTTPException(status_code=403, detail="Forbidden: Exam belongs to another branch/institute.")
    elif user_role == "TEACHER":
        if current_user.get("institute_id") and exam.institute_id != current_user.get("institute_id"):
            raise HTTPException(status_code=403, detail="Forbidden: Exam belongs to another institute.")
        if current_user.get("branch_id") and exam.branch_id != current_user.get("branch_id"):
            raise HTTPException(status_code=403, detail="Forbidden: Exam belongs to another branch.")
    elif user_role == "INSTITUTE_DIRECTOR":
        if current_user.get("institute_id") and exam.institute_id != current_user.get("institute_id"):
            raise HTTPException(status_code=403, detail="Forbidden: Exam belongs to another institute.")
    elif is_student:
        if current_user.get("institute_id") and exam.institute_id and exam.institute_id != current_user.get("institute_id"):
            raise HTTPException(status_code=403, detail="Forbidden: Exam belongs to another institute.")
    elif user_role != "ROOT_ADMIN":
        raise HTTPException(status_code=403, detail="Forbidden: Role not permitted to view exam rankings.")

    # Match student identity
    student_record = None
    caller_roll = current_user.get("roll_number") or ""
    if is_student:
        student_record = db.scalar(select(Student).where(Student.user_id == caller_user_id))
        if student_record:
            caller_roll = student_record.roll_number or caller_roll

    # Base query for evaluated submissions. Only the columns the leaderboard
    # renders are read; whole Submission rows cost needless egress.
    stmt = (
        select(
            Submission.id,
            Submission.student_id,
            Submission.student_name,
            Submission.roll_number,
            Submission.total_awarded_marks,
            Submission.percentage,
            Submission.max_marks,
            Submission.status,
        )
        .where(
            Submission.exam_id == exam_id,
            Submission.total_awarded_marks.isnot(None),
            Submission.status != 'FAILED',
            or_(
                Submission.status != 'ABSENT',
                Submission.status.is_(None)
            )
        )
    )
    subs = db.execute(stmt).all()

    is_exam_published = bool(
        exam.status == 'PUBLISHED' 
        or exam.lifecycle_status == 'PUBLISHED' 
        or bool(getattr(exam, 'is_published', False))
    )

    is_privileged = user_role in ["ROOT_ADMIN", "ADMIN", "TEACHER", "FACULTY", "INSTITUTE_DIRECTOR", "BRANCH_MANAGER"]

    # The ranking system must NOT be visible to students until the exam is officially published
    if not is_privileged and not is_exam_published:
        return {
            "exam_id": exam_id,
            "exam_title": exam.title,
            "subject": exam.subject,
            "is_published": False,
            "total_students": 0,
            "stats": {
                "total_students": 0,
                "top_score": 0,
                "class_mean": 0,
                "max_marks": float(exam.total_marks or 25)
            },
            "rankings": [],
            "message": "Class rankings will be visible once exam evaluation is published by faculty."
        }

    # Sort descending by awarded marks, then by percentage
    sorted_subs = sorted(
        subs,
        key=lambda s: (float(s.total_awarded_marks or 0), float(s.percentage or 0)),
        reverse=True
    )

    # Batch-resolve linked Google profile pictures (zero N+1 queries)
    picture_by_student_id: Dict[str, str] = {}
    picture_by_roll: Dict[str, str] = {}
    sub_student_ids = [s.student_id for s in sorted_subs if s.student_id]
    sub_rolls = [s.roll_number.strip().upper() for s in sorted_subs if s.roll_number]
    if sub_student_ids or sub_rolls:
        stu_filters = []
        if sub_student_ids:
            stu_filters.append(Student.id.in_(sub_student_ids))
        if sub_rolls:
            stu_filters.append(func.upper(Student.roll_number).in_(sub_rolls))
        pic_rows = db.execute(
            select(Student.id, Student.roll_number, User.google_picture)
            .join(User, Student.user_id == User.id)
            .where(or_(*stu_filters), User.google_picture.isnot(None))
        ).all()
        for st_id, st_roll, g_pic in pic_rows:
            if st_id and g_pic:
                picture_by_student_id[st_id] = g_pic
            if st_roll and g_pic:
                picture_by_roll[st_roll.strip().upper()] = g_pic

    # Compute Dense Rank:
    # Tied scores share the exact same rank.
    # The subsequent distinct score gets rank + 1 (dense ranking: 1, 1, 2, 3...)
    rankings = []
    current_dense_rank = 1
    prev_score = None
    effective_max = float(exam.total_marks or 25)

    for idx, s in enumerate(sorted_subs):
        score = round(float(s.total_awarded_marks or 0), 1)
        if prev_score is not None and abs(score - prev_score) > 0.001:
            current_dense_rank += 1
        prev_score = score

        is_you = False
        if is_student:
            if (student_record and s.student_id == student_record.id) or \
               (caller_roll and s.roll_number and s.roll_number.strip().lower() == caller_roll.strip().lower()) or \
               (str(s.student_id) == str(caller_user_id)) or \
               (str(getattr(s, 'user_id', '')) == str(caller_user_id)):
                is_you = True

        sub_max = float(s.max_marks or effective_max)
        pct = round(float(s.percentage if s.percentage is not None else ((score / sub_max) * 100)), 1)

        google_pic = (
            picture_by_student_id.get(s.student_id or "")
            or picture_by_roll.get((s.roll_number or "").strip().upper())
        )

        item: Dict[str, Any] = {
            "id": s.id,
            "rank": current_dense_rank,
            "student_name": s.student_name or f"Student {idx + 1}",
            "google_picture": google_pic,
            "score": score,
            "total_awarded_marks": score,
            "max_marks": sub_max,
            "percentage": pct,
            "is_current_student": is_you,
            "status": s.status or "COMPLETED",
        }

        # Include roll_number ONLY for staff/faculty, NEVER for student view
        if not is_student:
            item["roll_number"] = s.roll_number

        rankings.append(item)

    scores_list = [r["score"] for r in rankings]
    stats = {
        "total_students": len(rankings),
        "top_score": rankings[0]["score"] if rankings else 0,
        "class_mean": round(sum(scores_list) / len(scores_list), 1) if scores_list else 0,
        "max_marks": effective_max
    }

    return {
        "exam_id": exam_id,
        "exam_title": exam.title,
        "subject": exam.subject,
        "is_published": is_exam_published or len(rankings) > 0,
        "total_students": len(rankings),
        "stats": stats,
        "rankings": rankings
    }
