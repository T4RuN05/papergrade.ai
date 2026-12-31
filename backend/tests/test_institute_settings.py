"""Comprehensive unit & integration tests for Phase 1 Multi-Tenant Institute Settings.

Uses an isolated temp SQLite database so remote Supabase / production data (CATCH 25)
is never touched.
"""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from backend.app.config import settings
from backend.app.db.base import Base, get_iso_now
from backend.app.db.models import (
    AuditLog,
    Batch,
    Branch,
    Exam,
    ExamAnalyticsSnapshot,
    ExamBatch,
    GoogleStorageConnection,
    Institute,
    InstituteSettings,
    ParentStudent,
    PublishedDocumentArchive,
    Student,
    Submission,
    SubmissionWindow,
    User,
)
from backend.app.db.session import get_db
from backend.app.routers import (
    analytics as analytics_router,
    batch_invites as bi_router,
    chat as chat_router,
    institute_settings as is_router,
    oauth as oauth_router,
    parent_auth as parent_auth_router,
    revaluation as reval_router,
    students as students_router,
    submissions as submissions_router,
    tenancy as tenancy_router,
)
from backend.app.services import (
    analytics_service,
    auth as auth_service,
    banner_service,
    batch_pilot,
    exam_lock_service,
    google_drive_service,
    institute_settings_service as iss,
    revaluation_service,
)
from backend.app.services.grading_service import GradingService


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_file = tmp_path / "institute_settings_test.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL;")
        cur.execute("PRAGMA foreign_keys=ON;")
        cur.close()

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    @contextmanager
    def fake_get_session():
        s = factory()
        try:
            yield s
        finally:
            s.close()

    def override_get_db():
        s = factory()
        try:
            yield s
        finally:
            s.close()

    monkeypatch.setattr("backend.app.db.session.get_session", fake_get_session)
    monkeypatch.setattr(iss, "get_session", fake_get_session)
    monkeypatch.setattr(chat_router, "get_chat_session", fake_get_session)
    monkeypatch.setattr(bi_router, "get_session", fake_get_session)
    monkeypatch.setattr(analytics_router, "get_session", fake_get_session)
    monkeypatch.setattr("backend.app.services.grading_service.get_session", fake_get_session)
    monkeypatch.setattr(auth_service, "get_session", fake_get_session, raising=False)
    monkeypatch.setattr(oauth_router, "get_session", fake_get_session, raising=False)
    monkeypatch.setattr(oauth_router, "_validate_payload_state", lambda _p: None)
    monkeypatch.setattr(
        iss,
        "PortalStateEpochManager",
        type("E", (), {"bump_branch": staticmethod(lambda _b: None)}),
    )
    monkeypatch.setattr(
        bi_router,
        "PortalStateEpochManager",
        type("E", (), {"bump_branch": staticmethod(lambda _b: None)}),
    )

    # Clear caches cleanly per test
    iss.invalidate_institute_settings_cache()
    exam_lock_service.invalidate_branch_lock_cache(None)
    parent_auth_router._parent_lookup_rate_cache.clear()
    auth_service._user_auth_cache.clear()
    auth_service._session_auth_cache.clear()
    banner_service._banner_cache.clear() if hasattr(banner_service, "_banner_cache") else None

    actor = {
        "sub": "usr_root",
        "role": "ROOT_ADMIN",
        "email": "root@test.local",
        "full_name": "Root Admin",
        "institute_id": None,
        "branch_id": None,
    }

    now = get_iso_now()
    with factory() as s:
        s.add_all(
            [
                Institute(id="inst_a", name="Alpha Academy", code="ALPHA", created_at=now),
                Institute(id="inst_b", name="Beta Academy", code="BETA", created_at=now),
                Branch(id="br_a1", institute_id="inst_a", name="Alpha Main", code="ALP1", city="Mumbai", created_at=now),
                Branch(id="br_b1", institute_id="inst_b", name="Beta Main", code="BET1", city="Pune", created_at=now),
                Batch(id="bat_a1", branch_id="br_a1", name="12th Sci", academic_year="2026", created_at=now, updated_at=now),
                Batch(id="bat_b1", branch_id="br_b1", name="12th Sci", academic_year="2026", created_at=now, updated_at=now),
                User(
                    id="usr_root",
                    email="root@test.local",
                    full_name="Root Admin",
                    password_hash="x",
                    role="ROOT_ADMIN",
                    is_active=1,
                    token_version=1,
                    created_at=now,
                ),
                User(
                    id="usr_dir_a",
                    email="dir@alpha.local",
                    full_name="Alpha Director",
                    password_hash="x",
                    role="INSTITUTE_DIRECTOR",
                    institute_id="inst_a",
                    is_active=1,
                    token_version=1,
                    created_at=now,
                ),
                User(
                    id="usr_mgr_a",
                    email="mgr@alpha.local",
                    full_name="Alpha Manager",
                    password_hash="x",
                    role="BRANCH_MANAGER",
                    institute_id="inst_a",
                    branch_id="br_a1",
                    is_active=1,
                    token_version=1,
                    created_at=now,
                ),
                User(
                    id="usr_stu_a",
                    email="stu@alpha.local",
                    full_name="Alice Student",
                    password_hash="x",
                    role="STUDENT",
                    institute_id="inst_a",
                    branch_id="br_a1",
                    is_active=1,
                    token_version=1,
                    created_at=now,
                ),
                Student(
                    id="stu_a1",
                    user_id="usr_stu_a",
                    batch_id="bat_a1",
                    student_id_num="100001",
                    roll_number="ALP1-001",
                    full_name="Alice Student",
                    parent_phone=None,
                    account_claimed=1,
                    created_at=now,
                ),
            ]
        )
        s.commit()

    app = FastAPI()
    app.include_router(is_router.router)
    app.include_router(tenancy_router.router)
    app.include_router(bi_router.router)
    app.include_router(chat_router.router)
    app.include_router(analytics_router.router, prefix="/api/analytics")
    app.include_router(parent_auth_router.router)
    app.include_router(students_router.router)
    app.include_router(reval_router.router)
    app.include_router(oauth_router.router)

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[auth_service.get_current_user] = lambda: actor
    app.dependency_overrides[auth_service.require_branch_manager] = lambda: actor
    app.dependency_overrides[auth_service.require_root_admin] = lambda: actor

    client = TestClient(app)

    yield {
        "client": client,
        "factory": factory,
        "actor": actor,
        "engine": engine,
    }

    iss.invalidate_institute_settings_cache()
    exam_lock_service.invalidate_branch_lock_cache(None)
    engine.dispose()


def _set_actor(env, *, sub, role, institute_id=None, branch_id=None):
    env["actor"].clear()
    env["actor"].update(
        {
            "sub": sub,
            "role": role,
            "email": f"{sub}@test.local",
            "full_name": sub,
            "institute_id": institute_id,
            "branch_id": branch_id,
        }
    )


def test_defaults_resolve_all_19_keys_without_db_row(env):
    r = env["client"].get("/api/institute-settings/inst_a")
    assert r.status_code == 200
    body = r.json()
    assert len(body["settings"]) == 21
    assert body["overrides"] == {}
    assert len(body["root_only_keys"]) == 11
    assert len(body["operational_keys"]) == 10
    assert body["settings"]["vertex_batch_enabled"] is None
    assert body["settings"]["default_evaluation_mode"] == "REALTIME"
    assert body["settings"]["default_vertex_batch_model"] == "gemini-3.8-flash"
    assert body["settings"]["submission_retention_days"] == settings.SUBMISSION_RETENTION_DAYS
    assert body["settings"]["student_replacement_grace_minutes"] == settings.STUDENT_REPLACEMENT_GRACE_MINUTES
    assert body["settings"]["revaluation_window_days"] == settings.REVALUATION_WINDOW_DAYS
    assert body["settings"]["pass_percentage"] == 40.0
    assert body["settings"]["distinction_percentage"] == 75.0


def test_two_tier_rbac_and_audit_log_diff(env):
    client = env["client"]

    # 1. INSTITUTE_DIRECTOR: 200 on all 10 operational keys for own institute
    _set_actor(env, sub="usr_dir_a", role="INSTITUTE_DIRECTOR", institute_id="inst_a")
    op_patch = {
        "mark_ai_default_detail_level": "FULL_RUBRIC",
        "mark_ai_lock_during_exam_window": False,
        "default_window_duration_minutes": 45,
        "student_replacement_grace_minutes": 0,
        "revaluation_enabled": False,
        "revaluation_window_days": 5,
        "pass_percentage": 35.0,
        "distinction_percentage": 80.0,
        "student_can_edit_parent_phone": False,
        "qr_onboarding_enabled": False,
    }
    r = client.patch("/api/institute-settings/inst_a", json={"settings": op_patch})
    assert r.status_code == 200
    assert r.json()["settings"]["pass_percentage"] == 35.0
    assert r.json()["settings"]["student_replacement_grace_minutes"] == 0

    # 2. INSTITUTE_DIRECTOR: 403 on EVERY root-only key
    for root_key, sample_val in [
        ("vertex_batch_enabled", True),
        ("default_evaluation_mode", "VERTEX_BATCH"),
        ("default_vertex_batch_model", "gemini-3-flash-preview"),
        ("submission_retention_days", 120),
        ("byos_google_drive_enabled", False),
        ("mark_ai_enabled", False),
        ("kb_enabled", False),
        ("kb_max_documents", 50),
        ("kb_max_file_size_mb", 30),
        ("parent_portal_enabled", False),
        ("transactional_emails_enabled", False),
    ]:
        resp = client.patch("/api/institute-settings/inst_a", json={"settings": {root_key: sample_val}})
        assert resp.status_code == 403, f"Director should not edit {root_key}"

    # 3. INSTITUTE_DIRECTOR: 403 on resetting root-only key, 200 on resetting operational keys
    assert client.post("/api/institute-settings/inst_a/reset", json={"keys": ["mark_ai_enabled"]}).status_code == 403
    assert client.post("/api/institute-settings/inst_a/reset", json={"keys": ["pass_percentage"]}).status_code == 200

    # 4. INSTITUTE_DIRECTOR: 403 accessing another institute
    assert client.get("/api/institute-settings/inst_b").status_code == 403
    assert client.patch("/api/institute-settings/inst_b", json={"settings": {"pass_percentage": 33.0}}).status_code == 403

    # 5. BRANCH_MANAGER & STUDENT: 403 on management routes, 200 on /effective
    for role, uid in [("BRANCH_MANAGER", "usr_mgr_a"), ("STUDENT", "usr_stu_a")]:
        _set_actor(env, sub=uid, role=role, institute_id="inst_a", branch_id="br_a1")
        assert client.get("/api/institute-settings/inst_a").status_code == 403
        assert client.patch("/api/institute-settings/inst_a", json={"settings": {"qr_onboarding_enabled": True}}).status_code == 403
        assert client.post("/api/institute-settings/inst_a/reset", json={"keys": None}).status_code == 403
        eff = client.get("/api/institute-settings/effective")
        assert eff.status_code == 200
        assert eff.json()["institute_id"] == "inst_a"

    # 6. ROOT_ADMIN: 200 across all 9 root-only keys + exact AuditLog diff
    _set_actor(env, sub="usr_root", role="ROOT_ADMIN")
    r_root = client.patch(
        "/api/institute-settings/inst_b",
        json={
            "settings": {
                "vertex_batch_enabled": True,
                "default_evaluation_mode": "VERTEX_BATCH",
                "default_vertex_batch_model": "gemini-3-flash-preview",
                "submission_retention_days": 90,
                "byos_google_drive_enabled": False,
                "mark_ai_enabled": False,
                "kb_enabled": False,
                "parent_portal_enabled": False,
                "transactional_emails_enabled": False,
            }
        },
    )
    assert r_root.status_code == 200
    assert r_root.json()["settings"]["default_vertex_batch_model"] == "gemini-3-flash-preview"

    with env["factory"]() as s:
        audit = s.scalar(
            select(AuditLog).where(
                AuditLog.resource_id == "inst_b",
                AuditLog.action == "UPDATE_INSTITUTE_SETTINGS",
            )
        )
        assert audit is not None
        diff = json.loads(audit.details_json)["diff"]
        assert diff["submission_retention_days"] == {
            "old": settings.SUBMISSION_RETENTION_DAYS,
            "new": 90,
        }
        assert diff["mark_ai_enabled"] == {"old": True, "new": False}


def test_validation_bounds(env):
    client = env["client"]
    # distinction <= pass
    assert client.patch(
        "/api/institute-settings/inst_a",
        json={"settings": {"pass_percentage": 60, "distinction_percentage": 60}},
    ).status_code == 422
    assert client.patch(
        "/api/institute-settings/inst_a",
        json={"settings": {"pass_percentage": 80, "distinction_percentage": 75}},
    ).status_code == 422
    # Out-of-range fields
    for bad in [
        {"submission_retention_days": 3},
        {"submission_retention_days": 900},
        {"student_replacement_grace_minutes": -1},
        {"student_replacement_grace_minutes": 90},
        {"revaluation_window_days": 0},
        {"default_window_duration_minutes": 2},
    ]:
        assert client.patch("/api/institute-settings/inst_a", json={"settings": bad}).status_code == 422


def test_vertex_batch_db_override_precedence(env, monkeypatch):
    monkeypatch.setattr(settings, "VERTEX_BATCH_ENABLED", True)
    monkeypatch.setattr(settings, "VERTEX_BATCH_TEST_INSTITUTE_ONLY", False)
    monkeypatch.setattr(settings, "VERTEX_BATCH_ALLOWED_INSTITUTE_IDS", "inst_b")
    monkeypatch.setattr(settings, "GCP_PROJECT_ID", "demo-proj")
    monkeypatch.setattr(settings, "VERTEX_BATCH_BUCKET", "demo-bucket")
    monkeypatch.setattr(settings, "GCP_SERVICE_ACCOUNT_JSON", "{}")

    # Default inherits .env allowlist
    assert batch_pilot.vertex_batch_allowed_for_institute("inst_a") is False
    assert batch_pilot.vertex_batch_allowed_for_institute("inst_b") is True

    # DB True enables inst_a without editing .env
    assert env["client"].patch(
        "/api/institute-settings/inst_a", json={"settings": {"vertex_batch_enabled": True}}
    ).status_code == 200
    assert batch_pilot.vertex_batch_allowed_for_institute("inst_a") is True

    # DB False overrides .env allowlist for inst_b
    assert env["client"].patch(
        "/api/institute-settings/inst_b", json={"settings": {"vertex_batch_enabled": False}}
    ).status_code == 200
    assert batch_pilot.vertex_batch_allowed_for_institute("inst_b") is False


def test_replacement_grace_zero_blocks_student_immediately(env):
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    with env["factory"]() as s:
        s.add(
            Exam(
                id="ex_rep",
                institute_id="inst_a",
                branch_id="br_a1",
                title="Chem Test",
                subject="Chemistry",
                total_marks=50,
                batch_scope="ALL",
                created_at=now_iso,
                updated_at=now_iso,
            )
        )
        s.add(
            Submission(
                id="sub_rep1",
                exam_id="ex_rep",
                batch_id="bat_a1",
                student_id="stu_a1",
                roll_number="ALP1-001",
                student_name="Alice Student",
                original_file_path="orig.pdf",
                canonical_pdf_path="canon.pdf",
                submission_status="SUBMITTED",
                submitted_at=(now_dt - timedelta(seconds=10)).isoformat(),
                created_at=now_iso,
                updated_at=now_iso,
            )
        )
        s.commit()

    assert env["client"].patch(
        "/api/institute-settings/inst_a",
        json={"settings": {"student_replacement_grace_minutes": 0}},
    ).status_code == 200

    with env["factory"]() as s:
        exam = s.scalar(select(Exam).where(Exam.id == "ex_rep"))
        with pytest.raises(Exception) as exc:
            submissions_router._verify_student_exam_eligibility(
                exam=exam,
                window_reopen_scope="ALL_STUDENTS",
                clean_roll="ALP1-001",
                student_id="stu_a1",
                batch_id="bat_a1",
                current_user_id="usr_stu_a",
                db=s,
                window_number=1,
                window_opened_at=(now_dt - timedelta(minutes=5)).isoformat(),
                current_user_role="STUDENT",
            )
        assert getattr(exc.value, "status_code", None) == 403
        assert "disabled" in str(getattr(exc.value, "detail", "")).lower()


def test_revaluation_disabled_and_custom_window_days(env):
    pub_dt = datetime.now(timezone.utc) - timedelta(days=3)
    with env["factory"]() as s:
        s.add(
            Exam(
                id="ex_rev",
                institute_id="inst_a",
                branch_id="br_a1",
                title="Bio Test",
                subject="Biology",
                total_marks=40,
                is_published=1,
                published_at=pub_dt.isoformat(),
                created_at=pub_dt.isoformat(),
                updated_at=pub_dt.isoformat(),
            )
        )
        s.add(
            Submission(
                id="sub_rev1",
                exam_id="ex_rev",
                batch_id="bat_a1",
                student_id="stu_a1",
                roll_number="ALP1-001",
                student_name="Alice Student",
                original_file_path="orig.pdf",
                canonical_pdf_path="canon.pdf",
                publication_status="PUBLISHED",
                submitted_at=pub_dt.isoformat(),
                created_at=pub_dt.isoformat(),
                updated_at=pub_dt.isoformat(),
            )
        )
        s.commit()

    # Custom window = 2 days closes a 3-day-old published exam
    assert env["client"].patch(
        "/api/institute-settings/inst_a",
        json={"settings": {"revaluation_window_days": 2}},
    ).status_code == 200
    _set_actor(env, sub="usr_stu_a", role="STUDENT", institute_id="inst_a", branch_id="br_a1")
    r_closed = env["client"].post(
        "/api/revaluation/sub_rev1/request",
        json={"question_ids": ["Q1"], "student_reason": "Please check"},
    )
    assert r_closed.status_code == 400
    assert "2 calendar days" in r_closed.json()["detail"]
    with env["factory"]() as s:
        ex = s.scalar(select(Exam).where(Exam.id == "ex_rev"))
        closes = revaluation_service.revaluation_window_closes_at(ex, window_days=2)
        assert closes < datetime.now(timezone.utc)

    # Disabled completely blocks even if window is 30 days
    _set_actor(env, sub="usr_root", role="ROOT_ADMIN")
    env["client"].patch(
        "/api/institute-settings/inst_a",
        json={"settings": {"revaluation_enabled": False, "revaluation_window_days": 30}},
    )
    _set_actor(env, sub="usr_stu_a", role="STUDENT", institute_id="inst_a", branch_id="br_a1")
    r_dis = env["client"].post(
        "/api/revaluation/sub_rev1/request",
        json={"question_ids": ["Q1"], "student_reason": "Recheck"},
    )
    assert r_dis.status_code == 403
    assert "disabled" in r_dis.json()["detail"].lower()


def test_parent_portal_and_phone_edit_and_banners(env):
    with env["factory"]() as s:
        stu = s.scalar(select(Student).where(Student.id == "stu_a1"))
        stu.parent_phone = "9876543210"
        s.commit()

    # Baseline: missing parent phone banner shows when parent_phone is cleared
    with env["factory"]() as s:
        stu = s.scalar(select(Student).where(Student.id == "stu_a1"))
        stu.parent_phone = None
        s.commit()
        banners = banner_service.resolve_state_banners(s, "usr_stu_a")
        assert any(b["kind"] == "PARENT_PHONE_MISSING" for b in banners)

    # Disable student_can_edit_parent_phone -> 403 PATCH & banner suppressed
    env["client"].patch(
        "/api/institute-settings/inst_a",
        json={"settings": {"student_can_edit_parent_phone": False}},
    )
    with env["factory"]() as s:
        assert banner_service.resolve_state_banners(s, "usr_stu_a") == []

    _set_actor(env, sub="usr_stu_a", role="STUDENT", institute_id="inst_a", branch_id="br_a1")
    r_phone = env["client"].patch(
        "/api/student/me/parent-phone", json={"parent_phone": "9876543210"}
    )
    assert r_phone.status_code == 403

    # Re-enable phone edit, disable parent_portal_enabled -> 403 lookup & banner suppressed
    _set_actor(env, sub="usr_root", role="ROOT_ADMIN")
    env["client"].patch(
        "/api/institute-settings/inst_a",
        json={"settings": {"student_can_edit_parent_phone": True, "parent_portal_enabled": False}},
    )
    r_lookup = env["client"].post(
        "/api/auth/parent-lookup",
        json={"roll_number": "ALP1-001", "phone_number": "9876543210"},
    )
    assert r_lookup.status_code == 403
    with env["factory"]() as s:
        assert banner_service.resolve_state_banners(s, "usr_stu_a") == []


def test_qr_onboarding_disabled_blocks_create_and_register(env):
    # Create an active invite first while enabled
    r_create = env["client"].post(
        "/api/tenancy/batches/bat_a1/invites",
        json={"expires_in_minutes": 60, "max_uses": 10},
    )
    assert r_create.status_code == 200
    token = r_create.json()["token"]

    # Disable QR onboarding -> create, preview, and register return 403
    assert env["client"].patch(
        "/api/institute-settings/inst_a",
        json={"settings": {"qr_onboarding_enabled": False}},
    ).status_code == 200
    assert env["client"].post(
        "/api/tenancy/batches/bat_a1/invites",
        json={"expires_in_minutes": 60, "max_uses": 10, "replace_existing": True},
    ).status_code == 403
    preview = env["client"].get(f"/api/auth/invite/{token}")
    assert preview.status_code == 200
    assert preview.json()["valid"] is False
    assert preview.json()["reason"] == "REVOKED"
    assert env["client"].post(
        f"/api/auth/invite/{token}/register",
        json={
            "full_name": "Late Student",
            "password": "Password123!",
            "confirm_password": "Password123!",
        },
    ).status_code == 410


def test_mark_ai_disabled_and_exam_lock_setting(env, monkeypatch):
    monkeypatch.setenv("CHAT_ENABLED", "1")
    now_dt = datetime.now(timezone.utc)
    with env["factory"]() as s:
        s.add(
            Exam(
                id="ex_lock",
                institute_id="inst_a",
                branch_id="br_a1",
                title="Live Physics",
                subject="Physics",
                total_marks=30,
                batch_scope="ALL",
                created_at=now_dt.isoformat(),
                updated_at=now_dt.isoformat(),
            )
        )
        s.add(
            SubmissionWindow(
                id="win_lock",
                exam_id="ex_lock",
                branch_id="br_a1",
                window_number=1,
                opened_at=(now_dt - timedelta(minutes=2)).isoformat(),
                deadline_at=(now_dt + timedelta(minutes=25)).isoformat(),
                grace_deadline_at=(now_dt + timedelta(minutes=27)).isoformat(),
                status="OPEN",
                created_by="usr_root",
                created_at=now_dt.isoformat(),
            )
        )
        s.commit()

    stu_user = {
        "sub": "usr_stu_a",
        "role": "STUDENT",
        "institute_id": "inst_a",
        "branch_id": "br_a1",
        "batch_id": "bat_a1",
    }

    # With default lock enabled, student is locked during active exam window
    with env["factory"]() as s:
        assert exam_lock_service.get_student_active_exam_lock(s, stu_user) is not None

    # Disabling exam lock unlocks immediately
    env["client"].patch(
        "/api/institute-settings/inst_a",
        json={"settings": {"mark_ai_lock_during_exam_window": False}},
    )
    with env["factory"]() as s:
        assert exam_lock_service.get_student_active_exam_lock(s, stu_user) is None

    # Disabling Mark AI disables /status and blocks /ask with 403 for students (ROOT_ADMIN bypasses)
    env["client"].patch(
        "/api/institute-settings/inst_a",
        json={"settings": {"mark_ai_enabled": False}},
    )
    _set_actor(env, sub="usr_stu_a", role="STUDENT", institute_id="inst_a", branch_id="br_a1")
    r_status = env["client"].get("/api/chat/status")
    assert r_status.status_code == 200
    assert r_status.json()["chat_enabled"] is False
    assert r_status.json()["disabled_reason"] == "INSTITUTE_DISABLED"
    assert env["client"].post("/api/chat/ask", json={"query": "Hi"}).status_code == 403

    _set_actor(env, sub="usr_root", role="ROOT_ADMIN")
    assert env["client"].get("/api/chat/status").json()["chat_enabled"] is True


def test_byos_google_drive_disabled_blocks_oauth_and_quota(env, monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    env["client"].patch(
        "/api/institute-settings/inst_a",
        json={"settings": {"byos_google_drive_enabled": False}},
    )
    stu_token = auth_service.create_access_token(
        {
            "sub": "usr_stu_a",
            "role": "STUDENT",
            "institute_id": "inst_a",
            "branch_id": "br_a1",
            "tv": 1,
        }
    )
    r_auth = env["client"].get(
        f"/api/oauth/google/authorize?mode=byos&user_token={stu_token}"
    )
    assert r_auth.status_code == 403

    _set_actor(env, sub="usr_stu_a", role="STUDENT", institute_id="inst_a", branch_id="br_a1")
    r_quota = env["client"].get("/api/oauth/google/storage-quota")
    assert r_quota.status_code == 200
    assert r_quota.json()["is_connected"] is False
    assert r_quota.json()["byos_disabled"] is True


def test_pass_percentage_updates_snapshot_and_invalidates_cache(env):
    now_iso = get_iso_now()
    with env["factory"]() as s:
        s.add(
            Exam(
                id="ex_ana",
                institute_id="inst_a",
                branch_id="br_a1",
                title="Maths Test",
                subject="Maths",
                total_marks=100,
                is_published=1,
                published_at=now_iso,
                created_at=now_iso,
                updated_at=now_iso,
            )
        )
        s.add_all(
            [
                Submission(
                    id="sub_ana1",
                    exam_id="ex_ana",
                    batch_id="bat_a1",
                    student_id="stu_a1",
                    roll_number="ALP1-001",
                    student_name="Alice Student",
                    original_file_path="orig.pdf",
                    canonical_pdf_path="canon.pdf",
                    status="COMPLETED",
                    submission_status="SUBMITTED",
                    total_awarded_marks=35.0,
                    max_marks=100.0,
                    percentage=35.0,
                    created_at=now_iso,
                    updated_at=now_iso,
                ),
                ExamAnalyticsSnapshot(
                    id="eas_1",
                    exam_id="ex_ana",
                    institute_id="inst_a",
                    branch_id="br_a1",
                    batch_id=None,
                    scope_key="ALL",
                    enrolled_count=1,
                    submitted_count=1,
                    mean_pct=35.0,
                    median_pct=35.0,
                    std_dev_pct=0.0,
                    pass_pct=0.0,
                    score_bands_json="{}",
                    question_stats_json="[]",
                    criterion_stats_json="[]",
                    integrity_stats_json="{}",
                    data_hash="oldhash",
                    computed_at=now_iso,
                ),
            ]
        )
        s.commit()

    # Updating pass_percentage invalidates stale snapshot
    assert env["client"].patch(
        "/api/institute-settings/inst_a",
        json={"settings": {"pass_percentage": 33.0}},
    ).status_code == 200
    with env["factory"]() as s:
        assert s.scalar(
            select(ExamAnalyticsSnapshot).where(ExamAnalyticsSnapshot.exam_id == "ex_ana")
        ) is None
        snap = analytics_service.compute_exam_snapshot(s, "ex_ana")
        assert snap is not None
        assert snap.pass_pct == 100.0


def test_purge_institute_cascade_deletes_institute_settings(env):
    assert env["client"].patch(
        "/api/institute-settings/inst_b",
        json={"settings": {"pass_percentage": 35.0, "mark_ai_enabled": False}},
    ).status_code == 200
    with env["factory"]() as s:
        assert s.scalar(
            select(InstituteSettings).where(InstituteSettings.institute_id == "inst_b")
        ) is not None
        tenancy_router.purge_institute_cascade(s, "inst_b")
        s.commit()

    with env["factory"]() as s:
        assert s.scalar(select(Institute).where(Institute.id == "inst_b")) is None
        assert s.scalar(
            select(InstituteSettings).where(InstituteSettings.institute_id == "inst_b")
        ) is None


def test_byos_disabled_skips_auto_drive_sync_and_hides_status(env):
    import asyncio

    now_iso = get_iso_now()
    with env["factory"]() as s:
        s.add(
            Exam(
                id="ex_byos",
                institute_id="inst_a",
                branch_id="br_a1",
                title="Drive Test",
                subject="Physics",
                total_marks=50,
                is_published=1,
                published_at=now_iso,
                created_at=now_iso,
                updated_at=now_iso,
            )
        )
        s.add(
            Submission(
                id="sub_byos",
                exam_id="ex_byos",
                batch_id="bat_a1",
                student_id="stu_a1",
                roll_number="ALP1-001",
                student_name="Alice Student",
                original_file_path="orig.pdf",
                canonical_pdf_path="canon.pdf",
                publication_status="PUBLISHED",
                created_at=now_iso,
                updated_at=now_iso,
            )
        )
        s.add(
            GoogleStorageConnection(
                id="gconn_a1",
                user_id="usr_stu_a",
                google_sub="gsub_a1",
                google_email="alice@gmail.com",
                encrypted_refresh_token="enc",
                is_active=1,
                created_at=now_iso,
            )
        )
        s.commit()

    assert env["client"].patch(
        "/api/institute-settings/inst_a",
        json={"settings": {"byos_google_drive_enabled": False}},
    ).status_code == 200

    with env["factory"]() as s:
        res = asyncio.run(
            google_drive_service.sync_published_submission_to_google_drive(s, "sub_byos")
        )
        assert res is None
        assert s.scalar(
            select(PublishedDocumentArchive).where(
                PublishedDocumentArchive.submission_id == "sub_byos"
            )
        ) is None

    _set_actor(env, sub="usr_stu_a", role="STUDENT", institute_id="inst_a", branch_id="br_a1")
    r_status = env["client"].get("/api/oauth/google/status")
    assert r_status.status_code == 200
    assert r_status.json()["is_connected"] is False
    assert r_status.json()["byos_enabled"] is False


def test_mark_ai_disabled_blocks_chat_sessions_and_history(env, monkeypatch):
    monkeypatch.setenv("CHAT_ENABLED", "1")
    assert env["client"].patch(
        "/api/institute-settings/inst_a",
        json={"settings": {"mark_ai_enabled": False}},
    ).status_code == 200

    _set_actor(env, sub="usr_stu_a", role="STUDENT", institute_id="inst_a", branch_id="br_a1")
    assert env["client"].get("/api/chat/sessions").status_code == 403
    assert env["client"].get("/api/chat/sessions/sess_missing/messages").status_code == 403


def test_parent_portal_disabled_blocks_parent_analytics_and_chat(env, monkeypatch):
    monkeypatch.setenv("CHAT_ENABLED", "1")
    now_iso = get_iso_now()
    with env["factory"]() as s:
        s.add(
            User(
                id="usr_par_a",
                email=None,
                phone_number="9876543210",
                full_name="Parent A",
                role="PARENT",
                institute_id="inst_a",
                is_active=1,
                token_version=1,
                created_at=now_iso,
            )
        )
        s.add(
            ParentStudent(
                id="ps_a1",
                parent_user_id="usr_par_a",
                student_id="stu_a1",
                institute_id="inst_a",
                is_active=1,
                created_at=now_iso,
            )
        )
        s.commit()

    assert env["client"].patch(
        "/api/institute-settings/inst_a",
        json={"settings": {"parent_portal_enabled": False}},
    ).status_code == 200

    _set_actor(env, sub="usr_par_a", role="PARENT", institute_id="inst_a")
    r_parent_ana = env["client"].get("/api/analytics/parent?student_id=stu_a1")
    assert r_parent_ana.status_code == 403
    assert env["client"].get("/api/chat/status").json()["chat_enabled"] is False


def test_retention_and_revaluation_settings_flow_to_submission_details(env):
    pub_dt = datetime.now(timezone.utc) - timedelta(days=3)
    with env["factory"]() as s:
        s.add(
            Exam(
                id="ex_det",
                institute_id="inst_a",
                branch_id="br_a1",
                title="Detail Test",
                subject="Physics",
                total_marks=50,
                is_published=1,
                published_at=pub_dt.isoformat(),
                created_at=pub_dt.isoformat(),
                updated_at=pub_dt.isoformat(),
            )
        )
        s.add(
            Submission(
                id="sub_det",
                exam_id="ex_det",
                batch_id="bat_a1",
                student_id="stu_a1",
                roll_number="ALP1-001",
                student_name="Alice Student",
                original_file_path="orig.pdf",
                canonical_pdf_path="canon.pdf",
                publication_status="PUBLISHED",
                submitted_at=pub_dt.isoformat(),
                created_at=pub_dt.isoformat(),
                updated_at=pub_dt.isoformat(),
            )
        )
        s.commit()

    assert env["client"].patch(
        "/api/institute-settings/inst_a",
        json={"settings": {"revaluation_window_days": 2, "revaluation_enabled": True}},
    ).status_code == 200
    details = GradingService.get_submission_details("sub_det")
    assert details is not None
    assert details["exam"]["institute_id"] == "inst_a"
    assert details["revaluation_window_open"] is False

    assert env["client"].patch(
        "/api/institute-settings/inst_a",
        json={"settings": {"revaluation_window_days": 30, "revaluation_enabled": False}},
    ).status_code == 200
    details_dis = GradingService.get_submission_details("sub_det")
    assert details_dis is not None
    assert details_dis["revaluation_window_open"] is False
