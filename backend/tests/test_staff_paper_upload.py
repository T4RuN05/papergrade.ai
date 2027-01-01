"""Tests for multi-role staff answer sheet upload (ROOT_ADMIN, INSTITUTE_DIRECTOR, BRANCH_MANAGER)."""

from contextlib import contextmanager

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db.base import Base, get_iso_now
from backend.app.db.models import Batch, Branch, Exam, Institute, Student, Submission, User
from backend.app.db.session import get_db
from backend.app.routers import submissions as sub_router
from backend.app.services.auth import get_current_user


class _FakeStorage:
    def __init__(self):
        self.files = set()

    def generate_presigned_upload_url(self, key: str, content_type: str = "application/pdf", expires_in: int = 300):
        self.files.add(key)
        return {
            "url": f"https://fake-storage.invalid/{key}",
            "method": "PUT",
            "fields": {},
            "headers": {"Content-Type": content_type},
            "is_direct_cloud": True,
        }

    def file_exists(self, key: str) -> bool:
        return key in self.files

    def delete_file(self, key: str) -> None:
        self.files.discard(key)


@pytest.fixture()
def env(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    storage = _FakeStorage()

    @contextmanager
    def _fake_session():
        s = factory()
        try:
            yield s
        finally:
            s.close()

    def _override_get_db():
        s = factory()
        try:
            yield s
        finally:
            s.close()

    actor = {"sub": "u_bm1", "role": "BRANCH_MANAGER", "institute_id": "inst_1", "branch_id": "br_1"}

    app = FastAPI()
    app.include_router(sub_router.router, prefix="/api/submissions")
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = lambda: dict(actor)

    monkeypatch.setattr(sub_router, "get_session", _fake_session)
    monkeypatch.setattr(sub_router, "get_storage_service", lambda: storage)

    now = get_iso_now()
    with factory() as s:
        s.add_all(
            [
                Institute(id="inst_1", name="Inst 1", code="I1", created_at=now),
                Institute(id="inst_2", name="Inst 2", code="I2", created_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                Branch(id="br_1", institute_id="inst_1", name="Branch 1", code="B1", city="Mumbai", created_at=now),
                Branch(id="br_2", institute_id="inst_1", name="Branch 2", code="B2", city="Mumbai", created_at=now),
                Branch(id="br_3", institute_id="inst_2", name="Branch 3", code="B3", city="Pune", created_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                Batch(id="bat_1", branch_id="br_1", name="Batch 1", academic_year="2026", created_at=now, updated_at=now),
                Batch(id="bat_2", branch_id="br_2", name="Batch 2", academic_year="2026", created_at=now, updated_at=now),
                Batch(id="bat_3", branch_id="br_3", name="Batch 3", academic_year="2026", created_at=now, updated_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                User(id="u_bm1", email="bm1@t.local", full_name="BM 1", role="BRANCH_MANAGER", institute_id="inst_1", branch_id="br_1", password_hash="x", is_active=1, token_version=1, created_at=now),
                User(id="u_dir1", email="dir1@t.local", full_name="Dir 1", role="INSTITUTE_DIRECTOR", institute_id="inst_1", branch_id=None, password_hash="x", is_active=1, token_version=1, created_at=now),
                User(id="u_root", email="root@t.local", full_name="Root", role="ROOT_ADMIN", institute_id=None, branch_id=None, password_hash="x", is_active=1, token_version=1, created_at=now),
                User(id="u_teach", email="t@t.local", full_name="Teacher", role="TEACHER", institute_id="inst_1", branch_id="br_1", password_hash="x", is_active=1, token_version=1, created_at=now),
                User(id="u_stu", email="s@t.local", full_name="Student", role="STUDENT", institute_id="inst_1", branch_id="br_1", password_hash="x", is_active=1, token_version=1, created_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                Student(id="stu_1", batch_id="bat_1", student_id_num="1", full_name="Student One", roll_number="B1-001", created_at=now),
                Student(id="stu_2", batch_id="bat_2", student_id_num="2", full_name="Student Two", roll_number="B2-001", created_at=now),
                Student(id="stu_3", batch_id="bat_3", student_id_num="3", full_name="Student Three", roll_number="B3-001", created_at=now),
                # Published exam in br_1 (should STILL allow upload for all 3 roles)
                Exam(id="ex_1", institute_id="inst_1", branch_id="br_1", title="Published B1 Exam", subject="Physics", batch_ids='["bat_1"]', status="PUBLISHED", is_published=1, total_marks=40.0, created_at=now, updated_at=now),
                Exam(id="ex_2", institute_id="inst_1", branch_id="br_2", title="B2 Exam", subject="Chemistry", batch_ids='["bat_2"]', status="DRAFT", is_published=0, total_marks=40.0, created_at=now, updated_at=now),
                Exam(id="ex_3", institute_id="inst_2", branch_id="br_3", title="Inst 2 Exam", subject="Maths", batch_ids='["bat_3"]', status="DRAFT", is_published=0, total_marks=40.0, created_at=now, updated_at=now),
            ]
        )
        s.commit()

    yield {"client": TestClient(app), "actor": actor, "factory": factory}
    engine.dispose()


def test_branch_manager_scope_published_allowed_and_student_validation(env):
    client = env["client"]
    actor = env["actor"]

    # Own branch + PUBLISHED exam -> ALLOWED
    assert client.get("/api/submissions/ex_1/admin-seed/candidates").status_code == 200
    r_req = client.post(
        "/api/submissions/ex_1/admin-seed/request-upload",
        json={"student_id": "stu_1", "roll_number": "B1-001", "batch_id": "bat_1"},
    )
    assert r_req.status_code == 200
    r_conf = client.post(
        "/api/submissions/ex_1/admin-seed/confirm-upload",
        json={
            "student_id": "stu_1",
            "roll_number": "B1-001",
            "student_name": "Student One",
            "batch_id": "bat_1",
            "storage_key": r_req.json()["destination_key"],
            "upload_session_id": r_req.json()["upload_session_id"],
            "page_count": 3,
        },
    )
    assert r_conf.status_code == 200
    with env["factory"]() as s:
        sub = s.scalar(select(Submission).where(Submission.id == r_conf.json()["submission_id"]))
        assert sub is not None
        assert sub.capture_source == "BRANCH_MANAGER_UPLOAD"

    # Cross-branch exam -> 403
    assert client.get("/api/submissions/ex_2/admin-seed/candidates").status_code == 403

    # Student from another branch attached to ex_1 -> 403
    r_bad = client.post(
        "/api/submissions/ex_1/admin-seed/request-upload",
        json={"student_id": "stu_2", "roll_number": "B2-001", "batch_id": "bat_2"},
    )
    assert r_bad.status_code == 403

    # Director can upload to ANY branch in own institute, blocked on Inst 2
    actor.update({"sub": "u_dir1", "role": "INSTITUTE_DIRECTOR", "institute_id": "inst_1", "branch_id": None})
    r_d = client.post(
        "/api/submissions/ex_2/admin-seed/request-upload",
        json={"student_id": "stu_2", "roll_number": "B2-001", "batch_id": "bat_2"},
    )
    assert r_d.status_code == 200
    r_dc = client.post(
        "/api/submissions/ex_2/admin-seed/confirm-upload",
        json={
            "student_id": "stu_2",
            "roll_number": "B2-001",
            "student_name": "Student Two",
            "batch_id": "bat_2",
            "storage_key": r_d.json()["destination_key"],
            "upload_session_id": r_d.json()["upload_session_id"],
            "page_count": 2,
        },
    )
    assert r_dc.status_code == 200
    with env["factory"]() as s:
        sub2 = s.scalar(select(Submission).where(Submission.id == r_dc.json()["submission_id"]))
        assert sub2.capture_source == "DIRECTOR_UPLOAD"

    assert client.get("/api/submissions/ex_3/admin-seed/candidates").status_code == 403

    # TEACHER and STUDENT -> 403
    for bad_role, bad_uid in (("TEACHER", "u_teach"), ("STUDENT", "u_stu")):
        actor.update({"sub": bad_uid, "role": bad_role, "institute_id": "inst_1", "branch_id": "br_1"})
        assert client.get("/api/submissions/ex_1/admin-seed/candidates").status_code == 403
