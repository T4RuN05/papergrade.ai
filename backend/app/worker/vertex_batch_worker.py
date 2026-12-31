import json
import logging
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from sqlalchemy import and_, false, func, or_, select, update

from backend.app.config import settings
from backend.app.db.base import get_iso_now
from backend.app.db.models import (
    EvaluationQueue,
    Branch,
    Exam,
    RubricVersion,
    Submission,
    VertexBatchRun,
)
from backend.app.db.session import get_session
from backend.app.services.grading_service import grading_service
from backend.app.services.storage import get_storage_service
from backend.app.services.vertex_batch import (
    VertexBatchGateway,
    VertexBatchSubmission,
    parse_vertex_batch_output_record,
)
from backend.app.services.vertex_batch_telemetry import persist_vertex_batch_usage_events
from backend.app.services.batch_pilot import TEST_INSTITUTE_ID

logger = logging.getLogger(__name__)

_ACTIVE_RUN_STATES = (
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
)
_TERMINAL_PROVIDER_STATES = {
    "JOB_STATE_SUCCEEDED",
    "JOB_STATE_PARTIALLY_SUCCEEDED",
    "JOB_STATE_FAILED",
    "JOB_STATE_CANCELLED",
    "JOB_STATE_EXPIRED",
}


def _batch_institute_scope_filter():
    """Restrict batch selection to explicitly allowlisted or DB-enabled institutes."""
    if settings.VERTEX_BATCH_TEST_INSTITUTE_ONLY:
        allowed_ids = {TEST_INSTITUTE_ID}
    else:
        allowed_ids = set(settings.vertex_batch_allowed_institute_ids)
        try:
            from backend.app.services.institute_settings_service import (
                get_vertex_batch_db_overrides,
            )

            enabled_ids, disabled_ids = get_vertex_batch_db_overrides()
            allowed_ids = (allowed_ids | enabled_ids) - disabled_ids
        except Exception:
            pass
    allowed = sorted(allowed_ids)
    if not allowed:
        return false()
    return or_(
        Exam.institute_id.in_(allowed),
        and_(Exam.institute_id.is_(None), Branch.institute_id.in_(allowed)),
    )


class VertexBatchWorker:
    """On-demand worker for durable primary-grading Vertex Batch jobs."""

    def __init__(self):
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._wake_event = threading.Event()
        self._stop_event = threading.Event()

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def wake_up(self):
        with self._lock:
            if self.running:
                if not self._stop_event.is_set():
                    self._wake_event.set()
                return
            if not settings.VERTEX_BATCH_BUCKET:
                raise RuntimeError(
                    "VERTEX_BATCH_ENABLED is true but VERTEX_BATCH_BUCKET is empty."
                )
            self._wake_event.clear()
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run,
                daemon=True,
                name="VertexBatchWorker",
            )
            self._thread.start()
            logger.info("Vertex Batch worker started on demand.")

    def has_pending_jobs(self) -> bool:
        """Check durable runs and queued batch exams without starting an idle poller."""
        try:
            with get_session() as session:
                active_run = session.scalar(
                    select(VertexBatchRun.id)
                    .where(VertexBatchRun.status.in_(_ACTIVE_RUN_STATES))
                    .limit(1)
                )
                if active_run:
                    return settings.is_vertex_batch_credentials_configured
                if not settings.is_vertex_batch_configured:
                    return False

                stmt = (
                    select(func.count(Submission.id))
                    .join(Exam, Submission.exam_id == Exam.id)
                    .outerjoin(Branch, Exam.branch_id == Branch.id)
                    .outerjoin(EvaluationQueue, EvaluationQueue.submission_id == Submission.id)
                    .where(
                        Submission.status == "QUEUED",
                        func.coalesce(EvaluationQueue.evaluation_mode, Exam.evaluation_mode) == "VERTEX_BATCH",
                        _batch_institute_scope_filter(),
                    )
                )
                return bool(session.scalar(stmt))
        except Exception:
            logger.exception("Unable to check for pending Vertex Batch work on startup.")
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
        gateway = None
        while not self._stop_event.is_set():
            try:
                if gateway is None:
                    gateway = VertexBatchGateway()
                run = self._active_run()
                if run:
                    if run.status == "CANCELLING":
                        if not self._cancel_run(gateway, run.id):
                            self._stop_event.wait(max(1, settings.VERTEX_BATCH_POLL_SECONDS))
                        continue
                    if not run.provider_job_name:
                        is_unknown = run.status != "STAGING"
                        self._fail_unsubmitted_run(
                            run.id,
                            (
                                "Worker restarted while submitting to Vertex; "
                                "automatic resubmission was blocked to avoid duplicate billing."
                                if is_unknown
                                else "Worker restarted during staging before calling Vertex; safe to retry."
                            ),
                            unknown=is_unknown,
                        )
                        continue
                    if run.status == "RECONCILING":
                        self._reconcile_run(gateway, run.id)
                        continue
                    if self._poll_run(gateway, run):
                        continue
                    self._stop_event.wait(max(1, settings.VERTEX_BATCH_POLL_SECONDS))
                    continue

                if not self._submit_next_group(gateway):
                    with self._lock:
                        if self._stop_event.is_set():
                            self._thread = None
                            return
                        if self._wake_event.is_set():
                            self._wake_event.clear()
                            continue
                        self._thread = None
                    logger.info("No queued submissions remain; Vertex Batch worker is dormant.")
                    return
            except Exception:
                logger.exception("Vertex Batch worker iteration failed.")
                if self._stop_event.wait(max(1, settings.VERTEX_BATCH_POLL_SECONDS)):
                    return

    @staticmethod
    def _active_run() -> Optional[VertexBatchRun]:
        with get_session() as session:
            run = session.scalar(
                select(VertexBatchRun)
                .where(VertexBatchRun.status.in_(_ACTIVE_RUN_STATES))
                .order_by(VertexBatchRun.created_at.asc())
                .limit(1)
            )
            if run:
                session.expunge(run)
            return run

    def _submit_next_group(self, gateway: VertexBatchGateway) -> bool:
        if not settings.is_vertex_batch_configured:
            return False
        now = get_iso_now()
        with get_session() as session:
            institute_scope = _batch_institute_scope_filter()
            first = session.scalar(
                select(Submission)
                .join(Exam, Submission.exam_id == Exam.id)
                .outerjoin(Branch, Exam.branch_id == Branch.id)
                .outerjoin(EvaluationQueue, EvaluationQueue.submission_id == Submission.id)
                .where(
                    Submission.status == "QUEUED",
                    func.coalesce(EvaluationQueue.evaluation_mode, Exam.evaluation_mode) == "VERTEX_BATCH",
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
                .outerjoin(EvaluationQueue, EvaluationQueue.submission_id == Submission.id)
                .where(
                    Submission.exam_id == exam_id,
                    Submission.status == "QUEUED",
                    func.coalesce(EvaluationQueue.evaluation_mode, Exam.evaluation_mode) == "VERTEX_BATCH",
                    institute_scope,
                )
                .order_by(Submission.roll_number.asc(), Submission.created_at.asc())
                .with_for_update(of=Submission, skip_locked=True)
            ).all()
            seen_sub_ids = set()
            unique_submissions = []
            for sub in submissions:
                if sub.id not in seen_sub_ids:
                    seen_sub_ids.add(sub.id)
                    unique_submissions.append(sub)
            submissions = unique_submissions
            if not submissions:
                return False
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
                    "No approved rubric is available for Vertex Batch grading.",
                    now,
                )
                session.commit()
                self._refresh_exam_and_batches(exam_id, [sub.batch_id for sub in submissions])
                return True

            rubric_json = json.loads(rubric_row.rubric_data)
            queued_model = session.scalar(
                select(EvaluationQueue.vertex_batch_model)
                .where(
                    EvaluationQueue.submission_id.in_([sub.id for sub in submissions]),
                    EvaluationQueue.vertex_batch_model.isnot(None),
                )
                .order_by(EvaluationQueue.updated_at.desc())
                .limit(1)
            )
            exam_row = session.execute(
                select(Exam.vertex_batch_model, Exam.institute_id).where(Exam.id == exam_id)
            ).first()
            exam_model = exam_row[0] if exam_row else None
            exam_inst_id = exam_row[1] if exam_row else None
            from backend.app.services.institute_settings_service import get_institute_settings

            inst_default = get_institute_settings(
                exam_inst_id, db=session
            ).default_vertex_batch_model
            resolved_model = (
                queued_model or exam_model or inst_default or settings.VERTEX_BATCH_MODEL
            ).strip()
            run_id = f"vbr_{uuid.uuid4().hex[:16]}"
            mapping = {sub.id: sub.id for sub in submissions}
            batch_ids = sorted({sub.batch_id for sub in submissions if sub.batch_id})
            run = VertexBatchRun(
                id=run_id,
                exam_id=exam_id,
                status="STAGING",
                model_name=resolved_model,
                provider_location=settings.GCP_LOCATION or "global",
                compact_output=int(settings.GEMINI_COMPACT_GRADING_OUTPUT),
                request_keys_json=json.dumps(mapping),
                rubric_json=json.dumps(rubric_json, ensure_ascii=False),
                rubric_version_id=rubric_row.id,
                rubric_version_num=rubric_row.version_num,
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
                        claimed_by_worker=f"vertex-batch-{run_id}",
                        claimed_at=now,
                        updated_at=now,
                    )
                )
            submission_files = [
                (sub.id, sub.canonical_pdf_path)
                for sub in submissions
            ]
            session.commit()

        staged_inputs = []
        missing_submission_ids = []
        try:
            storage = get_storage_service()
        except Exception as error:
            logger.exception("Unable to initialize storage for Vertex Batch run %s.", run_id)
            self._fail_unsubmitted_run(run_id, str(error), unknown=False)
            self._refresh_exam_and_batches(exam_id, batch_ids)
            return True

        for submission_id, raw_pdf_path in submission_files:
            try:
                pdf_path = Path(raw_pdf_path) if raw_pdf_path else None
                if not pdf_path or not pdf_path.is_file():
                    pdf_path = storage.get_local_path_or_download(raw_pdf_path)
                if not pdf_path.is_file():
                    raise FileNotFoundError(
                        f"Canonical PDF missing or unreadable for submission {submission_id}."
                    )
                try:
                    from backend.app.services.pdf_service import PDFService
                    PDFService.normalize_landscape_pages_if_needed(
                        pdf_path=pdf_path,
                        submission_id=submission_id,
                        storage_key=raw_pdf_path,
                        exam_id=exam_id,
                    )
                except Exception as orient_exc:
                    logger.warning(
                        "Orientation check skipped for submission %s in Vertex Batch run %s (fail-open): %s",
                        submission_id,
                        run_id,
                        orient_exc,
                    )
                staged_inputs.append(
                    VertexBatchSubmission(
                        submission_id=submission_id,
                        pdf_path=pdf_path,
                        rubric_json=rubric_json,
                    )
                )
            except Exception as error:
                logger.warning(
                    "Skipping submission %s for Vertex Batch run %s: %s",
                    submission_id,
                    run_id,
                    error,
                )
                missing_submission_ids.append((submission_id, str(error)))

        if missing_submission_ids:
            for missing_id, message in missing_submission_ids:
                mapping.pop(missing_id, None)
                self._mark_submission_failed(
                    missing_id,
                    f"Could not stage PDF for Vertex Batch: {message}",
                )
            with get_session() as session:
                persisted_run = session.scalar(
                    select(VertexBatchRun).where(VertexBatchRun.id == run_id)
                )
                if persisted_run:
                    persisted_run.request_keys_json = json.dumps(mapping)
                    persisted_run.updated_at = get_iso_now()
                session.commit()
            if not staged_inputs:
                self._fail_unsubmitted_run(
                    run_id,
                    "No submission PDFs could be staged for Vertex Batch.",
                    unknown=False,
                )
                self._refresh_exam_and_batches(exam_id, batch_ids)
                return True

        # Transition STAGING -> SUBMITTING strictly before calling Vertex submit API
        # so a crash during staging requeues cleanly while a crash mid-submit locks safely.
        with get_session() as session:
            persisted_run = session.scalar(
                select(VertexBatchRun).where(VertexBatchRun.id == run_id)
            )
            if persisted_run:
                persisted_run.status = "SUBMITTING"
                persisted_run.updated_at = get_iso_now()
            session.commit()

        try:
            result = gateway.submit(
                staged_inputs,
                rubric_json,
                run_id=run_id,
                compact_output=bool(run.compact_output),
                model_name=resolved_model,
            )
        except (ValueError, FileNotFoundError) as error:
            logger.exception("Pre-flight error submitting Vertex Batch run %s.", run_id)
            self._fail_unsubmitted_run(run_id, str(error), unknown=False)
            self._refresh_exam_and_batches(exam_id, batch_ids)
            return True
        except Exception as error:
            logger.exception("Unable to submit Vertex Batch run %s.", run_id)
            self._fail_unsubmitted_run(run_id, str(error), unknown=True)
            self._refresh_exam_and_batches(exam_id, batch_ids)
            return True

        with get_session() as session:
            persisted_run = session.scalar(
                select(VertexBatchRun).where(VertexBatchRun.id == run_id)
            )
            if persisted_run:
                persisted_run.provider_job_name = result.job_name
                persisted_run.input_uri = result.input_uri
                persisted_run.output_uri = result.output_uri
                persisted_run.status = "SUBMITTED"
                persisted_run.submitted_at = get_iso_now()
                persisted_run.updated_at = get_iso_now()
            session.commit()
        logger.info(
            "Submitted Vertex Batch job %s for %s submissions.",
            result.job_name,
            len(staged_inputs),
        )
        return True

    def _cancel_run(self, gateway: VertexBatchGateway, run_id: str) -> bool:
        """Ask the provider to cancel an active job; returns False if it should be retried."""
        with get_session() as session:
            run = session.scalar(select(VertexBatchRun).where(VertexBatchRun.id == run_id))
            if not run:
                return True
            job_name = run.provider_job_name

        if not job_name:
            self._fail_unsubmitted_run(
                run_id,
                "Cancelled before the Vertex provider job was submitted.",
                unknown=False,
            )
            return True

        try:
            gateway.cancel(job_name)
        except Exception as error:
            logger.exception("Unable to cancel Vertex Batch job %s.", job_name)
            with get_session() as session:
                current = session.scalar(
                    select(VertexBatchRun).where(VertexBatchRun.id == run_id)
                )
                if current:
                    current.last_error = f"Provider cancellation failed: {error}"[:1000]
                    current.updated_at = get_iso_now()
                session.commit()
            return False

        with get_session() as session:
            current = session.scalar(
                select(VertexBatchRun).where(VertexBatchRun.id == run_id)
            )
            if current:
                current.status = "JOB_STATE_CANCELLING"
                current.updated_at = get_iso_now()
            session.commit()
        logger.info("Requested provider cancellation for Vertex Batch job %s.", job_name)
        return True

    def _poll_run(self, gateway: VertexBatchGateway, run: VertexBatchRun) -> bool:
        job = gateway.get_job(run.provider_job_name)
        provider_state = getattr(job.state, "value", str(job.state))
        if provider_state not in _TERMINAL_PROVIDER_STATES:
            with get_session() as session:
                current = session.scalar(
                    select(VertexBatchRun).where(VertexBatchRun.id == run.id)
                )
                if current:
                    current.status = provider_state
                    current.updated_at = get_iso_now()
                session.commit()
            return False

        if provider_state in ("JOB_STATE_SUCCEEDED", "JOB_STATE_PARTIALLY_SUCCEEDED"):
            with get_session() as session:
                current = session.scalar(
                    select(VertexBatchRun).where(VertexBatchRun.id == run.id)
                )
                if current:
                    current.status = "RECONCILING"
                    current.updated_at = get_iso_now()
                session.commit()
            self._reconcile_run(gateway, run.id)
            return True

        self._fail_run(
            run.id,
            f"Vertex Batch job reached terminal state {provider_state}.",
        )
        self._cleanup_staged_objects(
            gateway,
            run.id,
            run.input_uri,
            run.output_uri,
        )
        return True

    def _reconcile_run(self, gateway: VertexBatchGateway, run_id: str):
        with get_session() as session:
            run = session.scalar(select(VertexBatchRun).where(VertexBatchRun.id == run_id))
            if not run:
                return
            session.expunge(run)

        try:
            mapping = json.loads(run.request_keys_json)
            rubric_json = json.loads(run.rubric_json)
            records = gateway.read_output_records(run.output_uri or "")
        except Exception as error:
            logger.exception("Unable to read Vertex output for run %s.", run_id)
            self._fail_run(run_id, f"Could not read Vertex output: {error}")
            self._cleanup_staged_objects(
                gateway,
                run_id,
                run.input_uri,
                run.output_uri,
            )
            return

        try:
            with get_session() as session:
                persist_vertex_batch_usage_events(
                    session,
                    run=run,
                    records=records,
                    request_mapping=mapping,
                )
        except Exception:
            logger.exception(
                "Unable to persist Vertex Batch usage telemetry for run %s; "
                "continuing grading reconciliation.",
                run_id,
            )

        results_by_key: Dict[str, Dict[str, Any]] = {}
        duplicate_keys = set()
        for record in records:
            key = record.get("key")
            if not isinstance(key, str) or key not in mapping:
                logger.error("Ignoring unmapped Vertex output row for run %s.", run_id)
                continue
            if key in results_by_key:
                duplicate_keys.add(key)
            else:
                results_by_key[key] = record

        for request_key, submission_id in mapping.items():
            submission_status = self._submission_status(submission_id)
            if submission_status in ("COMPLETED", "NEEDS_REVIEW"):
                self._mark_queue_completed(submission_id)
                continue
            if submission_status == "FAILED":
                self._mark_queue_failed(submission_id)
                continue
            if request_key in duplicate_keys:
                self._mark_submission_failed(
                    submission_id,
                    "Vertex Batch returned duplicate rows for this request key.",
                )
                continue
            record = results_by_key.get(request_key)
            if record is None:
                self._mark_submission_failed(
                    submission_id,
                    "Vertex Batch completed without returning this submission's request key.",
                )
                continue
            try:
                parsed_key, grading_result = parse_vertex_batch_output_record(
                    record,
                    rubric_json,
                    compact_output=bool(run.compact_output),
                )
                if parsed_key != submission_id:
                    raise ValueError("Vertex output key did not match the persisted submission mapping.")
                preserve_overrides = True
                force_review = False
                with get_session() as session:
                    q_row = session.scalar(
                        select(EvaluationQueue)
                        .where(EvaluationQueue.submission_id == submission_id)
                        .order_by(EvaluationQueue.updated_at.desc())
                        .limit(1)
                    )
                    if q_row is not None:
                        preserve_overrides = bool(q_row.preserve_manual_overrides)
                        force_review = bool(q_row.force_needs_review)

                grading_service.enforce_invariants_and_save(
                    submission_id=submission_id,
                    exam_id=run.exam_id,
                    grading_result=grading_result,
                    rubric_data=rubric_json,
                    rubric_version_id=run.rubric_version_id,
                    rubric_version_num=run.rubric_version_num,
                    preserve_manual_overrides=preserve_overrides,
                    force_needs_review=force_review,
                )
                now = get_iso_now()
                with get_session() as session:
                    session.execute(
                        update(EvaluationQueue)
                        .where(EvaluationQueue.submission_id == submission_id)
                        .values(status="COMPLETED", updated_at=now, last_error=None)
                    )
                    session.commit()
            except Exception as error:
                logger.exception(
                    "Failed to reconcile Vertex output for submission %s.",
                    submission_id,
                )
                self._mark_submission_failed(submission_id, str(error))

        failures = self._count_failed(mapping.values())
        with get_session() as session:
            current = session.scalar(select(VertexBatchRun).where(VertexBatchRun.id == run_id))
            if current:
                current.status = "PARTIAL" if failures else "SUCCEEDED"
                current.completed_at = get_iso_now()
                current.updated_at = current.completed_at
                if failures:
                    current.last_error = f"{failures} submission(s) failed output reconciliation."
            session.commit()

        batch_ids = json.loads(run.batch_ids_json or "[]")
        self._refresh_exam_and_batches(run.exam_id, batch_ids)
        self._cleanup_staged_objects(
            gateway,
            run_id,
            run.input_uri,
            run.output_uri,
        )

    @staticmethod
    def _cleanup_staged_objects(
        gateway: VertexBatchGateway,
        run_id: str,
        input_uri: Optional[str],
        output_uri: Optional[str],
    ):
        try:
            gateway.cleanup_run(input_uri=input_uri, output_uri=output_uri)
        except Exception:
            logger.exception(
                "Could not remove temporary GCS objects for Vertex Batch run %s.",
                run_id,
            )

    @staticmethod
    def _submission_status(submission_id: str) -> Optional[str]:
        with get_session() as session:
            return session.scalar(
                select(Submission.status).where(Submission.id == submission_id)
            )

    @staticmethod
    def _mark_queue_completed(submission_id: str):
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

    @staticmethod
    def _mark_queue_failed(submission_id: str):
        now = get_iso_now()
        with get_session() as session:
            session.execute(
                update(EvaluationQueue)
                .where(
                    EvaluationQueue.submission_id == submission_id,
                    EvaluationQueue.status == "PROCESSING",
                )
                .values(status="FAILED", updated_at=now)
            )
            session.commit()

    @staticmethod
    def _count_failed(submission_ids) -> int:
        with get_session() as session:
            return session.scalar(
                select(func.count(Submission.id))
                .where(
                    Submission.id.in_(list(submission_ids)),
                    Submission.status == "FAILED",
                )
            ) or 0

    def _mark_submission_failed(self, submission_id: str, message: str):
        now = get_iso_now()
        with get_session() as session:
            session.execute(
                update(Submission)
                .where(
                    Submission.id == submission_id,
                    Submission.status == "PROCESSING",
                )
                .values(status="FAILED", error_message=message[:500], updated_at=now)
            )
            session.execute(
                update(EvaluationQueue)
                .where(
                    EvaluationQueue.submission_id == submission_id,
                    EvaluationQueue.status == "PROCESSING",
                )
                .values(status="FAILED", last_error=message[:500], updated_at=now)
            )
            session.commit()

    def _fail_unsubmitted_run(self, run_id: str, message: str, *, unknown: bool):
        with get_session() as session:
            run = session.scalar(select(VertexBatchRun).where(VertexBatchRun.id == run_id))
            if not run:
                return
            submission_ids = list(json.loads(run.request_keys_json).values())
            exam_id = run.exam_id
            batch_ids = json.loads(run.batch_ids_json or "[]")
            run.status = "SUBMISSION_UNKNOWN" if unknown else "FAILED"
            run.last_error = message[:1000]
            run.completed_at = get_iso_now()
            run.updated_at = run.completed_at
            session.commit()
        for submission_id in submission_ids:
            self._mark_submission_failed(submission_id, message)
        self._refresh_exam_and_batches(exam_id, batch_ids)

    def _fail_run(self, run_id: str, message: str):
        with get_session() as session:
            run = session.scalar(select(VertexBatchRun).where(VertexBatchRun.id == run_id))
            if not run:
                return
            submission_ids = list(json.loads(run.request_keys_json).values())
            run.status = "FAILED"
            run.last_error = message[:1000]
            run.completed_at = get_iso_now()
            run.updated_at = run.completed_at
            exam_id = run.exam_id
            batch_ids = json.loads(run.batch_ids_json or "[]")
            session.commit()
        for submission_id in submission_ids:
            if self._submission_status(submission_id) not in (
                "COMPLETED",
                "NEEDS_REVIEW",
                "FAILED",
            ):
                self._mark_submission_failed(submission_id, message)
        self._refresh_exam_and_batches(exam_id, batch_ids)

    @staticmethod
    def _mark_submissions_failed(session, submissions, message: str, now: str):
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
    def _refresh_exam_and_batches(exam_id: str, batch_ids):
        from backend.app.worker.queue_worker import queue_worker

        for batch_id in set(filter(None, batch_ids)):
            queue_worker._update_batch_progress(batch_id)
        queue_worker._update_exam_evaluation_status(exam_id)


vertex_batch_worker = VertexBatchWorker()
