"""End-to-end coverage for the free AI Studio batch grading path.

The previous attempt at this feature shipped 1,200 lines that could never run:
its submit payload was rejected by the SDK and its result parser read a field
that does not exist. These tests fail on exactly those two mistakes, plus the
state-machine bugs that made a run unrecoverable.
"""

import json
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient
from google.genai import types

from backend.app.config import settings
from backend.app.db.base import Base
from backend.app.db.models import (
    AIStudioBatchRun,
    EvaluationQueue,
    Exam,
    RubricVersion,
    Submission,
)
from backend.app.db.session import get_db
from backend.app.main import app
from backend.app.gemini.ai_studio_batch_client import (
    build_inlined_request,
    parse_grading_response,
)
from backend.app.schemas import CompactStudentGradingResult
from backend.app.services.auth import require_root_admin
from backend.app.worker import ai_studio_batch_worker as worker_module
from backend.app.worker.ai_studio_batch_worker import AIStudioBatchWorker

RUBRIC = {
    "exam_title": "Batch Physics",
    "subject": "Physics",
    "total_marks": 4,
    "questions": [
        {
            "question_id": "Q1",
            "question_text": "State Newton's second law.",
            "max_marks": 4,
            "official_answer": "F = ma",
            "criteria": [{"criterion_id": "C1", "description": "Formula", "marks": 4}],
        }
    ],
}

GRADING_PAYLOAD = {
    "submission_identifier": "sub-0",
    "student_name_detected": "Aarav",
    "roll_number_detected": "1",
    "answers": [
        {
            "question_id": "Q1",
            "page_number": 1,
            "extracted_student_answer": "F = ma",
            "max_marks": 4,
            "criterion_scores": [
                {
                    "criterion_id": "C1",
                    "description": "Formula",
                    "max_marks": 4,
                    "awarded_marks": 4,
                    "evidence": 'PASS | QUOTE: "F = ma"',
                }
            ],
            "grading_rationale": "Correct formula.",
            "awarded_marks": 4,
            "transcription_uncertainty": 0.0,
            "grading_uncertainty": 0.0,
            "needs_review": False,
        }
    ],
}

STAMP = "2026-11-29T00:00:00+00:00"


def _stub_grading(monkeypatch, graded):
    """Mirror the real contract: grading persists answers and sets the submission status."""

    def fake(**kwargs):
        submission_id = kwargs["submission_id"]
        graded.append(submission_id)
        with worker_module.get_session() as session:
            session.execute(
                update(Submission)
                .where(Submission.id == submission_id)
                .values(status="COMPLETED")
            )
            session.commit()
        return {}

    monkeypatch.setattr(worker_module.grading_service, "enforce_invariants_and_save", fake)


def _provider_response(payload=GRADING_PAYLOAD):
    return SimpleNamespace(
        text=json.dumps(payload),
        usage_metadata=SimpleNamespace(
            prompt_token_count=1200,
            candidates_token_count=200,
            total_token_count=1400,
            thoughts_token_count=0,
            cached_content_token_count=0,
        ),
    )


@pytest.fixture
def batch_env(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)

    @contextmanager
    def session_context():
        with sessions() as session:
            yield session

    monkeypatch.setattr(settings, "AI_STUDIO_BATCH_ENABLED", True)
    monkeypatch.setattr(settings, "AI_STUDIO_BATCH_API_KEY", "test-key")
    monkeypatch.setattr(settings, "AI_STUDIO_BATCH_TEST_INSTITUTE_ONLY", True)
    monkeypatch.setattr(settings, "GEMINI_COMPACT_GRADING_OUTPUT", False)
    monkeypatch.setattr(worker_module, "get_session", session_context)
    monkeypatch.setattr(
        AIStudioBatchWorker,
        "_refresh_exam_and_batches",
        staticmethod(lambda *args, **kwargs: None),
    )
    yield sessions
    engine.dispose()


def _seed_exam(sessions, *, mode="AI_STUDIO_BATCH", submission_status="QUEUED", count=2):
    with sessions() as session:
        session.add(
            Exam(
                id="exam-as",
                institute_id="inst_test_institute",
                title="Batch Physics",
                subject="Physics",
                total_marks=4,
                status="RUBRIC_APPROVED",
                lifecycle_status="RUBRIC_APPROVED",
                evaluation_mode=mode,
            )
        )
        session.add(
            RubricVersion(
                id="rub-as",
                exam_id="exam-as",
                version_num=1,
                is_approved=1,
                rubric_data=json.dumps(RUBRIC),
            )
        )
        for index in range(count):
            submission_id = f"sub-{index}"
            session.add(
                Submission(
                    id=submission_id,
                    exam_id="exam-as",
                    student_name=f"Student {index}",
                    roll_number=str(index),
                    original_file_path="answer.pdf",
                    canonical_pdf_path="answer.pdf",
                    status=submission_status,
                )
            )
            session.add(
                EvaluationQueue(
                    id=f"q-{index}",
                    submission_id=submission_id,
                    exam_id="exam-as",
                    priority=100,
                    status=submission_status,
                    created_at=STAMP,
                    updated_at=STAMP,
                )
            )
        session.commit()


def _seed_run(sessions, *, status="SUBMITTED", count=2):
    _seed_exam(sessions, submission_status="PROCESSING", count=count)
    with sessions() as session:
        session.add(
            AIStudioBatchRun(
                id="asbr_1",
                exam_id="exam-as",
                status=status,
                provider_job_name="batches/abc123",
                model_name="gemini-3.8-flash",
                compact_output=0,
                request_keys_json=json.dumps(
                    {f"sub-{index}": f"sub-{index}" for index in range(count)}
                ),
                rubric_json=json.dumps(RUBRIC),
                batch_ids_json="[]",
                submitted_at=STAMP,
                created_at=STAMP,
                updated_at=STAMP,
            )
        )
        session.commit()


# --------------------------------------------------------------------- client


def test_inlined_request_validates_against_sdk_types(tmp_path):
    """The old version sent ``{"batch": {...}}`` and was rejected with extra_forbidden."""
    pdf = tmp_path / "answer.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")

    request = build_inlined_request(
        submission_id="sub-0",
        pdf_path=pdf,
        rubric_json=RUBRIC,
        model_name="gemini-3.8-flash",
    )

    assert isinstance(request, types.InlinedRequest)
    assert request.model == "gemini-3.8-flash"
    assert request.metadata == {"key": "sub-0"}
    assert request.config.response_mime_type == "application/json"

    source = types.BatchJobSource(inlined_requests=[request])
    assert len(source.inlined_requests) == 1


def test_parse_grading_response_reads_candidates_not_candidate():
    result = parse_grading_response(
        _provider_response(),
        submission_id="sub-0",
        rubric_json=RUBRIC,
        compact_output=False,
    )
    assert result.answers[0].question_id == "Q1"
    assert result.answers[0].awarded_marks == 4


# --------------------------------------------------------------------- worker


def test_submit_failure_returns_submissions_to_queue(batch_env, monkeypatch, tmp_path):
    """A pre-submit failure must not strand submissions in PROCESSING."""
    sessions = batch_env
    _seed_exam(sessions)
    pdf = tmp_path / "answer.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    monkeypatch.setattr(
        worker_module, "get_storage_service", lambda: SimpleNamespace(
            get_local_path_or_download=lambda _path: pdf
        )
    )

    class FailingClient:
        def submit(self, requests, display_name=None):
            raise RuntimeError("provider rejected the batch")

    worker = AIStudioBatchWorker()
    assert worker._submit_next_group(FailingClient()) is True

    with sessions() as session:
        run = session.scalar(select(AIStudioBatchRun))
        assert run is not None
        assert run.status == "FAILED"
        assert "provider rejected the batch" in (run.last_error or "")
        assert {sub.status for sub in session.scalars(select(Submission)).all()} == {"QUEUED"}
        assert {row.status for row in session.scalars(select(EvaluationQueue)).all()} == {"QUEUED"}


class _RetryableFailure(Exception):
    """Transient: no HTTP status attached."""


class _PreconditionFailure(Exception):
    code = 400

    def __str__(self):
        return "400 FAILED_PRECONDITION. {'error': {'code': 400, 'status': 'FAILED_PRECONDITION'}}"


def test_non_retryable_submit_failure_is_terminal(batch_env, monkeypatch, tmp_path):
    """400 FAILED_PRECONDITION must not be resubmitted (batch create is not idempotent)."""
    sessions = batch_env
    _seed_exam(sessions)
    pdf = tmp_path / "answer.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    monkeypatch.setattr(
        worker_module, "get_storage_service", lambda: SimpleNamespace(
            get_local_path_or_download=lambda _path: pdf
        )
    )

    class RejectingClient:
        calls = 0

        def submit(self, requests, display_name=None):
            RejectingClient.calls += 1
            raise _PreconditionFailure("billing required")

    worker = AIStudioBatchWorker()
    assert worker._submit_next_group(RejectingClient()) is True
    # Nothing left QUEUED, so a second pass must not build another run.
    assert worker._submit_next_group(RejectingClient()) is False
    assert RejectingClient.calls == 1

    with sessions() as session:
        assert {sub.status for sub in session.scalars(select(Submission)).all()} == {"FAILED"}
        run = session.scalar(select(AIStudioBatchRun))
        assert run.status == "FAILED"
        assert "will not succeed on retry" in (run.last_error or "")


def test_transient_submit_failure_rolls_back_and_backs_off(batch_env, monkeypatch, tmp_path):
    sessions = batch_env
    _seed_exam(sessions)
    pdf = tmp_path / "answer.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    monkeypatch.setattr(
        worker_module, "get_storage_service", lambda: SimpleNamespace(
            get_local_path_or_download=lambda _path: pdf
        )
    )

    class FlakyClient:
        def submit(self, requests, display_name=None):
            raise _RetryableFailure("timed out")

    worker = AIStudioBatchWorker()
    assert worker._submit_next_group(FlakyClient()) is True

    with sessions() as session:
        assert {sub.status for sub in session.scalars(select(Submission)).all()} == {"QUEUED"}
    assert worker._submit_backoff_until > time.monotonic()
    assert worker._consecutive_submit_failures == 1


def test_terminal_provider_failure_never_marks_succeeded(batch_env):
    sessions = batch_env
    _seed_run(sessions)

    class FailedJobClient:
        def get_job(self, name):
            return SimpleNamespace(state=SimpleNamespace(value="JOB_STATE_FAILED"))

    worker = AIStudioBatchWorker()
    run = worker._active_run()
    worker._handle_run(FailedJobClient(), run)

    with sessions() as session:
        stored = session.get(AIStudioBatchRun, "asbr_1")
        assert stored.status == "FAILED"
        assert stored.status != "SUCCEEDED"
        assert {sub.status for sub in session.scalars(select(Submission)).all()} == {"QUEUED"}


def test_reconcile_requires_every_row_before_succeeding(batch_env, monkeypatch):
    sessions = batch_env
    _seed_run(sessions, count=2)
    graded = []
    _stub_grading(monkeypatch, graded)

    class OneMissingRowClient:
        def results(self, name):
            return SimpleNamespace(), [
                {
                    "key": "sub-0",
                    "response": _provider_response(),
                    "error": None,
                    "usage": {
                        "input_tokens": 1200,
                        "output_tokens": 200,
                        "total_tokens": 1400,
                        "thinking_tokens": 0,
                        "cached_tokens": 0,
                    },
                }
            ]

    worker = AIStudioBatchWorker()
    worker._reconcile_run(OneMissingRowClient(), "asbr_1")

    assert graded == ["sub-0"]
    with sessions() as session:
        stored = session.get(AIStudioBatchRun, "asbr_1")
        assert stored.status == "PARTIAL"
        assert stored.status != "SUCCEEDED"
        statuses = {sub.id: sub.status for sub in session.scalars(select(Submission)).all()}
        assert statuses == {"sub-0": "COMPLETED", "sub-1": "FAILED"}


def test_reconcile_succeeds_when_every_row_is_graded(batch_env, monkeypatch):
    sessions = batch_env
    _seed_run(sessions)
    _stub_grading(monkeypatch, [])

    class HealthyClient:
        def results(self, name):
            return SimpleNamespace(), [
                {
                    "key": f"sub-{index}",
                    "response": _provider_response(),
                    "error": None,
                    "usage": {
                        "input_tokens": 1200,
                        "output_tokens": 200,
                        "total_tokens": 1400,
                        "thinking_tokens": 0,
                        "cached_tokens": 0,
                    },
                }
                for index in range(2)
            ]

    worker = AIStudioBatchWorker()
    worker._reconcile_run(HealthyClient(), "asbr_1")

    with sessions() as session:
        stored = session.get(AIStudioBatchRun, "asbr_1")
        assert stored.status == "SUCCEEDED"
        assert {sub.status for sub in session.scalars(select(Submission)).all()} == {"COMPLETED"}


# ------------------------------------------------------------------------ api


def test_api_toggle_is_gated_and_available_flag_is_exposed(batch_env, monkeypatch):
    sessions = batch_env
    client = TestClient(app)
    original_overrides = app.dependency_overrides.copy()

    def override_get_db():
        session = sessions()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_root_admin] = lambda: {"sub": "root-test"}
    try:
        _seed_exam(sessions, count=0)
        enabled = client.patch(
            "/api/exams/exam-as/evaluation-mode",
            json={"evaluation_mode": "AI_STUDIO_BATCH"},
        )
        assert enabled.status_code == 200
        assert enabled.json()["evaluation_mode"] == "AI_STUDIO_BATCH"

        with sessions() as session:
            assert session.get(Exam, "exam-as").evaluation_mode == "AI_STUDIO_BATCH"

        monkeypatch.setattr(settings, "AI_STUDIO_BATCH_ENABLED", False)
        disabled = client.patch(
            "/api/exams/exam-as/evaluation-mode",
            json={"evaluation_mode": "REALTIME"},
        )
        assert disabled.status_code == 200

        disabled = client.patch(
            "/api/exams/exam-as/evaluation-mode",
            json={"evaluation_mode": "AI_STUDIO_BATCH"},
        )
        assert disabled.status_code == 503
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)


# -------------------------------------------------------------------- compact

COMPACT_PAYLOAD = {
    "sn": "Aarav",
    "rn": "1",
    "a": [
        {
            "q": "Q1",
            "p": 1,
            "t": "F = ma",
            "c": [{"i": "C1", "e": 'PASS | QUOTE: "F = ma"', "m": 4}],
            "b": [{"p": 1, "x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0}],
            "g": "Correct formula.",
            "m": 4,
            "u": 0.0,
            "v": 0.0,
            "n": False,
        }
    ],
}


def _compact_provider_response():
    return SimpleNamespace(
        text=json.dumps(COMPACT_PAYLOAD),
        usage_metadata=SimpleNamespace(
            prompt_token_count=400,
            candidates_token_count=80,
            total_token_count=480,
            thoughts_token_count=0,
            cached_content_token_count=0,
        ),
    )


def test_compact_output_switches_schema_and_expands_back(tmp_path):
    """Compact grading must change the request schema and still yield canonical results."""
    pdf = tmp_path / "answer.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")

    request = build_inlined_request(
        submission_id="sub-0",
        pdf_path=pdf,
        rubric_json=RUBRIC,
        model_name="gemini-3.8-flash",
        compact_output=True,
    )
    assert request.config.response_schema is CompactStudentGradingResult
    assert "compact" in (request.config.system_instruction or "").lower()

    result = parse_grading_response(
        _compact_provider_response(),
        submission_id="sub-0",
        rubric_json=RUBRIC,
        compact_output=True,
    )

    assert result.answers[0].question_id == "Q1"
    assert result.answers[0].awarded_marks == 4
    # Description is resolved from the rubric during expansion, not taken from the model.
    assert result.answers[0].criterion_scores[0].description == "Formula"


def test_reconcile_uses_the_runs_stored_compact_flag(batch_env, monkeypatch):
    """A settings flip mid-flight must not mis-parse rows produced in compact format."""
    sessions = batch_env
    _seed_run(sessions)
    with sessions() as session:
        stored = session.get(AIStudioBatchRun, "asbr_1")
        stored.compact_output = 1
        session.commit()

    # The live setting disagrees with the run on purpose: reconcile must trust the run.
    monkeypatch.setattr(settings, "GEMINI_COMPACT_GRADING_OUTPUT", False)
    graded = []
    _stub_grading(monkeypatch, graded)

    class CompactResultClient:
        def results(self, name):
            return SimpleNamespace(), [
                {
                    "key": "sub-0",
                    "response": _compact_provider_response(),
                    "error": None,
                    "usage": {
                        "input_tokens": 400,
                        "output_tokens": 80,
                        "total_tokens": 480,
                        "thinking_tokens": 0,
                        "cached_tokens": 0,
                    },
                }
            ]

    worker = AIStudioBatchWorker()
    worker._reconcile_run(CompactResultClient(), "asbr_1")

    assert graded == ["sub-0"]
    with sessions() as session:
        assert session.get(Submission, "sub-0").status == "COMPLETED"
        assert session.get(AIStudioBatchRun, "asbr_1").status == "PARTIAL"
