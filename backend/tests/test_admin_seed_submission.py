from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db.base import Base, get_iso_now
from backend.app.db.models import (
    Batch,
    Branch,
    Exam,
    Institute,
    Notification,
    Student,
    Submission,
    User,
)
from backend.app.db.session import get_db
from backend.app.main import app
from backend.app.routers import submissions as submissions_router
from backend.app.services.auth import get_current_user


class _FakeStorage:
    def __init__(self):
        self.existing = set()
        self.deleted = []

    def generate_presigned_upload_url(self, *, key: str, content_type: str, expires_in: int = 300):
        self.existing.add(key)
        return {
            "url": f"https://r2.example.test/{key}?X-Amz-Signature=fakehmac",
            "method": "PUT",
            "fields": {},
            "headers": {"Content-Type": content_type},
            "is_direct_cloud": True,
        }

    def file_exists(self, key: str) -> bool:
        return key in self.existing

    def delete_file(self, key: str) -> None:
        self.deleted.append(key)
        self.existing.discard(key)


@pytest.fixture
def admin_seed_env(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)

    @contextmanager
    def fake_get_session():
        s = sessions()
        try:
            yield s
        finally:
            s.close()

    fake_storage = _FakeStorage()
    monkeypatch.setattr(submissions_router, "get_session", fake_get_session)
    monkeypatch.setattr(submissions_router, "get_storage_service", lambda: fake_storage)

    previous_overrides = app.dependency_overrides.copy()

    def override_get_db():
        s = sessions()
        try:
            yield s
        finally:
            s.close()

    current_role = {"role": "ROOT_ADMIN", "sub": "root-1"}

    def override_user():
        return dict(current_role)

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_user

    with sessions() as s:
        inst = Institute(id="inst_test_institute", name="TEST INSTITUTE", code="TEST")
        branch = Branch(id="br_test", institute_id=inst.id, name="Test Branch", code="TST", city="Mumbai")
        batch = Batch(id="bat_test", branch_id=branch.id, name="Batch A")
        exam = Exam(
            id="exam-seed-1",
            institute_id=inst.id,
            branch_id=branch.id,
            title="Chem Seed Test",
            subject="Chemistry",
            total_marks=25.0,
            batch_scope="SPECIFIC",
            batch_ids='["bat_test"]',
            status="EVALUATED",
            lifecycle_status="EVALUATED",
        )
        u1 = User(id="usr-s1", email="s1@test.local", password_hash="x", role="STUDENT", full_name="Aarav", institute_id=inst.id)
        stu1 = Student(id="stu-1", user_id=u1.id, batch_id=batch.id, student_id_num="2001", roll_number="001", full_name="Aarav")
        stu2 = Student(id="stu-2", batch_id=batch.id, student_id_num="2002", roll_number="002", full_name="Zoya")
        s.add_all([inst, branch, batch, exam, u1, stu1, stu2])
        s.commit()

    yield TestClient(app), sessions, fake_storage, current_role
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous_overrides)
    engine.dispose()


def test_admin_seed_endpoints_forbid_non_root_roles(admin_seed_env):
    client, _, _, current_role = admin_seed_env
    for role in ("BRANCH_MANAGER", "TEACHER", "STUDENT", "PARENT"):
        current_role["role"] = role
        assert client.get("/api/submissions/exam-seed-1/admin-seed/candidates").status_code == 403
        assert (
            client.post(
                "/api/submissions/exam-seed-1/admin-seed/request-upload",
                json={"student_id": "stu-1", "roll_number": "001"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/submissions/exam-seed-1/admin-seed/confirm-upload",
                json={
                    "student_id": "stu-1",
                    "roll_number": "001",
                    "student_name": "Aarav",
                    "storage_key": "submissions/exam-seed-1/stu-1/x.pdf",
                },
            ).status_code
            == 403
        )


def test_root_admin_can_seed_silently_and_replace(admin_seed_env):
    client, sessions, _, current_role = admin_seed_env
    current_role["role"] = "ROOT_ADMIN"

    cand_res = client.get("/api/submissions/exam-seed-1/admin-seed/candidates")
    assert cand_res.status_code == 200
    assert len(cand_res.json()["candidates"]) == 2

    req_res = client.post(
        "/api/submissions/exam-seed-1/admin-seed/request-upload",
        json={"student_id": "stu-1", "roll_number": "001", "batch_id": "bat_test"},
    )
    assert req_res.status_code == 200
    req_data = req_res.json()
    assert "X-Amz-Signature=fakehmac" in req_data["upload_url"]

    conf_res = client.post(
        "/api/submissions/exam-seed-1/admin-seed/confirm-upload",
        json={
            "student_id": "stu-1",
            "roll_number": "001",
            "student_name": "Aarav",
            "batch_id": "bat_test",
            "storage_key": req_data["destination_key"],
            "upload_session_id": req_data["upload_session_id"],
            "file_size_bytes": 102400,
            "page_count": 4,
            "sha256_hash": "abc123",
            "page_hashes": ["1111111111111111"],
        },
    )
    assert conf_res.status_code == 200, conf_res.text

    with sessions() as s:
        sub = s.scalar(select(Submission).where(Submission.student_id == "stu-1"))
        assert sub is not None
        assert sub.capture_source == "ROOT_ADMIN_SEED"
        assert sub.status == "UPLOADED"
        assert sub.page_count == 4
        # Zero notifications to anyone
        assert s.scalars(select(Notification)).all() == []

    # Attempting to seed again without replace_existing=True returns 409
    dup_res = client.post(
        "/api/submissions/exam-seed-1/admin-seed/request-upload",
        json={"student_id": "stu-1", "roll_number": "001", "replace_existing": False},
    )
    assert dup_res.status_code == 409
