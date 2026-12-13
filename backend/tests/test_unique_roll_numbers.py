import pytest
from sqlalchemy import select, text
from backend.app.db.session import get_session
from backend.app.db.models import Institute, Branch, Batch, Student, User
from backend.app.routers.tenancy import allocate_next_roll_numbers

def test_atomic_roll_allocation():
    with get_session() as session:
        # Use the isolated TEST INSTITUTE branch; never touch a production branch.
        test_branch = session.scalar(
            select(Branch).where(Branch.institute_id == "inst_test_institute").limit(1)
        )
        assert test_branch is not None, "TEST INSTITUTE branch required"
        institute = session.get(Institute, test_branch.institute_id)
        assert institute is not None
        initial_seq = test_branch.last_roll_sequence
        prefix = f"{institute.code}-{test_branch.code}-"

        # Allocate 3 roll numbers
        allocated = allocate_next_roll_numbers(session, test_branch.id, count=3)
        assert len(allocated) == 3
        assert allocated[0] == f"{prefix}{initial_seq + 1:03d}"
        assert allocated[1] == f"{prefix}{initial_seq + 2:03d}"
        assert allocated[2] == f"{prefix}{initial_seq + 3:03d}"
        assert test_branch.last_roll_sequence == initial_seq + 3

        # Restore the sequence so repeated runs stay deterministic.
        test_branch.last_roll_sequence = initial_seq
        session.commit()

def test_unique_roll_numbers_across_database():
    with get_session() as session:
        # Assert no duplicate roll numbers exist anywhere in the database
        rows = session.execute(
            text("SELECT roll_number, count(*) FROM students GROUP BY roll_number HAVING count(*) > 1;")
        ).fetchall()
        assert len(rows) == 0, f"Found duplicate roll numbers: {rows}"

        # Assert TEST INSTITUTE students have TEST_INST prefix
        test_students = session.scalars(
            select(Student)
            .join(Batch, Student.batch_id == Batch.id)
            .join(Branch, Batch.branch_id == Branch.id)
            .join(Institute, Branch.institute_id == Institute.id)
            .where(Institute.code == "TEST_INST")
        ).all()
        for s in test_students:
            assert s.roll_number.startswith("TEST_INST-TEST_BVI")

        # Assert CATCH 25 students have C25 prefix
        c25_students = session.scalars(
            select(Student)
            .join(Batch, Student.batch_id == Batch.id)
            .join(Branch, Batch.branch_id == Branch.id)
            .join(Institute, Branch.institute_id == Institute.id)
            .where(Institute.code == "C25")
        ).all()
        for s in c25_students:
            assert s.roll_number.startswith("C25-BVI-")

