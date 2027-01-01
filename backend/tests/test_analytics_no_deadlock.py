"""Regression test: compute_exam_topic_snapshot(persist=False) never locks outer read session."""

from contextlib import contextmanager

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db.base import Base, get_iso_now
from backend.app.db.models import (
    Batch,
    Branch,
    Exam,
    ExamAnalyticsSnapshot,
    Institute,
)
from backend.app.services import analytics_service


def test_compute_exam_topic_snapshot_persist_false_does_not_dirty_outer_session(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    now = get_iso_now()
    with factory() as s:
        s.add(Institute(id="inst_t", name="Test Inst", code="TI", created_at=now))
        s.flush()
        s.add(Branch(id="br_t", institute_id="inst_t", name="Branch T", code="BT", city="Mumbai", created_at=now))
        s.flush()
        s.add(Batch(id="bat_t", branch_id="br_t", name="Batch T", academic_year="2026", created_at=now, updated_at=now))
        s.flush()
        s.add(
            Exam(
                id="exam_t",
                institute_id="inst_t",
                branch_id="br_t",
                title="Test Exam",
                subject="Physics",
                batch_ids='["bat_t"]',
                status="PUBLISHED",
                is_published=1,
                total_marks=40.0,
                created_at=now,
                updated_at=now,
            )
        )
        s.flush()
        s.add(
            ExamAnalyticsSnapshot(
                id="snap_t",
                exam_id="exam_t",
                institute_id="inst_t",
                branch_id="br_t",
                scope_key="ALL",
                score_bands_json="[]",
                question_stats_json="[]",
                criterion_stats_json="[]",
                integrity_stats_json="{}",
                topic_snapshot_json=None,
                submitted_count=0,
                data_hash="h",
                computed_at=now,
            )
        )
        s.commit()

    analytics_service._EXAM_TOPIC_SNAP_CACHE.invalidate("exam_t")

    with factory() as read_db:
        snap = read_db.scalar(
            select(ExamAnalyticsSnapshot).where(ExamAnalyticsSnapshot.exam_id == "exam_t")
        )
        assert snap is not None and snap.topic_snapshot_json is None

        payload = analytics_service.compute_exam_topic_snapshot(read_db, "exam_t", persist=False)
        assert payload["exam_id"] == "exam_t"
        # Outer read session must remain completely clean (no dirty row, no flush/lock)
        assert len(read_db.dirty) == 0
        assert snap.topic_snapshot_json is None
        assert analytics_service._EXAM_TOPIC_SNAP_CACHE.get("exam_t") is not None

    # Verify _collect_cohort_topic_student_rows persists via separate session cleanly
    @contextmanager
    def _fake_session():
        s = factory()
        try:
            yield s
        finally:
            s.close()

    monkeypatch.setattr("backend.app.db.session.get_session", _fake_session)
    analytics_service._EXAM_TOPIC_SNAP_CACHE.invalidate("exam_t")

    with factory() as outer_db:
        analytics_service._collect_cohort_topic_student_rows(
            outer_db,
            institute_id="inst_t",
            branch_id="br_t",
        )
        assert len(outer_db.dirty) == 0

    with factory() as check_db:
        updated = check_db.scalar(
            select(ExamAnalyticsSnapshot).where(ExamAnalyticsSnapshot.exam_id == "exam_t")
        )
        assert updated is not None and updated.topic_snapshot_json is not None

    analytics_service._EXAM_TOPIC_SNAP_CACHE.invalidate("exam_t")
    engine.dispose()
