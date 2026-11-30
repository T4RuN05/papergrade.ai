"""Regression tests: a rubric entry's identity is (question_id, subquestion_id).

MCQ sections repeat ``question_id`` for every sub-question (Q1.1..Q1.5 all carry
``question_id`` "Q1"). A ``question_id``-only map collapsed them, so every sibling
displayed the last entry's model solution, max marks and criteria, and a manual
override on one sub-question suppressed re-grading of all of them.
"""
import json
import uuid

from sqlalchemy import delete, select

from backend.app.db.base import get_iso_now
from backend.app.db.models import Answer, CriterionScore, Exam, RubricVersion, Submission
from backend.app.db.session import get_session
from backend.app.schemas import (
    CriterionScoreItem,
    GradedAnswerItem,
    StudentGradingExtractionResult,
)
from backend.app.services.grading_service import (
    _enforce_evidence_grounding_and_verdict,
    _rubric_question_key,
    grading_service,
)


def _question(sub_token: str, expected: str, marks: float, criterion_id: str) -> dict:
    return {
        "question_id": "Q1",
        "subquestion_id": sub_token,
        "section_id": "SEC_A",
        "question_text": f"MCQ {sub_token}",
        "official_answer": expected,
        "max_marks": marks,
        "criteria": [
            {"criterion_id": criterion_id, "description": "Correct option", "marks": marks}
        ],
    }


RUBRIC = {
    "exam_title": "Pair Keying",
    "subject": "Chemistry",
    "total_marks": 3.0,
    "sections": [{"section_id": "SEC_A", "max_marks": 3.0, "question_ids": ["Q1"]}],
    "questions": [
        _question("1", "a) Diborane (B2H6)", 1.0, "Q1.1_C1"),
        _question("2", "b) 3 hours", 0.5, "Q1.2_C1"),
        _question("3", "c) Zero order", 1.5, "Q1.3_C1"),
    ],
}


def _answer(sub_token: str, option: str, marks: float) -> GradedAnswerItem:
    return GradedAnswerItem(
        question_id="Q1",
        subquestion_id=sub_token,
        section_id="SEC_A",
        page_number=1,
        extracted_student_answer=f"option {option}",
        max_marks=marks,
        criterion_scores=[
            CriterionScoreItem(
                criterion_id=f"Q1.{sub_token}_C1",
                description="Correct option",
                max_marks=marks,
                awarded_marks=round(marks / 2, 2),  # model under-awards a PASS verdict
                evidence=f'PASS | QUOTE: "option {option}"',
            )
        ],
        grading_rationale="Matches the key",
        awarded_marks=round(marks / 2, 2),
        needs_review=False,
    )


def test_rubric_key_normalizes_subquestion_tokens():
    assert _rubric_question_key("Q1", "1") == _rubric_question_key(" Q1 ", "(1)")
    assert _rubric_question_key("Q1", "1") != _rubric_question_key("Q1", "2")
    assert _rubric_question_key("Q1", None) == ("q1", None)


def test_grounded_pass_pays_full_criterion_marks():
    assert (
        _enforce_evidence_grounding_and_verdict(
            awarded_marks=0.5,
            max_marks=1.0,
            evidence='PASS | QUOTE: "option a"',
            extracted_student_answer="option a",
        )
        == 1.0
    )


def test_subquestions_keep_their_own_answer_key_and_marks():
    exam_id = str(uuid.uuid4())
    sub_id = str(uuid.uuid4())
    rub_id = str(uuid.uuid4())
    now = get_iso_now()

    try:
        with get_session() as session:
            session.add(Exam(
                id=exam_id, title="Pair Keying", subject="Chemistry", total_marks=3.0,
                status="RUBRIC_APPROVED", created_at=now, updated_at=now,
            ))
            session.add(Submission(
                id=sub_id, exam_id=exam_id, student_name="Pair Keying Student",
                roll_number="PK1", original_file_path="dummy.pdf",
                canonical_pdf_path="dummy.pdf", max_marks=3.0, status="PROCESSING",
                created_at=now, updated_at=now,
            ))
            session.add(RubricVersion(
                id=rub_id, exam_id=exam_id, version_num=1, is_approved=1,
                rubric_data=json.dumps(RUBRIC), created_at=now,
            ))
            session.commit()

        result = StudentGradingExtractionResult(
            answers=[
                _answer("1", "a", 1.0),
                _answer("2", "b", 0.5),
                _answer("3", "c", 1.5),
            ]
        )
        details = grading_service.enforce_invariants_and_save(sub_id, exam_id, result, RUBRIC)

        by_sub = {a["subquestion_id"]: a for a in details["answers"]}
        assert set(by_sub) == {"1", "2", "3"}

        # Each sibling resolves its own rubric entry instead of the last one.
        assert by_sub["1"]["official_answer"] == "a) Diborane (B2H6)"
        assert by_sub["2"]["official_answer"] == "b) 3 hours"
        assert by_sub["3"]["official_answer"] == "c) Zero order"
        assert by_sub["1"]["question_text"] == "MCQ 1"
        assert by_sub["3"]["question_text"] == "MCQ 3"

        # Per-sub-question marks come from the matching rubric entry.
        assert by_sub["1"]["max_marks"] == 1.0
        assert by_sub["2"]["max_marks"] == 0.5
        assert by_sub["3"]["max_marks"] == 1.5

        # A grounded PASS pays full criterion marks, clamped to the question max.
        assert by_sub["1"]["awarded_marks"] == 1.0
        assert by_sub["2"]["awarded_marks"] == 0.5
        assert by_sub["3"]["awarded_marks"] == 1.5
        assert details["total_awarded_marks"] == 3.0
    finally:
        with get_session() as session:
            answer_ids = session.scalars(
                select(Answer.id).where(Answer.submission_id == sub_id)
            ).all()
            if answer_ids:
                session.execute(
                    delete(CriterionScore).where(CriterionScore.answer_id.in_(answer_ids))
                )
            session.execute(delete(Answer).where(Answer.submission_id == sub_id))
            session.execute(delete(RubricVersion).where(RubricVersion.exam_id == exam_id))
            session.execute(delete(Submission).where(Submission.id == sub_id))
            session.execute(delete(Exam).where(Exam.id == exam_id))
            session.commit()
