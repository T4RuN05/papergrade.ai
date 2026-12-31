"""End-to-end tests for Student Resources Library & Mark AI Citation Slide-In PDF API.

Runs strictly against an isolated temp SQLite DB + temp LocalStorageService +
deterministic mock embeddings. Never touches remote Supabase or CATCH 25 prod data.
"""

from contextlib import contextmanager
import fitz
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from backend.app.db.base import Base, get_iso_now
from backend.app.db.models import (
    Batch,
    Branch,
    ChatMessage,
    ChatSession,
    Institute,
    KbChunk,
    KbDocument,
    KbDocumentInstitute,
    Student,
    User,
)
from backend.app.db.session import get_db
from backend.app.chat import orchestrator, vector_store
from backend.app.routers import (
    chat as chat_router,
    kb as kb_router,
    resources as resources_router,
    tenancy as tenancy_router,
)
from backend.app.services import (
    auth as auth_service,
    institute_settings_service as iss,
    kb_ingestion_service as kbi,
)
from backend.app.services.storage import LocalStorageService


def _unit_vec(idx: int = 0) -> list[float]:
    v = [0.0] * 768
    v[idx % 768] = 1.0
    return v


def _make_multipage_pdf(pages_text: list[str]) -> bytes:
    doc = fitz.open()
    for text in pages_text:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_file = tmp_path / "student_resources_test.db"
    storage_dir = tmp_path / "storage"
    storage_dir.mkdir(parents=True, exist_ok=True)
    local_storage = LocalStorageService(base_dir=storage_dir)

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
    monkeypatch.setattr(kbi, "get_session", fake_get_session)
    monkeypatch.setattr(chat_router, "get_chat_session", fake_get_session)
    monkeypatch.setattr(kbi, "get_storage_service", lambda: local_storage)
    monkeypatch.setattr(kb_router, "get_storage_service", lambda: local_storage)
    monkeypatch.setattr(resources_router, "get_storage_service", lambda: local_storage)
    monkeypatch.setattr(resources_router.settings, "DATA_DIR", tmp_path / "data")
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)

    embed_calls = {"count": 0}

    def _fake_embed(texts):
        embed_calls["count"] += len(texts)
        return [_unit_vec(0) for _ in texts]

    monkeypatch.setattr(kbi, "embed_document_chunks", _fake_embed)
    monkeypatch.setattr(
        kb_router,
        "enqueue_kb_ingestion",
        lambda doc_id, storage_key, file_bytes=None, file_name="": kbi.ingest_kb_document_sync(
            doc_id, storage_key, file_bytes, file_name
        ),
    )

    iss.invalidate_institute_settings_cache()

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
                Institute(id="inst_a", name="Alpha Institute", code="ALPHA", created_at=now),
                Institute(id="inst_b", name="Beta Institute", code="BETA", created_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                Branch(id="br_a1", institute_id="inst_a", name="Alpha Br 1", code="A1", city="Mumbai", created_at=now),
                Branch(id="br_a2", institute_id="inst_a", name="Alpha Br 2", code="A2", city="Pune", created_at=now),
                Branch(id="br_b1", institute_id="inst_b", name="Beta Br 1", code="B1", city="Delhi", created_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                Batch(id="bat_a1", branch_id="br_a1", name="12th A1", academic_year="2026", created_at=now, updated_at=now),
                Batch(id="bat_a2", branch_id="br_a1", name="12th A2", academic_year="2026", created_at=now, updated_at=now),
                Batch(id="bat_b1", branch_id="br_b1", name="12th B1", academic_year="2026", created_at=now, updated_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                User(id="usr_root", email="root@test.local", full_name="Root", role="ROOT_ADMIN", password_hash="x", is_active=1, token_version=1, created_at=now),
                User(id="usr_stu_a1", email="a1@test.local", full_name="Alice A1", role="STUDENT", institute_id="inst_a", branch_id="br_a1", password_hash="x", is_active=1, token_version=1, created_at=now),
                User(id="usr_stu_a2", email="a2@test.local", full_name="Bob A2", role="STUDENT", institute_id="inst_a", branch_id="br_a1", password_hash="x", is_active=1, token_version=1, created_at=now),
                User(id="usr_stu_b1", email="b1@test.local", full_name="Cara B1", role="STUDENT", institute_id="inst_b", branch_id="br_b1", password_hash="x", is_active=1, token_version=1, created_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                Student(id="stu_a1", user_id="usr_stu_a1", batch_id="bat_a1", student_id_num="100001", full_name="Alice A1", roll_number="A1-001", created_at=now),
                Student(id="stu_a2", user_id="usr_stu_a2", batch_id="bat_a2", student_id_num="100002", full_name="Bob A2", roll_number="A2-001", created_at=now),
                Student(id="stu_b1", user_id="usr_stu_b1", batch_id="bat_b1", student_id_num="100003", full_name="Cara B1", roll_number="B1-001", created_at=now),
            ]
        )
        s.commit()

    def _require_root():
        if actor.get("role") != "ROOT_ADMIN":
            from fastapi import HTTPException

            raise HTTPException(status_code=403, detail="Root Admin access required.")
        return actor

    def _require_bm():
        if actor.get("role") not in ("ROOT_ADMIN", "INSTITUTE_DIRECTOR", "BRANCH_MANAGER"):
            from fastapi import HTTPException

            raise HTTPException(status_code=403, detail="Staff access required.")
        return actor

    app = FastAPI()
    app.include_router(kb_router.router)
    app.include_router(resources_router.router)
    app.include_router(chat_router.router)
    app.include_router(tenancy_router.router)
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[auth_service.get_current_user] = lambda: actor
    app.dependency_overrides[auth_service.require_root_admin] = _require_root
    app.dependency_overrides[auth_service.require_branch_manager] = _require_bm

    client = TestClient(app)
    yield {
        "client": client,
        "factory": factory,
        "actor": actor,
        "storage": local_storage,
        "embed_calls": embed_calls,
    }
    iss.invalidate_institute_settings_cache()
    engine.dispose()


def _as(env, *, sub, role, institute_id=None, branch_id=None):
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


def test_three_upload_modes_and_visibility_isolation(env):
    client = env["client"]
    text_pdf = _make_multipage_pdf([
        "Page one rotational kinematics angular displacement velocity and acceleration equations for class 12 physics."
    ])
    blank_pdf = _make_multipage_pdf([""])

    # 1. Embeddings Only (default) -> searchable in Mark, hidden from Student Resources, non-clickable citation
    r_emb = client.post(
        "/api/kb/documents",
        data={
            "title": "Internal AI Notes",
            "doc_type": "NOTES",
            "subject": "Physics",
            "visibility": "INSTITUTE",
            "institute_id": "inst_a",
            "enable_embeddings": "true",
            "is_student_visible": "false",
        },
        files={"file": ("internal.pdf", text_pdf, "application/pdf")},
    )
    assert r_emb.status_code == 202, r_emb.text
    emb_id = r_emb.json()["id"]

    # 2. Resources Only (No Embeddings) -> accepts scanned/blank PDF, 0 embed calls, READY immediately
    calls_before = env["embed_calls"]["count"]
    r_res = client.post(
        "/api/kb/documents",
        data={
            "title": "Scanned Timetable",
            "doc_type": "SYLLABUS",
            "visibility": "INSTITUTE",
            "institute_id": "inst_a",
            "enable_embeddings": "false",
            "is_student_visible": "true",
        },
        files={"file": ("timetable.pdf", blank_pdf, "application/pdf")},
    )
    assert r_res.status_code == 202, r_res.text
    assert r_res.json()["status"] == "READY"
    assert r_res.json()["chunk_count"] == 0
    assert env["embed_calls"]["count"] == calls_before
    res_id = r_res.json()["id"]

    # 3. Both (Mark AI + Student Resources)
    both_pdf = _make_multipage_pdf([
        "Faraday law of electromagnetic induction states induced emf equals negative rate of change of magnetic flux."
    ])
    r_both = client.post(
        "/api/kb/documents",
        data={
            "title": "EMI Public Notes",
            "doc_type": "FORMULA_SHEET",
            "subject": "Physics",
            "visibility": "INSTITUTE",
            "institute_id": "inst_a",
            "enable_embeddings": "true",
            "is_student_visible": "true",
            "description": "Quick Faraday & Lenz revision formulas.",
        },
        files={"file": ("emi.pdf", both_pdf, "application/pdf")},
    )
    assert r_both.status_code == 202, r_both.text
    both_id = r_both.json()["id"]

    # Student checks /api/resources & /file & /page/1
    _as(env, sub="usr_stu_a1", role="STUDENT", institute_id="inst_a", branch_id="br_a1")
    stu_list = client.get("/api/resources")
    assert stu_list.status_code == 200
    ids = {r["id"] for r in stu_list.json()}
    assert ids == {res_id, both_id}
    assert emb_id not in ids

    assert client.get(f"/api/resources/{emb_id}/file").status_code == 403
    assert client.get(f"/api/resources/{emb_id}/page/1").status_code == 403
    assert client.get(f"/api/resources/{both_id}/page/1").status_code == 200

    # Mark search_kb + _dedup_kb_sources: emb_id -> can_open_pdf=False; both_id -> can_open_pdf=True
    with env["factory"]() as s:
        hits = vector_store.search_kb(s, "inst_a", _unit_vec(0), top_k=5, query="")
    stu_sources = orchestrator._dedup_kb_sources(hits, role="STUDENT")
    by_id = {x["document_id"]: x for x in stu_sources}
    assert by_id[emb_id]["can_open_pdf"] is False
    assert by_id[both_id]["can_open_pdf"] is True
    assert by_id[both_id]["citation_excerpt"]

    # Staff can still open emb_id citations inline
    staff_sources = orchestrator._dedup_kb_sources(hits, role="INSTITUTE_DIRECTOR")
    staff_by_id = {x["document_id"]: x for x in staff_sources}
    assert staff_by_id[emb_id]["can_open_pdf"] is True


def test_library_per_institute_student_visibility(env):
    client = env["client"]
    lib_pdf = _make_multipage_pdf([
        "Shared HSC Biology textbook chapter on photosynthesis light reactions and Calvin cycle steps."
    ])
    r_up = client.post(
        "/api/kb/documents",
        data={
            "title": "HSC Biology Shared",
            "doc_type": "TEXTBOOK",
            "subject": "Biology",
            "visibility": "LIBRARY",
            "grant_institute_id": "inst_a",
            "enable_embeddings": "true",
            "is_student_visible": "false",
        },
        files={"file": ("hsc_bio.pdf", lib_pdf, "application/pdf")},
    )
    assert r_up.status_code == 202, r_up.text
    lib_id = r_up.json()["id"]

    # Also grant to inst_b as AI-only
    assert client.post(
        f"/api/kb/documents/{lib_id}/grants",
        json={"institute_id": "inst_b", "is_student_visible": False},
    ).status_code == 200

    # Expose ONLY to inst_a students
    r_vis = client.patch(
        f"/api/kb/documents/{lib_id}/grants/inst_a",
        json={"is_student_visible": True},
    )
    assert r_vis.status_code == 200
    assert r_vis.json()["is_student_visible"] is True

    _as(env, sub="usr_stu_a1", role="STUDENT", institute_id="inst_a", branch_id="br_a1")
    assert [r["id"] for r in client.get("/api/resources").json()] == [lib_id]

    _as(env, sub="usr_stu_b1", role="STUDENT", institute_id="inst_b", branch_id="br_b1")
    assert client.get("/api/resources").json() == []
    assert client.get(f"/api/resources/{lib_id}/page/1").status_code == 403


def test_batch_scoping_allow_download_and_delete_batch_unlink(env):
    client = env["client"]
    pdf_bytes = _make_multipage_pdf([
        "Batch A1 exclusive organic chemistry reaction sheet with named mechanisms and reagents."
    ])
    r_up = client.post(
        "/api/kb/documents",
        data={
            "title": "Batch A1 Exclusive Sheet",
            "doc_type": "NOTES",
            "subject": "Chemistry",
            "visibility": "INSTITUTE",
            "institute_id": "inst_a",
            "branch_id": "br_a1",
            "batch_id": "bat_a1",
            "enable_embeddings": "false",
            "is_student_visible": "true",
            "allow_download": "false",
        },
        files={"file": ("a1_sheet.pdf", pdf_bytes, "application/pdf")},
    )
    assert r_up.status_code == 202, r_up.text
    doc_id = r_up.json()["id"]

    # Student in bat_a1 can read inline & /page/1, CANNOT download (?download=true -> 403)
    _as(env, sub="usr_stu_a1", role="STUDENT", institute_id="inst_a", branch_id="br_a1")
    assert [r["id"] for r in client.get("/api/resources").json()] == [doc_id]
    assert client.get(f"/api/resources/{doc_id}/file?download=false").status_code == 200
    assert client.get(f"/api/resources/{doc_id}/page/1").status_code == 200
    assert client.get(f"/api/resources/{doc_id}/file?download=true").status_code == 403

    # Student in bat_a2 CANNOT see or open bat_a1 resource
    _as(env, sub="usr_stu_a2", role="STUDENT", institute_id="inst_a", branch_id="br_a1")
    assert client.get("/api/resources").json() == []
    assert client.get(f"/api/resources/{doc_id}/file").status_code == 403

    # Deleting bat_a1 unlinks kb_documents.batch_id cleanly
    _as(env, sub="usr_root", role="ROOT_ADMIN")
    assert client.delete("/api/tenancy/batches/bat_a1").status_code == 200
    with env["factory"]() as s:
        row = s.scalar(select(KbDocument).where(KbDocument.id == doc_id))
        assert row is not None and row.batch_id is None


def test_single_page_fitz_slice_and_non_pdf_rejection(env):
    client = env["client"]
    pdf_bytes = _make_multipage_pdf([
        "Alpha page one kinematics velocity time graph basics.",
        "Beta page two thermodynamics entropy and Carnot cycle efficiency.",
        "Gamma page three modern physics photoelectric effect Einstein equation.",
    ])
    r_pdf = client.post(
        "/api/kb/documents",
        data={
            "title": "Three Page Handbook",
            "doc_type": "TEXTBOOK",
            "subject": "Physics",
            "visibility": "INSTITUTE",
            "institute_id": "inst_a",
            "enable_embeddings": "false",
            "is_student_visible": "true",
        },
        files={"file": ("handbook.pdf", pdf_bytes, "application/pdf")},
    )
    assert r_pdf.status_code == 202
    pdf_id = r_pdf.json()["id"]

    r_txt = client.post(
        "/api/kb/documents",
        data={
            "title": "Plain Notes",
            "doc_type": "NOTES",
            "visibility": "INSTITUTE",
            "institute_id": "inst_a",
            "enable_embeddings": "false",
            "is_student_visible": "true",
        },
        files={"file": ("notes.txt", b"Plain text study notes for quick revision.", "text/plain")},
    )
    assert r_txt.status_code == 202
    txt_id = r_txt.json()["id"]

    _as(env, sub="usr_stu_a1", role="STUDENT", institute_id="inst_a", branch_id="br_a1")
    r_p2 = client.get(f"/api/resources/{pdf_id}/page/2")
    assert r_p2.status_code == 200
    assert r_p2.headers.get("x-total-pages") == "3"
    with fitz.open(stream=r_p2.content, filetype="pdf") as sliced:
        assert len(sliced) == 1
        extracted = sliced[0].get_text("text")
        assert "Carnot cycle" in extracted
        assert "Alpha page one" not in extracted

    assert client.get(f"/api/resources/{pdf_id}/page/99").status_code == 404
    assert client.get(f"/api/resources/{txt_id}/page/1").status_code == 400


def test_patch_live_toggles_and_chat_sources_persistence(env):
    client = env["client"]
    pdf_bytes = _make_multipage_pdf([
        "Waves and oscillations standing waves harmonics in open and closed organ pipes physics."
    ])
    r_up = client.post(
        "/api/kb/documents",
        data={
            "title": "Waves Notes",
            "doc_type": "NOTES",
            "subject": "Physics",
            "visibility": "INSTITUTE",
            "institute_id": "inst_a",
            "enable_embeddings": "true",
            "is_student_visible": "false",
        },
        files={"file": ("waves.pdf", pdf_bytes, "application/pdf")},
    )
    assert r_up.status_code == 202
    doc_id = r_up.json()["id"]

    # Toggle is_student_visible=True live
    r_show = client.patch(f"/api/kb/documents/{doc_id}", json={"is_student_visible": True})
    assert r_show.status_code == 200 and r_show.json()["is_student_visible"] is True

    # Toggle enable_embeddings=False -> clears chunks while keeping file
    r_no_emb = client.patch(f"/api/kb/documents/{doc_id}", json={"enable_embeddings": False})
    assert r_no_emb.status_code == 200 and r_no_emb.json()["chunk_count"] == 0
    with env["factory"]() as s:
        assert s.scalars(select(KbChunk).where(KbChunk.document_id == doc_id)).all() == []

    # Toggle enable_embeddings=True -> re-embeds from archived file
    r_re_emb = client.patch(f"/api/kb/documents/{doc_id}", json={"enable_embeddings": True})
    assert r_re_emb.status_code == 200 and r_re_emb.json()["enable_embeddings"] is True
    with env["factory"]() as s:
        row = s.scalar(select(KbDocument).where(KbDocument.id == doc_id))
        assert row.status == "READY" and row.chunk_count >= 1

    # GLOBAL policy doc rejects student visibility
    now = get_iso_now()
    with env["factory"]() as s:
        s.add(
            KbDocument(
                id="kbd_glob_test",
                institute_id=None,
                title="Platform Policy",
                doc_type="POLICY",
                visibility="GLOBAL",
                status="READY",
                chunk_count=0,
                created_at=now,
            )
        )
        s.commit()
    assert client.patch("/api/kb/documents/kbd_glob_test", json={"is_student_visible": True}).status_code == 400

    # ChatMessage.sources_json round-trip via GET /api/chat/sessions/{id}/messages
    import json

    saved_sources = [
        {
            "title": "Waves Notes",
            "doc_type": "NOTES",
            "document_id": doc_id,
            "page_number": 1,
            "page_count": 1,
            "score": 0.91,
            "citation_excerpt": "standing waves harmonics in open and closed organ pipes",
            "can_open_pdf": True,
        }
    ]
    with env["factory"]() as s:
        s.add(
            ChatSession(
                id="chs_res_test",
                user_id="usr_stu_a1",
                institute_id="inst_a",
                role="STUDENT",
                title="Waves Q",
                created_at=now,
                updated_at=now,
            )
        )
        s.flush()
        s.add(
            ChatMessage(
                id="chm_res_test",
                session_id="chs_res_test",
                user_id="usr_stu_a1",
                sender="ASSISTANT",
                content="Check page 1 of Waves Notes.",
                sources_json=json.dumps(saved_sources),
                created_at=now,
            )
        )
        s.commit()

    _as(env, sub="usr_stu_a1", role="STUDENT", institute_id="inst_a", branch_id="br_a1")
    r_msgs = client.get("/api/chat/sessions/chs_res_test/messages")
    assert r_msgs.status_code == 200
    msg0 = r_msgs.json()["messages"][0]
    assert msg0["sources"] == saved_sources


def test_root_tool_submission_ids_preserved_and_fake_ids_rewritten(monkeypatch):
    ctx = {}
    monkeypatch.setattr(
        orchestrator,
        "execute_root_admin_tool",
        lambda _name, _args: {"rows": [{"submission_id": "sub_real123456"}]},
    )
    orchestrator._append_root_tool_round(
        [],
        [("root_inspect_student", {"query": "test"})],
        ctx=ctx,
    )
    text = (
        "Real: [Paper A](/grading/sub_real123456) | "
        "Fake: [Paper B](/grading/sub_fake999999)"
    )
    out = orchestrator._sanitize_submission_links(text, ctx, "ROOT_ADMIN")
    assert "[Paper A](/grading/sub_real123456)" in out
    assert "[Paper B](/marks)" in out
    assert "sub_fake999999" not in out
