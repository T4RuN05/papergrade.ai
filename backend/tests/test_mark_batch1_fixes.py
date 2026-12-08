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
    _followup_contents,
    _followup_facts,
    _intended_student_note,
    _looks_truncated,
    _prioritize_matched,
    _mark_truncated,
    _prompt_analytics,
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


def test_generic_nouns_never_resolve_to_synthetic_students():
    """Live bug: "students ke parents" scored 0.93 against "Test Student 23"."""
    test_student = SimpleNamespace(full_name="Test Student 23", roll_number="T-23")
    words = ["students", "parents", "account", "link"]
    assert _student_match_score(test_student, "students ke parents account link", words) == 0.0
    # The exact name must still resolve when the manager means that student.
    assert _student_match_score(test_student, "test student 23", ["test", "student", "23"]) == 1.0


def test_batch_names_match_across_dashes_and_spacing():
    """Live bug: "CET – 1" (en dash) and "CET 2" missed the stored "CET - 2"."""
    from backend.app.chat.context import _entity_name_matches

    assert _entity_name_matches("CET - 2", "cet 2 batch mein students kaise perform kar raha hai", []) > 0
    assert _entity_name_matches("CET - 1", "cet \u2013 1 ke bare mein bataiye", []) > 0
    assert _entity_name_matches("CET - 1", "cet-1", []) > 0
    assert _entity_name_matches("CET - 1", "cet 2 batch", []) == 0.0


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
    assert _looks_truncated(cut, interrupted=True)
    marked, note = _mark_truncated(cut, interrupted=True)
    assert note
    assert marked.endswith(note)
    # Applying it twice must never duplicate the note.
    again, note2 = _mark_truncated(marked, interrupted=True)
    assert note2 == ""
    assert again.count("response was cut off") == 1


def test_token_ceiling_is_reported_as_truncated():
    text = "Aarav Mehta ne abhi tak 17 exams diye hain, jismein published 13 aur pending"
    assert _looks_truncated(text, finish_reason="MAX_TOKENS")
    marked, note = _mark_truncated(text, finish_reason="MAX_TOKENS")
    assert note and marked.endswith(note)


def test_complete_reply_is_left_alone():
    assert not _looks_truncated("Your last paper scored 8.5 out of 25.", finish_reason="STOP")
    text, note = _mark_truncated("Your last paper scored 8.5 out of 25.", finish_reason="STOP")
    assert note == ""
    assert text == "Your last paper scored 8.5 out of 25."


def test_finished_reply_ending_on_a_digit_or_path_is_not_cut():
    """Live bug: three complete answers were persisted with a bogus cut-off note."""
    for complete in (
        "Aarav Mehta ne abhi tak 17 exams diye hain, jismein pending results: 4",
        "- **Route:** /revaluation",
        "- /analytics?exam=exam_a95858a5af10",
    ):
        assert not _looks_truncated(complete, finish_reason="STOP")
        marked, note = _mark_truncated(complete, finish_reason="STOP")
        assert note == ""
        assert marked == complete


def test_missing_finish_reason_never_invents_a_cut():
    assert not _looks_truncated("- **Route:** /revaluation")


def test_voice_mangled_name_is_tied_to_the_candidate():
    """"Priya Ne Lash" is "Priya ne last…"; the earliest name word wins."""
    ctx = {
        "matched_students": [
            {"student_profile": {"full_name": "Diya Sharma", "roll_number": "R2"}},
            {"student_profile": {"full_name": "Priya Deshmukh", "roll_number": "R6"}},
        ]
    }
    note = _intended_student_note("Priya Ne Lash kaun sa exam diya tha", ctx)
    assert "Priya Deshmukh" in note
    assert "do not say the record is missing" in note


def test_named_student_survives_the_two_profile_prompt_cap():
    students = [
        {"student_profile": {"full_name": "Diya Sharma"}},
        {"student_profile": {"full_name": "Priya Deshmukh"}},
    ]
    ordered = _prioritize_matched("Priya Ne Lash kaun sa exam diya tha", students)
    assert ordered[0]["student_profile"]["full_name"] == "Priya Deshmukh"
    assert _prioritize_matched("branch ka average", students) is students


def test_exact_name_needs_no_candidate_note():
    ctx = {"matched_students": [{"student_profile": {"full_name": "Priya Deshmukh"}}]}
    assert _intended_student_note("Priya Deshmukh ke marks", ctx) == ""
    assert _intended_student_note("branch ka average batao", ctx) == ""


def test_prompt_analytics_keeps_batches_and_caps_the_at_risk_list():
    analytics = {
        "at_risk_students": [{"full_name": f"S{i}"} for i in range(25)],
        "data_hash": "deadbeef",
        "batches": [{"batch_name": "CET - 2", "mean_pct": 80.4}],
        "total_students": 60,
    }
    trimmed = _prompt_analytics(analytics)
    assert list(trimmed)[:2] == ["total_students", "batches"]
    assert "data_hash" not in trimmed
    assert len(trimmed["at_risk_students"]) == 10
    # The full object is untouched for cards.
    assert len(analytics["at_risk_students"]) == 25


def test_followup_turn_carries_the_student_facts():
    """A card raised on a student question must still answer about that student."""
    ctx = {
        "matched_students": [
            {
                "student_profile": {"full_name": "Priya Deshmukh", "roll_number": "C25-BVI-006"},
                "published_results_count": 13,
                "pending_results_count": 4,
                "recent_published_submissions": [
                    {"exam_title": "3.8 Flash", "subject": "Physics", "awarded_marks": 5.0, "max_marks": 40.0, "percentage": 12.5}
                ],
            }
        ],
        "analytics": {"batches": [], "drive_connected_students": 3, "parent_linked_students": 1, "total_students": 60, "parent_adoption_pct": 1.7},
        "portal_routes": {"marks_and_inspection": "/marks"},
    }
    facts = _followup_facts(ctx, "BRANCH_MANAGER")
    blob = "\n".join(facts)
    assert "Priya Deshmukh" in blob
    assert "total exams 17" in blob
    assert "3.8 Flash" in blob
    assert "Google Drive connected: 3" in blob
    contents = _followup_contents("Priya ke marks", [], False, None, facts=facts)
    prompt = contents[0].parts[0].text
    assert "VERIFIED FACTS" in prompt
    assert "Priya Deshmukh" in prompt
