"""Voice dictation endpoint: caps, role/mode gating, MIME handling, telemetry.

Gemini is always mocked here; no live API quota is spent and no audio hits disk.
"""

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.chat import transcribe
from backend.app.db.base import Base
from backend.app.db.models import ApiUsageEvent
from backend.app.main import app
from backend.app.routers import chat as chat_router
from backend.app.services.auth import _user_auth_cache, create_access_token

TRANSCRIPT = "गणित मध्ये माझे गुण कमी का आहेत?"


@pytest.fixture()
def sqlite_factory():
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


def _install_mocks(monkeypatch, Session, captured: list, text: str = TRANSCRIPT):
    @contextmanager
    def _session():
        db = Session()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    class _Models:
        def generate_content(self, **kwargs):
            captured.append(kwargs)
            return SimpleNamespace(
                text=text,
                usage_metadata=SimpleNamespace(prompt_token_count=11, candidates_token_count=7),
            )

    class _Client:
        def __init__(self, *args, **kwargs):
            self.models = _Models()

    monkeypatch.setattr(transcribe, "get_ordered_chat_keys", lambda: ["test_key"])
    monkeypatch.setattr(transcribe, "mark_key_unhealthy", lambda key: None)
    monkeypatch.setattr(transcribe.genai, "Client", _Client)
    monkeypatch.setattr(chat_router, "get_chat_session", _session)
    return _session


def _headers(uid: str, role: str):
    _user_auth_cache.set(uid, (True, 0))
    token = create_access_token({"sub": uid, "role": role})
    return {"Authorization": f"Bearer {token}"}


def _post(client: TestClient, headers, payload: bytes = b"a" * 900, ctype: str = "audio/webm;codecs=opus", **data):
    form = {"lang": "auto", **data}
    return client.post(
        "/api/chat/transcribe",
        headers=headers,
        files={"audio": ("voice.webm", payload, ctype)},
        data=form,
    )


@pytest.mark.parametrize("role", ["STUDENT", "PARENT", "BRANCH_MANAGER", "INSTITUTE_DIRECTOR"])
def test_allowed_roles_receive_transcript(monkeypatch, sqlite_factory, role):
    Session = sqlite_factory
    captured: list = []
    _install_mocks(monkeypatch, Session, captured)

    res = _post(
        TestClient(app),
        _headers(f"usr_voice_{role.lower()}", role),
        lang="mr-IN",
        duration_sec="8.4",
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body == {"text": TRANSCRIPT, "lang": "mr-IN", "duration_sec": 8.4}
    assert len(captured) == 1


def test_unknown_role_and_anonymous_are_rejected_and_root_admin_allowed(monkeypatch, sqlite_factory):
    captured: list = []
    _install_mocks(monkeypatch, sqlite_factory, captured)
    client = TestClient(app)

    res = _post(client, _headers("usr_voice_unknown", "GUEST"))
    assert res.status_code == 403

    res = client.post(
        "/api/chat/transcribe",
        files={"audio": ("voice.webm", b"a" * 900, "audio/webm")},
        data={"lang": "auto"},
    )
    assert res.status_code == 401
    assert captured == []

    res = _post(client, _headers("usr_voice_root", "ROOT_ADMIN"))
    assert res.status_code == 200
    assert len(captured) == 1


def test_oversized_audio_is_rejected_before_gemini(monkeypatch, sqlite_factory):
    captured: list = []
    _install_mocks(monkeypatch, sqlite_factory, captured)

    res = _post(TestClient(app), _headers("usr_voice_big", "STUDENT"), payload=b"a" * 520_000)
    assert res.status_code == 413
    assert captured == []


def test_short_audio_and_long_duration_are_rejected(monkeypatch, sqlite_factory):
    captured: list = []
    _install_mocks(monkeypatch, sqlite_factory, captured)
    client = TestClient(app)

    res = _post(client, _headers("usr_voice_tiny", "STUDENT"), payload=b"a" * 100)
    assert res.status_code == 400
    assert "too short" in res.json()["detail"].lower()

    res = _post(client, _headers("usr_voice_long", "STUDENT"), duration_sec="27")
    assert res.status_code == 400
    assert "25 second" in res.json()["detail"].lower()
    assert captured == []


def test_disallowed_mime_rejected_and_audio_aliases_normalized(monkeypatch, sqlite_factory):
    captured: list = []
    _install_mocks(monkeypatch, sqlite_factory, captured)
    client = TestClient(app)

    for ctype in ("image/png", "application/pdf"):
        res = _post(client, _headers(f"usr_voice_mime_{ctype[:5]}", "STUDENT"), ctype=ctype)
        assert res.status_code == 415, (ctype, res.text)

    res = _post(client, _headers("usr_voice_webm", "PARENT"), ctype="audio/webm;codecs=opus")
    assert res.status_code == 200

    res = _post(client, _headers("usr_voice_m4a", "PARENT"), ctype="audio/x-m4a")
    assert res.status_code == 200
    sent_mime = captured[-1]["contents"][0].inline_data.mime_type
    assert sent_mime == "audio/mp4"
    assert len(captured) == 2


def test_degraded_mode_returns_503_without_calling_gemini(monkeypatch, sqlite_factory):
    captured: list = []
    _install_mocks(monkeypatch, sqlite_factory, captured)
    monkeypatch.setattr(
        chat_router.ModeController,
        "get_mode",
        staticmethod(lambda: ("DEGRADED", 1502.0, True)),
    )

    res = _post(TestClient(app), _headers("usr_voice_degraded", "STUDENT"))
    assert res.status_code == 503
    assert "paused while exam grading is running" in res.json()["detail"]
    assert captured == []


def test_thinking_config_only_for_gemini_3_and_4():
    modern = transcribe.build_generation_config("gemini-3.5-flash-lite", "hi-IN")
    assert modern.thinking_config is not None
    assert str(modern.thinking_config.thinking_level).upper().endswith("LOW")
    assert modern.temperature == 0.0
    assert modern.max_output_tokens == 256

    legacy = transcribe.build_generation_config("gemini-2.5-pro", "hi-IN")
    assert legacy.thinking_config is None


def test_usage_event_logged_and_no_temp_files_used(monkeypatch, sqlite_factory):
    Session = sqlite_factory
    captured: list = []
    _install_mocks(monkeypatch, Session, captured)

    res = _post(TestClient(app), _headers("usr_voice_usage", "STUDENT"), duration_sec="6")
    assert res.status_code == 200

    with Session() as db:
        rows = db.scalars(
            select(ApiUsageEvent).where(ApiUsageEvent.request_purpose == "chat_transcribe")
        ).all()
    assert len(rows) == 1
    row = rows[0]
    assert row.exam_id is None and row.batch_id is None and row.submission_id is None
    assert row.input_tokens == 11 and row.output_tokens == 7
    assert row.success == 1

    source = Path(transcribe.__file__).read_text(encoding="utf-8")
    for banned in ("whisper", "ffmpeg", "pydub", "tempfile", "NamedTemporaryFile"):
        assert banned not in source


def test_transcribed_queries_route_to_sql_buckets():
    from backend.app.chat.artifacts import _ACADEMIC_RE, _COMPARE_RE, _KPI_RE, _LINK_RE, _TABLE_RE

    cases = [
        ("माझे अंक कमी का आहेत", _COMPARE_RE),
        ("माझे गुण किती", _KPI_RE),
        ("गैरहजर किती परीक्षा", _TABLE_RE),
        ("रीचेक कसा करू", _LINK_RE),
        ("mera kam marks kyu", _COMPARE_RE),
        ("chuki kuthli", _COMPARE_RE),
        ("absent kiti exams", _TABLE_RE),
    ]
    for query, regex in cases:
        assert regex.search(query), query
        assert _ACADEMIC_RE.search(query), query
