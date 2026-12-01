from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from backend.app.services.export_service import ExportService
from backend.app.services.grading_service import GradingService, _export_dirty, _export_dirty_lock


def test_trigger_background_export_clears_annotated_pdf_path_and_forces_regen(tmp_path):
    sub_id = "sub_test_export_inval"
    fake_sub = SimpleNamespace(
        id=sub_id,
        annotated_pdf_path=f"exports/{sub_id}_annotated.pdf",
        updated_at=None,
    )

    mock_session = MagicMock()
    mock_session.__enter__ = MagicMock(return_value=mock_session)
    mock_session.__exit__ = MagicMock(return_value=False)
    mock_session.scalar.return_value = fake_sub

    mock_storage = MagicMock()

    with patch("backend.app.services.grading_service.get_session", return_value=mock_session), \
         patch("backend.app.services.grading_service.get_storage_service", return_value=mock_storage), \
         patch("backend.app.services.grading_service.is_remote_storage", return_value=True):
        GradingService.trigger_background_export_pdf(sub_id)

    assert fake_sub.annotated_pdf_path is None
    mock_session.commit.assert_called_once()
    mock_storage.delete_file.assert_called_once_with(f"exports/{sub_id}_annotated.pdf")

    # Simulate server restart: clear in-memory _export_dirty set
    with _export_dirty_lock:
        _export_dirty.discard(sub_id)

    # Now ExportService.get_submission_pdf_path must NOT use stale R2 file when annotated_pdf_path is None
    regen_called = []

    def fake_regen(sid: str):
        regen_called.append(sid)
        out = tmp_path / f"{sid}_annotated.pdf"
        out.write_bytes(b"%PDF-1.4 fresh")

    with patch("backend.app.services.export_service.settings") as mock_settings, \
         patch("backend.app.services.export_service.get_session", return_value=mock_session), \
         patch("backend.app.services.export_service.get_storage_service", return_value=mock_storage), \
         patch("backend.app.services.export_service.is_remote_storage", return_value=True), \
         patch("backend.app.services.export_service.grading_service.generate_export_pdf_for_submission", side_effect=fake_regen):
        mock_settings.EXPORTS_DIR = tmp_path
        mock_storage.file_exists.return_value = True  # Stale file still exists in R2

        result = ExportService.get_submission_pdf_path(sub_id)

    assert regen_called == [sub_id]
    assert result == tmp_path / f"{sub_id}_annotated.pdf"
    mock_storage.get_local_path_or_download.assert_not_called()
