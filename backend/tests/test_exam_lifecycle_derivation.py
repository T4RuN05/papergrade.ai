from datetime import datetime, timedelta, timezone

from backend.app.services.authorization import (
    derive_effective_lifecycle,
    derive_window_is_open,
    is_exam_absent_eligible,
)


def test_derive_window_is_open_respects_grace_deadline():
    now = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)
    past = (now - timedelta(minutes=5)).isoformat()
    future = (now + timedelta(minutes=5)).isoformat()

    assert derive_window_is_open("OPEN", future, future, now) is True
    assert derive_window_is_open("OPEN", past, future, now) is True  # inside grace window
    assert derive_window_is_open("GRACE", past, future, now) is True
    assert derive_window_is_open("OPEN", past, past, now) is False  # expired lazy-OPEN
    assert derive_window_is_open("CLOSED", future, future, now) is False
    assert derive_window_is_open("OPEN", None, None, now) is False


def test_derive_effective_lifecycle_normalizes_stale_submission_open():
    assert derive_effective_lifecycle("SUBMISSION_OPEN", window_is_open=False) == "SUBMISSION_CLOSED"
    assert derive_effective_lifecycle("SUBMISSION_OPEN", window_is_open=True) == "SUBMISSION_OPEN"
    assert derive_effective_lifecycle("DRAFT", window_is_open=True) == "SUBMISSION_OPEN"
    assert derive_effective_lifecycle("DRAFT", window_is_open=False, has_closed_window=True) == "SUBMISSION_CLOSED"
    assert derive_effective_lifecycle("DRAFT", window_is_open=False, has_closed_window=False) == "DRAFT"


def test_derive_effective_lifecycle_preserves_terminal_and_eval_states():
    assert derive_effective_lifecycle("ARCHIVED", is_published=True, window_is_open=True) == "ARCHIVED"
    assert derive_effective_lifecycle("SUBMISSION_OPEN", is_published=True, window_is_open=True) == "PUBLISHED"
    assert derive_effective_lifecycle("PUBLISHED", window_is_open=False) == "PUBLISHED"
    assert derive_effective_lifecycle("EVALUATING", window_is_open=False) == "EVALUATING"
    assert derive_effective_lifecycle("EVALUATED", window_is_open=False) == "EVALUATED"
    assert derive_effective_lifecycle("EVALUATION_READY", window_is_open=False) == "EVALUATION_READY"


def test_is_exam_absent_eligible_handles_expired_vs_active_vs_draft():
    # Expired lazy-OPEN window MUST be absent-eligible
    assert is_exam_absent_eligible("SUBMISSION_OPEN", is_published=False, window_is_open=False, has_closed_window=True) is True
    assert is_exam_absent_eligible("SUBMISSION_OPEN", is_published=False, window_is_open=False, has_closed_window=False) is True
    # Live open window (unpublished) MUST NOT mark students absent yet
    assert is_exam_absent_eligible("SUBMISSION_OPEN", is_published=False, window_is_open=True, has_closed_window=False) is False
    # Never-opened draft exam MUST NOT mark students absent
    assert is_exam_absent_eligible("DRAFT", is_published=False, window_is_open=False, has_closed_window=False) is False
    # Published exam is always absent-eligible
    assert is_exam_absent_eligible("PUBLISHED", is_published=True, window_is_open=False, has_closed_window=True) is True
