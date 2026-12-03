"""End-to-end persistence test for unverified criterion evidence.

A PASS whose QUOTE cannot be located in the transcript used to be zeroed
silently, so the review card rendered "PASS" next to "0". Now the model's marks
are kept, the stored evidence is prefixed ``UNVERIFIED:`` and the answer and
submission are flagged for teacher review.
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
from backend.app.services.grading_service import UNVERIFIED_EVIDENCE_PREFIX, grading_service

RUBRIC = {
    "exam_title": "Unverified Evidence",
    "subject": "Physics",
    "total_marks": 4.0,
    "sections": [{"section_id": "SEC_A", "max_marks": 4.0, "question_ids": ["Q14"]}],
    "questions": [
        {
            "question_id": "Q14",
            "subquestion_id": None,
            "section_id": "SEC_A",
            "question_text": "Normal modes of a stretched string",
            "official_answer": "n = (1/2L) sqrt(T/m)",
            "max_marks": 4.0,
            "criteria": [
                {"criterion_id": "C1", "description": "Wave speed", "marks": 0.5},
                {"criterion_id": "C2", "description": "Fundamental", "marks": 1.5},
                {"criterion_id": "C3", "description": "First overtone", "marks": 1.0},
                {"criterion_id": "C4", "description": "Second overtone", "marks": 1.0},
            ],
        }
    ],
}

TRANSCRIPT = (
    "v = sqrt(T/m). for fundamental l = lambda/2 -> lambda = 2l. "
    "n = 1/2l sqrt(T/m). for 1st overtone l = lambda. n1 = v/l = 2n. "
    "for 2nd overtone l = 3lambda/2. n2 = 3/2l sqrt(T/m) = 3n."
)


def _answer() -> GradedAnswerItem:
    return GradedAnswerItem(
        question_id="Q14",
        subquestion_id=None,
        section_id="SEC_A",
        page_number=1,
        extracted_student_answer=TRANSCRIPT,
        max_marks=4.0,
        criterion_scores=[
            # Grounded: the quote is in the transcript.
            CriterionScoreItem(
                criterion_id="C1",
                description="Wave speed",
                max_marks=0.5,
                awarded_marks=0.5,
                evidence='PASS | QUOTE: "v = sqrt(T/m)"',
            ),
            # Elided equation: grounds through the token subsequence check.
            CriterionScoreItem(
                criterion_id="C2",
                description="Fundamental",
                max_marks=1.5,
                awarded_marks=1.5,
                evidence='PASS | QUOTE: "n = 1/2l sqrt(T/m)"',
            ),
            # Ungrounded: the quote is nowhere in the transcript.
            CriterionScoreItem(
                criterion_id="C3",
                description="First overtone",
                max_marks=1.0,
                awarded_marks=1.0,
                evidence='PASS | QUOTE: "n1 = 4n"',
            ),
            CriterionScoreItem(
                criterion_id="C4",
                description="Second overtone",
                max_marks=1.0,
                awarded_marks=1.0,
                evidence='PASS | QUOTE: "n2 = 5n"',
            ),
        ],
        grading_rationale="Complete derivation.",
        awarded_marks=4.0,
        needs_review=False,
    )


def test_unverified_evidence_is_stored_flagged_and_not_zeroed():
    exam_id = str(uuid.uuid4())
    sub_id = str(uuid.uuid4())
    rub_id = str(uuid.uuid4())
    now = get_iso_now()

    try:
        with get_session() as session:
            session.add(Exam(
                id=exam_id, title="Unverified Evidence", subject="Physics", total_marks=4.0,
                status="RUBRIC_APPROVED", created_at=now, updated_at=now,
            ))
            session.add(Submission(
                id=sub_id, exam_id=exam_id, student_name="Unverified Student",
                roll_number="UV1", original_file_path="dummy.pdf",
                canonical_pdf_path="dummy.pdf", max_marks=4.0, status="PROCESSING",
                created_at=now, updated_at=now,
            ))
            session.add(RubricVersion(
                id=rub_id, exam_id=exam_id, version_num=1, is_approved=1,
                rubric_data=json.dumps(RUBRIC), created_at=now,
            ))
            session.commit()

        details = grading_service.enforce_invariants_and_save(
            sub_id, exam_id, StudentGradingExtractionResult(answers=[_answer()]), RUBRIC
        )

        # Marks are kept, not silently zeroed.
        assert details["total_awarded_marks"] == 4.0

        with get_session() as session:
            answer = session.scalars(select(Answer).where(Answer.submission_id == sub_id)).one()
            assert answer.awarded_marks == 4.0
            assert answer.needs_review == 1
            assert "C3" in (answer.review_reason or "")
            assert "C4" in (answer.review_reason or "")

            scores = {
                cs.criterion_id: cs
                for cs in session.scalars(
                    select(CriterionScore).where(CriterionScore.answer_id == answer.id)
                ).all()
            }
            # Grounded criteria keep their verdict untouched.
            assert scores["C1"].evidence == 'PASS | QUOTE: "v = sqrt(T/m)"'
            assert scores["C2"].awarded_marks == 1.5
            # Elided equation grounds, so it is NOT flagged.
            assert not scores["C2"].evidence.startswith(UNVERIFIED_EVIDENCE_PREFIX)
            # Unverifiable quotes keep their marks and say so in the stored evidence.
            assert scores["C3"].awarded_marks == 1.0
            assert scores["C3"].evidence.startswith(UNVERIFIED_EVIDENCE_PREFIX)
            assert scores["C4"].evidence.startswith(UNVERIFIED_EVIDENCE_PREFIX)

            submission = session.scalars(select(Submission).where(Submission.id == sub_id)).one()
            assert submission.status == "NEEDS_REVIEW"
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
