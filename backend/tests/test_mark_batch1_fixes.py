"""Batch 1 regression tests: lead-ins, truncation honesty, fuzzy entity lookup.

Local SQLite only; nothing here touches the production database.
"""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.chat import orchestrator
from backend.app.chat.context import (
    _get_scoped_entity_lookup,
    _get_student_full_profile,
    _student_match_score,
)
from backend.app.chat.orchestrator import (
    _LEAD_IN_STUB,
    _deterministic_lead_in,
    _looks_truncated,
    _mark_truncated,
)
from backend.app.db.base import Base
from backend.app.db.models import Batch, Branch, Exam, Institute, Student, Submission


@pytest.fixture()
def session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        yield Session
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture()
def db_session(session_factory):
    with session_factory() as db:
        yield db


def _seed(db):
    db.add(Institute(id="inst_x", name="Test Institute", code="TX"))
    db.add(
        Branch(
            id="br_x",
            institute_id="inst_x",
            name="Branch X",
            code="BX",
            city="Pune",
            last_roll_sequence=0,
        )
    )
    db.add(Batch(id="batch_x", branch_id="br_x", name="Batch A", academic_year="2026"))
    db.add(
        Student(
            id="stu_jayetta",
            batch_id="batch_x",
            student_id_num="79",
            roll_number="C25-BVI-079",
            full_name="Jayetta Fernandes",
        )
    )
    db.add(
        Student(
            id="stu_aarav",
            batch_id="batch_x",
            student_id_num="80",
            roll_number="C25-BVI-080",
            full_name="Aarav Mehta",
        )
    )
    db.add(
        Exam(
            id="exam_1",
            institute_id="inst_x",
            branch_id="br_x",
            title="Complex Numbers",
            subject="Maths",
            total_marks=25.0,
            is_published=1,
            published_at="2026-12-01T10:00:00+00:00",
        )
    )
    db.add(
        Submission(
            id="sub_jayetta_1",
            exam_id="exam_1",
            batch_id="batch_x",
            student_id="stu_jayetta",
            student_name="Jayetta Fernandes",
            roll_number="C25-BVI-079",
            original_file_path="p.pdf",
            canonical_pdf_path="c.pdf",
            status="COMPLETED",
            publication_status="PUBLISHED",
            total_awarded_marks=8.5,
            max_marks=25.0,
            percentage=34.0,
        )
    )
    # Aarav exists but every paper is still awaiting publication.
    db.add(
        Submission(
            id="sub_aarav_1",
            exam_id="exam_1",
            batch_id="batch_x",
            student_id="stu_aarav",
            student_name="Aarav Mehta",
            roll_number="C25-BVI-080",
            original_file_path="p.pdf",
            canonical_pdf_path="c.pdf",
            status="COMPLETED",
            publication_status="PENDING",
            total_awarded_marks=20.0,
            max_marks=25.0,
            percentage=80.0,
        )
    )
    db.commit()


def test_fuzzy_name_matches_a_misspelt_name():
    jayetta = SimpleNamespace(full_name="Jayetta Fernandes", roll_number="C25-BVI-079")
    score = _student_match_score(jayetta, "jayeeta marks last time k kitne he", ["jayeeta", "marks", "last", "time", "kitne"])
    assert score >= 0.82


def test_question_words_never_resolve_to_a_student():
    ishaan = SimpleNamespace(full_name="Ishaan Verma", roll_number="R2")
    # "marks last time" is all stopwords: no name-like token remains.
    assert _student_match_score(ishaan, "marks last time", ["marks", "last", "time"]) == 0.0
    # A genuinely different word must not fuzzy-match a name either.
    assert _student_match_score(ishaan, "branch average", ["branch", "average"]) == 0.0


def test_entity_lookup_tolerates_the_reported_typo(db_session):
    _seed(db_session)
    ctx = _get_scoped_entity_lookup(db_session, query="Jayeeta marks last time k kitne he")
    assert ctx["matched_students"], "expected the misspelt name to resolve"
    assert [
        p["name"] for p in ctx["artifact_pii"]["matched_students"]
    ] == ["Jayetta Fernandes"]
    assert ctx["matched_students"][0]["published_results_count"] == 1


def test_unpublished_student_is_found_and_flagged(db_session):
    _seed(db_session)
    profile = _get_student_full_profile(db_session, "stu_aarav")
    assert profile["published_results_count"] == 0
    assert profile["pending_results_count"] == 1
    assert profile["recent_published_submissions"] == []


def test_stub_is_replaced_by_a_verified_lead_in():
    card = {
        "type": "trend_line_chart",
        "title": "Your score trend",
        "data": {
            "y_unit": "%",
            "series": [
                {"label": "You", "points": [{"x": "Test 1", "y": 68.0}, {"x": "Test 2", "y": 68.8}]}
            ],
        },
    }
    lead = _deterministic_lead_in([card])
    assert lead and lead != _LEAD_IN_STUB
    assert "68.0" in lead and "68.8" in lead


def test_route_lead_in_is_used_for_navigation_turns():
    lead = _deterministic_lead_in([], [("Past exams", "/student/portal?tab=exams")])
    assert "/student/portal?tab=exams" in lead


def test_truncated_reply_gets_one_explicit_note():
    cut = "You have only one advantage of the photometric analysis described here: it is quick and cheap but still the phot"
    assert _looks_truncated(cut)
    marked, note = _mark_truncated(cut)
    assert note
    assert marked.endswith(note)
    # Applying it twice must never duplicate the note.
    again, note2 = _mark_truncated(marked)
    assert note2 == ""
    assert again.count("response was cut off") == 1


def test_complete_reply_is_left_alone():
    assert not _looks_truncated("Your last paper scored 8.5 out of 25.")
    text, note = _mark_truncated("Your last paper scored 8.5 out of 25.")
    assert note == ""
    assert text == "Your last paper scored 8.5 out of 25."
