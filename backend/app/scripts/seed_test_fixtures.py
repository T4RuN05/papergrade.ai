"""Idempotent fixtures for the isolated test database.

Several legacy integration tests were written against the production database,
which happened to contain a `TEST INSTITUTE` (code `TEST_INST`) with a `BVI`
branch. These helpers recreate the minimum of that shape on a fresh test
database so those tests can run without touching production.

Ids and codes are deliberate: `inst_test_institute`, branch `br_28c2a5dfe193`,
institute code `TEST_INST`, branch code `TEST_BVI`, user `usr_test_bvi_001`.
"""

import logging
from sqlalchemy import select

from backend.app.db.base import get_iso_now
from backend.app.db.models import (
    Answer,
    Batch,
    Branch,
    Exam,
    ExamBatch,
    Institute,
    Student,
    Submission,
    User,
)
from backend.app.db.session import get_session
from backend.app.services.auth import hash_password

logger = logging.getLogger("SeedTestFixtures")

TEST_INSTITUTE_ID = "inst_test_institute"
TEST_INSTITUTE_CODE = "TEST_INST"
TEST_BRANCH_ID = "br_28c2a5dfe193"
TEST_BRANCH_CODE = "TEST_BVI"
TEST_BATCH_ID = "batch_test_bvi_seed"
TEST_STUDENT_USER_ID = "usr_test_bvi_001"
TEST_STUDENT_ID = "stu_test_bvi_001"
TEST_EXAM_ID = "exam_test_seed_posl"
TEST_SUBMISSION_ID = "sub_test_seed_posl_001"
TEST_ANSWER_ID = "ans_test_seed_posl_001"


def seed_test_fixtures() -> None:
    now = get_iso_now()
    with get_session() as session:
        institute = session.get(Institute, TEST_INSTITUTE_ID)
        if not institute:
            institute = Institute(
                id=TEST_INSTITUTE_ID,
                name="TEST INSTITUTE",
                code=TEST_INSTITUTE_CODE,
                created_at=now,
            )
            session.add(institute)

        branch = session.get(Branch, TEST_BRANCH_ID)
        if not branch:
            branch = Branch(
                id=TEST_BRANCH_ID,
                institute_id=TEST_INSTITUTE_ID,
                name="BVI",
                code=TEST_BRANCH_CODE,
                city="Mumbai",
                last_roll_sequence=0,
                created_at=now,
            )
            session.add(branch)

        batch = session.get(Batch, TEST_BATCH_ID)
        if not batch:
            batch = Batch(
                id=TEST_BATCH_ID,
                branch_id=TEST_BRANCH_ID,
                name="TEST INSTITUTE Batch",
                academic_year="2026",
                created_at=now,
            )
            session.add(batch)

        student_user = session.get(User, TEST_STUDENT_USER_ID)
        if not student_user:
            student_user = User(
                id=TEST_STUDENT_USER_ID,
                institute_id=TEST_INSTITUTE_ID,
                branch_id=TEST_BRANCH_ID,
                email="test.bvi.001@papergrade.ai",
                role="STUDENT",
                password_hash=hash_password("StudentPassword123!"),
                full_name="Test BVI Student",
                is_active=1,
                created_at=now,
            )
            session.add(student_user)

        student = session.get(Student, TEST_STUDENT_ID)
        if not student:
            student = Student(
                id=TEST_STUDENT_ID,
                batch_id=TEST_BATCH_ID,
                user_id=TEST_STUDENT_USER_ID,
                student_id_num="T00001",
                roll_number="TEST_INST-TEST_BVI-001",
                full_name="Test BVI Student",
                email="test.bvi.001@papergrade.ai",
                account_claimed=1,
                claimed_at=now,
                created_at=now,
            )
            session.add(student)

        exam = session.get(Exam, TEST_EXAM_ID)
        if not exam:
            exam = Exam(
                id=TEST_EXAM_ID,
                institute_id=TEST_INSTITUTE_ID,
                branch_id=TEST_BRANCH_ID,
                title="POSL Test",
                subject="Physics",
                total_marks=25.0,
                created_at=now,
            )
            session.add(exam)
        # Reconcile publication state even if the row pre-existed from an
        # earlier seed run (the fixture needs a *published* result to rank).
        exam.institute_id = TEST_INSTITUTE_ID
        exam.branch_id = TEST_BRANCH_ID
        exam.title = "POSL Test"
        exam.subject = "Physics"
        exam.total_marks = 25.0
        exam.status = "PUBLISHED"
        exam.lifecycle_status = "PUBLISHED"
        exam.is_published = 1
        exam.published_at = exam.published_at or now
        exam.batch_scope = "ALL"
        exam.chat_detail_level = "DETAILED"

        exam_batch = session.get(ExamBatch, f"eb_{TEST_EXAM_ID}")
        if not exam_batch:
            session.add(
                ExamBatch(
                    id=f"eb_{TEST_EXAM_ID}",
                    exam_id=TEST_EXAM_ID,
                    batch_id=TEST_BATCH_ID,
                )
            )

        submission = session.get(Submission, TEST_SUBMISSION_ID)
        if not submission:
            submission = Submission(
                id=TEST_SUBMISSION_ID,
                exam_id=TEST_EXAM_ID,
                batch_id=TEST_BATCH_ID,
                student_id=TEST_STUDENT_ID,
                student_name="Test BVI Student",
                roll_number="TEST_INST-TEST_BVI-001",
                original_file_path="test/posl-001.pdf",
                canonical_pdf_path="test/posl-001.pdf",
                page_count=3,
                file_size_bytes=1024,
                submission_status="SUBMITTED",
                status="COMPLETED",
                publication_status="PUBLISHED",
                total_awarded_marks=18.0,
                max_marks=25.0,
                percentage=72.0,
                submitted_at=now,
                graded_at=now,
                created_at=now,
            )
            session.add(submission)

        answer = session.get(Answer, TEST_ANSWER_ID)
        if not answer:
            session.add(
                Answer(
                    id=TEST_ANSWER_ID,
                    submission_id=TEST_SUBMISSION_ID,
                    question_id="Q1",
                    awarded_marks=18.0,
                    max_marks=25.0,
                    needs_review=0,
                    extracted_text="Test answer text.",
                    grading_rationale="Accepted.",
                    created_at=now,
                )
            )

        session.commit()

        present = session.scalar(
            select(Student.id).where(Student.id == TEST_STUDENT_ID)
        )
        logger.info("test fixtures present: %s", bool(present))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    seed_test_fixtures()
    print("Test fixtures seeded.")
