from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from backend.app.services.google_drive_service import run_nightly_drive_backfill


def test_nightly_drive_backfill_skips_during_daytime_window():
    with patch("backend.app.services.google_drive_service._is_overnight_window_ist", return_value=False):
        res = run_nightly_drive_backfill(respect_window=True)
    assert res["status"] == "skipped_daytime_window"
    assert res["processed"] == 0


def test_nightly_drive_backfill_processes_pending_user_and_clears_flag():
    conn = SimpleNamespace(user_id="usr_stu_1", is_active=1, backfill_pending=1, error_state=None, updated_at=None)
    user = SimpleNamespace(id="usr_stu_1")
    student = SimpleNamespace(id="stu_1", roll_number="C25-BVI-001", branch_id="br_1")

    mock_session = MagicMock()
    mock_session.__enter__ = MagicMock(return_value=mock_session)
    mock_session.__exit__ = MagicMock(return_value=False)

    # Sequence of scalars().all() calls:
    # 1. pending_conns
    # 2. sub_ids
    mock_session.scalars.side_effect = [
        MagicMock(all=MagicMock(return_value=[conn])),
        MagicMock(all=MagicMock(return_value=["sub_old_1", "sub_old_2"])),
    ]
    # student_rows now uses session.execute(...).all() with branch_id scoping
    mock_session.execute.return_value = MagicMock(all=MagicMock(return_value=[student]))
    mock_session.get.return_value = user
    mock_session.scalar.return_value = conn

    sync_mock = AsyncMock(return_value={"status": "success", "file_id": "drv_1"})

    with patch("backend.app.services.google_drive_service._is_overnight_window_ist", return_value=True), \
         patch("backend.app.db.session.get_session", return_value=mock_session), \
         patch("backend.app.services.google_drive_service.sync_published_submission_to_google_drive", sync_mock):
        res = run_nightly_drive_backfill(respect_window=True, pace_seconds=0)

    assert res["status"] == "completed"
    assert res["processed"] == 2
    assert res["synced"] == 2
    assert res["failed"] == 0
    assert conn.backfill_pending == 0
