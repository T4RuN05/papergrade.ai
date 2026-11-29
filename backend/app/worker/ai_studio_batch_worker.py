"""
Free AI Studio Batch API worker.

One job per exam, submitted via the Gemini Developer API ``batches.create`` (inline
requests, PDF-first, same prompt/schema/compact path as realtime grading), then polled
until terminal and reconciled into per-submission results + per-request usage events.

Lifecycle mirrors the existing Vertex Batch worker shape, but the provider surface is the
free AI Studio Batch API (``generativelanguage.googleapis.com``) and the cost is 50% of
standard interactive pricing per the Batch API docs.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, func, or_, select, update

from backend.app.config import settings
from backend.app.db.base import get_iso_now
from backend.app.db.models import (
    AIStudioBatchRun,
    Answer,
    AnswerRegion,
    Branch,
    CriterionScore,
    Exam,
    EvaluationQueue,
    RubricVersion,
    Submission,
)
from backend.app.db.session import get_session
from backend.app.services.batch_pilot import (
    PROD_CATCH25_INSTITUTE_ID,
    TEST_INSTITUTE_ID,
    ai_studio_batch_allowed_for_institute,
)
from backend.app.services.grading_service import grading_service
from backend.app.services.storage import get_storage_service
from backend.app.services.vertex_batch import parse_vertex_batch_output_record
from backend.app.gemini.ai_studio_batch_client import (
    AiStudioBatchJobResult,
    AiStudioBatchSubmission,
    AiStudioBatchResponseRow,
    create_batch_job,
    get_batch_job,
    inline_payload_estimate_bytes,
    parse_batch_output,
)

logger = logging.getLogger(__name__)

_ACTIVE_RUN_STATES = (
    "STAGING",
    "SUBMITTED",
    "JOB_STATE_QUEUED",
    "JOB_STATE_PENDING",
    "JOB_STATE_RUNNING",
    "JOB_STATE_PAUSED",
    "JOB_STATE_CANCELLING",
    "CANCELLING",
    "RECONCILING",
)

_TERMINAL_PROVIDER_STATES = {
    "JOB_STATE_SUCCEEDED",
    "JOB_STATE_PARTIALLY_SUCCEEDED",
    "JOB_STATE_FAILED",
    "JOB_STATE_CANCELLED",
    "JOB_STATE_EXPIRED",
}

_INLINE_BUDGET_BYTES = 20 * 1024 * 1024


def _batch_institute_scope_filter() -> Any:
    """Restrict batch selection to eligible institutes; CATCH 25 is always excluded."""
    conditions = [
        or_(Exam.institute_id.is_(None), Exam.institute_id != PROD_CATCH25_INSTITUTE_ID),
        or_(
            Exam.institute_id.is_not(None),
            Branch.institute_id.is_(None),
            Branch.institute_id != PROD_CATCH25_INSTITUTE_ID,
        ),
    ]
    if settings.AI_STUDIO_BATCH_TEST_INSTITUTE_ONLY:
        conditions.append(
            or_(
                Exam.institute_id == TEST_INSTITUTE_ID,
                and_(
                    Exam.institute_id.is_(None),
                    Branch.institute_id == TEST_INSTITUTE_ID,
                ),
            )
        )
    return and_(*conditions)


def _effective_exam_institute_id(session, exam: Exam) -> Optional[str]:
    if exam.institute_id:
        return exam.institute_id
    if exam.branch_id:
        return session.scalar(select(Branch.institute_id).where(Branch.id == exam.branch_id))
    return None


class AIStudioBatchWorker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    def wake_up(self) -> None:
        with self._lock:
            if self._running:
                self._wake_event.set()
                return
            self._start_locked()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        with self._lock:
            thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=5.0)
        with self._lock:
            if self._thread is thread and thread and not thread.is_alive():
                self._thread = None
            self._running = False
            self._wake_event.clear()

    def has_pending_jobs(self) -> bool:
        try:
            with get_session() as session:
                return bool(
                    session.scalar(
                        select(func.count(Submission.id))
                        .join(Exam, Submission.exam_id == Exam.id)
                        .outerjoin(Branch, Exam.branch_id == Branch.id)
                        .where(
                            Submission.status == "QUEUED",
                            Exam.evaluation_mode == "AI_STUDIO_BATCH",
                            _batch_institute_scope_filter(),
                        )
                    )
                )
        except Exception:
            logger.exception("Unable to check for pending AI Studio Batch work on startup.")
            return False

    def _start_locked(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True, name="AIStudioBatchWorker")
        self._thread.start()
        self._running = True

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                if not self._submit_next_group():
                    with self._lock:
                        if self._stop_event.is_set():
                            self._thread = None
                            self._running = False
                            return
                        if self._wake_event.is_set():
                            self._wake_event.clear()
                            continue
                        self._thread = None
                        self._running = False
                    logger.info("No queued submissions remain; AI Studio Batch worker is dormant.")
                    return
            except Exception:
                logger.exception("AI Studio Batch worker iteration failed.")
                self._stop_event.wait(max(1, settings.AI_STUDIO_BATCH_POLL_SECONDS))
                continue

    def _submit_next_group(self) -> bool:
        if not settings.is_ai_studio_batch_configured:
            return False
        now = get_iso_now()
        with get_session() as session:
            institute_scope = _batch_institute_scope_filter()
            first = session.scalar(
                select(Submission)
                .join(Exam, Submission.exam_id == Exam.id)
                .outerjoin(Branch, Exam.branch_id == Branch.id)
                .where(
                    Submission.status == "QUEUED",
                    Exam.evaluation_mode == "AI_STUDIO_BATCH",
                    institute_scope,
                )
                .order_by(Submission.roll_number.asc(), Submission.created_at.asc())
                .with_for_update(of=Submission, skip_locked=True)
                .limit(1)
            )
            if not first:
                return False

            exam_id = first.exam_id
            submissions = session.scalars(
                select(Submission)
                .join(Exam, Submission.exam_id == Exam.id)
                .outerjoin(Branch, Exam.branch_id == Branch.id)
                .where(
                    Submission.exam_id == exam_id,
                    Submission.status == "QUEUED",
                    Exam.evaluation_mode == "AI_STUDIO_BATCH",
                    institute_scope,
                )
                .order_by(Submission.roll_number.asc(), Submission.created_at.asc())
                .with_for_update(of=Submission, skip_locked=True)
            ).all()

            rubric_row = session.scalar(
                select(RubricVersion)
                .where(RubricVersion.exam_id == exam_id, RubricVersion.is_approved == 1)
                .order_by(RubricVersion.version_num.desc())
                .limit(1)
            )
            if not rubric_row or not rubric_row.rubric_data:
                self._mark_submissions_failed(
                    session,
                    submissions,
                    "No approved rubric is available for AI Studio Batch grading.",
                    now,
                )
                session.commit()
                self._refresh_exam_and_batches(exam_id)
                return True

            rubric_json = json.loads(rubric_row.rubric_data)
            run_id = f"ai_b_{uuid.uuid4().hex[:12]}"
            mapping = {sub.id: sub.id for sub in submissions}
            batch_ids = sorted({sub.batch_id for sub in submissions if sub.batch_id})

            run = AIStudioBatchRun(
                id=run_id,
                exam_id=exam_id,
                model_name=settings.AI_STUDIO_BATCH_MODEL,
                status="STAGING",
                request_keys_json=json.dumps(mapping),
                rubric_json=json.dumps(rubric_json, ensure_ascii=False),
                batch_ids_json=json.dumps(batch_ids),
                created_at=now,
                updated_at=now,
            )
            session.add(run)

            for sub in submissions:
                sub.status = "PROCESSING"
                sub.updated_at = now
                session.execute(
                    update(EvaluationQueue)
                    .where(EvaluationQueue.submission_id == sub.id)
                    .values(
                        status="PROCESSING",
                        claimed_by_worker=f"ai-studio-batch-{run_id}",
                        claimed_at=now,
                        updated_at=now,
                    )
                )
            session.commit()

        staged_inputs: List[AiStudioBatchSubmission] = []
        missing_submission_ids: List[Tuple[str, str]] = []

        try:
            storage = get_storage_service()
        except Exception as error:
            logger.exception("Unable to initialize storage for AI Studio Batch run %s.", run_id)
            self._fail_unsubmitted_run(run_id, str(error), unknown=False)
            self._refresh_exam_and_batches(exam_id)
            return True

        for sub in submissions:
            try:
                pdf_path = Path(sub.canonical_pdf_path) if sub.canonical_pdf_path else None
                if not pdf_path or not pdf_path.is_file():
                    pdf_path = storage.get_local_path_or_download(sub.canonical_pdf_path)
                if not pdf_path.is_file():
                    raise FileNotFoundError(
                        f"Canonical PDF missing or unreadable for submission {sub.id}."
                    )
                staged_inputs.append(
                    AiStudioBatchSubmission(
                        submission_id=sub.id,
                        pdf_path=pdf_path,
                        rubric_json=rubric_json,
                    )
                )
            except Exception as error:
                missing_submission_ids.append((sub.id, str(error)))

        if missing_submission_ids:
            for missing_id, message in missing_submission_ids:
                mapping.pop(missing_id, None)
                self._mark_submission_failed(
                    missing_id,
                    f"Could not stage PDF for AI Studio Batch: {message}",
                    now,
                )

        if not staged_inputs:
            self._fail_unsubmitted_run(run_id, "No submissions could be staged.", unknown=False)
            self._refresh_exam_and_batches(exam_id)
            return True

        estimated_bytes = inline_payload_estimate_bytes(staged_inputs)
        if estimated_bytes > _INLINE_BUDGET_BYTES:
            self._fail_unsubmitted_run(
                run_id,
                f"Inline batch payload too large ({_human_size(estimated_bytes)}; limit 20MB). "
                "Use a smaller exam, or the file-based JSONL path once it is implemented.",
                unknown=False,
            )
            self._refresh_exam_and_batches(exam_id)
            return True

        try:
            display_name = f"papergrade-ai-studio-{run_id}"
            provider_job_name = create_batch_job(
                staged_inputs,
                display_name=display_name,
                model=settings.AI_STUDIO_BATCH_MODEL,
                compact_output=bool(settings.GEMINI_COMPACT_GRADING_OUTPUT),
            )
        except Exception as error:
            logger.exception("AI Studio Batch job submission failed for run %s.", run_id)
            self._fail_unsubmitted_run(run_id, str(error), unknown=False)
            self._refresh_exam_and_batches(exam_id)
            return True

        with get_session() as session:
            run = session.get(AIStudioBatchRun, run_id)
            if run is None:
                return True
            run.provider_job_name = provider_job_name
            run.status = "SUBMITTED"
            run.submitted_at = now
            run.updated_at = now
            session.commit()

        self._poll_and_reconcile(run_id)
        self._refresh_exam_and_batches(exam_id)
        return True

    def _poll_and_reconcile(self, run_id: str) -> None:
        max_poll = timedelta(hours=settings.AI_STUDIO_BATCH_MAX_POLL_HOURS)
        deadline = datetime.now(timezone.utc) + max_poll

        with get_session() as session:
            run = session.get(AIStudioBatchRun, run_id)
            if run is None:
                return
            run.status = "POLLING"
            run.updated_at = get_iso_now()
            session.commit()

        terminal = False
        while not terminal and not self._stop_event.is_set() and datetime.now(timezone.utc) < deadline:
            try:
                job = get_batch_job(run.provider_job_name)
                state = job.get("state")
                run = self._touch_run(run_id, state)

                if state in _TERMINAL_PROVIDER_STATES:
                    terminal = True
                    self._reconcile_run(run_id)
                    break

                if state == "JOB_STATE_FAILED":
                    terminal = True
                    self._reconcile_run(run_id, failed=True)
                    break

                if state == "JOB_STATE_CANCELLED" or state == "JOB_STATE_EXPIRED":
                    terminal = True
                    self._reconcile_run(run_id, failed=True, cancelled=True)
                    break

                self._stop_event.wait(max(1, settings.AI_STUDIO_BATCH_POLL_SECONDS))
            except Exception:
                logger.exception("AI Studio Batch poll failed for run %s.", run_id)
                self._stop_event.wait(max(1, settings.AI_STUDIO_BATCH_POLL_SECONDS))

        if not terminal:
            with get_session() as session:
                run = session.get(AIStudioBatchRun, run_id)
                if run is not None and run.status not in _TERMINAL_PROVIDER_STATES:
                    run.status = "FAILED"
                    run.last_error = (
                        "AI Studio Batch job did not reach a terminal state within the "
                        f"max poll window ({settings.AI_STUDIO_BATCH_MAX_POLL_HOURS}h)."
                    )
                    run.updated_at = get_iso_now()
                    session.commit()
            self._refresh_exam_and_batches(run_id)

    def _reconcile_run(self, run_id: str, *, failed: bool = False, cancelled: bool = False) -> None:
        with get_session() as session:
            run = session.get(AIStudioBatchRun, run_id)
            if run is None:
                return
            run.status = "RECONCILING"
            run.updated_at = get_iso_now()
            session.commit()

        parsed = None
        failed_request_count = 0
        if not failed and not cancelled:
            try:
                parsed = parse_batch_output(
                    run.provider_job_name,
                    json.loads(run.request_keys_json),
                )
                failed_request_count = parsed.failed_request_count
            except Exception as error:
                logger.exception("AI Studio Batch output parse failed for run %s.", run_id)
                with get_session() as s:
                    run = s.get(AIStudioBatchRun, run_id)
                    if run is not None:
                        run.status = "FAILED"
                        run.last_error = f"Output parse failed: {error}"
                        run.updated_at = get_iso_now()
                        s.commit()
                self._refresh_exam_and_batches(run_id)
                return

            with get_session() as s:
                run = s.get(AIStudioBatchRun, run_id)
                if run is not None:
                    run.result_payload_json = json.dumps(
                        {
                            "responses": [
                                {"request_key": r.request_key, "response": r.response}
                                for r in parsed.responses
                            ],
                            "errors": [
                                {"request_key": e.request_key, "error": e.error}
                                for e in parsed.errors
                            ],
                        },
                        default=str,
                    )
                    run.failed_request_count = failed_request_count
                    run.completed_at = get_iso_now()
                    run.updated_at = get_iso_now()
                    s.commit()

        if parsed is None:
            return

        for row in parsed.responses:
            self._reconcile_submission(
                run.exam_id,
                json.loads(run.rubric_json),
                row.request_key,
                row.response,
            )

        for err in parsed.errors:
            self._mark_submission_failed(
                err.request_key,
                f"AI Studio Batch request failed: {json.dumps(err.error, default=str)[:500]}",
                get_iso_now(),
            )

        self._record_usage_for_run(run, parsed)

        with get_session() as session:
            run = session.get(AIStudioBatchRun, run_id)
            if run is not None:
                run.status = "SUCCEEDED" if not failed and not cancelled else "FAILED"
                run.completed_at = get_iso_now()
                run.failed_request_count = failed_request_count
                run.updated_at = get_iso_now()
                session.commit()

        self._refresh_exam_and_batches(run_id)

    def _record_usage_for_run(
        self,
        run: AIStudioBatchRun,
        parsed: AiStudioBatchJobResult,
    ) -> None:
        from backend.app.services.usage_service import usage_service
        from backend.app.gemini.ai_studio_batch_client import batch_request_cost

        exam_id = run.exam_id
        model_name = run.model_name

        with get_session() as session:
            subs = {
                sub.id: sub
                for sub in session.scalars(
                    select(Submission).where(Submission.exam_id == exam_id)
                ).all()
            }

        for row in parsed.responses:
            sub = subs.get(row.request_key)
            if sub is None:
                continue
            try:
                result = self._to_grading_result(row.response, json.loads(run.rubric_json), row.request_key)
                input_tokens = getattr(result, "input_tokens", None)
                output_tokens = getattr(result, "output_tokens", None)
                thinking_tokens = getattr(result, "thinking_tokens", None)
                cached_tokens = getattr(result, "cached_tokens", None)
            except Exception:
                input_tokens = output_tokens = thinking_tokens = cached_tokens = None

            cost, pricing_version = batch_request_cost(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                thinking_tokens=thinking_tokens,
                cached_tokens=cached_tokens,
                model_name=model_name,
            )
            usage_service.record_usage_event(
                exam_id=exam_id,
                batch_id=None,
                submission_id=row.request_key,
                request_purpose="STUDENT_GRADING_AI_STUDIO_BATCH",
                duration_ms=0,
                success=True,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=None,
                cached_tokens=cached_tokens,
                thinking_tokens=thinking_tokens,
                http_status=200,
                model_name=model_name,
                pricing_version=pricing_version,
            )

        for err in parsed.errors:
            usage_service.record_usage_event(
                exam_id=exam_id,
                batch_id=None,
                submission_id=err.request_key,
                request_purpose="STUDENT_GRADING_AI_STUDIO_BATCH",
                duration_ms=0,
                success=False,
                model_name=model_name,
                pricing_version="vertex-ai-studio-batch-google-unpriced",
            )

    def _to_grading_result(self, payload: Dict[str, Any], rubric_json: Dict[str, Any], submission_id: str):
        from backend.app.gemini.client import GeminiGradingClient
        from backend.app.schemas import CompactStudentGradingResult, StudentGradingExtractionResult

        if "sn" in payload or "rn" in payload:
            compact = CompactStudentGradingResult.model_validate(payload)
            return GeminiGradingClient._expand_compact_grading_result(
                compact, rubric_json, submission_id
            )
        return StudentGradingExtractionResult.model_validate(payload)

    def _reconcile_submission(
        self,
        exam_id: str,
        rubric_json: Dict[str, Any],
        submission_id: str,
        payload: Dict[str, Any],
    ) -> None:
        try:
            result = self._to_grading_result(payload, rubric_json, submission_id)
        except Exception as error:
            self._mark_submission_failed(submission_id, f"AI Studio Batch result parse failed: {error}", get_iso_now())
            return

        grading_service.enforce_invariants_and_save(
            submission_id=submission_id,
            exam_id=exam_id,
            grading_result=result,
            rubric_json=rubric_json,
        )
        now_str = get_iso_now()
        with get_session() as session:
            session.execute(
                update(EvaluationQueue)
                .where(EvaluationQueue.submission_id == submission_id)
                .values(status="COMPLETED", updated_at=now_str)
            )
            session.commit()

    def _mark_submission_failed(self, submission_id: str, message: str, now: Optional[str]) -> None:
        now_str = now or get_iso_now()
        with get_session() as session:
            session.execute(
                update(Submission)
                .where(Submission.id == submission_id)
                .values(status="FAILED", error_message=message[:500], updated_at=now_str)
            )
            session.execute(
                update(EvaluationQueue)
                .where(EvaluationQueue.submission_id == submission_id)
                .values(status="FAILED", last_error=message[:500], updated_at=now_str)
            )
            session.commit()

    def _fail_unsubmitted_run(self, run_id: str, message: str, *, unknown: bool) -> None:
        status = "SUBMISSION_UNKNOWN" if unknown else "FAILED"
        with get_session() as session:
            run = session.get(AIStudioBatchRun, run_id)
            if run is not None:
                run.status = status
                run.last_error = message[:1000]
                run.updated_at = get_iso_now()
                session.commit()

    def _touch_run(self, run_id: str, state: Optional[str]) -> AIStudioBatchRun:
        with get_session() as session:
            run = session.get(AIStudioBatchRun, run_id)
            if run is None:
                raise RuntimeError(f"AI Studio Batch run {run_id} not found during poll.")
            if state is not None and run.status == "POLLING":
                run.status = state
            run.last_google_status = state
            run.updated_at = get_iso_now()
            session.commit()
            return run

    def _refresh_exam_and_batches(self, exam_id: str) -> None:
        now = get_iso_now()
        with get_session() as session:
            rows = session.execute(
                select(Submission.status, func.count(Submission.id))
                .where(Submission.exam_id == exam_id)
                .group_by(Submission.status)
            ).all()
            counts = {status: cnt for status, cnt in rows}

            completed = counts.get("COMPLETED", 0) + counts.get("NEEDS_REVIEW", 0)
            failed = counts.get("FAILED", 0)
            queued = counts.get("QUEUED", 0)
            processing = counts.get("PROCESSING", 0)

            exam = session.scalar(select(Exam).where(Exam.id == exam_id))
            if exam is None:
                return

            batch_status = "COMPLETED" if (queued == 0 and processing == 0) else "PROCESSING"
            exam.status = (
                "PUBLISHED" if exam.is_published
                else ("EVALUATED" if batch_status == "COMPLETED" else "EVALUATING")
            )
            exam.lifecycle_status = exam.status
            exam.updated_at = now

            if queued == 0 and processing == 0 and exam.status not in ("PUBLISHED",):
                session.execute(
                    update(Submission)
                    .where(Submission.exam_id == exam_id)
                    .where(Submission.status == "PROCESSING")
                    .values(status="COMPLETED")
                )
                session.commit()

            batch_ids = json.loads(exam.batch_ids) if exam.batch_ids else []
            for batch_id in batch_ids:
                br = session.scalar(select(Batch).where(Batch.id == batch_id))
                if br is None:
                    continue
                br.completed_submissions = completed
                br.failed_submissions = failed
                br.status = batch_status
                br.updated_at = now

            session.commit()


def _human_size(nbytes: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if nbytes < 1024:
            return f"{nbytes:.1f} {unit}"
        nbytes /= 1024
    return f"{nbytes:.1f} TB"


ai_studio_batch_worker = AIStudioBatchWorker()
