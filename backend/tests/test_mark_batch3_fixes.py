"""Batch 3 regression tests: route validation, language mirroring, submission status.

Local SQLite only; nothing here touches the production database.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.chat.context import _get_student_extras
from backend.app.chat.orchestrator import (
    _StreamLinkGuard,
    _build_prompt_payload,
    _language_directive,
    _sanitize_submission_links,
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


def _ctx(**overrides):
    base = {
        "recent_published_submissions": [{"submission_id": "sub_known123456"}],
        "pending_submissions": [],
        "revaluation_requests": [],
    }
    base.update(overrides)
    return base


def test_unknown_submission_link_is_rewritten_to_the_portal():
    text = "Open [POSL paper](/student/submissions/sub_255375501869) to review it."
    clean = _sanitize_submission_links(text, _ctx(), "STUDENT")
    assert "sub_255375501869" not in clean
    assert "[POSL paper](/student/portal?tab=exams)" in clean


def test_known_submission_link_is_preserved():
    text = "Open [POSL paper](/student/submissions/sub_known123456)."
    clean = _sanitize_submission_links(text, _ctx(), "STUDENT")
    assert clean == text


def test_parent_links_use_the_parent_portal_fallback():
    text = "See [paper](/parent/submissions/sub_missing99999)."
    clean = _sanitize_submission_links(text, _ctx(), "PARENT")
    assert "[paper](/parent/portal?tab=exams)" in clean


def test_bare_unknown_ids_are_removed_from_prose():
    clean = _sanitize_submission_links("Record sub_255375501869 was not found.", _ctx(), "STUDENT")
    assert "sub_255375501869" not in clean


def test_stream_guard_holds_a_split_submission_id():
    guard = _StreamLinkGuard(_ctx(), "STUDENT")
    out = guard.feed("Open [paper](/student/submissions/sub_25")
    out += guard.feed("5375501869) now.")
    out += guard.flush()
    assert "sub_255375501869" not in out
    assert "[paper](/student/portal?tab=exams)" in out
    assert out.endswith(" now.")


def test_tamil_query_forces_a_tamil_reply_directive():
    directive = _language_directive("என் மதிப்பெண்கள் என்ன?")
    assert "Tamil" in directive
    assert "do not switch to English" in directive


def test_bengali_query_forces_a_bengali_reply_directive():
    assert "Bengali" in _language_directive("আমার নম্বর কত?")


def test_devanagari_query_forces_the_same_script():
    assert "Devanagari" in _language_directive("माझे गुण किती आहेत?")


def test_english_query_has_no_forced_script():
    assert _language_directive("What were my marks last time?") == ""


def test_prompt_carries_status_and_language_blocks():
    prompt = _build_prompt_payload(
        "STUDENT",
        {
            "submission_status_summary": {
                "published": 1,
                "pending_or_unpublished": 2,
                "newest_pending": {"exam_title": "Unit Test 3", "publication_status": "UNPUBLISHED"},
            }
        },
        [],
        "என் பேப்பர் சரி பார்க்கப்பட்டதா?",
    )
    assert "SUBMISSION_STATUS_SUMMARY" in prompt
    assert "Unit Test 3" in prompt
    assert "LANGUAGE_DIRECTIVE" in prompt
    assert "Tamil" in prompt


def _seed_student(db):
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
            id="stu_1",
            batch_id="batch_x",
            student_id_num="1",
            roll_number="R1",
            full_name="Aarav",
        )
    )
    db.add(
        Exam(
            id="exam_1",
            institute_id="inst_x",
            branch_id="br_x",
            title="Unit Test 3",
            subject="Physics",
            total_marks=25.0,
            is_published=0,
        )
    )
    db.add(
        Exam(
            id="exam_2",
            institute_id="inst_x",
            branch_id="br_x",
            title="Unit Test 2",
            subject="Physics",
            total_marks=25.0,
            is_published=1,
        )
    )
    for index, (status, created) in enumerate(
        (("UNPUBLISHED", "2026-12-03T10:00:00+00:00"), ("PUBLISHED", "2026-12-01T10:00:00+00:00"))
    ):
        db.add(
            Submission(
                id=f"sub_{index}",
                exam_id="exam_1" if status == "UNPUBLISHED" else "exam_2",
                batch_id="batch_x",
                student_id="stu_1",
                student_name="Aarav",
                roll_number="R1",
                original_file_path="p.pdf",
                canonical_pdf_path="c.pdf",
                status="COMPLETED",
                publication_status=status,
                total_awarded_marks=20.0,
                max_marks=25.0,
                percentage=80.0,
                created_at=created,
            )
        )
    db.commit()


def test_submission_status_summary_names_the_newest_pending_paper(session_factory):
    with session_factory() as db:
        _seed_student(db)
        extras = _get_student_extras(db, "stu_1", "batch_x", role="STUDENT")
    summary = extras["submission_status_summary"]
    assert summary["published"] == 1
    assert summary["pending_or_unpublished"] == 1
    assert summary["newest_pending"]["exam_title"] == "Unit Test 3"
    assert summary["newest_pending"]["publication_status"] == "UNPUBLISHED"
