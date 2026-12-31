"""Comprehensive concurrency, security, lifecycle, and cleanup tests for QR batch invites."""

import asyncio
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from backend.app.db.base import Base, get_iso_now
from backend.app.db.models import (
    Batch,
    BatchInviteLink,
    Branch,
    Exam,
    ExamBatch,
    Institute,
    Notification,
    Student,
    SubmissionWindow,
    User,
    UserSession,
)
from backend.app.db.session import get_db
from backend.app.routers import auth as auth_router
from backend.app.routers import batch_invites as bi_router
from backend.app.routers import tenancy as tenancy_router
from backend.app.services import auth as auth_service


@pytest.fixture
def invite_env(tmp_path, monkeypatch):
    db_file = tmp_path / "batch_invites_test.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record):
        dbapi_connection.isolation_level = None
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA journal_mode=WAL;")
        cur.execute("PRAGMA busy_timeout=30000;")
        cur.execute("PRAGMA foreign_keys=ON;")
        cur.close()

    @event.listens_for(engine, "begin")
    def _do_begin(conn):
        conn.exec_driver_sql("BEGIN IMMEDIATE")

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    # Speed up bcrypt rounds ONLY inside this test fixture while exercising real bcrypt + semaphore.
    import bcrypt

    def fast_hash(password: str) -> str:
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=4)).decode("utf-8")

    monkeypatch.setattr(bi_router, "hash_password", fast_hash)
    monkeypatch.setattr(auth_service, "hash_password", fast_hash)

    # Reset rate limiters per test
    bi_router._invalid_token_limiter._hits.clear()
    bi_router._register_burst_limiter._hits.clear()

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

    monkeypatch.setattr(bi_router, "get_session", fake_get_session)
    monkeypatch.setattr(auth_service, "get_session", fake_get_session, raising=False)
    monkeypatch.setattr("backend.app.db.session.get_session", fake_get_session)

    # Bypass external portal epoch broadcast
    monkeypatch.setattr(
        bi_router,
        "PortalStateEpochManager",
        type("E", (), {"bump_branch": staticmethod(lambda _b: None)}),
    )

    # Clear auth caches so tokens from prior tests never bleed over
    auth_service._user_auth_cache.clear()
    auth_service._session_auth_cache.clear()
    auth_service._pwd_verify_cache.clear()

    # Configurable active staff actor
    actor = {
        "sub": "usr_root_test",
        "role": "ROOT_ADMIN",
        "email": "root@test.local",
        "institute_id": None,
        "branch_id": None,
    }

    app = FastAPI()
    app.include_router(auth_router.router)
    app.include_router(tenancy_router.router)
    app.include_router(bi_router.router)
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[auth_service.require_branch_manager] = lambda: actor
    app.dependency_overrides[auth_service.require_root_admin] = lambda: actor

    now = get_iso_now()
    with factory() as s:
        s.add(
            User(
                id="usr_root_test",
                email="root@test.local",
                role="ROOT_ADMIN",
                password_hash=fast_hash("AdminPass123!"),
                full_name="Root Tester",
                is_active=1,
                has_changed_password=1,
                token_version=1,
                created_at=now,
            )
        )
        s.add(
            Institute(
                id="inst_demo_1",
                name="Apex Demo Institute",
                code="APEX",
                subjects='["Physics"]',
                created_at=now,
            )
        )
        s.add(
            Branch(
                id="br_demo_1",
                institute_id="inst_demo_1",
                name="Andheri",
                code="AN",
                city="Mumbai",
                last_roll_sequence=0,
                created_at=now,
            )
        )
        s.add(
            Branch(
                id="br_demo_2",
                institute_id="inst_demo_1",
                name="Dadar",
                code="DD",
                city="Mumbai",
                last_roll_sequence=0,
                created_at=now,
            )
        )
        s.add(
            Batch(
                id="batch_demo_1",
                branch_id="br_demo_1",
                name="12th Demo Batch",
                academic_year="2026",
                created_at=now,
                updated_at=now,
            )
        )
        s.add(
            Batch(
                id="batch_demo_other",
                branch_id="br_demo_2",
                name="12th Dadar Batch",
                academic_year="2026",
                created_at=now,
                updated_at=now,
            )
        )
        s.commit()

    with TestClient(app) as client:
        yield client, app, factory, actor
    engine.dispose()


def _create_invite(client, batch_id="batch_demo_1", **payload):
    body = {"expires_in_minutes": 30, **payload}
    resp = client.post(f"/api/tenancy/batches/{batch_id}/invites", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_thundering_herd_30_concurrent_registrations_zero_collisions(invite_env):
    client, app, factory, _actor = invite_env
    invite = _create_invite(client, label="30-Student Classroom Burst")
    token = invite["token"]

    async def run_burst():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            tasks = [
                ac.post(
                    f"/api/auth/invite/{token}/register",
                    json={
                        "full_name": f"  Student   {idx:02d}  ",
                        "password": f"StrongPass{idx:02d}!",
                        "confirm_password": f"StrongPass{idx:02d}!",
                        "idempotency_key": f"idem-burst-{idx:02d}-abcd",
                    },
                )
                for idx in range(1, 31)
            ]
            return await asyncio.gather(*tasks)

    responses = asyncio.run(run_burst())

    assert all(r.status_code == 200 for r in responses), [
        (r.status_code, r.text) for r in responses if r.status_code != 200
    ]

    rolls = sorted(r.json()["user"]["roll_number"] for r in responses)
    expected_rolls = [f"APEX-AN-{i:03d}" for i in range(1, 31)]
    assert rolls == expected_rolls

    with factory() as s:
        branch = s.get(Branch, "br_demo_1")
        inv = s.get(BatchInviteLink, invite["id"])
        students = s.scalars(select(Student).where(Student.batch_id == "batch_demo_1")).all()
        assert branch.last_roll_sequence == 30
        assert inv.use_count == 30
        assert len(students) == 30
        assert len({st.student_id_num for st in students}) == 30
        assert all(st.account_claimed == 1 for st in students)
        assert all(st.invite_link_id == invite["id"] for st in students)

    # First registered student can immediately log in using their assigned roll number.
    first_user = responses[0].json()["user"]
    first_idx = int(first_user["full_name"].split()[-1])
    login_resp = client.post(
        "/api/auth/login",
        json={
            "email": first_user["roll_number"],
            "password": f"StrongPass{first_idx:02d}!",
        },
    )
    assert login_resp.status_code == 200, login_resp.text
    assert login_resp.json()["user"]["roll_number"] == first_user["roll_number"]


def test_capacity_cap_allows_exact_limit_and_leaks_zero_roll_numbers(invite_env):
    client, app, factory, _actor = invite_env
    invite = _create_invite(client, max_uses=10)
    token = invite["token"]

    async def run_cap_burst():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            tasks = [
                ac.post(
                    f"/api/auth/invite/{token}/register",
                    json={
                        "full_name": f"Cap Student {idx}",
                        "password": "Password123!",
                        "confirm_password": "Password123!",
                        "idempotency_key": f"idem-cap-{idx:02d}-xyz9",
                    },
                )
                for idx in range(20)
            ]
            return await asyncio.gather(*tasks)

    responses = asyncio.run(run_cap_burst())

    ok = [r for r in responses if r.status_code == 200]
    gone = [r for r in responses if r.status_code == 410]
    assert len(ok) == 10, [(r.status_code, r.text) for r in responses]
    assert len(gone) == 10

    with factory() as s:
        assert s.get(BatchInviteLink, invite["id"]).use_count == 10
        assert s.get(Branch, "br_demo_1").last_roll_sequence == 10

    preview = client.get(f"/api/auth/invite/{token}").json()
    assert preview["valid"] is False
    assert preview["reason"] == "CAPACITY_REACHED"


def test_concurrent_double_tap_same_idempotency_key(invite_env):
    client, app, factory, _actor = invite_env
    invite = _create_invite(client)
    token = invite["token"]

    payload = {
        "full_name": "Double Tap Student",
        "password": "SamePassword1!",
        "confirm_password": "SamePassword1!",
        "idempotency_key": "same-tap-key-9999",
    }

    async def run_double_taps():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            return await asyncio.gather(
                *[ac.post(f"/api/auth/invite/{token}/register", json=payload) for _ in range(5)]
            )

    responses = asyncio.run(run_double_taps())
    assert all(r.status_code == 200 for r in responses), [
        (r.status_code, r.text) for r in responses if r.status_code != 200
    ]

    student_ids = {r.json()["user"]["student_id"] for r in responses}
    rolls = {r.json()["user"]["roll_number"] for r in responses}
    assert len(student_ids) == 1
    assert len(rolls) == 1

    with factory() as s:
        assert s.get(BatchInviteLink, invite["id"]).use_count == 1
        assert s.get(Branch, "br_demo_1").last_roll_sequence == 1
        assert len(s.scalars(select(Student).where(Student.batch_id == "batch_demo_1")).all()) == 1


def test_idempotency_double_tap_returns_same_roll_and_rejects_wrong_password(invite_env):
    client, _app, factory, _actor = invite_env
    invite = _create_invite(client)
    token = invite["token"]

    payload = {
        "full_name": "Aarav Sharma",
        "password": "MyPassword1!",
        "confirm_password": "MyPassword1!",
        "idempotency_key": "wifi-retry-key-0001",
    }
    first = client.post(f"/api/auth/invite/{token}/register", json=payload)
    assert first.status_code == 200, first.text
    second = client.post(f"/api/auth/invite/{token}/register", json=payload)
    assert second.status_code == 200, second.text

    assert first.json()["user"]["student_id"] == second.json()["user"]["student_id"]
    assert first.json()["user"]["roll_number"] == second.json()["user"]["roll_number"]

    wrong_pw = client.post(
        f"/api/auth/invite/{token}/register",
        json={
            **payload,
            "password": "WrongPassword9!",
            "confirm_password": "WrongPassword9!",
        },
    )
    assert wrong_pw.status_code == 409

    with factory() as s:
        assert s.get(BatchInviteLink, invite["id"]).use_count == 1
        assert s.get(Branch, "br_demo_1").last_roll_sequence == 1


def test_legacy_branch_zero_sequence_seeds_past_existing_roll(invite_env):
    client, _app, factory, _actor = invite_env
    now = get_iso_now()
    with factory() as s:
        s.add(
            Student(
                id="stu_legacy_5",
                batch_id="batch_demo_1",
                student_id_num="555005",
                roll_number="APEX-AN-005",
                full_name="Legacy Student",
                account_claimed=0,
                created_at=now,
            )
        )
        s.commit()

    invite = _create_invite(client)
    resp = client.post(
        f"/api/auth/invite/{invite['token']}/register",
        json={
            "full_name": "New Joiner",
            "password": "Password123!",
            "confirm_password": "Password123!",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["user"]["roll_number"] == "APEX-AN-006"


def test_expiry_revoke_extend_replace_and_validation(invite_env):
    client, _app, factory, actor = invite_env

    # Validation checks
    inv1 = _create_invite(client)
    assert client.post(
        f"/api/auth/invite/{inv1['token']}/register",
        json={"full_name": "A", "password": "Password123!", "confirm_password": "Password123!"},
    ).status_code == 400
    assert client.post(
        f"/api/auth/invite/{inv1['token']}/register",
        json={"full_name": "Valid Name", "password": "short", "confirm_password": "short"},
    ).status_code == 400
    assert client.post(
        f"/api/auth/invite/{inv1['token']}/register",
        json={"full_name": "Valid Name", "password": "Password123!", "confirm_password": "Password456!"},
    ).status_code == 400

    # Replace existing auto-revokes inv1
    inv2 = _create_invite(client)
    assert client.get(f"/api/auth/invite/{inv1['token']}").json()["reason"] == "REVOKED"
    assert client.get(f"/api/auth/invite/{inv2['token']}").json()["valid"] is True

    # Expire inv2 then extend it cleanly
    past_iso = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    with factory() as s:
        row = s.get(BatchInviteLink, inv2["id"])
        row.expires_at = past_iso
        s.commit()

    assert client.get(f"/api/auth/invite/{inv2['token']}").json()["reason"] == "EXPIRED"
    assert client.post(
        f"/api/auth/invite/{inv2['token']}/register",
        json={"full_name": "Late Student", "password": "Password123!", "confirm_password": "Password123!"},
    ).status_code == 410

    ext = client.patch(
        f"/api/tenancy/batches/batch_demo_1/invites/{inv2['id']}",
        json={"extend_minutes": 15},
    )
    assert ext.status_code == 200
    assert client.get(f"/api/auth/invite/{inv2['token']}").json()["valid"] is True

    # Branch manager from br_demo_2 is blocked from managing br_demo_1 invites
    actor.update({
        "sub": "usr_bm_2",
        "role": "BRANCH_MANAGER",
        "institute_id": "inst_demo_1",
        "branch_id": "br_demo_2",
    })
    assert client.get("/api/tenancy/batches/batch_demo_1/invites/active").status_code == 403
    assert client.post(
        f"/api/tenancy/batches/batch_demo_1/invites/{inv2['id']}/revoke"
    ).status_code == 403

    # Restore root admin and revoke inv2
    actor.update({"sub": "usr_root_test", "role": "ROOT_ADMIN", "institute_id": None, "branch_id": None})
    rev = client.post(f"/api/tenancy/batches/batch_demo_1/invites/{inv2['id']}/revoke")
    assert rev.status_code == 200
    assert rev.json()["is_revoked"] is True
    assert client.get(f"/api/auth/invite/{inv2['token']}").json()["reason"] == "REVOKED"


def test_window_notification_backfill_respects_batch_scope(invite_env):
    client, _app, factory, _actor = invite_env
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    deadline = (now_dt + timedelta(minutes=30)).isoformat()
    grace = (now_dt + timedelta(minutes=32)).isoformat()

    with factory() as s:
        s.add(
            Exam(
                id="ex_all",
                institute_id="inst_demo_1",
                branch_id="br_demo_1",
                title="All Batch Physics",
                subject="Physics",
                total_marks=40,
                batch_scope="ALL",
                status="SUBMISSION_OPEN",
                lifecycle_status="SUBMISSION_OPEN",
                created_at=now_iso,
                updated_at=now_iso,
            )
        )
        s.add(
            SubmissionWindow(
                id="win_all",
                exam_id="ex_all",
                branch_id="br_demo_1",
                opened_at=now_iso,
                deadline_at=deadline,
                grace_deadline_at=grace,
                status="OPEN",
                created_at=now_iso,
            )
        )
        s.add(
            Exam(
                id="ex_other",
                institute_id="inst_demo_1",
                branch_id="br_demo_1",
                title="Other Batch Only",
                subject="Chemistry",
                total_marks=40,
                batch_scope="SPECIFIC",
                batch_ids='["batch_demo_other"]',
                status="SUBMISSION_OPEN",
                lifecycle_status="SUBMISSION_OPEN",
                created_at=now_iso,
                updated_at=now_iso,
            )
        )
        s.add(
            ExamBatch(id="eb_other", exam_id="ex_other", batch_id="batch_demo_other", created_at=now_iso)
        )
        s.add(
            SubmissionWindow(
                id="win_other",
                exam_id="ex_other",
                branch_id="br_demo_1",
                opened_at=now_iso,
                deadline_at=deadline,
                grace_deadline_at=grace,
                status="OPEN",
                created_at=now_iso,
            )
        )
        s.commit()

    invite = _create_invite(client)
    resp = client.post(
        f"/api/auth/invite/{invite['token']}/register",
        json={
            "full_name": "Meera Nair",
            "password": "Password123!",
            "confirm_password": "Password123!",
        },
    )
    assert resp.status_code == 200, resp.text
    uid = resp.json()["user"]["id"]

    with factory() as s:
        notifs = s.scalars(select(Notification).where(Notification.user_id == uid)).all()
        assert len(notifs) == 1
        assert "All Batch Physics" in notifs[0].message


def test_delete_batch_cleans_invite_links(invite_env):
    client, _app, factory, _actor = invite_env
    invite = _create_invite(client)
    token = invite["token"]

    for i in range(2):
        r = client.post(
            f"/api/auth/invite/{token}/register",
            json={
                "full_name": f"Batch Kid {i}",
                "password": "Password123!",
                "confirm_password": "Password123!",
            },
        )
        assert r.status_code == 200, r.text

    del_resp = client.delete("/api/tenancy/batches/batch_demo_1")
    assert del_resp.status_code == 200, del_resp.text

    with factory() as s:
        assert s.scalars(
            select(BatchInviteLink).where(BatchInviteLink.batch_id == "batch_demo_1")
        ).all() == []


def test_permanent_demo_institute_purge_cleans_invites_and_students(invite_env, monkeypatch):
    client, _app, factory, _actor = invite_env
    invite = _create_invite(client)
    token = invite["token"]

    for i in range(3):
        r = client.post(
            f"/api/auth/invite/{token}/register",
            json={
                "full_name": f"Demo Kid {i}",
                "password": "Password123!",
                "confirm_password": "Password123!",
            },
        )
        assert r.status_code == 200, r.text

    soft = client.delete("/api/tenancy/institutes/inst_demo_1")
    assert soft.status_code == 200
    assert client.get(f"/api/auth/invite/{token}").json()["valid"] is False

    monkeypatch.setattr(
        tenancy_router,
        "get_storage_service",
        lambda: type("S", (), {"delete_file": staticmethod(lambda _k: None)})(),
    )
    perm = client.delete("/api/tenancy/institutes/inst_demo_1?permanent=true")
    assert perm.status_code == 200, perm.text

    with factory() as s:
        assert s.scalars(select(Institute).where(Institute.id == "inst_demo_1")).all() == []
        assert s.scalars(select(Branch).where(Branch.institute_id == "inst_demo_1")).all() == []
        assert s.scalars(select(Batch).where(Batch.branch_id == "br_demo_1")).all() == []
        assert s.scalars(select(BatchInviteLink)).all() == []
        assert s.scalars(select(Student)).all() == []
        assert s.scalars(select(User).where(User.role == "STUDENT")).all() == []
        assert s.scalars(select(UserSession)).all() == []
