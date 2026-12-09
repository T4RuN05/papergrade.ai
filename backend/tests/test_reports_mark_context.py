"""Regression tests for AI-assistant answer reports (Mark answer reporting).

Local SQLite only; nothing here touches the production database.
"""

import json
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db.base import Base
from backend.app.db.models import (
    Branch,
    ChatMessage,
    ChatSession,
    Institute,
    TechnicalReport,
    TechnicalReportContext,
    User,
)
from backend.app.db.session import get_db
from backend.app.main import app
from backend.app.routers import reports as reports_router
from backend.app.services.auth import get_current_user

NOW = "2026-12-09T10:00:00+00:00"


@pytest.fixture()
def session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        yield Session
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@contextmanager
def _ctx(Session):
    db = Session()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _seed(Session, user_id="usr_stu_report", role="STUDENT"):
    with _ctx(Session) as db:
        db.add(Institute(id="inst_rep", name="Report Institute", code="RPI"))
        db.add(
            Branch(
                id="br_rep",
                institute_id="inst_rep",
                name="Report Branch",
                code="RBR",
                city="Pune",
                last_roll_sequence=0,
            )
        )
        db.add(
            User(
                id=user_id,
                institute_id="inst_rep",
                branch_id="br_rep",
                email=f"{user_id}@test.edu",
                role=role,
                full_name="Report Student",
                is_active=1,
                has_changed_password=1,
            )
        )
        db.add(
            ChatSession(
                id="chs_report_1",
                user_id=user_id,
                institute_id="inst_rep",
                role=role,
                title="Maths marks",
                created_at=NOW,
                updated_at=NOW,
            )
        )
        db.add_all(
            [
                ChatMessage(
                    id="chm_user_1",
                    session_id="chs_report_1",
                    user_id=user_id,
                    sender="USER",
                    content="Why did I get 12/25 in Maths?",
                    created_at=NOW,
                ),
                ChatMessage(
                    id="chm_asst_1",
                    session_id="chs_report_1",
                    user_id=user_id,
                    sender="ASSISTANT",
                    content="You scored 17/25 in the latest Maths paper.",
                    created_at="2026-12-09T10:00:10+00:00",
                ),
                ChatMessage(
                    id="chm_user_2",
                    session_id="chs_report_1",
                    user_id=user_id,
                    sender="USER",
                    content="Show my trend",
                    created_at="2026-12-09T10:05:00+00:00",
                ),
                ChatMessage(
                    id="chm_asst_2",
                    session_id="chs_report_1",
                    user_id=user_id,
                    sender="ASSISTANT",
                    content="Here is your trend card.",
                    created_at="2026-12-09T10:05:10+00:00",
                ),
            ]
        )


@pytest.fixture()
def wired(session_factory, monkeypatch):
    """TestClient with local DB, caller auth, and no real email/storage side effects."""
    Session = session_factory

    def _db_override():
        with _ctx(Session) as db:
            yield db

    @contextmanager
    def _local_session():
        with _ctx(Session) as db:
            yield db

    sent = []

    class _Storage:
        def upload_file(self, *a, **k):
            return None

        def get_direct_url(self, *a, **k):
            return None

    monkeypatch.setattr(reports_router, "get_session", _local_session)
    monkeypatch.setattr(reports_router, "get_storage_service", lambda: _Storage())
    monkeypatch.setattr(
        reports_router,
        "send_admin_issue_email",
        lambda **kwargs: sent.append(kwargs),
    )

    app.dependency_overrides[get_db] = _db_override
    client = TestClient(app)

    def as_user(user_id="usr_stu_report", role="STUDENT"):
        app.dependency_overrides[get_current_user] = lambda: {
            "sub": user_id,
            "role": role,
            "institute_id": "inst_rep",
            "branch_id": "br_rep",
        }

    try:
        yield client, Session, as_user, sent
    finally:
        app.dependency_overrides.clear()


def _submit_turn(client, **overrides):
    data = {
        "category": "AI_ASSISTANT_ANSWER",
        "subcategory": "WRONG_FACT",
        "reference_type": "TURN",
        "session_ref": "chs_report_1",
        "turn_ref": "chm_asst_1",
        "description": "The mark shown is wrong.",
        "subject": "",
    }
    data.update(overrides)
    return client.post("/api/reports", data=data)


def test_turn_report_builds_server_side_snapshot_and_hides_ids(wired):
    client, Session, as_user, sent = wired
    _seed(Session)
    as_user()

    res = _submit_turn(client)
    assert res.status_code == 201, res.text

    with _ctx(Session) as db:
        report = db.scalar(select(TechnicalReport))
        ctx = db.scalar(select(TechnicalReportContext))
        assert report.origin == "AI_ASSISTANT"
        assert report.category == "AI_ASSISTANT_ANSWER"
        assert report.subcategory == "WRONG_FACT"
        assert report.institute_id == "inst_rep"
        assert report.dedupe_key
        assert ctx.reference_type == "TURN"
        assert ctx.chat_session_id == "chs_report_1"
        assert ctx.assistant_message_id == "chm_asst_1"
        snap = json.loads(ctx.snapshot_json)
        assert snap["turn"]["query"] == "Why did I get 12/25 in Maths?"
        assert snap["turn"]["answer"] == "You scored 17/25 in the latest Maths paper."

    # Admin email must carry no raw chat IDs.
    assert sent and "chs_report_1" not in json.dumps(sent) and "chm_asst_1" not in json.dumps(sent)

    my = client.get("/api/reports/my")
    assert my.status_code == 200, my.text
    body_text = my.text
    assert "chs_report_1" not in body_text
    assert "chm_asst_1" not in body_text
    payload = my.json()["reports"][0]
    assert payload["origin"] == "AI_ASSISTANT"
    assert payload["subcategory"] == "WRONG_FACT"
    assert payload["evidence_preview"]["query"].startswith("Why did I get")


def test_duplicate_turn_report_returns_409(wired):
    client, Session, as_user, _ = wired
    _seed(Session)
    as_user()

    assert _submit_turn(client).status_code == 201
    res = _submit_turn(client)
    assert res.status_code == 409, res.text


def test_cross_user_session_is_not_reportable(wired):
    client, Session, as_user, _ = wired
    _seed(Session)
    as_user(user_id="usr_other_student")

    res = _submit_turn(client)
    assert res.status_code == 404, res.text


def test_non_assistant_target_rejected(wired):
    client, Session, as_user, _ = wired
    _seed(Session)
    as_user()

    res = _submit_turn(client, turn_ref="chm_user_1")
    assert res.status_code == 409, res.text


def test_missing_or_invalid_reason_rejected(wired):
    client, Session, as_user, _ = wired
    _seed(Session)
    as_user()

    res = _submit_turn(client, subcategory="NOT_A_REASON")
    assert res.status_code == 400, res.text


def test_whole_session_report_snapshots_turns(wired):
    client, Session, as_user, _ = wired
    _seed(Session)
    as_user()

    res = _submit_turn(
        client,
        reference_type="SESSION",
        turn_ref="",
        subcategory="MISSING_CONTEXT",
        description="",
    )
    assert res.status_code == 201, res.text

    with _ctx(Session) as db:
        ctx = db.scalar(select(TechnicalReportContext))
        snap = json.loads(ctx.snapshot_json)
        assert snap["reference_type"] == "SESSION"
        assert len(snap["turns"]) == 2
        assert ctx.reference_type == "SESSION"

    my = client.get("/api/reports/my").json()["reports"][0]
    assert my["evidence_preview"]["reference_type"] == "SESSION"
    assert "chs_" not in json.dumps(my)


def test_root_admin_cannot_file_ai_report(wired):
    client, Session, _, _ = wired
    _seed(Session, user_id="usr_root_rep", role="ROOT_ADMIN")
    client.app.dependency_overrides[get_current_user] = lambda: {
        "sub": "usr_root_rep",
        "role": "ROOT_ADMIN",
        "institute_id": "inst_rep",
    }

    res = _submit_turn(client)
    assert res.status_code == 403, res.text


def test_other_reason_requires_description(wired):
    client, Session, as_user, _ = wired
    _seed(Session)
    as_user()

    res = _submit_turn(client, subcategory="OTHER", description="")
    assert res.status_code == 400, res.text


def test_general_report_still_works(wired):
    client, Session, as_user, _ = wired
    _seed(Session)
    as_user()

    res = client.post(
        "/api/reports",
        data={
            "category": "UI_BUG",
            "subject": "Button broken",
            "description": "The submit button does nothing.",
        },
    )
    assert res.status_code == 201, res.text

    with _ctx(Session) as db:
        report = db.scalar(select(TechnicalReport))
        assert report.origin == "GENERAL"
        assert report.subcategory is None
        assert db.scalar(select(TechnicalReportContext)) is None
