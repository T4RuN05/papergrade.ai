import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import fitz
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backend.app.db.base import Base, get_iso_now
from backend.app.db.models import (
    Batch,
    Branch,
    EvaluationQueue,
    Exam,
    Institute,
    RubricVersion,
    Submission,
    VertexBatchRun,
)
from backend.app.worker import vertex_batch_worker as vbw


@pytest.fixture
def sqlite_session_factory(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'vbw_dedupe.db'}", future=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def _make_pdf(path: Path) -> Path:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Sample answer sheet")
    doc.save(str(path))
    doc.close()
    return path


def _seed_duplicate_queue_exam(session_factory, pdf_path: Path):
    now = get_iso_now()
    with session_factory() as s:
        s.add(Institute(id="inst_test", name="TEST INSTITUTE", code="TST", created_at=now))
        s.add(Branch(id="br_test", institute_id="inst_test", name="Test Branch", code="TB", city="Mumbai", created_at=now))
        s.add(Batch(id="batch_1", branch_id="br_test", name="12th NEET", academic_year="2026", created_at=now))
        s.add(
            Exam(
                id="exam_dup_q",
                institute_id="inst_test",
                branch_id="br_test",
                title="Bio Dup Queue Test",
                subject="Biology",
                total_marks=70.0,
                evaluation_mode="VERTEX_BATCH",
                status="EVALUATING",
                lifecycle_status="EVALUATING",
                created_at=now,
                updated_at=now,
            )
        )
        s.add(
            RubricVersion(
                id="rub_dup_q",
                exam_id="exam_dup_q",
                version_num=1,
                is_approved=1,
                rubric_data=json.dumps({"exam_title": "Bio Dup Queue Test", "questions": []}),
                created_at=now,
            )
        )
        s.add(
            Submission(
                id="sub_dup_1",
                exam_id="exam_dup_q",
                batch_id="batch_1",
                roll_number="TEST-001",
                student_name="Test Student",
                original_file_path=str(pdf_path),
                canonical_pdf_path=str(pdf_path),
                submission_status="SUBMITTED",
                status="QUEUED",
                created_at=now,
                updated_at=now,
            )
        )
        # Two historical/duplicate evaluation_queue rows for the same submission
        s.add(
            EvaluationQueue(
                id="q_old",
                submission_id="sub_dup_1",
                exam_id="exam_dup_q",
                status="FAILED",
                created_at=now,
                updated_at=now,
            )
        )
        s.add(
            EvaluationQueue(
                id="q_new",
                submission_id="sub_dup_1",
                exam_id="exam_dup_q",
                status="QUEUED",
                created_at=now,
                updated_at=now,
            )
        )
        s.commit()


def test_submit_next_group_deduplicates_duplicate_evaluation_queue_rows(
    sqlite_session_factory, tmp_path, monkeypatch
):
    pdf_path = _make_pdf(tmp_path / "sheet.pdf")
    _seed_duplicate_queue_exam(sqlite_session_factory, pdf_path)

    @contextmanager
    def fake_get_session():
        s = sqlite_session_factory()
        try:
            yield s
        finally:
            s.close()

    received_ids = []

    class FakeGateway:
        def submit(
            self,
            staged_inputs,
            rubric_json,
            *,
            run_id=None,
            compact_output=None,
            model_name=None,
        ):
            ids = [item.submission_id for item in staged_inputs]
            received_ids.extend(ids)
            if len(set(ids)) != len(ids):
                raise ValueError("Vertex batch submissions must have unique IDs.")
            return SimpleNamespace(
                job_name="projects/test/locations/global/batchPredictionJobs/123",
                input_uri="gs://bucket/in.jsonl",
                output_uri="gs://bucket/out/",
            )

    monkeypatch.setattr(vbw, "get_session", fake_get_session)
    monkeypatch.setattr(vbw, "get_storage_service", lambda: SimpleNamespace())
    monkeypatch.setattr(
        "backend.app.services.pdf_service.PDFService.normalize_landscape_pages_if_needed",
        lambda **kwargs: None,
    )

    worker = vbw.VertexBatchWorker()
    monkeypatch.setattr(worker, "_refresh_exam_and_batches", lambda *a, **kw: None)
    monkeypatch.setattr(
        type(vbw.settings),
        "is_vertex_batch_configured",
        property(lambda self: True),
    )
    monkeypatch.setattr(vbw, "_batch_institute_scope_filter", lambda: True)

    handled = worker._submit_next_group(FakeGateway())
    assert handled is True
    assert received_ids == ["sub_dup_1"]

    with sqlite_session_factory() as s:
        run = s.scalar(select(VertexBatchRun))
        assert run is not None
        assert run.status == "SUBMITTED"
        assert run.provider_job_name == "projects/test/locations/global/batchPredictionJobs/123"


def test_preflight_value_error_marks_failed_not_submission_unknown(
    sqlite_session_factory, tmp_path, monkeypatch
):
    pdf_path = _make_pdf(tmp_path / "sheet.pdf")
    _seed_duplicate_queue_exam(sqlite_session_factory, pdf_path)

    @contextmanager
    def fake_get_session():
        s = sqlite_session_factory()
        try:
            yield s
        finally:
            s.close()

    class FailingPreflightGateway:
        def submit(
            self,
            staged_inputs,
            rubric_json,
            *,
            run_id=None,
            compact_output=None,
            model_name=None,
        ):
            raise ValueError("Invalid local batch manifest")

    monkeypatch.setattr(vbw, "get_session", fake_get_session)
    monkeypatch.setattr(vbw, "get_storage_service", lambda: SimpleNamespace())
    monkeypatch.setattr(
        "backend.app.services.pdf_service.PDFService.normalize_landscape_pages_if_needed",
        lambda **kwargs: None,
    )

    worker = vbw.VertexBatchWorker()
    monkeypatch.setattr(worker, "_refresh_exam_and_batches", lambda *a, **kw: None)
    monkeypatch.setattr(
        type(vbw.settings),
        "is_vertex_batch_configured",
        property(lambda self: True),
    )
    monkeypatch.setattr(vbw, "_batch_institute_scope_filter", lambda: True)

    handled = worker._submit_next_group(FailingPreflightGateway())
    assert handled is True

    with sqlite_session_factory() as s:
        run = s.scalar(select(VertexBatchRun))
        assert run is not None
        assert run.status == "FAILED"
        sub = s.scalar(select(Submission).where(Submission.id == "sub_dup_1"))
        assert sub.status == "FAILED"
