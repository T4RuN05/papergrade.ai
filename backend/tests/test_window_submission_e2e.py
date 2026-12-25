from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json

import fitz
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
    ExamBatch,
    Institute,
    Student,
    Submission,
    SubmissionWindow,
    User,
)
from backend.app.db.session import get_db
from backend.app.main import app
from backend.app.routers import students as students_router
from backend.app.routers import submissions as submissions_router
from backend.app.routers import windows as windows_router
from backend.app.services.auth import get_current_user


class _FakeStorage:
    def __init__(self):
        self.files = {}

    def generate_presigned_upload_url(self, *, key: str, content_type: str, expires_in: int = 300):
        return {
            "url": f"https://r2.example.test/{key}?X-Amz-Signature=hmac",
            "method": "PUT",
            "fields": {},
            "headers": {"Content-Type": content_type},
            "is_direct_cloud": True,
        }

    def put_simulated_r2_object(self, key: str, content: bytes):
        self.files[key] = content

    def upload_file(self, content: bytes, key: str, content_type: str = "application/pdf"):
        self.files[key] = content

    def file_exists(self, key: str) -> bool:
        return key in self.files

    def delete_file(self, key: str) -> None:
        self.files.pop(key, None)


def _make_sample_pdf_bytes(text: str = "Page 1") -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


@pytest.fixture
def e2e_env(monkeypatch):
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
    monkeypatch.setattr(windows_router, "_window_status_cache", windows_router.BoundedTTLCache(maxsize=64, ttl=2.0))
    monkeypatch.setattr(submissions_router, "_submission_confirm_cache", windows_router.BoundedTTLCache(maxsize=64, ttl=15.0))
    submissions_router._submission_in_flight.clear()
    students_router.invalidate_window_cache()

    previous_overrides = app.dependency_overrides.copy()

    def override_get_db():
        s = sessions()
        try:
            yield s
        finally:
            s.close()

    current_user = {
        "sub": "usr-admin",
        "role": "ROOT_ADMIN",
        "institute_id": "inst_test_institute",
        "branch_id": "br_test",
    }

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: dict(current_user)

    with sessions() as s:
        inst = Institute(id="inst_test_institute", name="TEST INSTITUTE", code="TEST")
        branch = Branch(id="br_test", institute_id=inst.id, name="Test Branch", code="TST", city="Mumbai")
        batch = Batch(id="bat_test", branch_id=branch.id, name="Batch A")
        exam = Exam(
            id="exam-e2e-1",
            institute_id=inst.id,
            branch_id=branch.id,
            title="E2E Physics",
            subject="Physics",
            total_marks=25.0,
            batch_scope="SPECIFIC",
            batch_ids='["bat_test"]',
            status="DRAFT",
            lifecycle_status="SETUP",
        )
        u1 = User(id="usr-s1", email="s1@test.local", password_hash="x", role="STUDENT", full_name="Student 1", institute_id=inst.id, branch_id=branch.id)
        u2 = User(id="usr-s2", email="s2@test.local", password_hash="x", role="STUDENT", full_name="Student 2", institute_id=inst.id, branch_id=branch.id)
        st1 = Student(id="stu-1", user_id=u1.id, batch_id=batch.id, student_id_num="1001", roll_number="001", full_name="Student 1")
        st2 = Student(id="stu-2", user_id=u2.id, batch_id=batch.id, student_id_num="1002", roll_number="002", full_name="Student 2")
        s.add_all([inst, branch, batch, exam, ExamBatch(exam_id=exam.id, batch_id=batch.id), u1, u2, st1, st2])
        s.commit()

    yield TestClient(app), sessions, fake_storage, current_user
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous_overrides)
    engine.dispose()


def _as_student(current_user: dict, user_id: str, student_id: str, roll: str, name: str):
    current_user.clear()
    current_user.update({
        "sub": user_id,
        "role": "STUDENT",
        "institute_id": "inst_test_institute",
        "branch_id": "br_test",
        "batch_id": "bat_test",
        "student_id": student_id,
        "roll_number": roll,
        "full_name": name,
    })


def _as_admin(current_user: dict):
    current_user.clear()
    current_user.update({
        "sub": "usr-admin",
        "role": "ROOT_ADMIN",
        "institute_id": "inst_test_institute",
        "branch_id": "br_test",
    })


def test_window_lifecycle_and_student_cache_invalidation(e2e_env):
    client, sessions, _, current_user = e2e_env
    _as_admin(current_user)

    # Seed stale entry in students._window_cache
    with students_router._cache_lock:
        students_router._window_cache["window_exam_exam-e2e-1"] = {"time": 9999999999.0, "data": None}

    open_res = client.post("/api/windows/exam-e2e-1/open", json={"duration_minutes": 10, "grace_minutes": 2})
    assert open_res.status_code == 200, open_res.text
    # PortalStateEpochManager.bump_branch must clear students._window_cache
    with students_router._cache_lock:
        assert "window_exam_exam-e2e-1" not in students_router._window_cache

    ext_res = client.post("/api/windows/exam-e2e-1/extend", json={"additional_minutes": 5})
    assert ext_res.status_code == 200

    close_res = client.post("/api/windows/exam-e2e-1/close", json={"reason": "Done"})
    assert close_res.status_code == 200
    assert close_res.json()["is_active"] is False

    stat_res = client.get("/api/windows/exam-e2e-1/status")
    assert stat_res.status_code == 200
    assert stat_res.json()["is_active"] is False


def test_grace_period_and_expired_window_enforcement(e2e_env):
    client, sessions, fake_storage, current_user = e2e_env
    pdf_bytes = _make_sample_pdf_bytes("Grace test")

    now = datetime.now(timezone.utc)
    with sessions() as s:
        s.add(SubmissionWindow(
            id="win-grace",
            exam_id="exam-e2e-1",
            branch_id="br_test",
            window_number=1,
            opened_at=(now - timedelta(minutes=11)).isoformat(),
            deadline_at=(now - timedelta(minutes=1)).isoformat(),
            grace_deadline_at=(now + timedelta(minutes=1)).isoformat(),
            status="OPEN",
            created_at=now.isoformat(),
        ))
        s.commit()

    # Inside 2-min grace period: request-upload & confirm-upload succeed
    _as_student(current_user, "usr-s1", "stu-1", "001", "Student 1")
    req_res = client.post(
        "/api/submissions/exam-e2e-1/request-upload",
        json={"roll_number": "001", "student_id": "stu-1", "batch_id": "bat_test"},
    )
    assert req_res.status_code == 200, req_res.text
    key = req_res.json()["destination_key"]
    fake_storage.put_simulated_r2_object(key, pdf_bytes)

    conf_res = client.post(
        "/api/submissions/exam-e2e-1/confirm-upload",
        json={
            "roll_number": "001",
            "student_name": "Student 1",
            "student_id": "stu-1",
            "batch_id": "bat_test",
            "storage_key": key,
            "upload_session_id": req_res.json()["upload_session_id"],
            "file_size_bytes": len(pdf_bytes),
            "page_count": 1,
            "capture_source": "NATIVE_CAMERA",
        },
    )
    assert conf_res.status_code == 200, conf_res.text

    # Past grace_deadline_at: upload-single fallback & request-upload are rejected
    with sessions() as s:
        w = s.get(SubmissionWindow, "win-grace")
        w.grace_deadline_at = (now - timedelta(seconds=5)).isoformat()
        s.commit()

    expired_req = client.post(
        "/api/submissions/exam-e2e-1/request-upload",
        json={"roll_number": "001", "student_id": "stu-1", "batch_id": "bat_test"},
    )
    assert expired_req.status_code == 400


def test_unsubmitted_only_reopen_blocks_prior_submitter_but_allows_new_replacement(e2e_env):
    client, sessions, fake_storage, current_user = e2e_env
    pdf_bytes = _make_sample_pdf_bytes("Reopen test")

    now = datetime.now(timezone.utc)
    with sessions() as s:
        s.add(Submission(
            id="sub-prior-1",
            exam_id="exam-e2e-1",
            batch_id="bat_test",
            student_id="stu-1",
            student_name="Student 1",
            roll_number="001",
            original_file_path="old.pdf",
            canonical_pdf_path="old.pdf",
            submission_status="SUBMITTED",
            status="UPLOADED",
            submitted_at=(now - timedelta(minutes=20)).isoformat(),
        ))
        s.add(SubmissionWindow(
            id="win-1",
            exam_id="exam-e2e-1",
            branch_id="br_test",
            window_number=1,
            opened_at=(now - timedelta(minutes=30)).isoformat(),
            deadline_at=(now - timedelta(minutes=10)).isoformat(),
            grace_deadline_at=(now - timedelta(minutes=8)).isoformat(),
            status="CLOSED",
            created_at=(now - timedelta(minutes=30)).isoformat(),
        ))
        s.commit()

    _as_admin(current_user)
    reopen = client.post(
        "/api/windows/exam-e2e-1/reopen",
        json={"reason": "Network outage", "reopen_scope": "UNSUBMITTED_ONLY", "duration_minutes": 15},
    )
    assert reopen.status_code == 200

    # Student 1 (submitted before reopen) is blocked
    _as_student(current_user, "usr-s1", "stu-1", "001", "Student 1")
    r1 = client.post(
        "/api/submissions/exam-e2e-1/request-upload",
        json={"roll_number": "001", "student_id": "stu-1", "batch_id": "bat_test"},
    )
    assert r1.status_code == 403

    # Student 2 (previously unsubmitted) can submit and then replace within the same reopened window
    _as_student(current_user, "usr-s2", "stu-2", "002", "Student 2")
    for attempt in range(2):
        r2 = client.post(
            "/api/submissions/exam-e2e-1/request-upload",
            json={"roll_number": "002", "student_id": "stu-2", "batch_id": "bat_test"},
        )
        assert r2.status_code == 200
        key = r2.json()["destination_key"]
        fake_storage.put_simulated_r2_object(key, pdf_bytes)
        c2 = client.post(
            "/api/submissions/exam-e2e-1/confirm-upload",
            json={
                "roll_number": "002",
                "student_name": "Student 2",
                "student_id": "stu-2",
                "batch_id": "bat_test",
                "storage_key": key,
                "upload_session_id": r2.json()["upload_session_id"],
                "file_size_bytes": len(pdf_bytes),
                "page_count": 1,
                "capture_source": "NATIVE_CAMERA",
            },
        )
        assert c2.status_code == 200
        assert c2.json()["is_replacement"] is (attempt == 1)


def test_confirm_upload_idempotency_inflight_lock_and_integrity_flags(e2e_env):
    client, sessions, fake_storage, current_user = e2e_env
    pdf_bytes = _make_sample_pdf_bytes("Same paper")

    _as_admin(current_user)
    client.post("/api/windows/exam-e2e-1/open", json={"duration_minutes": 15, "grace_minutes": 2})

    # Security: student cannot submit for another roll number or with GALLERY source
    _as_student(current_user, "usr-s1", "stu-1", "001", "Student 1")
    bola = client.post(
        "/api/submissions/exam-e2e-1/request-upload",
        json={"roll_number": "002", "student_id": "stu-2", "batch_id": "bat_test"},
    )
    assert bola.status_code == 403

    r1 = client.post(
        "/api/submissions/exam-e2e-1/request-upload",
        json={"roll_number": "001", "student_id": "stu-1", "batch_id": "bat_test"},
    )
    key1 = r1.json()["destination_key"]
    fake_storage.put_simulated_r2_object(key1, pdf_bytes)

    bad_src = client.post(
        "/api/submissions/exam-e2e-1/confirm-upload",
        json={
            "roll_number": "001",
            "student_name": "Student 1",
            "student_id": "stu-1",
            "batch_id": "bat_test",
            "storage_key": key1,
            "upload_session_id": r1.json()["upload_session_id"],
            "capture_source": "GALLERY",
        },
    )
    assert bad_src.status_code == 400

    payload1 = {
        "roll_number": "001",
        "student_name": "Student 1",
        "student_id": "stu-1",
        "batch_id": "bat_test",
        "storage_key": key1,
        "upload_session_id": r1.json()["upload_session_id"],
        "file_size_bytes": len(pdf_bytes),
        "page_count": 1,
        "sha256_hash": "deadbeef1234",
        "page_hashes": ["a1b2c3d4e5f60718"],
        "capture_source": "NATIVE_CAMERA",
    }
    ok1 = client.post("/api/submissions/exam-e2e-1/confirm-upload", json=payload1)
    assert ok1.status_code == 200
    # Network retry with same upload_session_id returns cached idempotent response
    ok1_retry = client.post("/api/submissions/exam-e2e-1/confirm-upload", json=payload1)
    assert ok1_retry.status_code == 200
    assert ok1_retry.json()["submission_id"] == ok1.json()["submission_id"]

    # Shared in-flight lock blocks concurrent admin-seed confirmation for same roll
    _as_admin(current_user)
    submissions_router._submission_in_flight.add("exam-e2e-1:001")
    try:
        locked = client.post(
            "/api/submissions/exam-e2e-1/admin-seed/confirm-upload",
            json={
                "student_id": "stu-1",
                "roll_number": "001",
                "student_name": "Student 1",
                "storage_key": key1,
                "replace_existing": True,
            },
        )
        assert locked.status_code == 409
    finally:
        submissions_router._submission_in_flight.discard("exam-e2e-1:001")

    # Duplicate SHA-256 / page_hash from Student 2 triggers integrity flags
    _as_student(current_user, "usr-s2", "stu-2", "002", "Student 2")
    r2 = client.post(
        "/api/submissions/exam-e2e-1/request-upload",
        json={"roll_number": "002", "student_id": "stu-2", "batch_id": "bat_test"},
    )
    key2 = r2.json()["destination_key"]
    fake_storage.put_simulated_r2_object(key2, pdf_bytes)
    ok2 = client.post(
        "/api/submissions/exam-e2e-1/confirm-upload",
        json={
            "roll_number": "002",
            "student_name": "Student 2",
            "student_id": "stu-2",
            "batch_id": "bat_test",
            "storage_key": key2,
            "upload_session_id": r2.json()["upload_session_id"],
            "file_size_bytes": len(pdf_bytes),
            "page_count": 1,
            "sha256_hash": "deadbeef1234",
            "page_hashes": ["a1b2c3d4e5f60718"],
            "capture_source": "NATIVE_CAMERA",
        },
    )
    assert ok2.status_code == 200
    with sessions() as s:
        sub2 = s.get(Submission, ok2.json()["submission_id"])
        flags = json.loads(sub2.integrity_flags_json or "[]")
        assert any(f.get("code") == "DUPLICATE_PDF_MATCH" for f in flags)


def test_confirm_upload_retry_after_cache_expiry_preserves_live_pdf(e2e_env):
    """Regression: retry after the 15s RAM cache expires must NOT delete the live R2 PDF."""
    client, sessions, fake_storage, current_user = e2e_env
    pdf_bytes = _make_sample_pdf_bytes("Persistent paper")

    _as_admin(current_user)
    client.post("/api/windows/exam-e2e-1/open", json={"duration_minutes": 15, "grace_minutes": 2})

    _as_student(current_user, "usr-s1", "stu-1", "001", "Student 1")
    r1 = client.post(
        "/api/submissions/exam-e2e-1/request-upload",
        json={"roll_number": "001", "student_id": "stu-1", "batch_id": "bat_test"},
    )
    key1 = r1.json()["destination_key"]
    sess1 = r1.json()["upload_session_id"]
    fake_storage.put_simulated_r2_object(key1, pdf_bytes)

    payload = {
        "roll_number": "001",
        "student_name": "Student 1",
        "student_id": "stu-1",
        "batch_id": "bat_test",
        "storage_key": key1,
        "upload_session_id": sess1,
        "file_size_bytes": len(pdf_bytes),
        "page_count": 1,
        "capture_source": "NATIVE_CAMERA",
    }
    first = client.post("/api/submissions/exam-e2e-1/confirm-upload", json=payload)
    assert first.status_code == 200
    first_sub_id = first.json()["submission_id"]
    assert fake_storage.file_exists(key1)

    # Simulate >15s cache expiry (or server restart) by clearing the in-memory idempotency cache
    submissions_router._submission_confirm_cache.clear()

    retry = client.post("/api/submissions/exam-e2e-1/confirm-upload", json=payload)
    assert retry.status_code == 200
    assert retry.json()["submission_id"] == first_sub_id
    assert retry.json()["is_replacement"] is False
    # Live file MUST still exist in storage
    assert fake_storage.file_exists(key1)


def test_confirm_upload_blocks_student_id_spoofing_bola(e2e_env):
    """Regression: student cannot spoof another student's student_id/storage_key in confirm-upload."""
    client, sessions, fake_storage, current_user = e2e_env
    pdf_bytes = _make_sample_pdf_bytes("Victim paper")

    _as_admin(current_user)
    client.post("/api/windows/exam-e2e-1/open", json={"duration_minutes": 15, "grace_minutes": 2})

    # Student 2 legitimately uploads their own paper
    _as_student(current_user, "usr-s2", "stu-2", "002", "Student 2")
    r2 = client.post(
        "/api/submissions/exam-e2e-1/request-upload",
        json={"roll_number": "002", "student_id": "stu-2", "batch_id": "bat_test"},
    )
    victim_key = r2.json()["destination_key"]
    fake_storage.put_simulated_r2_object(victim_key, pdf_bytes)
    c2 = client.post(
        "/api/submissions/exam-e2e-1/confirm-upload",
        json={
            "roll_number": "002",
            "student_name": "Student 2",
            "student_id": "stu-2",
            "batch_id": "bat_test",
            "storage_key": victim_key,
            "upload_session_id": r2.json()["upload_session_id"],
            "file_size_bytes": len(pdf_bytes),
            "page_count": 1,
            "capture_source": "NATIVE_CAMERA",
        },
    )
    assert c2.status_code == 200
    victim_sub_id = c2.json()["submission_id"]

    # Student 1 attempts BOLA by passing own roll_number + victim's student_id & storage_key
    _as_student(current_user, "usr-s1", "stu-1", "001", "Student 1")
    attack = client.post(
        "/api/submissions/exam-e2e-1/confirm-upload",
        json={
            "roll_number": "001",
            "student_name": "Student 1",
            "student_id": "stu-2",
            "batch_id": "bat_test",
            "storage_key": victim_key,
            "upload_session_id": "sess_spoof",
            "file_size_bytes": len(pdf_bytes),
            "page_count": 1,
            "capture_source": "NATIVE_CAMERA",
        },
    )
    assert attack.status_code == 403
    assert fake_storage.file_exists(victim_key)
    with sessions() as s:
        assert s.get(Submission, victim_sub_id) is not None


def test_close_after_natural_expiry_clamps_instead_of_extending(e2e_env):
    """Regression: calling /close after natural expiry must not overwrite deadlines forward to now."""
    from datetime import datetime, timedelta, timezone
    from backend.app.db.models import SubmissionWindow

    client, sessions, _fake_storage, current_user = e2e_env
    _as_admin(current_user)
    resp = client.post("/api/windows/exam-e2e-1/open", json={"duration_minutes": 15, "grace_minutes": 2})
    assert resp.status_code == 200

    past_deadline = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
    past_grace = (datetime.now(timezone.utc) - timedelta(hours=4, minutes=58)).isoformat()
    with sessions() as s:
        w = s.scalar(select(SubmissionWindow).where(SubmissionWindow.exam_id == "exam-e2e-1"))
        w.deadline_at = past_deadline
        w.grace_deadline_at = past_grace
        s.commit()

    close_resp = client.post("/api/windows/exam-e2e-1/close", json={"reason": "Cleanup close"})
    assert close_resp.status_code == 200
    with sessions() as s:
        w = s.scalar(select(SubmissionWindow).where(SubmissionWindow.exam_id == "exam-e2e-1"))
        assert w.status == "CLOSED"
        assert w.deadline_at == past_deadline
        assert w.grace_deadline_at == past_grace


def test_reopen_unsubmitted_only_notifies_only_unsubmitted_students(e2e_env, monkeypatch):
    """Regression: UNSUBMITTED_ONLY window alerts/WebPush must exclude students who already submitted."""
    from backend.app.db.models import Notification
    from backend.app.services import notification_service

    client, sessions, fake_storage, current_user = e2e_env
    pdf_bytes = _make_sample_pdf_bytes("Already submitted")

    _as_admin(current_user)
    client.post("/api/windows/exam-e2e-1/open", json={"duration_minutes": 15, "grace_minutes": 2})

    # Student 1 submits; Student 2 does NOT submit
    _as_student(current_user, "usr-s1", "stu-1", "001", "Student 1")
    r1 = client.post(
        "/api/submissions/exam-e2e-1/request-upload",
        json={"roll_number": "001", "student_id": "stu-1", "batch_id": "bat_test"},
    )
    key1 = r1.json()["destination_key"]
    fake_storage.put_simulated_r2_object(key1, pdf_bytes)
    c1 = client.post(
        "/api/submissions/exam-e2e-1/confirm-upload",
        json={
            "roll_number": "001",
            "student_name": "Student 1",
            "student_id": "stu-1",
            "batch_id": "bat_test",
            "storage_key": key1,
            "upload_session_id": r1.json()["upload_session_id"],
            "file_size_bytes": len(pdf_bytes),
            "page_count": 1,
            "capture_source": "NATIVE_CAMERA",
        },
    )
    assert c1.status_code == 200

    pushed_users = []
    monkeypatch.setattr(notification_service, "_is_test_institute_scope", lambda *a, **kw: False)
    monkeypatch.setattr(
        notification_service,
        "dispatch_webpush_for_users",
        lambda uids, *a, **kw: pushed_users.extend(uids),
    )

    with sessions() as s:
        count = notification_service.notify_branch_students(
            cursor=s,
            branch_id="br_test",
            notif_type="WINDOW_REOPENED",
            title="Submission Window Reopened",
            message="Reopened for unsubmitted students",
            link_url="/student/portal",
            exam_id="exam-e2e-1",
            unsubmitted_only=True,
        )
        s.commit()

    assert count == 1
    assert pushed_users == ["usr-s2"]
    with sessions() as s:
        reopen_notifs = s.scalars(
            select(Notification).where(Notification.type == "WINDOW_REOPENED")
        ).all()
        assert [n.user_id for n in reopen_notifs] == ["usr-s2"]


