"""Comprehensive tests for 3-tier multi-tenant KB visibility, uploads, library grants, R2 archival, and cascade safety.

Runs strictly against an isolated temp SQLite DB + temp LocalStorageService +
deterministic mock embeddings. Never touches remote Supabase or CATCH 25 prod data.
"""

from contextlib import contextmanager
import io
import math
import zipfile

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
    Institute,
    KbChunk,
    KbDocument,
    KbDocumentInstitute,
    User,
)
from backend.app.db.session import get_db
from backend.app.chat import vector_store
from backend.app.routers import (
    institute_settings as is_router,
    kb as kb_router,
    tenancy as tenancy_router,
)
from backend.app.services import (
    auth as auth_service,
    institute_settings_service as iss,
    kb_ingestion_service as kbi,
)
from backend.app.services.storage import LocalStorageService


def _unit_vec(seed_idx: int) -> list[float]:
    v = [0.0] * 768
    v[seed_idx % 768] = 1.0
    return v


def _make_text_pdf(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def _make_blank_pdf() -> bytes:
    doc = fitz.open()
    doc.new_page()
    data = doc.tobytes()
    doc.close()
    return data


def _make_docx(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/>'
            "</Types>",
        )
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>",
        )
    return buf.getvalue()


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_file = tmp_path / "kb_multitenant_test.db"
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
    monkeypatch.setattr(kbi, "get_storage_service", lambda: local_storage)
    monkeypatch.setattr(kb_router, "get_storage_service", lambda: local_storage)
    monkeypatch.setattr(tenancy_router, "get_storage_service", lambda: local_storage)

    # Deterministic embeddings pointing every chunk to dim 0 (cosine=1.0 with query vec dim 0)
    monkeypatch.setattr(
        kbi,
        "embed_document_chunks",
        lambda texts: [_unit_vec(0) for _ in texts],
    )
    monkeypatch.setattr(kb_router, "embed_query", lambda _q: _unit_vec(0))
    monkeypatch.setattr(vector_store, "embed_query", lambda _q: _unit_vec(0))

    # Execute ingestion synchronously inline so tests observe READY immediately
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
                Institute(id="inst_e1eeda3473c3", name="Catch 25 Mock", code="C25MOCK", created_at=now),
                Institute(id="inst_test_institute", name="Test Institute", code="TEST", created_at=now),
                Institute(id="inst_cbse", name="CBSE Academy", code="CBSE", created_at=now),
                Branch(id="br_cbse1", institute_id="inst_cbse", name="CBSE Main", code="CB1", city="Delhi", created_at=now),
                Batch(id="bat_cbse1", branch_id="br_cbse1", name="12th CBSE", academic_year="2026", created_at=now, updated_at=now),
                User(id="usr_root", email="root@test.local", full_name="Root Admin", role="ROOT_ADMIN", password_hash="x", is_active=1, token_version=1, created_at=now),
                User(id="usr_dir_cbse", email="dir@cbse.local", full_name="CBSE Director", role="INSTITUTE_DIRECTOR", institute_id="inst_cbse", password_hash="x", is_active=1, token_version=1, created_at=now),
                User(id="usr_mgr_cbse", email="mgr@cbse.local", full_name="CBSE Manager", role="BRANCH_MANAGER", institute_id="inst_cbse", branch_id="br_cbse1", password_hash="x", is_active=1, token_version=1, created_at=now),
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
    app.include_router(is_router.router)
    app.include_router(kb_router.router)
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
        "storage_dir": storage_dir,
    }
    iss.invalidate_institute_settings_cache()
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


def test_private_hsc_library_isolation_and_global_policy_only(env):
    now = get_iso_now()
    with env["factory"]() as s:
        s.add_all(
            [
                KbDocument(
                    id="kbd_policy",
                    institute_id=None,
                    title="PaperGrade Platform Policy",
                    doc_type="POLICY",
                    visibility="GLOBAL",
                    status="READY",
                    chunk_count=1,
                    created_at=now,
                ),
                KbDocument(
                    id="kbd_hsc",
                    institute_id=None,
                    title="Maharashtra HSC Physics 12",
                    doc_type="TEXTBOOK",
                    subject="Physics",
                    visibility="LIBRARY",
                    status="READY",
                    chunk_count=1,
                    created_at=now,
                ),
            ]
        )
        s.flush()
        s.add_all(
            [
                KbChunk(
                    id="kbc_policy",
                    document_id="kbd_policy",
                    institute_id=None,
                    chunk_index=0,
                    content="Revaluation window rules and platform policy guidance.",
                    embedding=_unit_vec(0),
                    created_at=now,
                ),
                KbChunk(
                    id="kbc_hsc",
                    document_id="kbd_hsc",
                    institute_id=None,
                    chunk_index=0,
                    content="[Page 42] Rotational dynamics angular momentum conservation HSC.",
                    embedding=_unit_vec(0),
                    created_at=now,
                ),
                KbDocumentInstitute(
                    document_id="kbd_hsc",
                    institute_id="inst_e1eeda3473c3",
                    created_at=now,
                ),
                KbDocumentInstitute(
                    document_id="kbd_hsc",
                    institute_id="inst_test_institute",
                    created_at=now,
                ),
            ]
        )
        s.commit()

    with env["factory"]() as s:
        # CATCH 25 & TEST INSTITUTE see BOTH global policy & private HSC library
        for hsc_inst in ("inst_e1eeda3473c3", "inst_test_institute"):
            hits = vector_store.search_kb(s, hsc_inst, _unit_vec(0), top_k=5, query="")
            titles = {h["title"] for h in hits}
            assert "PaperGrade Platform Policy" in titles
            assert "Maharashtra HSC Physics 12" in titles

        # CBSE Academy sees ONLY GLOBAL policy — ZERO HSC textbooks!
        cbse_hits = vector_store.search_kb(s, "inst_cbse", _unit_vec(0), top_k=5, query="")
        cbse_titles = {h["title"] for h in cbse_hits}
        assert cbse_titles == {"PaperGrade Platform Policy"}

        # Unscoped non-root fails closed to GLOBAL only
        unscoped_hits = vector_store.search_kb(s, None, _unit_vec(0), top_k=5, query="", allow_all_institutes=False)
        assert {h["title"] for h in unscoped_hits} == {"PaperGrade Platform Policy"}

        # Topic tagging textbook lookup isolates CBSE from HSC library
        assert vector_store.search_textbook_chunks(s, _unit_vec(0), subject="Physics", institute_id="inst_cbse") == []
        assert len(vector_store.search_textbook_chunks(s, _unit_vec(0), subject="Physics", institute_id="inst_test_institute")) == 1


def test_private_upload_never_leaks_even_for_textbook_or_policy_doc_type(env):
    client = env["client"]
    tb_bytes = _make_text_pdf(
        "Private Institute X Chemistry Textbook covering special synthesis mechanisms and proprietary shortcuts."
    )
    r_tb = client.post(
        "/api/kb/documents",
        data={
            "title": "Private Test Chemistry Book",
            "doc_type": "TEXTBOOK",
            "subject": "Chemistry",
            "visibility": "INSTITUTE",
            "institute_id": "inst_test_institute",
        },
        files={"file": ("chem_private.pdf", tb_bytes, "application/pdf")},
    )
    assert r_tb.status_code == 202, r_tb.text
    assert r_tb.json()["status"] == "PROCESSING"
    assert r_tb.json()["page_count"] == 1
    with env["factory"]() as s:
        tb_row = s.scalar(select(KbDocument).where(KbDocument.id == r_tb.json()["id"]))
        assert tb_row is not None
        assert tb_row.status == "READY"
        assert tb_row.chunk_count >= 1
        assert tb_row.page_count == 1

    pol_bytes = _make_docx(
        "Private Test Institute Fee Refund Policy stating confidential internal procedures for students."
    )
    r_pol = client.post(
        "/api/kb/documents",
        data={
            "title": "Internal Refund Policy",
            "doc_type": "POLICY",
            "visibility": "INSTITUTE",
            "institute_id": "inst_test_institute",
        },
        files={"file": ("policy.docx", pol_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert r_pol.status_code == 202, r_pol.text

    with env["factory"]() as s:
        own_hits = vector_store.search_kb(s, "inst_test_institute", _unit_vec(0), top_k=10, query="")
        assert {"Private Test Chemistry Book", "Internal Refund Policy"} <= {h["title"] for h in own_hits}

        other_hits = vector_store.search_kb(s, "inst_cbse", _unit_vec(0), top_k=10, query="")
        assert other_hits == []

        assert vector_store.search_textbook_chunks(s, _unit_vec(0), subject="Chemistry", institute_id="inst_cbse") == []
        assert len(vector_store.search_textbook_chunks(s, _unit_vec(0), subject="Chemistry", institute_id="inst_test_institute")) == 1


def test_library_grant_revoke_and_search_preview(env):
    client = env["client"]
    md_bytes = (
        "# Electrostatics Quick Revision\n\nCoulomb's law gives electrostatic force between point charges in vacuum."
    ).encode("utf-8")
    r_up = client.post(
        "/api/kb/documents",
        data={
            "title": "Electrostatics Notes",
            "doc_type": "NOTES",
            "subject": "Physics",
            "visibility": "LIBRARY",
        },
        files={"file": ("electrostatics.md", md_bytes, "text/markdown")},
    )
    assert r_up.status_code == 202, r_up.text
    doc_id = r_up.json()["id"]

    # Initially unassigned to CBSE
    p0 = client.post("/api/kb/search-preview", json={"query": "Coulomb law", "institute_id": "inst_cbse"})
    assert p0.status_code == 200
    assert p0.json()["hits"] == []

    # Grant privately to CBSE
    assert client.post(f"/api/kb/documents/{doc_id}/grants", json={"institute_id": "inst_cbse"}).status_code == 200
    p1 = client.post("/api/kb/search-preview", json={"query": "Coulomb law", "institute_id": "inst_cbse"})
    assert len(p1.json()["hits"]) == 1
    assert p1.json()["hits"][0]["title"] == "Electrostatics Notes"

    # Revoke grant
    assert client.delete(f"/api/kb/documents/{doc_id}/grants/inst_cbse").status_code == 200
    p2 = client.post("/api/kb/search-preview", json={"query": "Coulomb law", "institute_id": "inst_cbse"})
    assert p2.json()["hits"] == []


def test_r2_archive_download_reembed_and_delete(env):
    client = env["client"]
    txt_bytes = (
        "Thermodynamics first law states energy cannot be created or destroyed, only converted between forms."
    ).encode("utf-8")
    r_up = client.post(
        "/api/kb/documents",
        data={
            "title": "Thermo Summary",
            "doc_type": "FORMULA_SHEET",
            "subject": "Physics",
            "visibility": "INSTITUTE",
            "institute_id": "inst_cbse",
        },
        files={"file": ("thermo.txt", txt_bytes, "text/plain")},
    )
    assert r_up.status_code == 202, r_up.text
    doc_id = r_up.json()["id"]
    assert r_up.json()["has_source_file"] is True

    # Download returns exact raw bytes
    r_dl = client.get(f"/api/kb/documents/{doc_id}/download")
    assert r_dl.status_code == 200
    assert r_dl.content == txt_bytes

    # Re-embed rebuilds chunks from archived source file
    with env["factory"]() as s:
        storage_key = s.scalar(select(KbDocument.storage_key).where(KbDocument.id == doc_id))
        assert storage_key and env["storage"].file_exists(storage_key)

    r_re = client.post(f"/api/kb/documents/{doc_id}/reembed")
    assert r_re.status_code == 202
    assert r_re.json()["status"] == "PROCESSING"
    with env["factory"]() as s:
        re_row = s.scalar(select(KbDocument).where(KbDocument.id == doc_id))
        assert re_row is not None
        assert re_row.status == "READY"
        assert re_row.chunk_count >= 1

    # Delete removes DB doc, chunks, AND archived source file
    assert client.delete(f"/api/kb/documents/{doc_id}").status_code == 200
    assert not env["storage"].file_exists(storage_key)
    with env["factory"]() as s:
        assert s.scalar(select(KbDocument).where(KbDocument.id == doc_id)) is None
        assert s.scalars(select(KbChunk).where(KbChunk.document_id == doc_id)).all() == []


def test_rbac_quotas_scanned_pdf_and_dedupe(env):
    client = env["client"]
    good_txt = (
        "Simple harmonic motion occurs when restoring force is directly proportional to displacement from equilibrium."
    ).encode("utf-8")

    # GLOBAL rejects non-POLICY doc_type
    assert client.post(
        "/api/kb/documents",
        data={"title": "Bad Global", "doc_type": "TEXTBOOK", "visibility": "GLOBAL"},
        files={"file": ("bad.txt", good_txt, "text/plain")},
    ).status_code == 400

    # Image-only / blank PDF rejected with 422
    assert client.post(
        "/api/kb/documents",
        data={
            "title": "Scanned Blank",
            "doc_type": "NOTES",
            "visibility": "INSTITUTE",
            "institute_id": "inst_cbse",
        },
        files={"file": ("blank.pdf", _make_blank_pdf(), "application/pdf")},
    ).status_code == 422

    # First upload succeeds
    r1 = client.post(
        "/api/kb/documents",
        data={
            "title": "SHM Notes",
            "doc_type": "NOTES",
            "visibility": "INSTITUTE",
            "institute_id": "inst_cbse",
        },
        files={"file": ("shm.txt", good_txt, "text/plain")},
    )
    assert r1.status_code == 202
    doc_id = r1.json()["id"]

    # Duplicate content hash -> 409; replace_existing -> 202
    assert client.post(
        "/api/kb/documents",
        data={
            "title": "SHM Duplicate",
            "doc_type": "NOTES",
            "visibility": "INSTITUTE",
            "institute_id": "inst_cbse",
        },
        files={"file": ("shm2.txt", good_txt, "text/plain")},
    ).status_code == 409

    r_rep = client.post(
        "/api/kb/documents",
        data={
            "title": "SHM Updated",
            "doc_type": "NOTES",
            "visibility": "INSTITUTE",
            "institute_id": "inst_cbse",
            "replace_existing": "true",
        },
        files={"file": ("shm2.txt", good_txt, "text/plain")},
    )
    assert r_rep.status_code == 202
    new_doc_id = r_rep.json()["id"]
    assert new_doc_id != doc_id

    # Quota limit enforced (kb_max_documents = 1)
    assert client.patch(
        "/api/institute-settings/inst_cbse",
        json={"settings": {"kb_max_documents": 1}},
    ).status_code == 200
    other_txt = (
        "Kirchhoff's voltage law states the directed sum of potential differences around any closed loop is zero."
    ).encode("utf-8")
    assert client.post(
        "/api/kb/documents",
        data={
            "title": "KVL Notes",
            "doc_type": "NOTES",
            "visibility": "INSTITUTE",
            "institute_id": "inst_cbse",
        },
        files={"file": ("kvl.txt", other_txt, "text/plain")},
    ).status_code == 400

    # KB disabled blocks upload with 403
    assert client.patch(
        "/api/institute-settings/inst_cbse",
        json={"settings": {"kb_enabled": False, "kb_max_documents": 25}},
    ).status_code == 200
    assert client.post(
        "/api/kb/documents",
        data={
            "title": "Blocked Notes",
            "doc_type": "NOTES",
            "visibility": "INSTITUTE",
            "institute_id": "inst_cbse",
        },
        files={"file": ("blocked.txt", other_txt, "text/plain")},
    ).status_code == 403

    # Directors & Branch Managers are read-only (200 on GET, 403 on mutations)
    for role, uid, bid in [
        ("INSTITUTE_DIRECTOR", "usr_dir_cbse", None),
        ("BRANCH_MANAGER", "usr_mgr_cbse", "br_cbse1"),
    ]:
        _set_actor(env, sub=uid, role=role, institute_id="inst_cbse", branch_id=bid)
        assert client.get("/api/kb/documents").status_code == 200
        assert client.get("/api/kb/status").status_code == 200
        assert client.post(
            "/api/kb/documents",
            data={"title": "Nope", "doc_type": "NOTES", "visibility": "INSTITUTE", "institute_id": "inst_cbse"},
            files={"file": ("nope.txt", other_txt, "text/plain")},
        ).status_code == 403
        assert client.post(f"/api/kb/documents/{new_doc_id}/reembed").status_code == 403
        assert client.get(f"/api/kb/documents/{new_doc_id}/download").status_code == 403
        assert client.post(f"/api/kb/documents/{new_doc_id}/grants", json={"institute_id": "inst_cbse"}).status_code == 403
        assert client.delete(f"/api/kb/documents/{new_doc_id}").status_code == 403
        assert client.post("/api/kb/search-preview", json={"query": "SHM", "institute_id": "inst_cbse"}).status_code == 403


def test_purge_institute_cascade_preserves_global_and_library_docs(env):
    client = env["client"]
    now = get_iso_now()
    with env["factory"]() as s:
        s.add_all(
            [
                KbDocument(id="kbd_glob", institute_id=None, title="Global Policy", doc_type="POLICY", visibility="GLOBAL", status="READY", chunk_count=1, created_at=now),
                KbDocument(id="kbd_lib", institute_id=None, title="Shared HSC Book", doc_type="TEXTBOOK", visibility="LIBRARY", status="READY", chunk_count=1, created_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                KbChunk(id="kbc_glob", document_id="kbd_glob", institute_id=None, chunk_index=0, content="Global policy text.", embedding=_unit_vec(0), created_at=now),
                KbChunk(id="kbc_lib", document_id="kbd_lib", institute_id=None, chunk_index=0, content="Shared textbook text.", embedding=_unit_vec(0), created_at=now),
                KbDocumentInstitute(document_id="kbd_lib", institute_id="inst_cbse", created_at=now),
            ]
        )
        s.commit()

    priv_txt = (
        "CBSE Academy exclusive private chemistry formula sheet covering electrochemistry equations."
    ).encode("utf-8")
    r_priv = client.post(
        "/api/kb/documents",
        data={
            "title": "CBSE Private Sheet",
            "doc_type": "FORMULA_SHEET",
            "visibility": "INSTITUTE",
            "institute_id": "inst_cbse",
        },
        files={"file": ("cbse_priv.txt", priv_txt, "text/plain")},
    )
    assert r_priv.status_code == 202
    priv_id = r_priv.json()["id"]

    with env["factory"]() as s:
        priv_key = s.scalar(select(KbDocument.storage_key).where(KbDocument.id == priv_id))
        assert priv_key and env["storage"].file_exists(priv_key)
        tenancy_router.purge_institute_cascade(s, "inst_cbse")

    assert not env["storage"].file_exists(priv_key)
    with env["factory"]() as s:
        assert s.scalar(select(Institute).where(Institute.id == "inst_cbse")) is None
        assert s.scalar(select(KbDocument).where(KbDocument.id == priv_id)) is None
        assert s.scalars(select(KbDocumentInstitute).where(KbDocumentInstitute.institute_id == "inst_cbse")).all() == []
        # GLOBAL & LIBRARY docs + chunks untouched!
        assert s.scalar(select(KbDocument).where(KbDocument.id == "kbd_glob")) is not None
        assert s.scalar(select(KbDocument).where(KbDocument.id == "kbd_lib")) is not None
        assert s.scalar(select(KbChunk).where(KbChunk.id == "kbc_glob")) is not None
        assert s.scalar(select(KbChunk).where(KbChunk.id == "kbc_lib")) is not None


def test_audit_regressions_download_json_replace_grants_reembed_409_branch_delete_and_guards(env, monkeypatch):
    from backend.app.chat.kb_figures import match_kb_figures

    client = env["client"]
    # 1. search_textbook_chunks fails closed when institute_id is None
    with env["factory"]() as s:
        assert vector_store.search_textbook_chunks(s, _unit_vec(0), subject="Physics", institute_id=None) == []

    # 2. match_kb_figures ignores ungranted/unknown docs even when titled like HSC books
    with env["factory"]() as s:
        assert match_kb_figures(
            s,
            "motion diagram",
            [{"document_id": "kbd_missing_priv", "doc_type": "TEXTBOOK", "visibility": "INSTITUTE", "title": "Physics XI", "page_number": 10, "content": "Fig 1.1 motion", "score": 0.99}],
            institute_id=None,
            role="STUDENT",
        ) == []

    # 3. replace_existing on LIBRARY doc preserves ALL prior grants while adding grant_institute_id
    lib_txt = (
        "Shared electrostatics library chapter covering Gauss law and electric flux through closed surfaces."
    ).encode("utf-8")
    r_lib = client.post(
        "/api/kb/documents",
        data={
            "title": "Gauss Law Library",
            "doc_type": "TEXTBOOK",
            "subject": "Physics",
            "visibility": "LIBRARY",
            "grant_institute_id": "inst_e1eeda3473c3",
        },
        files={"file": ("gauss.txt", lib_txt, "text/plain")},
    )
    assert r_lib.status_code == 202, r_lib.text
    lib_id_1 = r_lib.json()["id"]
    assert client.post(f"/api/kb/documents/{lib_id_1}/grants", json={"institute_id": "inst_test_institute"}).status_code == 200

    r_rep = client.post(
        "/api/kb/documents",
        data={
            "title": "Gauss Law Library v2",
            "doc_type": "TEXTBOOK",
            "subject": "Physics",
            "visibility": "LIBRARY",
            "grant_institute_id": "inst_cbse",
            "replace_existing": "true",
        },
        files={"file": ("gauss_v2.txt", lib_txt, "text/plain")},
    )
    assert r_rep.status_code == 202, r_rep.text
    lib_id_2 = r_rep.json()["id"]
    assert lib_id_2 != lib_id_1
    assert set(r_rep.json()["granted_institute_ids"]) == {
        "inst_e1eeda3473c3",
        "inst_test_institute",
        "inst_cbse",
    }

    # 4. download?format=json returns direct=False locally and sanitized Content-Disposition
    r_local_meta = client.get(f"/api/kb/documents/{lib_id_2}/download?format=json")
    assert r_local_meta.status_code == 200
    assert r_local_meta.json()["direct"] is False
    assert r_local_meta.json()["url"] is None

    # Mock R2 presigned URL -> ?format=json returns direct=True without 307 redirect
    monkeypatch.setattr(
        env["storage"],
        "generate_presigned_download_url",
        lambda *_a, **_kw: "https://r2.example.invalid/signed-kb-file",
    )
    r_r2_meta = client.get(f"/api/kb/documents/{lib_id_2}/download?format=json")
    assert r_r2_meta.status_code == 200
    assert r_r2_meta.json() == {
        "url": "https://r2.example.invalid/signed-kb-file",
        "direct": True,
        "file_name": "gauss_v2.txt",
    }

    # Restore local download check with unsafe quotes/newlines in file_name
    monkeypatch.setattr(
        env["storage"],
        "generate_presigned_download_url",
        lambda *_a, **_kw: "/api/v1/storage/download?key=x",
    )
    with env["factory"]() as s:
        row = s.scalar(select(KbDocument).where(KbDocument.id == lib_id_2))
        row.file_name = 'evil"\r\nX-Injected:1.txt'
        s.commit()
    r_dl = client.get(f"/api/kb/documents/{lib_id_2}/download")
    assert r_dl.status_code == 200
    disp = r_dl.headers.get("content-disposition", "")
    assert "\r" not in disp and "\n" not in disp
    assert disp == 'attachment; filename="evil_X-Injected:1.txt"'

    # 5. reembed rejects 409 when PROCESSING, and startup cleanup marks fresh PROCESSING as FAILED
    with env["factory"]() as s:
        row = s.scalar(select(KbDocument).where(KbDocument.id == lib_id_2))
        row.status = "PROCESSING"
        s.commit()
    assert client.post(f"/api/kb/documents/{lib_id_2}/reembed").status_code == 409
    assert kbi.fail_stale_processing_kb_documents(stale_only=False) == 1
    with env["factory"]() as s:
        row = s.scalar(select(KbDocument).where(KbDocument.id == lib_id_2))
        assert row.status == "FAILED"

    # 6. search-preview returns 503 when embed_query raises
    def _boom(_q):
        raise RuntimeError("key pool exhausted")

    monkeypatch.setattr(kb_router, "embed_query", _boom)
    assert client.post("/api/kb/search-preview", json={"query": "Gauss law", "institute_id": "inst_cbse"}).status_code == 503

    # 7. Invalid branch_id rejected with 404; valid branch KB doc deleted cleanly on delete_branch
    br_txt = (
        "Branch-private mechanics revision notes covering Newton second law and friction examples."
    ).encode("utf-8")
    assert client.post(
        "/api/kb/documents",
        data={
            "title": "Bad Branch Doc",
            "doc_type": "NOTES",
            "visibility": "INSTITUTE",
            "institute_id": "inst_cbse",
            "branch_id": "br_does_not_exist",
        },
        files={"file": ("bad_br.txt", br_txt, "text/plain")},
    ).status_code == 404

    r_br = client.post(
        "/api/kb/documents",
        data={
            "title": "CBSE Main Branch Notes",
            "doc_type": "NOTES",
            "visibility": "INSTITUTE",
            "institute_id": "inst_cbse",
            "branch_id": "br_cbse1",
        },
        files={"file": ("br_notes.txt", br_txt, "text/plain")},
    )
    assert r_br.status_code == 202, r_br.text
    br_doc_id = r_br.json()["id"]
    with env["factory"]() as s:
        br_key = s.scalar(select(KbDocument.storage_key).where(KbDocument.id == br_doc_id))
        assert br_key and env["storage"].file_exists(br_key)

    r_del_br = client.delete("/api/tenancy/branches/br_cbse1?permanent=true")
    assert r_del_br.status_code == 200, r_del_br.text
    assert not env["storage"].file_exists(br_key)
    with env["factory"]() as s:
        assert s.scalar(select(KbDocument).where(KbDocument.id == br_doc_id)) is None
        assert s.scalars(select(KbChunk).where(KbChunk.document_id == br_doc_id)).all() == []
