from contextlib import contextmanager
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.db.base import Base, get_iso_now
from backend.app.db.models import (
    Answer,
    Batch,
    Branch,
    Exam,
    EvaluationQueue,
    Institute,
    Notification,
    RubricVersion,
    Student,
    Submission,
    User,
)
from backend.app.db.session import get_db
from backend.app.main import app
from backend.app.routers import exams as exams_router
from backend.app.schemas import GradedAnswerItem, StudentGradingExtractionResult
from backend.app.services import grading_service as grading_service_module
from backend.app.services import notification_service as notification_service_module
from backend.app.services.auth import require_root_admin
from backend.app.worker import queue_worker as queue_worker_module


@pytest.fixture
def reeval_client(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_sessions = sessionmaker(bind=engine, expire_on_commit=False)

    @contextmanager
    def fake_get_session():
        session = test_sessions()
        try:
            yield session
        finally:
            session.close()

    monkeypatch.setattr(exams_router, "get_session", fake_get_session, raising=False)
    monkeypatch.setattr(grading_service_module, "get_session", fake_get_session)
    monkeypatch.setattr(notification_service_module, "get_session", fake_get_session)
    from backend.app.services import exam_service as exam_service_module
    monkeypatch.setattr(exam_service_module, "get_session", fake_get_session)
    monkeypatch.setattr(queue_worker_module.queue_worker, "wake_up", lambda: None)
    monkeypatch.setattr(
        grading_service_module.GradingService,
        "regenerate_annotated_pdf_async",
        staticmethod(lambda *args, **kwargs: None),
        raising=False,
    )

    previous_overrides = app.dependency_overrides.copy()

    def override_get_db():
        session = test_sessions()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_root_admin] = lambda: {"sub": "root-test", "role": "ROOT_ADMIN"}
    yield TestClient(app), test_sessions
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous_overrides)
    engine.dispose()


def _seed_exam_with_submissions(session, *, is_published: bool = False):
    now = get_iso_now()
    inst = Institute(id="inst_test_institute", name="TEST INSTITUTE", code="TEST")
    branch = Branch(id="br_test", institute_id=inst.id, name="Test Branch", code="TST", city="Mumbai")
    batch = Batch(id="bat_test", branch_id=branch.id, name="Test Batch")
    session.add_all([inst, branch, batch])

    rubric_payload = {
        "total_exam_marks": 10.0,
        "questions": [
            {
                "question_id": "Q1",
                "max_marks": 10.0,
                "question_text": "Define Newton's second law.",
                "criteria": [],
            }
        ],
    }
    exam = Exam(
        id="exam-reeval-1",
        institute_id=inst.id,
        branch_id=branch.id,
        title="Physics Re-eval Test",
        subject="Physics",
        total_marks=10.0,
        answer_key_path="exams/exam-reeval-1/answer_key.pdf",
        current_rubric_version_id="rub-v2",
        status="PUBLISHED" if is_published else "EVALUATED",
        lifecycle_status="PUBLISHED" if is_published else "EVALUATED",
        is_published=1 if is_published else 0,
    )
    rv1 = RubricVersion(
        id="rub-v1",
        exam_id=exam.id,
        version_num=1,
        is_approved=0,
        rubric_data=json.dumps(rubric_payload),
        created_at=now,
    )
    rv2 = RubricVersion(
        id="rub-v2",
        exam_id=exam.id,
        version_num=2,
        is_approved=1,
        rubric_data=json.dumps(rubric_payload),
        created_at=now,
    )
    session.add_all([exam, rv1, rv2])

    u1 = User(id="usr-1", email="s1@test.local", password_hash="x", role="STUDENT", full_name="Student One", institute_id=inst.id)
    u2 = User(id="usr-2", email="s2@test.local", password_hash="x", role="STUDENT", full_name="Student Two", institute_id=inst.id)
    st1 = Student(id="stu-1", user_id=u1.id, batch_id=batch.id, student_id_num="1001", roll_number="001", full_name="Student One")
    st2 = Student(id="stu-2", user_id=u2.id, batch_id=batch.id, student_id_num="1002", roll_number="002", full_name="Student Two")
    session.add_all([u1, u2, st1, st2])

    pub_status = "PUBLISHED" if is_published else "UNPUBLISHED"
    sub1 = Submission(
        id="sub-1",
        exam_id=exam.id,
        student_id=st1.id,
        student_name="Student One",
        roll_number="001",
        original_file_path="sub1.pdf",
        canonical_pdf_path="sub1.pdf",
        submission_status="SUBMITTED",
        status="COMPLETED",
        publication_status=pub_status,
        total_awarded_marks=6.0,
        max_marks=10.0,
        percentage=60.0,
        is_manual_override=1,
        graded_rubric_version_id="rub-v1",
        graded_rubric_version_num=1,
    )
    sub2 = Submission(
        id="sub-2",
        exam_id=exam.id,
        student_id=st2.id,
        student_name="Student Two",
        roll_number="002",
        original_file_path="sub2.pdf",
        canonical_pdf_path="sub2.pdf",
        submission_status="SUBMITTED",
        status="COMPLETED",
        publication_status=pub_status,
        total_awarded_marks=8.0,
        max_marks=10.0,
        percentage=80.0,
        graded_rubric_version_id="rub-v2",
        graded_rubric_version_num=2,
    )
    session.add_all([sub1, sub2])
    session.add(
        Answer(
            id="ans-manual-1",
            submission_id=sub1.id,
            question_id="Q1",
            extracted_text="Old answer",
            max_marks=10.0,
            awarded_marks=6.0,
            grading_rationale="Manual",
            is_manual_override=1,
            created_at=now,
            updated_at=now,
        )
    )
    session.commit()
    return rubric_payload


def test_reevaluate_selected_and_stale_rubric_with_qwen(reeval_client, monkeypatch):
    client, sessions = reeval_client
    monkeypatch.setattr(settings, "AI_GATEWAY_API_KEY", "test-gateway-key")
    with sessions() as s:
        _seed_exam_with_submissions(s, is_published=False)

    from backend.app.services.exam_service import exam_service
    detail = exam_service.get_exam("exam-reeval-1")
    assert detail is not None
    assert detail["stale_rubric_count"] == 1
    assert detail["current_rubric_version_num"] == 2

    res = client.post(
        "/api/exams/exam-reeval-1/reevaluate",
        json={
            "scope": "stale_rubric",
            "evaluation_mode": "REALTIME",
            "realtime_engine": "AI_GATEWAY_QWEN",
            "preserve_manual_overrides": False,
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["enqueued_papers"] == 1
    assert body["realtime_engine"] == "AI_GATEWAY_QWEN"

    with sessions() as s:
        sub1 = s.get(Submission, "sub-1")
        sub2 = s.get(Submission, "sub-2")
        assert sub1.status == "QUEUED"
        assert sub2.status == "COMPLETED"
        q1 = s.scalar(select(EvaluationQueue).where(EvaluationQueue.submission_id == "sub-1"))
        assert q1 is not None
        assert q1.evaluation_mode == "REALTIME"
        assert q1.realtime_engine == "AI_GATEWAY_QWEN"
        assert q1.preserve_manual_overrides == 0
        assert q1.force_needs_review == 0


def test_published_paper_reeval_holds_in_needs_review_and_notifies_before_after_on_republish(reeval_client):
    client, sessions = reeval_client
    with sessions() as s:
        rubric_payload = _seed_exam_with_submissions(s, is_published=True)

    # 1. Trigger re-evaluation for sub-1 only (previously published at 6/10)
    res = client.post(
        "/api/exams/exam-reeval-1/reevaluate",
        json={
            "scope": "selected",
            "submission_ids": ["sub-1"],
            "evaluation_mode": "REALTIME",
            "realtime_engine": "GEMINI_POOL",
            "preserve_manual_overrides": False,
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["had_published_papers"] is True

    with sessions() as s:
        sub1 = s.get(Submission, "sub-1")
        exam = s.get(Exam, "exam-reeval-1")
        q1 = s.scalar(select(EvaluationQueue).where(EvaluationQueue.submission_id == "sub-1"))
        assert sub1.publication_status == "UNPUBLISHED"
        assert sub1.previous_published_marks == 6.0
        assert sub1.previous_published_max_marks == 10.0
        assert sub1.needs_republish_notification == 1
        assert exam.is_published == 0
        assert q1.force_needs_review == 1

    # 2. Simulate grading completion: old manual override is cleared & paper is forced into NEEDS_REVIEW
    grading_result = StudentGradingExtractionResult(
        answers=[
            GradedAnswerItem(
                question_id="Q1",
                page_number=1,
                extracted_student_answer="F = ma",
                max_marks=10.0,
                awarded_marks=9.0,
                grading_rationale="Full formula stated.",
                needs_review=False,
                is_missing=False,
                regions=[],
            )
        ]
    )
    grading_service_module.GradingService.process_submission(
        "sub-1",
        grading_result,
        rubric_payload,
        rubric_version_id="rub-v2",
        rubric_version_num=2,
        preserve_manual_overrides=False,
        force_needs_review=True,
    )

    with sessions() as s:
        sub1 = s.get(Submission, "sub-1")
        assert sub1.status == "NEEDS_REVIEW"
        assert sub1.total_awarded_marks == 9.0
        assert sub1.graded_rubric_version_id == "rub-v2"
        assert sub1.graded_rubric_version_num == 2
        assert sub1.is_manual_override == 0

    # 3. Publishing while NEEDS_REVIEW is blocked
    pub_blocked = client.post("/api/exams/exam-reeval-1/publish-results")
    assert pub_blocked.status_code == 400

    # 4. Admin clears review and republishes
    with sessions() as s:
        sub1 = s.get(Submission, "sub-1")
        sub1.status = "COMPLETED"
        s.commit()

    pub_ok = client.post("/api/exams/exam-reeval-1/publish-results")
    assert pub_ok.status_code == 200, pub_ok.text

    with sessions() as s:
        sub1 = s.get(Submission, "sub-1")
        assert sub1.publication_status == "PUBLISHED"
        assert sub1.needs_republish_notification == 0
        notifs_u1 = s.scalars(select(Notification).where(Notification.user_id == "usr-1")).all()
        notifs_u2 = s.scalars(select(Notification).where(Notification.user_id == "usr-2")).all()
        assert len(notifs_u1) == 1
        assert "6/10 -> 9/10" in notifs_u1[0].message
        # Student 2 was already published and NOT re-evaluated, so no duplicate notification
        assert len(notifs_u2) == 0


def test_unlock_rubric_preserves_evaluated_lifecycle(reeval_client):
    client, sessions = reeval_client
    with sessions() as s:
        _seed_exam_with_submissions(s, is_published=False)

    from backend.app.services.exam_service import exam_service
    detail = exam_service.get_exam("exam-reeval-1")
    assert detail is not None
    assert detail["stale_rubric_count"] == 1
    assert detail["current_rubric_version_num"] == 2

    res = client.post("/api/exams/exam-reeval-1/rubric/unlock")
    assert res.status_code == 200, res.text
    with sessions() as s:
        exam = s.get(Exam, "exam-reeval-1")
        assert exam.status == "RUBRIC_DRAFT"
        assert exam.lifecycle_status == "EVALUATED"
