import pytest
import io
import openpyxl
from backend.app.db.session import get_session
from backend.app.db.models import Branch, Exam, Batch, Student, User
from sqlalchemy import select, delete
from backend.app.routers.tenancy import (
    create_batch,
    CreateBatchRequest,
    add_single_student,
    CreateStudentRequest,
    generate_unique_student_id_num,
)
from backend.app.routers.auth import claim_account, ClaimAccountRequest
from starlette.requests import Request


def _mock_request() -> Request:
    """Minimal Starlette Request for direct (non-TestClient) route calls."""
    return Request({
        "type": "http",
        "method": "POST",
        "path": "/api/auth/claim-account",
        "headers": [],
        "client": ("127.0.0.1", 12345),
        "scheme": "http",
        "server": ("testserver", 80),
        "query_string": b"",
    })

def test_student_creation_and_account_claim():
    # 1. Setup test branch and test exam (never production CATCH 25)
    with get_session() as session:
        branch = session.scalar(select(Branch).where(Branch.institute_id == "inst_test_institute").limit(1))
        assert branch is not None, "TEST INSTITUTE branch required"
        branch_id = branch.id
        
        # Ensure a non-production test exam exists
        ex = session.scalar(select(Exam).where(Exam.institute_id == "inst_test_institute").limit(1))
        if not ex:
            ex = session.scalar(select(Exam).where(Exam.institute_id != "inst_e1eeda3473c3").limit(1))
        assert ex is not None, "Non-production Exam required"
        exam_id = ex.id

    admin_user = {"sub": "usr_test_admin", "role": "ROOT_ADMIN"}
    batch_id = None
    claimed_user_id = None
    student_id_num = None
    
    try:
        with get_session() as session:
            batch_res = create_batch(
                CreateBatchRequest(branch_id=branch_id, exam_id=exam_id, name="Grade 10 - Section A"),
                current_user=admin_user,
                db=session
            )
            batch_id = batch_res["id"]
            
            # 2. Add single student (system-allocated roll number)
            stu_res = add_single_student(
                batch_id,
                CreateStudentRequest(full_name="Alice Wonder"),
                current_user=admin_user,
                db=session
            )
            assert stu_res["status"] == "success"
            student_id_num = stu_res["student_id_num"]
            assert len(student_id_num) == 6
            allocated_roll = stu_res["roll_number"]
            
            # 3. Claim account without requiring student_id_num
            claim_res = claim_account(
                ClaimAccountRequest(
                    roll_number=allocated_roll,
                    password="MySecretPassword123"
                ),
                _mock_request(),
                db=session
            )
            assert claim_res.access_token is not None
            assert claim_res.user["role"] == "STUDENT"
            assert claim_res.user["full_name"] == "Alice Wonder"
            claimed_user_id = claim_res.user["id"]
            
            # 4. Attempt to claim again - must fail
            with pytest.raises(Exception):
                claim_account(
                    ClaimAccountRequest(
                        roll_number=allocated_roll,
                        password="AnotherPassword"
                    ),
                    _mock_request(),
                    db=session
                )
    finally:
        with get_session() as session:
            if claimed_user_id:
                session.execute(delete(User).where(User.id == claimed_user_id))
            if batch_id:
                session.execute(delete(Student).where(Student.batch_id == batch_id))
                session.execute(delete(Batch).where(Batch.id == batch_id))
            session.commit()
