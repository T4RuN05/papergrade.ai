"""Batch 2 regression tests: rubric grounding, lost-mark reconciliation, branch counts.

Local SQLite only; nothing here touches the production database.
"""

import json
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.chat.context import _lost_marks_summary, _question_payload
from backend.app.db.base import Base
from backend.app.db.models import (
    Branch,
    Exam,
    ExamAnalyticsSnapshot,
    Institute,
    Student,
    Batch,
)
from backend.app.services.analytics_service import get_branch_analytics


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


def _answer(**kwargs):
    base = dict(
        id="ans_1",
        submission_id="sub_1",
        question_id="Q2",
        subquestion_id="2.1",
        is_extra_attempt=0,
        max_marks=4.0,
        awarded_marks=1.0,
        grading_rationale="",
        transcription_uncertainty=0.0,
        grading_uncertainty=0.0,
        needs_review=0,
        review_reason=None,
        is_missing=0,
        is_manual_override=0,
        override_reason=None,
        revaluation_note=None,
    )
    base.update(kwargs)
    return SimpleNamespace(**base)


def test_question_payload_carries_the_approved_answer_and_criteria():
    answer = _answer()
    rubric = {
        ("q2", "2.1"): {
            "question_text": "Find k if x^2 + kxy - 3y^2 = 0 represents a pair of straight lines.",
            "official_answer": "k = -2 (discriminant h^2 - ab = 0 gives k^2 = 4).",
            "accepted_alternatives": ["k = 2 is rejected by the given condition"],
            "criteria": [
                {"description": "Correct discriminant condition", "marks": 2},
                {"description": "Correct final k", "marks": 2},
            ],
        }
    }
    payload = _question_payload(answer, rubric, "CRITERIA", [])
    assert payload["approved_answer"].startswith("k = -2")
    assert payload["accepted_alternatives"]
    assert [c["description"] for c in payload["rubric_criteria"]] == [
        "Correct discriminant condition",
        "Correct final k",
    ]
    assert "3y^2" in payload["question_text"]


def test_question_payload_omits_answer_when_rubric_has_none():
    payload = _question_payload(_answer(), {}, "CRITERIA", [])
    assert "approved_answer" not in payload
    assert "rubric_criteria" not in payload


def test_lost_marks_summary_reconciles_and_flags_mismatch():
    sub = SimpleNamespace(max_marks=25.0, total_awarded_marks=17.0)
    answers = [
        _answer(id="a1", question_id="Q2", subquestion_id="2.1", max_marks=4.0, awarded_marks=1.0),
        _answer(id="a2", question_id="Q2", subquestion_id="2.2", max_marks=4.0, awarded_marks=3.0),
        _answer(id="a3", question_id="Q3", subquestion_id="3.2", max_marks=4.0, awarded_marks=1.0),
        _answer(id="a4", question_id="Q4", subquestion_id="4.1", max_marks=4.0, awarded_marks=3.0),
        # Extra attempt is excluded; it borrowed maximum marks without adding any.
        _answer(id="a5", question_id="Q4", subquestion_id="4.3", max_marks=16.0, awarded_marks=10.0, is_extra_attempt=1),
    ]
    summary = _lost_marks_summary(sub, answers)
    assert summary["submission_lost_marks"] == 8.0
    assert summary["questions_lost_total"] == 8.0
    assert summary["answers_max_total"] == 16.0
    # 16 != 25, so the panel must not pretend the question rows add up to the paper.
    assert summary["reconciled"] is False
    assert "cannot be summed" in summary["integrity_note"]
    assert [row["subquestion_id"] for row in summary["by_question"]] == ["2.1", "3.2", "2.2", "4.1"]


def test_lost_marks_summary_is_reconciled_when_totals_match():
    sub = SimpleNamespace(max_marks=10.0, total_awarded_marks=6.0)
    answers = [
        _answer(id="a1", question_id="Q1", subquestion_id=None, max_marks=5.0, awarded_marks=2.0),
        _answer(id="a2", question_id="Q2", subquestion_id=None, max_marks=5.0, awarded_marks=4.0),
    ]
    summary = _lost_marks_summary(sub, answers)
    assert summary["reconciled"] is True
    assert summary["integrity_note"] is None


def _seed_branch_with_exams(db, count: int):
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
    for index in range(count):
        exam_id = f"exam_{index:02d}"
        db.add(
            Exam(
                id=exam_id,
                institute_id="inst_x",
                branch_id="br_x",
                title=f"Test {index}",
                subject="Physics",
                total_marks=100.0,
                is_published=1,
                created_at=f"2026-11-{index + 1:02d}T10:00:00+00:00",
                published_at=f"2026-11-{index + 1:02d}T10:00:00+00:00",
            )
        )
        db.add(
            ExamAnalyticsSnapshot(
                id=f"snap_{exam_id}",
                exam_id=exam_id,
                institute_id="inst_x",
                branch_id="br_x",
                scope_key="ALL",
                enrolled_count=1,
                submitted_count=1,
                mean_pct=50.0,
                median_pct=50.0,
                std_dev_pct=10.0,
                pass_pct=50.0,
                score_bands_json=json.dumps({"lt40": 0, "40_60": 1, "60_80": 0, "80_plus": 0}),
                question_stats_json="[]",
                criterion_stats_json="[]",
                integrity_stats_json="{}",
                data_hash="h",
                computed_at="2026-12-06T00:00:00+00:00",
            )
        )
    db.commit()


def test_published_exam_count_is_not_capped_by_the_display_limit(session_factory):
    with session_factory() as db:
        _seed_branch_with_exams(db, 14)
        payload = get_branch_analytics(db, "inst_x", "br_x")
    assert payload["published_exams_count"] == 14
    assert payload["latest_exam"]["title"] == "Test 13"
