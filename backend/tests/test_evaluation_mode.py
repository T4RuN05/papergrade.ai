from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.db.base import Base, get_iso_now
from backend.app.db.models import AuditLog, Exam, RubricVersion, Submission, VertexBatchRun
from backend.app.db.session import get_db
from backend.app.main import app
from backend.app.routers import exams as exams_router
from backend.app.services.auth import require_root_admin
from backend.app.services.batch_pilot import vertex_batch_allowed_for_institute
from backend.app.worker import queue_worker as queue_worker_module
from backend.app.worker.vertex_batch_worker import VertexBatchWorker


@pytest.fixture
def evaluation_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_sessions = sessionmaker(bind=engine, expire_on_commit=False)
    previous_overrides = app.dependency_overrides.copy()

    def override_get_db():
        session = test_sessions()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_root_admin] = lambda: {"sub": "root-test"}
    yield TestClient(app), test_sessions
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous_overrides)
    engine.dispose()


def _create_exam(session, exam_id="exam-test", institute_id="inst_test_institute", status="DRAFT"):
    exam = Exam(
        id=exam_id,
        institute_id=institute_id,
        title="Batch Mode Test",
        subject="Physics",
        total_marks=10,
        status=status,
        lifecycle_status=status,
    )
    session.add(exam)
    session.commit()
    return exam


def _enable_batch(monkeypatch):
    monkeypatch.setattr(settings, "VERTEX_BATCH_ENABLED", True)
    monkeypatch.setattr(settings, "VERTEX_BATCH_BUCKET", "test-bucket")
    monkeypatch.setattr(settings, "GCP_PROJECT_ID", "test-project")
    monkeypatch.setattr(settings, "GCP_SERVICE_ACCOUNT_JSON", '{"type":"service_account"}')
    monkeypatch.setattr(
        settings,
        "VERTEX_BATCH_STORAGE_SERVICE_ACCOUNT_JSON",
        '{"type":"service_account"}',
    )
    monkeypatch.setattr(settings, "VERTEX_BATCH_TEST_INSTITUTE_ONLY", True)
    monkeypatch.setattr(
        settings, "VERTEX_BATCH_ALLOWED_INSTITUTE_IDS", "inst_test_institute"
    )


def test_root_admin_can_set_batch_mode_for_test_institute(evaluation_client, monkeypatch):
    _enable_batch(monkeypatch)
    client, test_sessions = evaluation_client
    with test_sessions() as session:
        _create_exam(session)

    response = client.patch(
        "/api/exams/exam-test/evaluation-mode",
        json={"evaluation_mode": "VERTEX_BATCH"},
    )

    assert response.status_code == 200
    assert response.json()["evaluation_mode"] == "VERTEX_BATCH"
    with test_sessions() as session:
        exam = session.get(Exam, "exam-test")
        audit = session.scalar(
            select(AuditLog).where(AuditLog.action == "UPDATE_EVALUATION_MODE")
        )
        assert exam.evaluation_mode == "VERTEX_BATCH"
        assert audit.user_id == "root-test"


def test_batch_mode_is_rejected_when_disabled_or_outside_test_institute(
    evaluation_client, monkeypatch
):
    client, test_sessions = evaluation_client
    with test_sessions() as session:
        _create_exam(session)

    monkeypatch.setattr(settings, "VERTEX_BATCH_ENABLED", False)
    disabled_response = client.patch(
        "/api/exams/exam-test/evaluation-mode",
        json={"evaluation_mode": "VERTEX_BATCH"},
    )
    assert disabled_response.status_code == 503

    _enable_batch(monkeypatch)
    monkeypatch.setattr(
        exams_router,
        "_effective_exam_institute_id",
        lambda db, exam: "outside-test-institute",
    )

    institute_response = client.patch(
        "/api/exams/exam-test/evaluation-mode",
        json={"evaluation_mode": "VERTEX_BATCH"},
    )
    assert institute_response.status_code == 403


def test_evaluation_mode_cannot_change_during_active_evaluation(evaluation_client):
    client, test_sessions = evaluation_client
    with test_sessions() as session:
        _create_exam(session, status="EVALUATING")

    response = client.patch(
        "/api/exams/exam-test/evaluation-mode",
        json={"evaluation_mode": "VERTEX_BATCH"},
    )

    assert response.status_code == 409


def test_workers_partition_queued_submissions_by_exam_mode(evaluation_client, monkeypatch):
    _, test_sessions = evaluation_client
    with test_sessions() as session:
        realtime_exam = _create_exam(session, exam_id="exam-realtime")
        batch_exam = _create_exam(session, exam_id="exam-batch")
        batch_exam.evaluation_mode = "VERTEX_BATCH"
        session.add_all(
            [
                Submission(
                    id="sub-realtime",
                    exam_id=realtime_exam.id,
                    student_name="Realtime Student",
                    roll_number="1",
                    original_file_path="answer.pdf",
                    canonical_pdf_path="answer.pdf",
                    status="QUEUED",
                ),
                Submission(
                    id="sub-batch",
                    exam_id=batch_exam.id,
                    student_name="Batch Student",
                    roll_number="2",
                    original_file_path="answer.pdf",
                    canonical_pdf_path="answer.pdf",
                    status="QUEUED",
                ),
            ]
        )
        session.commit()

    @contextmanager
    def session_context():
        with test_sessions() as session:
            yield session

    monkeypatch.setattr(queue_worker_module, "get_session", session_context)
    monkeypatch.setattr(
        "backend.app.worker.vertex_batch_worker.get_session",
        session_context,
    )
    worker = queue_worker_module.PersistentQueueWorker()

    claimed = worker._claim_next_job()
    assert claimed["id"] == "sub-realtime"

    _enable_batch(monkeypatch)
    assert VertexBatchWorker().has_pending_jobs()


def test_batch_start_dispatches_to_batch_worker_only(evaluation_client, monkeypatch):
    _enable_batch(monkeypatch)
    client, test_sessions = evaluation_client
    with test_sessions() as session:
        exam = _create_exam(session)
        exam.evaluation_mode = "VERTEX_BATCH"
        exam.answer_key_path = "answer-key.pdf"
        exam.current_rubric_version_id = "rub-approved"
        session.add(RubricVersion(
            id="rub-approved",
            exam_id=exam.id,
            version_num=1,
            is_approved=1,
            rubric_data='{"questions":[]}',
        ))
        session.add(Submission(
            id="sub-batch-start",
            exam_id=exam.id,
            student_name="TEST INSTITUTE Student",
            roll_number="1",
            original_file_path="answer.pdf",
            canonical_pdf_path="answer.pdf",
            status="UPLOADED",
        ))
        session.commit()

    calls = []
    monkeypatch.setattr(
        "backend.app.worker.vertex_batch_worker.vertex_batch_worker.wake_up",
        lambda: calls.append("batch"),
    )
    monkeypatch.setattr(
        "backend.app.worker.queue_worker.queue_worker.wake_up",
        lambda: calls.append("realtime"),
    )

    response = client.post("/api/exams/exam-test/start-evaluation")

    assert response.status_code == 200
    assert response.json()["evaluation_mode"] == "VERTEX_BATCH"
    assert calls == ["batch"]


def test_batch_status_and_cancel_are_durable(evaluation_client, monkeypatch):
    _, test_sessions = evaluation_client
    now = get_iso_now()
    with test_sessions() as session:
        _create_exam(session)
        session.add(VertexBatchRun(
            id="vbr-test",
            exam_id="exam-test",
            status="SUBMITTED",
            provider_job_name="projects/test/locations/global/batchPredictionJobs/1",
            model_name="gemini-3.8-flash",
            provider_location="global",
            request_keys_json="{}",
            rubric_json="{}",
            created_at=now,
            updated_at=now,
        ))
        session.commit()

    wakes = []
    monkeypatch.setattr(
        "backend.app.worker.vertex_batch_worker.vertex_batch_worker.wake_up",
        lambda: wakes.append("batch"),
    )

    with test_sessions() as session:
        status = exams_router.get_exam_evaluation_status(
            "exam-test", False, {"role": "ROOT_ADMIN"}, session
        )
        assert status["vertex_batch"]["status"] == "SUBMITTED"

        result = exams_router.cancel_vertex_batch_runs(
            "exam-test", {"sub": "root-test"}, session
        )
        assert result["cancelling_runs"] == 1
        assert session.get(VertexBatchRun, "vbr-test").status == "CANCELLING"

    assert wakes == ["batch"]


def test_pilot_guard_uses_explicit_allowlist(monkeypatch):
    _enable_batch(monkeypatch)

    assert vertex_batch_allowed_for_institute("inst_test_institute") is True
    assert vertex_batch_allowed_for_institute("inst_e1eeda3473c3") is False
    assert vertex_batch_allowed_for_institute("inst_other") is False

    # Relaxing the test-only switch alone does not enroll CATCH 25.
    monkeypatch.setattr(settings, "VERTEX_BATCH_TEST_INSTITUTE_ONLY", False)
    assert vertex_batch_allowed_for_institute("inst_e1eeda3473c3") is False
    assert vertex_batch_allowed_for_institute("inst_other") is False
    assert vertex_batch_allowed_for_institute("inst_test_institute") is True

    # Production is enabled only by adding it to the explicit allowlist.
    monkeypatch.setattr(
        settings,
        "VERTEX_BATCH_ALLOWED_INSTITUTE_IDS",
        "inst_test_institute,inst_e1eeda3473c3",
    )
    assert vertex_batch_allowed_for_institute("inst_e1eeda3473c3") is True
    assert vertex_batch_allowed_for_institute("inst_other") is False

    # The test-only switch always wins, even if the allowlist contains production.
    monkeypatch.setattr(settings, "VERTEX_BATCH_TEST_INSTITUTE_ONLY", True)
    assert vertex_batch_allowed_for_institute("inst_e1eeda3473c3") is False


def _enable_gateway(monkeypatch):
    monkeypatch.setattr(settings, "AI_GATEWAY_ENABLED", True)
    monkeypatch.setattr(settings, "AI_GATEWAY_API_KEY", "vck_test_key")
    monkeypatch.setattr(settings, "AI_GATEWAY_MODEL", "alibaba/qwen3.7-flash")


def test_root_admin_can_switch_realtime_engine(evaluation_client, monkeypatch):
    _enable_gateway(monkeypatch)
    client, test_sessions = evaluation_client
    with test_sessions() as session:
        _create_exam(session)

    response = client.patch(
        "/api/exams/exam-test/realtime-engine",
        json={"realtime_engine": "AI_GATEWAY_QWEN"},
    )

    assert response.status_code == 200
    assert response.json()["realtime_engine"] == "AI_GATEWAY_QWEN"
    with test_sessions() as session:
        exam = session.get(Exam, "exam-test")
        audit = session.scalar(
            select(AuditLog).where(AuditLog.action == "UPDATE_REALTIME_ENGINE")
        )
        assert exam.realtime_engine == "AI_GATEWAY_QWEN"
        assert exam.evaluation_mode == "REALTIME"
        assert audit.user_id == "root-test"


def test_realtime_engine_rejected_when_gateway_unconfigured(evaluation_client, monkeypatch):
    monkeypatch.setattr(settings, "AI_GATEWAY_ENABLED", False)
    client, test_sessions = evaluation_client
    with test_sessions() as session:
        _create_exam(session)

    response = client.patch(
        "/api/exams/exam-test/realtime-engine",
        json={"realtime_engine": "AI_GATEWAY_QWEN"},
    )

    assert response.status_code == 503
    with test_sessions() as session:
        assert session.get(Exam, "exam-test").realtime_engine == "GEMINI_POOL"


def test_realtime_engine_only_applies_to_realtime_exams(evaluation_client, monkeypatch):
    _enable_gateway(monkeypatch)
    client, test_sessions = evaluation_client
    with test_sessions() as session:
        exam = _create_exam(session)
        exam.evaluation_mode = "VERTEX_BATCH"
        session.commit()

    response = client.patch(
        "/api/exams/exam-test/realtime-engine",
        json={"realtime_engine": "AI_GATEWAY_QWEN"},
    )

    assert response.status_code == 409


def test_root_admin_can_switch_vertex_batch_model(evaluation_client, monkeypatch):
    monkeypatch.setattr(settings, "VERTEX_BATCH_ENABLED", True)
    monkeypatch.setattr(settings, "VERTEX_BATCH_BUCKET", "test-bucket")
    monkeypatch.setattr(settings, "VERTEX_BATCH_TEST_INSTITUTE_ONLY", True)
    monkeypatch.setattr(settings, "VERTEX_BATCH_ALLOWED_INSTITUTE_IDS", "inst_test_institute")
    monkeypatch.setattr(settings, "GCP_PROJECT_ID", "test-project")
    monkeypatch.setattr(settings, "GCP_SERVICE_ACCOUNT_JSON", '{"type":"service_account"}')

    client, test_sessions = evaluation_client
    with test_sessions() as session:
        exam = _create_exam(session)
        exam.evaluation_mode = "VERTEX_BATCH"
        session.commit()

    response = client.patch(
        "/api/exams/exam-test/vertex-batch-model",
        json={"vertex_batch_model": "gemini-3-flash-preview"},
    )
    assert response.status_code == 200
    assert response.json()["vertex_batch_model"] == "gemini-3-flash-preview"
    with test_sessions() as session:
        exam = session.get(Exam, "exam-test")
        audit = session.scalar(
            select(AuditLog).where(AuditLog.action == "UPDATE_VERTEX_BATCH_MODEL")
        )
        assert exam.vertex_batch_model == "gemini-3-flash-preview"
        assert audit is not None
        assert audit.user_id == "root-test"

    switch_back = client.patch(
        "/api/exams/exam-test/vertex-batch-model",
        json={"vertex_batch_model": "gemini-3.8-flash"},
    )
    assert switch_back.status_code == 200
    assert switch_back.json()["vertex_batch_model"] == "gemini-3.8-flash"


def test_vertex_batch_model_only_applies_to_batch_exams_and_blocks_published(
    evaluation_client, monkeypatch
):
    monkeypatch.setattr(settings, "VERTEX_BATCH_ENABLED", True)
    monkeypatch.setattr(settings, "VERTEX_BATCH_BUCKET", "test-bucket")
    monkeypatch.setattr(settings, "VERTEX_BATCH_TEST_INSTITUTE_ONLY", True)
    monkeypatch.setattr(settings, "VERTEX_BATCH_ALLOWED_INSTITUTE_IDS", "inst_test_institute")
    monkeypatch.setattr(settings, "GCP_PROJECT_ID", "test-project")
    monkeypatch.setattr(settings, "GCP_SERVICE_ACCOUNT_JSON", '{"type":"service_account"}')

    client, test_sessions = evaluation_client
    with test_sessions() as session:
        _create_exam(session)

    rt_resp = client.patch(
        "/api/exams/exam-test/vertex-batch-model",
        json={"vertex_batch_model": "gemini-3-flash-preview"},
    )
    assert rt_resp.status_code == 409

    with test_sessions() as session:
        exam = session.get(Exam, "exam-test")
        exam.evaluation_mode = "VERTEX_BATCH"
        exam.is_published = 1
        session.commit()

    pub_resp = client.patch(
        "/api/exams/exam-test/vertex-batch-model",
        json={"vertex_batch_model": "gemini-3-flash-preview"},
    )
    assert pub_resp.status_code == 409

