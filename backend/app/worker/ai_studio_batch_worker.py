"""On-demand worker for free-tier AI Studio (Gemini Developer API) batch grading.

Lifecycle of one run::

    STAGING --submit--> SUBMITTED --poll--> RECONCILING --reconcile--> SUCCEEDED
                                                                   \\-> PARTIAL / FAILED

Invariants this worker enforces:

* A submission is only left in ``PROCESSING`` once a provider job name exists.
  Any pre-submit failure rolls submissions and queue rows back to ``QUEUED`` so
  the operator can retry without a stuck exam.
* ``SUCCEEDED`` is only written after every mapped submission was reconciled to
  ``COMPLETED``/``NEEDS_REVIEW``. A provider "success" with missing or broken
  rows becomes ``PARTIAL`` or ``FAILED``.
* Polling never blocks the worker thread for the whole job lifetime: each
  iteration handles one run and then waits ``AI_STUDIO_BATCH_POLL_SECONDS``.
* The ``AI_STUDIO_BATCH_MAX_POLL_HOURS`` bound expires the run, cancels the
  provider job best-effort, and returns the submissions to the queue.
"""

import hashlib
import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, func, or_, select, update

from backend.app.config import settings
from backend.app.db.base import get_iso_now
from backend.app.db.models import (
    AIStudioBatchRun,
    ApiUsageEvent,
    Branch,
    EvaluationQueue,
    Exam,
    RubricVersion,
    Submission,
)
from backend.app.db.session import get_session
from backend.app.gemini.ai_studio_batch_client import (
    AIStudioBatchClient,
    AIStudioBatchError,
    build_inlined_request,
    parse_grading_response,
    provider_state,
    result_error_text,
)
from backend.app.gemini.pricing import estimate_ai_studio_batch_cost
from backend.app.services.batch_pilot import (
    PROD_CATCH25_INSTITUTE_ID,
    TEST_INSTITUTE_ID,
)
from backend.app.services.grading_service import grading_service
from backend.app.services.storage import get_storage_service

logger = logging.getLogger(__name__)

_ACTIVE_RUN_STATES = (
    "STAGING",
    "SUBMITTED",
    "JOB_STATE_QUEUED",
    "JOB_STATE_PENDING",
    "JOB_STATE_RUNNING",
    "JOB_STATE_PAUSED",
    "CANCELLING",
    "RECONCILING",
)
_TERMINAL_SUCCESS_STATES = {"JOB_STATE_SUCCEEDED"}
_TERMINAL_FAILURE_STATES = {
    "JOB_STATE_FAILED",
    "JOB_STATE_CANCELLED",
    "JOB_STATE_EXPIRED",
}
_GRADED_STATUSES = ("COMPLETED", "NEEDS_REVIEW")


def _ai_studio_scope_filter():
    """Restrict selection to eligible institutes; CATCH 25 is always excluded."""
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


def is_non_retryable_submit_error(error: Exception) -> bool:
    """Provider rejections that will fail identically on every retry.

    ``400 FAILED_PRECONDITION`` is what the Gemini API returns when the project
    is not entitled to Batch (it is paid-tier only) and Google's docs state it is
    not retryable. Resubmitting such an error just floods the provider and, since
    batch creation is not idempotent, risks duplicate jobs.
    """
    code = getattr(error, "code", None)
    if isinstance(code, tuple):
        code = code[0] if code else None
    if code in (400, 401, 403, 404):
        return True
    text = str(error).upper()
    return any(
        marker in text
        for marker in (
            "FAILED_PRECONDITION",
            "PERMISSION_DENIED",
            "INVALID_ARGUMENT",
            "API_KEY_INVALID",
            "UNAUTHENTICATED",
        )
    )


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        stamped = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if stamped.tzinfo is None:
        stamped = stamped.replace(tzinfo=timezone.utc)
    return stamped


class AIStudioBatchWorker:
    """On-demand worker for the free AI Studio batch path."""

    def __init__(self):
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._wake_event = threading.Event()
        self._stop_event = threading.Event()
        # Transient submission failures are spaced out instead of hot-looping.
        self._consecutive_submit_failures = 0
        self._submit_backoff_until = 0.0

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def wake_up(self):
        with self._lock:
            if self.running:
                if not self._stop_event.is_set():
                    self._wake_event.set()
                return
            if not settings.is_ai_studio_batch_configured:
                raise RuntimeError(
                    "AI_STUDIO_BATCH_ENABLED is false or no Gemini API key is configured."
                )
            self._wake_event.clear()
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run,
                daemon=True,
                name="AIStudioBatchWorker",
            )
            self._thread.start()
            logger.info("AI Studio Batch worker started on demand.")

    def has_pending_jobs(self) -> bool:
        try:
            if not settings.is_ai_studio_batch_configured:
                return False
            with get_session() as session:
                active_run = session.scalar(
                    select(AIStudioBatchRun.id)
                    .where(AIStudioBatchRun.status.in_(_ACTIVE_RUN_STATES))
                    .limit(1)
                )
                if active_run:
                    return True
                queued = session.scalar(
                    select(func.count(Submission.id))
                    .join(Exam, Submission.exam_id == Exam.id)
                    .outerjoin(Branch, Exam.branch_id == Branch.id)
                    .where(
                        Submission.status == "QUEUED",
                        Exam.evaluation_mode == "AI_STUDIO_BATCH",
                        _ai_studio_scope_filter(),
                    )
                )
                return bool(queued)
        except Exception:
            logger.exception("Unable to check for pending AI Studio batch work on startup.")
            return False

    def stop(self):
        self._stop_event.set()
        self._wake_event.set()
        with self._lock:
            thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=5.0)
        with self._lock:
            if self._thread is thread and thread and not thread.is_alive():
                self._thread = None
            if not self.running:
                self._wake_event.clear()

    def _run(self):
        client: Optional[AIStudioBatchClient] = None
        while not self._stop_event.is_set():
            try:
                if client is None:
                    client = AIStudioBatchClient()
                run = self._active_run()
                if run:
                    self._handle_run(client, run)
                    continue
                backoff_remaining = self._submit_backoff_until - time.monotonic()
                if backoff_remaining > 0:
                    self._stop_event.wait(backoff_remaining)
                    continue
                if not self._submit_next_group(client):
                    with self._lock:
                        if self._stop_event.is_set():
                            self._thread = None
                            return
                        if self._wake_event.is_set():
                            self._wake_event.clear()
                            continue
                        self._thread = None
                    logger.info("No queued submissions remain; AI Studio Batch worker is dormant.")
                    return
            except Exception:
                logger.exception("AI Studio Batch worker iteration failed.")
                if self._stop_event.wait(max(1, settings.AI_STUDIO_BATCH_POLL_SECONDS)):
                    return

    @staticmethod
    def _active_run() -> Optional[AIStudioBatchRun]:
        with get_session() as session:
            run = session.scalar(
                select(AIStudioBatchRun)
                .where(AIStudioBatchRun.status.in_(_ACTIVE_RUN_STATES))
                .order_by(AIStudioBatchRun.created_at.asc())
                .limit(1)
            )
            if run:
                session.expunge(run)
            return run

    # ------------------------------------------------------------------ submit

    def _submit_next_group(self, client: AIStudioBatchClient) -> bool:
        if not settings.is_ai_studio_batch_configured:
            return False
        now_iso = get_iso_now()
        with get_session() as session:
            scope = _ai_studio_scope_filter()
            first = session.scalar(
                select(Submission)
                .join(Exam, Submission.exam_id == Exam.id)
                .outerjoin(Branch, Exam.branch_id == Branch.id)
                .where(
                    Submission.status == "QUEUED",
                    Exam.evaluation_mode == "AI_STUDIO_BATCH",
                    scope,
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
                    scope,
                )
                .order_by(Submission.roll_number.asc(), Submission.created_at.asc())
                .with_for_update(of=Submission, skip_locked=True)
                .limit(max(1, settings.AI_STUDIO_BATCH_MAX_REQUESTS))
            ).all()
            rubric_row = session.scalar(
                select(RubricVersion)
                .where(RubricVersion.exam_id == exam_id, RubricVersion.is_approved == 1)
                .order_by(RubricVersion.version_num.desc())
                .limit(1)
            )
            if not rubric_row or not rubric_row.rubric_data:
                self._mark_submissions_failed(
                    session, submissions, "No approved rubric is available for AI Studio batch grading.", now_iso
                )
                session.commit()
                self._refresh_exam_and_batches(exam_id, [sub.batch_id for sub in submissions])
                return True

            rubric_json = json.loads(rubric_row.rubric_data)
            run_id = f"asbr_{uuid_hex()}"
            mapping = {sub.id: sub.id for sub in submissions}
            batch_ids = sorted({sub.batch_id for sub in submissions if sub.batch_id})
            session.add(
                AIStudioBatchRun(
                    id=run_id,
                    exam_id=exam_id,
                    status="STAGING",
                    model_name=settings.AI_STUDIO_BATCH_MODEL,
                    compact_output=int(settings.GEMINI_COMPACT_GRADING_OUTPUT),
                    request_keys_json=json.dumps(mapping),
                    rubric_json=json.dumps(rubric_json, ensure_ascii=False),
                    batch_ids_json=json.dumps(batch_ids),
                    created_at=now_iso,
                    updated_at=now_iso,
                )
            )
            for sub in submissions:
                sub.status = "PROCESSING"
                sub.updated_at = now_iso
                session.execute(
                    update(EvaluationQueue)
                    .where(EvaluationQueue.submission_id == sub.id)
                    .values(
                        status="PROCESSING",
                        claimed_by_worker=f"ai-studio-batch-{run_id}",
                        claimed_at=now_iso,
                        updated_at=now_iso,
                    )
                )
            submission_files = [(sub.id, sub.canonical_pdf_path) for sub in submissions]
            session.commit()

        try:
            storage = get_storage_service()
        except Exception as error:
            logger.exception("Unable to initialize storage for AI Studio batch run %s.", run_id)
            self._fail_run(run_id, f"Storage unavailable: {error}", rollback=True)
            return True

        requests = []
        for submission_id, raw_pdf_path in submission_files:
            try:
                pdf_path = Path(raw_pdf_path) if raw_pdf_path else None
                if not pdf_path or not pdf_path.is_file():
                    pdf_path = storage.get_local_path_or_download(raw_pdf_path)
                if not pdf_path or not pdf_path.is_file():
                    raise FileNotFoundError("canonical PDF is missing or unreadable")
                requests.append(
                    build_inlined_request(
                        submission_id=submission_id,
                        pdf_path=pdf_path,
                        rubric_json=rubric_json,
                        model_name=settings.AI_STUDIO_BATCH_MODEL,
                        compact_output=bool(settings.GEMINI_COMPACT_GRADING_OUTPUT),
                    )
                )
            except Exception as error:
                logger.warning(
                    "Dropping submission %s from AI Studio batch run %s: %s",
                    submission_id,
                    run_id,
                    error,
                )
                self._mark_submission_failed(
                    submission_id, f"Could not prepare PDF for AI Studio batch: {error}"
                )
                mapping.pop(submission_id, None)

        if not requests:
            self._fail_run(run_id, "No submission PDFs could be prepared.", rollback=True)
            return True

        with get_session() as session:
            persisted = session.scalar(
                select(AIStudioBatchRun).where(AIStudioBatchRun.id == run_id)
            )
            if persisted:
                persisted.request_keys_json = json.dumps(mapping)
                persisted.updated_at = get_iso_now()
            session.commit()

        try:
            job = client.submit(requests, display_name=f"papergrade-{exam_id}-{run_id}")
        except Exception as error:
            logger.exception("Unable to submit AI Studio batch run %s.", run_id)
            if is_non_retryable_submit_error(error):
                # Terminal: returns the papers to a state an operator can retry from,
                # but does not resubmit automatically.
                self._fail_run(
                    run_id,
                    f"Provider rejected the batch and it will not succeed on retry: {error}",
                    rollback=False,
                )
                return True
            self._note_submit_failure()
            self._fail_run(
                run_id,
                f"Transient submission failure, will retry with backoff: {error}",
                rollback=True,
            )
            return True

        with get_session() as session:
            persisted = session.scalar(
                select(AIStudioBatchRun).where(AIStudioBatchRun.id == run_id)
            )
            if persisted:
                persisted.provider_job_name = job.name
                persisted.status = "SUBMITTED"
                persisted.submitted_at = get_iso_now()
                persisted.updated_at = persisted.submitted_at
            session.commit()
        self._consecutive_submit_failures = 0
        self._submit_backoff_until = 0.0
        logger.info("Submitted AI Studio batch job %s with %s requests.", job.name, len(requests))
        return True

    def _note_submit_failure(self, max_consecutive: int = 5) -> None:
        """Exponential backoff between transient submission attempts (capped)."""
        self._consecutive_submit_failures += 1
        if self._consecutive_submit_failures >= max_consecutive:
            logger.error(
                "AI Studio batch submission failed %s times consecutively; pausing before retry.",
                self._consecutive_submit_failures,
            )
        delay = min(5 * (2 ** (self._consecutive_submit_failures - 1)), 900)
        self._submit_backoff_until = time.monotonic() + delay
        logger.warning("Backing off AI Studio batch submission for %ss.", delay)

    # -------------------------------------------------------------------- poll

    def _handle_run(self, client: AIStudioBatchClient, run: AIStudioBatchRun) -> None:
        if not run.provider_job_name:
            self._fail_run(
                run.id,
                "Worker restarted before the provider job name was persisted; "
                "the submissions were returned to the queue instead of being resubmitted.",
                rollback=True,
            )
            return

        if run.status == "CANCELLING":
            try:
                client.cancel(run.provider_job_name)
            except Exception:
                logger.exception("Unable to cancel AI Studio batch job %s.", run.provider_job_name)
            self._fail_run(run.id, "Run was cancelled by the operator.", rollback=True)
            return

        if self._expire_if_overdue(client, run):
            return

        if run.status == "RECONCILING":
            self._reconcile_run(client, run.id)
            return

        try:
            job = client.get_job(run.provider_job_name)
        except Exception as error:
            logger.exception("Unable to poll AI Studio batch job %s.", run.provider_job_name)
            self._stop_event.wait(max(1, settings.AI_STUDIO_BATCH_POLL_SECONDS))
            logger.debug("Poll error retained for next tick: %s", error)
            return

        state = provider_state(job)
        if state in _TERMINAL_SUCCESS_STATES:
            self._set_status(run.id, "RECONCILING")
            self._reconcile_run(client, run.id)
            return
        if state in _TERMINAL_FAILURE_STATES:
            self._fail_run(
                run.id,
                f"Provider job reached terminal state {state}.",
                rollback=True,
            )
            return

        if state and state != run.status:
            self._set_status(run.id, state)
        self._stop_event.wait(max(1, settings.AI_STUDIO_BATCH_POLL_SECONDS))

    def _expire_if_overdue(self, client: AIStudioBatchClient, run: AIStudioBatchRun) -> bool:
        submitted = _parse_iso(run.submitted_at)
        if submitted is None:
            return False
        deadline = submitted + timedelta(hours=max(0, settings.AI_STUDIO_BATCH_MAX_POLL_HOURS))
        if datetime.now(timezone.utc) < deadline:
            return False
        try:
            client.cancel(run.provider_job_name)
        except Exception:
            logger.exception("Unable to cancel expired AI Studio batch job %s.", run.provider_job_name)
        self._fail_run(
            run.id,
            f"AI Studio batch job exceeded the {settings.AI_STUDIO_BATCH_MAX_POLL_HOURS}h "
            "polling window; submissions were returned to the queue.",
            rollback=True,
        )
        return True

    # --------------------------------------------------------------- reconcile

    def _reconcile_run(self, client: AIStudioBatchClient, run_id: str) -> None:
        with get_session() as session:
            run = session.scalar(select(AIStudioBatchRun).where(AIStudioBatchRun.id == run_id))
            if not run:
                return
            session.expunge(run)

        try:
            mapping = json.loads(run.request_keys_json)
            rubric_json = json.loads(run.rubric_json)
            _job, records = client.results(run.provider_job_name or "")
        except Exception as error:
            logger.exception("Unable to read AI Studio batch results for run %s.", run_id)
            self._fail_run(run_id, f"Could not read provider results: {error}", rollback=True)
            return

        try:
            self._record_usage(run, records)
        except Exception:
            logger.exception("Unable to persist AI Studio batch telemetry for run %s.", run_id)

        results_by_key: Dict[str, Dict[str, Any]] = {}
        duplicate_keys = set()
        for record in records:
            key = record.get("key")
            if not isinstance(key, str) or key not in mapping:
                logger.error("Ignoring unmapped AI Studio output row for run %s.", run_id)
                continue
            if key in results_by_key:
                duplicate_keys.add(key)
            else:
                results_by_key[key] = record

        succeeded = 0
        failed = 0
        for request_key, submission_id in mapping.items():
            status = self._submission_status(submission_id)
            if status in _GRADED_STATUSES:
                self._mark_queue_completed(submission_id)
                succeeded += 1
                continue
            if request_key in duplicate_keys:
                self._mark_submission_failed(
                    submission_id, "AI Studio batch returned duplicate rows for this request key."
                )
                failed += 1
                continue
            record = results_by_key.get(request_key)
            if record is None:
                self._mark_submission_failed(
                    submission_id, "AI Studio batch completed without returning this submission's request key."
                )
                failed += 1
                continue
            error_text = result_error_text(record)
            if error_text:
                self._mark_submission_failed(submission_id, f"Provider error: {error_text}")
                failed += 1
                continue
            try:
                grading_result = parse_grading_response(
                    record.get("response"),
                    submission_id=submission_id,
                    rubric_json=rubric_json,
                    compact_output=bool(run.compact_output),
                )
                grading_service.enforce_invariants_and_save(
                    submission_id=submission_id,
                    exam_id=run.exam_id,
                    grading_result=grading_result,
                    rubric_data=rubric_json,
                )
                self._mark_queue_completed(submission_id)
                succeeded += 1
            except Exception as error:
                logger.exception("Failed to reconcile AI Studio output for %s.", submission_id)
                self._mark_submission_failed(submission_id, str(error))
                failed += 1

        # A provider "success" is never enough: the run status reflects reconciled rows only.
        if failed == 0 and succeeded == len(mapping) and mapping:
            final_status = "SUCCEEDED"
        elif succeeded > 0:
            final_status = "PARTIAL"
        else:
            final_status = "FAILED"

        with get_session() as session:
            current = session.scalar(
                select(AIStudioBatchRun).where(AIStudioBatchRun.id == run_id)
            )
            if current:
                current.status = final_status
                current.completed_at = get_iso_now()
                current.updated_at = current.completed_at
                if final_status != "SUCCEEDED":
                    current.last_error = (
                        f"{failed} submission(s) failed reconciliation; "
                        f"{succeeded} of {len(mapping)} graded."
                    )[:1000]
            session.commit()

        batch_ids = json.loads(run.batch_ids_json or "[]")
        self._refresh_exam_and_batches(run.exam_id, batch_ids)

    # --------------------------------------------------------------- telemetry

    def _record_usage(self, run: AIStudioBatchRun, records: List[Dict[str, Any]]) -> None:
        job_name = run.provider_job_name or run.id
        timestamp = get_iso_now()
        with get_session() as session:
            for record in records:
                usage = record.get("usage") or {}
                error_text = result_error_text(record)
                event_key = f"{job_name}\0{record.get('key') or ''}"
                event_id = (
                    "use_as_"
                    + hashlib.sha256(event_key.encode("utf-8")).hexdigest()[:24]
                )
                if session.get(ApiUsageEvent, event_id) is not None:
                    continue
                cost, pricing_version = estimate_ai_studio_batch_cost(
                    model_name=run.model_name,
                    input_tokens=usage.get("input_tokens"),
                    output_tokens=usage.get("output_tokens"),
                    thinking_tokens=usage.get("thinking_tokens"),
                    cached_tokens=usage.get("cached_tokens"),
                )
                session.add(
                    ApiUsageEvent(
                        id=event_id,
                        timestamp=timestamp,
                        exam_id=run.exam_id,
                        submission_id=record.get("key"),
                        request_purpose="STUDENT_GRADING_AI_STUDIO_BATCH",
                        model_name=run.model_name,
                        api_key_masked="AI Studio free tier",
                        input_tokens=usage.get("input_tokens"),
                        output_tokens=usage.get("output_tokens"),
                        total_tokens=usage.get("total_tokens"),
                        thinking_tokens=usage.get("thinking_tokens"),
                        cached_tokens=usage.get("cached_tokens"),
                        duration_ms=0,
                        success=0 if error_text else 1,
                        error_code=error_text,
                        retry_attempt=0,
                        estimated_cost_usd=cost,
                        pricing_version=pricing_version,
                        is_mock=0,
                        is_paid_tier=0,
                    )
                )
            session.commit()

    # ------------------------------------------------------------------- state

    @staticmethod
    def _set_status(run_id: str, status: str) -> None:
        with get_session() as session:
            current = session.scalar(
                select(AIStudioBatchRun).where(AIStudioBatchRun.id == run_id)
            )
            if current:
                current.status = status
                current.updated_at = get_iso_now()
            session.commit()

    def _fail_run(self, run_id: str, message: str, *, rollback: bool) -> None:
        """Terminate a run; ``rollback`` returns unfinished submissions to the queue."""
        with get_session() as session:
            run = session.scalar(select(AIStudioBatchRun).where(AIStudioBatchRun.id == run_id))
            if not run:
                return
            submission_ids = list(json.loads(run.request_keys_json or "{}").values())
            exam_id = run.exam_id
            batch_ids = json.loads(run.batch_ids_json or "[]")
            now_iso = get_iso_now()
            run.status = "FAILED"
            run.last_error = message[:1000]
            run.completed_at = now_iso
            run.updated_at = now_iso
            if rollback:
                for submission_id in submission_ids:
                    session.execute(
                        update(Submission)
                        .where(
                            Submission.id == submission_id,
                            Submission.status == "PROCESSING",
                        )
                        .values(
                            status="QUEUED",
                            error_message=message[:500],
                            updated_at=now_iso,
                        )
                    )
                    session.execute(
                        update(EvaluationQueue)
                        .where(
                            EvaluationQueue.submission_id == submission_id,
                            EvaluationQueue.status == "PROCESSING",
                        )
                        .values(
                            status="QUEUED",
                            last_error=message[:500],
                            claimed_by_worker=None,
                            claimed_at=None,
                            updated_at=now_iso,
                        )
                    )
            session.commit()

        # Closed above on purpose: these helpers open their own sessions, and nesting
        # them under the run transaction would hold two connections for one write.
        if not rollback:
            for submission_id in submission_ids:
                if self._submission_status(submission_id) not in (*_GRADED_STATUSES, "FAILED"):
                    self._mark_submission_failed(submission_id, message)
        self._refresh_exam_and_batches(exam_id, batch_ids)

    @staticmethod
    def _mark_submissions_failed(session, submissions, message: str, now: str) -> None:
        for sub in submissions:
            sub.status = "FAILED"
            sub.error_message = message[:500]
            sub.updated_at = now
            session.execute(
                update(EvaluationQueue)
                .where(EvaluationQueue.submission_id == sub.id)
                .values(status="FAILED", last_error=message[:500], updated_at=now)
            )

    @staticmethod
    def _submission_status(submission_id: str) -> Optional[str]:
        with get_session() as session:
            return session.scalar(
                select(Submission.status).where(Submission.id == submission_id)
            )

    @staticmethod
    def _mark_queue_completed(submission_id: str) -> None:
        now = get_iso_now()
        with get_session() as session:
            session.execute(
                update(EvaluationQueue)
                .where(
                    EvaluationQueue.submission_id == submission_id,
                    EvaluationQueue.status == "PROCESSING",
                )
                .values(status="COMPLETED", updated_at=now, last_error=None)
            )
            session.commit()

    def _mark_submission_failed(self, submission_id: str, message: str) -> None:
        now = get_iso_now()
        with get_session() as session:
            session.execute(
                update(Submission)
                .where(
                    Submission.id == submission_id,
                    Submission.status.in_(("PROCESSING", "QUEUED")),
                )
                .values(status="FAILED", error_message=message[:500], updated_at=now)
            )
            session.execute(
                update(EvaluationQueue)
                .where(
                    EvaluationQueue.submission_id == submission_id,
                    EvaluationQueue.status.in_(("PROCESSING", "QUEUED")),
                )
                .values(status="FAILED", last_error=message[:500], updated_at=now)
            )
            session.commit()

    @staticmethod
    def _refresh_exam_and_batches(exam_id: str, batch_ids) -> None:
        from backend.app.worker.queue_worker import queue_worker

        for batch_id in set(filter(None, batch_ids)):
            queue_worker._update_batch_progress(batch_id)
        queue_worker._update_exam_evaluation_status(exam_id)


def uuid_hex() -> str:
    import uuid

    return uuid.uuid4().hex[:16]


ai_studio_batch_worker = AIStudioBatchWorker()
