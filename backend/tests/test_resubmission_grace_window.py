from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from backend.app.config import settings
from backend.app.routers import submissions as submissions_router


def _make_exam(batch_scope="ALL", branch_id="br_test"):
    return SimpleNamespace(
        id="exam_grace_test",
        title="Grace Window Test",
        institute_id="inst_test_institute",
        branch_id=branch_id,
        batch_scope=batch_scope,
        batch_ids=None,
    )


def _mock_db_with_first_submitted(first_submitted_at, branch_id="br_test"):
    db = MagicMock()
    db.scalar.return_value = first_submitted_at
    row = MagicMock()
    row.first.return_value = (branch_id,)
    db.execute.return_value = row
    return db


def test_first_submission_allowed_with_no_prior_submission(monkeypatch):
    monkeypatch.setattr(submissions_router, "_get_first_window_submission_at", lambda **kw: None)
    db = _mock_db_with_first_submitted(None)
    submissions_router._verify_student_exam_eligibility(
        exam=_make_exam(),
        window_reopen_scope=None,
        clean_roll="TEST-001",
        student_id="stu_1",
        batch_id="batch_1",
        current_user_id="usr_1",
        db=db,
        window_number=1,
        window_opened_at=(datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat(),
        current_user_role="STUDENT",
        allow_confirm_buffer=False,
    )


def test_unlimited_replacements_within_7_minutes_allowed(monkeypatch):
    # Original first submission was 5 minutes ago (still within 7-min window even after earlier replacement)
    first_ts = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    monkeypatch.setattr(submissions_router, "_get_first_window_submission_at", lambda **kw: first_ts)
    db = _mock_db_with_first_submitted(first_ts)
    submissions_router._verify_student_exam_eligibility(
        exam=_make_exam(),
        window_reopen_scope=None,
        clean_roll="TEST-001",
        student_id="stu_1",
        batch_id="batch_1",
        current_user_id="usr_1",
        db=db,
        window_number=1,
        window_opened_at=(datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat(),
        current_user_role="STUDENT",
        allow_confirm_buffer=False,
    )


def test_replacement_after_7m05s_blocked_on_request_upload(monkeypatch):
    first_ts = (datetime.now(timezone.utc) - timedelta(minutes=7, seconds=5)).isoformat()
    monkeypatch.setattr(submissions_router, "_get_first_window_submission_at", lambda **kw: first_ts)
    db = _mock_db_with_first_submitted(first_ts)
    with pytest.raises(HTTPException) as exc:
        submissions_router._verify_student_exam_eligibility(
            exam=_make_exam(),
            window_reopen_scope=None,
            clean_roll="TEST-001",
            student_id="stu_1",
            batch_id="batch_1",
            current_user_id="usr_1",
            db=db,
            window_number=1,
            window_opened_at=(datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat(),
            current_user_role="STUDENT",
            allow_confirm_buffer=False,
        )
    assert exc.value.status_code == 403
    assert f"{settings.STUDENT_REPLACEMENT_GRACE_MINUTES}-minute replacement window" in exc.value.detail


def test_confirm_upload_allowed_within_60s_network_buffer(monkeypatch):
    first_ts = (datetime.now(timezone.utc) - timedelta(minutes=7, seconds=30)).isoformat()
    monkeypatch.setattr(submissions_router, "_get_first_window_submission_at", lambda **kw: first_ts)
    db = _mock_db_with_first_submitted(first_ts)
    submissions_router._verify_student_exam_eligibility(
        exam=_make_exam(),
        window_reopen_scope=None,
        clean_roll="TEST-001",
        student_id="stu_1",
        batch_id="batch_1",
        current_user_id="usr_1",
        db=db,
        window_number=1,
        window_opened_at=(datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat(),
        current_user_role="STUDENT",
        allow_confirm_buffer=True,
    )


def test_confirm_upload_blocked_after_8m05s(monkeypatch):
    first_ts = (datetime.now(timezone.utc) - timedelta(minutes=8, seconds=5)).isoformat()
    monkeypatch.setattr(submissions_router, "_get_first_window_submission_at", lambda **kw: first_ts)
    db = _mock_db_with_first_submitted(first_ts)
    with pytest.raises(HTTPException) as exc:
        submissions_router._verify_student_exam_eligibility(
            exam=_make_exam(),
            window_reopen_scope=None,
            clean_roll="TEST-001",
            student_id="stu_1",
            batch_id="batch_1",
            current_user_id="usr_1",
            db=db,
            window_number=1,
            window_opened_at=(datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat(),
            current_user_role="STUDENT",
            allow_confirm_buffer=True,
        )
    assert exc.value.status_code == 403


def test_all_students_reopen_resets_anchor_to_current_window(monkeypatch):
    # First submission in the reopened window is None because prior submission was before window_opened_at
    seen_args = {}

    def _fake_first(**kw):
        seen_args.update(kw)
        return None

    monkeypatch.setattr(submissions_router, "_get_first_window_submission_at", _fake_first)
    reopen_at = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    db = _mock_db_with_first_submitted(None)
    submissions_router._verify_student_exam_eligibility(
        exam=_make_exam(),
        window_reopen_scope="ALL_STUDENTS",
        clean_roll="TEST-001",
        student_id="stu_1",
        batch_id="batch_1",
        current_user_id="usr_1",
        db=db,
        window_number=2,
        window_reopen_reason="Reopen for missing pages",
        window_opened_at=reopen_at,
        current_user_role="STUDENT",
        allow_confirm_buffer=False,
    )
    assert seen_args["window_opened_at"] == reopen_at


@pytest.mark.parametrize("role", ["ROOT_ADMIN", "BRANCH_MANAGER", "INSTITUTE_DIRECTOR"])
def test_staff_exempt_from_student_grace_lock(monkeypatch, role):
    called = {"flag": False}

    def _should_not_call(**kw):
        called["flag"] = True
        return (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()

    monkeypatch.setattr(submissions_router, "_get_first_window_submission_at", _should_not_call)
    db = _mock_db_with_first_submitted(None)
    submissions_router._verify_student_exam_eligibility(
        exam=_make_exam(),
        window_reopen_scope=None,
        clean_roll="TEST-001",
        student_id="stu_1",
        batch_id="batch_1",
        current_user_id="usr_admin",
        db=db,
        window_number=1,
        window_opened_at=(datetime.now(timezone.utc) - timedelta(hours=3)).isoformat(),
        current_user_role=role,
        allow_confirm_buffer=False,
    )
    assert called["flag"] is False
