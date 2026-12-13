from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db.base import Base
from backend.app.db.models import Submission, SubmissionWindow
from backend.app.routers.submissions import _verify_student_exam_eligibility


def _make_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_initial_submission_window_reopen_scope_defaults_none():
    win = SubmissionWindow(
        id="win_1",
        exam_id="exam_1",
        window_number=1,
        opened_at="2026-12-13T08:00:00+00:00",
        deadline_at="2026-12-13T08:15:00+00:00",
        grace_deadline_at="2026-12-13T08:17:00+00:00",
        status="OPEN",
    )
    assert win.reopen_scope is None


def test_window_1_allows_replacement_even_with_legacy_unsubmitted_only_scope():
    db = _make_db()
    db.add(
        Submission(
            id="sub_1",
            exam_id="exam_1",
            student_id="stu_1",
            student_name="Akshara Padia",
            roll_number="C25-KVIE-003",
            submission_status="SUBMITTED",
            original_file_path="submissions/exam_1/sub_1.pdf",
            canonical_pdf_path="submissions/exam_1/sub_1.pdf",
        )
    )
    db.commit()

    exam = SimpleNamespace(id="exam_1", batch_scope="ALL", batch_ids=None)
    # Must NOT raise 403 on initial Window #1 (window_number=1, no reopen_reason)
    _verify_student_exam_eligibility(
        exam=exam,
        window_reopen_scope="UNSUBMITTED_ONLY",
        clean_roll="C25-KVIE-003",
        student_id="stu_1",
        batch_id=None,
        current_user_id="usr_1",
        db=db,
        window_number=1,
        window_reopen_reason=None,
    )


def test_reopened_unsubmitted_only_window_blocks_prior_and_allows_current():
    db = _make_db()
    db.add(
        Submission(
            id="sub_prior",
            exam_id="exam_1",
            student_id="stu_1",
            student_name="Aarav Mehta",
            roll_number="C25-KVIE-001",
            submission_status="SUBMITTED",
            submitted_at="2026-12-13T13:00:00+00:00",
            original_file_path="submissions/exam_1/sub_prior.pdf",
            canonical_pdf_path="submissions/exam_1/sub_prior.pdf",
        )
    )
    db.add(
        Submission(
            id="sub_current",
            exam_id="exam_1",
            student_id="stu_2",
            student_name="Diya Sharma",
            roll_number="C25-KVIE-002",
            submission_status="SUBMITTED",
            submitted_at="2026-12-13T13:35:00+00:00",
            original_file_path="submissions/exam_1/sub_current.pdf",
            canonical_pdf_path="submissions/exam_1/sub_current.pdf",
        )
    )
    db.commit()

    exam = SimpleNamespace(id="exam_1", batch_scope="ALL", batch_ids=None)
    win_opened_at = "2026-12-13T13:30:00+00:00"

    # Prior-window student is blocked
    with pytest.raises(HTTPException) as exc:
        _verify_student_exam_eligibility(
            exam=exam,
            window_reopen_scope="UNSUBMITTED_ONLY",
            clean_roll="C25-KVIE-001",
            student_id="stu_1",
            batch_id=None,
            current_user_id="usr_1",
            db=db,
            window_number=2,
            window_reopen_reason="Latecomers",
            window_opened_at=win_opened_at,
        )
    assert exc.value.status_code == 403

    # Student who submitted DURING this reopened window can replace their sheet
    _verify_student_exam_eligibility(
        exam=exam,
        window_reopen_scope="UNSUBMITTED_ONLY",
        clean_roll="C25-KVIE-002",
        student_id="stu_2",
        batch_id=None,
        current_user_id="usr_2",
        db=db,
        window_number=2,
        window_reopen_reason="Latecomers",
        window_opened_at=win_opened_at,
    )
