"""Comprehensive tests for Option 2: Generic Multi-Tenant DB-Backed `kb_figures`.

Covers:
- Mid-page number recovery + citation chip generation
- Aarav Mehta 3-turn replay (DB-backed, zero static JSON reads)
- Strict 3-tier multi-tenant isolation (HSC vs CBSE vs no-grant vs private PDFs)
- Branch-scoped INSTITUTE PDF figure isolation
- Synthetic in-memory PyMuPDF PDF extraction (TOC bookmark chapters + vector diagram crop)
- Ingestion pipeline persisting `kb_figures` + `figure_count` & delete cleanup hooks
- Idempotent `seed_kb_figures_from_json` seeding
- End-to-end `ChatOrchestrator.ask()` persistence
"""

from contextlib import contextmanager
import json
from types import SimpleNamespace

import fitz
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from backend.app.chat import kb_figures, orchestrator, vector_store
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
    KbFigure,
    Student,
    User,
)
from backend.app.services import institute_settings_service as iss
from backend.app.services import kb_ingestion_service
from backend.app.services.kb_figures_extractor import (
    build_kb_figure_prefix,
    extract_pdf_figures,
)
from backend.scripts.seed_kb_figures_from_json import seed_kb_figures


def _unit_vec(idx: int = 0) -> list[float]:
    v = [0.0] * 768
    v[idx % 768] = 1.0
    return v


def _build_synthetic_pdf_bytes() -> bytes:
    """Create a tiny in-memory PDF with a TOC bookmark, vector diagram, and Fig 1.1 caption."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    # Draw a simple circuit-like vector diagram (rectangle + circle + line)
    page.draw_rect(fitz.Rect(100, 120, 260, 220), color=(0, 0, 0), width=2)
    page.draw_circle(fitz.Point(180, 170), 25, color=(0, 0, 1), width=2)
    page.draw_line(fitz.Point(100, 170), fitz.Point(260, 170), color=(1, 0, 0), width=1.5)
    page.insert_text((100, 240), "Fig 1.1: Simple series test circuit diagram", fontsize=11)
    page.insert_text(
        (100, 300),
        "This PDF explains Ohm's law, voltage drop, and series resistance with enough text for chunking.",
        fontsize=11,
    )
    doc.set_toc([[1, "Current Electricity", 1]])
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_file = tmp_path / "kb_figures_db.db"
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

    monkeypatch.setattr("backend.app.db.session.get_session", fake_get_session)
    monkeypatch.setattr(kb_ingestion_service, "get_session", fake_get_session)
    monkeypatch.setattr(orchestrator, "get_chat_session", fake_get_session)
    monkeypatch.setattr(iss, "get_session", fake_get_session)
    monkeypatch.setattr(
        kb_figures,
        "resolve_figure_image_url",
        lambda fig: f"https://r2.example.invalid/{fig['r2_key']}",
    )

    now = get_iso_now()
    with factory() as s:
        s.add_all(
            [
                Institute(id="inst_hsc", name="HSC Test Inst", code="HSCT", created_at=now),
                Institute(id="inst_cbse", name="CBSE Test Inst", code="CBSE", created_at=now),
                Institute(id="inst_none", name="No Grant Inst", code="NONE", created_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                Branch(id="br_hsc_1", institute_id="inst_hsc", name="HSC Branch 1", code="H1", city="Mumbai", created_at=now),
                Branch(id="br_hsc_2", institute_id="inst_hsc", name="HSC Branch 2", code="H2", city="Mumbai", created_at=now),
                Branch(id="br_cbse", institute_id="inst_cbse", name="CBSE Main", code="CM", city="Delhi", created_at=now),
                Branch(id="br_none", institute_id="inst_none", name="None Main", code="NM", city="Pune", created_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                Batch(id="bat_hsc", branch_id="br_hsc_1", name="12th Sci", academic_year="2026", created_at=now, updated_at=now),
                Batch(id="bat_cbse", branch_id="br_cbse", name="12th CBSE", academic_year="2026", created_at=now, updated_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                User(id="usr_hsc", email="hsc@test.local", full_name="Aarav Test", role="STUDENT", institute_id="inst_hsc", branch_id="br_hsc_1", password_hash="x", is_active=1, token_version=1, created_at=now),
                User(id="usr_cbse", email="cbse@test.local", full_name="CBSE Student", role="STUDENT", institute_id="inst_cbse", branch_id="br_cbse", password_hash="x", is_active=1, token_version=1, created_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                Student(id="stu_hsc", user_id="usr_hsc", batch_id="bat_hsc", student_id_num="200001", full_name="Aarav Test", roll_number="HM-001", created_at=now),
                Student(id="stu_cbse", user_id="usr_cbse", batch_id="bat_cbse", student_id_num="200002", full_name="CBSE Student", roll_number="CM-001", created_at=now),
                # Shared LIBRARY HSC Physics XI (granted ONLY to inst_hsc)
                KbDocument(
                    id="kbd_phy11",
                    institute_id=None,
                    title="Physics XI",
                    doc_type="TEXTBOOK",
                    subject="Physics",
                    visibility="LIBRARY",
                    status="READY",
                    enable_embeddings=1,
                    storage_key="kb/library/kbd_phy11/source.pdf",
                    file_name="Physics XI.pdf",
                    page_count=268,
                    chunk_count=4,
                    figure_count=3,
                    created_at=now,
                ),
                # Shared LIBRARY CBSE NCERT Physics (granted ONLY to inst_cbse)
                KbDocument(
                    id="kbd_ncert",
                    institute_id=None,
                    title="NCERT Physics XII",
                    doc_type="TEXTBOOK",
                    subject="Physics",
                    visibility="LIBRARY",
                    status="READY",
                    enable_embeddings=1,
                    storage_key="kb/library/kbd_ncert/source.pdf",
                    file_name="NCERT Physics XII.pdf",
                    page_count=250,
                    chunk_count=1,
                    figure_count=1,
                    created_at=now,
                ),
                # Branch-scoped private INSTITUTE notes PDF (br_hsc_1 only)
                KbDocument(
                    id="kbd_priv_b1",
                    institute_id="inst_hsc",
                    branch_id="br_hsc_1",
                    title="Branch 1 Optics Notes",
                    doc_type="NOTES",
                    subject="Physics",
                    visibility="INSTITUTE",
                    status="READY",
                    enable_embeddings=1,
                    storage_key="kb/inst_hsc/kbd_priv_b1/source.pdf",
                    file_name="optics.pdf",
                    page_count=12,
                    chunk_count=1,
                    figure_count=1,
                    created_at=now,
                ),
            ]
        )
        s.flush()
        s.add_all(
            [
                KbDocumentInstitute(document_id="kbd_phy11", institute_id="inst_hsc", is_student_visible=1, created_at=now),
                KbDocumentInstitute(document_id="kbd_ncert", institute_id="inst_cbse", is_student_visible=1, created_at=now),
                KbChunk(id="kbc_0", document_id="kbd_phy11", institute_id=None, chunk_index=0, content="Plain intro with no page tag at all.", embedding=_unit_vec(1), created_at=now),
                KbChunk(id="kbc_1", document_id="kbd_phy11", institute_id=None, chunk_index=1, content="[Page 217] Drift of electrons. [Page 218] Electric Current Through Conductors Fig 11.2 Free electrons in random motion.", embedding=_unit_vec(2), created_at=now),
                KbChunk(id="kbc_2", document_id="kbd_phy11", institute_id=None, chunk_index=2, content="Electric Current Through Conductors continued formulas drift velocity current density Ohm law.", embedding=_unit_vec(0), created_at=now),
                KbChunk(id="kbc_3", document_id="kbd_phy11", institute_id=None, chunk_index=3, content="Further derivation without any page tag three chunks after page 218.", embedding=_unit_vec(3), created_at=now),
                # HSC figures in DB
                KbFigure(id="kbf_hsc_11_1", document_id="kbd_phy11", institute_id=None, pdf_page=217, printed_page=207, chapter_title="Electric Current Through Conductors", fig_label="Fig 11.1", fig_num="11.1", caption="Current carrying wire", r2_key="kb-figures/physics_xi/p217_0.webp", width=300, height=200, is_valid_diagram=1, created_at=now),
                KbFigure(id="kbf_hsc_11_2", document_id="kbd_phy11", institute_id=None, pdf_page=218, printed_page=208, chapter_title="Electric Current Through Conductors", fig_label="Fig 11.2", fig_num="11.2", caption="Free electrons in random motion", r2_key="kb-figures/physics_xi/p218_0.webp", width=320, height=210, is_valid_diagram=1, created_at=now),
                KbFigure(id="kbf_hsc_11_3", document_id="kbd_phy11", institute_id=None, pdf_page=219, printed_page=209, chapter_title="Electric Current Through Conductors", fig_label="Fig 11.3", fig_num="11.3", caption="Drift velocity of electrons", r2_key="kb-figures/physics_xi/p219_0.webp", width=310, height=190, is_valid_diagram=1, created_at=now),
                # CBSE figure in DB
                KbFigure(id="kbf_ncert_1", document_id="kbd_ncert", institute_id=None, pdf_page=55, printed_page=55, chapter_title="Ray Optics", fig_label="Fig 9.1", fig_num="9.1", caption="Reflection from concave mirror", r2_key="kb/library/kbd_ncert/figures/p55_0.webp", width=400, height=240, is_valid_diagram=1, created_at=now),
                # Private Branch-1 NOTES figure in DB
                KbFigure(id="kbf_priv_1", document_id="kbd_priv_b1", institute_id="inst_hsc", pdf_page=4, printed_page=None, chapter_title="Optics", fig_label="Fig 2.1", fig_num="2.1", caption="Prism dispersion spectrum", r2_key="kb/inst_hsc/kbd_priv_b1/figures/p4_0.webp", width=360, height=220, is_valid_diagram=1, created_at=now),
            ]
        )
        s.commit()

    iss.invalidate_institute_settings_cache()
    yield {"factory": factory}
    iss.invalidate_institute_settings_cache()
    engine.dispose()


def test_mid_page_number_recovery_and_edge_cases(env):
    with env["factory"]() as s:
        hits = vector_store.search_kb(
            s,
            "inst_hsc",
            _unit_vec(0),
            top_k=2,
            query="Electric Current Through Conductors formulas",
        )
        assert len(hits) == 1
        assert hits[0]["title"] == "Physics XI"
        assert hits[0]["page_number"] == 218
        assert hits[0]["is_student_visible"] is True

        sources = orchestrator._dedup_kb_sources(hits, role="STUDENT")
        assert sources[0]["page_number"] == 218
        assert sources[0]["can_open_pdf"] is True

        hits_gap = vector_store.search_kb(s, "inst_hsc", _unit_vec(3), top_k=2, query="")
        assert hits_gap[0]["page_number"] == 218

        hits_zero = vector_store.search_kb(s, "inst_hsc", _unit_vec(1), top_k=2, query="")
        assert hits_zero[0]["page_number"] is None


def test_aarav_mehta_three_turn_replay_uses_db_figures(env):
    turn1_q = "Explain key formulas and board-exam concepts from Electric Current Through Conductors (Physics)"
    turn1_a = "Here are key concepts from **Electric Current Through Conductors** (**Physics XI**, pp. 207-220)."
    turn2_q = "Important diagrams from this chapter"
    turn3_q = "Show me each one from textbook"

    prior_after_t1 = [
        {"role": "user", "text": turn1_q},
        {"role": "model", "text": turn1_a},
    ]
    rag_q2 = orchestrator._build_effective_rag_query(turn2_q, prior_after_t1)
    assert "Electric Current Through Conductors" in rag_q2

    with env["factory"]() as s:
        cards_t2 = kb_figures.match_kb_figures(
            s,
            rag_q2,
            [],
            institute_id="inst_hsc",
            branch_id="br_hsc_1",
            role="STUDENT",
            max_figures=2,
        )
        assert len(cards_t2) == 3
        assert all(c["data"]["book_title"] == "Physics XI" for c in cards_t2)

        prior_after_t2 = prior_after_t1 + [
            {"role": "user", "text": turn2_q},
            {"role": "model", "text": "Here are diagrams."},
        ]
        rag_q3 = orchestrator._build_effective_rag_query(turn3_q, prior_after_t2)
        want_diag_t3 = orchestrator._followup_has_diagram_intent(turn3_q, prior_after_t2)
        assert want_diag_t3 is True

        cards_t3 = kb_figures.match_kb_figures(
            s,
            rag_q3,
            [],
            institute_id="inst_hsc",
            branch_id="br_hsc_1",
            role="STUDENT",
            max_figures=2,
            explicit_diagram=want_diag_t3,
        )
        assert len(cards_t3) == 3


def test_strict_multi_tenant_and_branch_isolation(env):
    with env["factory"]() as s:
        # CBSE institute asking explicitly for HSC chapter gets ZERO HSC diagrams!
        assert (
            kb_figures.match_kb_figures(
                s,
                "Important diagrams from Electric Current Through Conductors (Physics)",
                [],
                institute_id="inst_cbse",
                branch_id="br_cbse",
                role="STUDENT",
            )
            == []
        )

        # CBSE institute asking for Ray Optics gets ONLY NCERT Physics XII
        cbse_cards = kb_figures.match_kb_figures(
            s,
            "Show diagrams from Ray Optics Physics",
            [],
            institute_id="inst_cbse",
            branch_id="br_cbse",
            role="STUDENT",
        )
        assert len(cbse_cards) == 1
        assert cbse_cards[0]["data"]["book_title"] == "NCERT Physics XII"

        # Institute with zero grants gets zero figures
        assert (
            kb_figures.match_kb_figures(
                s,
                "Show diagrams from Ray Optics Physics",
                [],
                institute_id="inst_none",
                branch_id="br_none",
                role="STUDENT",
            )
            == []
        )

        # Branch 1 gets private Optics NOTES figure (Tier 2 + Tier 3 work for NOTES!)
        b1_cards = kb_figures.match_kb_figures(
            s,
            "prism dispersion diagram",
            [{"document_id": "kbd_priv_b1", "page_number": 4, "content": "Prism dispersion spectrum Fig 2.1", "score": 0.9}],
            institute_id="inst_hsc",
            branch_id="br_hsc_1",
            role="STUDENT",
        )
        assert len(b1_cards) == 1
        assert b1_cards[0]["data"]["book_title"] == "Branch 1 Optics Notes"

        # Branch 2 MUST NOT see Branch 1's private NOTES figure even if passed in kb_hits
        assert (
            kb_figures.match_kb_figures(
                s,
                "prism dispersion diagram",
                [{"document_id": "kbd_priv_b1", "page_number": 4, "content": "Prism dispersion spectrum Fig 2.1", "score": 0.9}],
                institute_id="inst_hsc",
                branch_id="br_hsc_2",
                role="STUDENT",
            )
            == []
        )

        # Non-diagram query with empty KB hits returns nothing
        assert (
            kb_figures.match_kb_figures(
                s,
                "What is the formula for drift velocity?",
                [],
                institute_id="inst_hsc",
                branch_id="br_hsc_1",
                role="STUDENT",
            )
            == []
        )


def test_generic_pdf_figure_extractor_and_ingestion(env, monkeypatch):
    pdf_bytes = _build_synthetic_pdf_bytes()
    figs = extract_pdf_figures(
        pdf_bytes,
        visibility="INSTITUTE",
        institute_id="inst_cbse",
        doc_id="kbd_syn_1",
    )
    assert len(figs) == 1
    f = figs[0]
    assert f["fig_num"] == "1.1"
    assert f["fig_label"] == "Fig 1.1"
    assert f["chapter_title"] == "Current Electricity"
    assert f["r2_key"] == "kb/inst_cbse/kbd_syn_1/figures/p1_0.webp"
    assert f["webp_bytes"][:4] == b"RIFF"  # valid WebP container

    # Verify ingestion persists KbFigure + figure_count and uploads WebP to R2
    uploaded_keys: list[str] = []
    deleted_prefixes: list[str] = []

    class _FakeStorage:
        def upload_file(self, data, key, content_type="application/octet-stream"):
            uploaded_keys.append(key)
            return key

        def delete_prefix(self, prefix):
            deleted_prefixes.append(prefix)
            return 1

    monkeypatch.setattr(kb_ingestion_service, "get_storage_service", lambda: _FakeStorage())
    monkeypatch.setattr(
        kb_ingestion_service,
        "embed_document_chunks",
        lambda texts: [_unit_vec(i) for i in range(len(texts))],
    )

    now = get_iso_now()
    with env["factory"]() as s:
        s.add(
            KbDocument(
                id="kbd_syn_1",
                institute_id="inst_cbse",
                title="CBSE Circuit Notes",
                doc_type="NOTES",
                subject="Physics",
                visibility="INSTITUTE",
                status="PROCESSING",
                enable_embeddings=1,
                storage_key="kb/inst_cbse/kbd_syn_1/source.pdf",
                file_name="circuits.pdf",
                chunk_count=0,
                figure_count=0,
                created_at=now,
            )
        )
        s.commit()

    kb_ingestion_service.ingest_kb_document_sync(
        "kbd_syn_1",
        "kb/inst_cbse/kbd_syn_1/source.pdf",
        file_bytes=pdf_bytes,
        file_name="circuits.pdf",
    )

    assert deleted_prefixes == [build_kb_figure_prefix("INSTITUTE", "inst_cbse", "kbd_syn_1")]
    assert uploaded_keys == ["kb/inst_cbse/kbd_syn_1/figures/p1_0.webp"]

    with env["factory"]() as s:
        doc = s.scalar(select(KbDocument).where(KbDocument.id == "kbd_syn_1"))
        assert doc is not None and doc.status == "READY"
        assert doc.figure_count == 1
        db_figs = s.scalars(select(KbFigure).where(KbFigure.document_id == "kbd_syn_1")).all()
        assert len(db_figs) == 1
        assert db_figs[0].chapter_title == "Current Electricity"


def test_seeder_idempotency(env, tmp_path):
    seed_file = tmp_path / "seed_figs.json"
    seed_file.write_text(
        json.dumps(
            {
                "figures": [
                    {
                        "id": "physics_xi_p12_0",
                        "book_title": "Physics XI",
                        "subject": "Physics",
                        "pdf_page": 12,
                        "printed_page": 2,
                        "chapter_title": "Units and Measurements",
                        "fig_label": "Fig 1.1 (a)",
                        "fig_num": "1.1a",
                        "caption": "Plane angle",
                        "semantic_caption": "Plane angle dtheta",
                        "keywords": ["plane angle", "radian"],
                        "r2_key": "kb-figures/physics_xi/p12_0.webp",
                        "width": 404,
                        "height": 99,
                        "is_valid_diagram": True,
                    },
                    {
                        "id": "missing_book_p1_0",
                        "book_title": "Unmatched Book",
                        "pdf_page": 1,
                        "fig_label": "Fig 1.1",
                        "fig_num": "1.1",
                        "r2_key": "kb-figures/unmatched/p1_0.webp",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    with env["factory"]() as s:
        res1 = seed_kb_figures(s, index_path=seed_file)
        assert res1["inserted"] == 1
        assert res1["updated"] == 0
        assert res1["unmatched_books"] == ["Unmatched Book"]

        res2 = seed_kb_figures(s, index_path=seed_file)
        assert res2["inserted"] == 0
        assert res2["updated"] == 1

        doc = s.scalar(select(KbDocument).where(KbDocument.id == "kbd_phy11"))
        # 3 original + 1 seeded = 4
        assert doc is not None and doc.figure_count == 4


def test_orchestrator_ask_persists_db_figures_on_followup_turn(env, monkeypatch):
    now = get_iso_now()
    with env["factory"]() as s:
        s.add(
            ChatSession(
                id="chs_aarav_replay",
                user_id="usr_hsc",
                institute_id="inst_hsc",
                role="STUDENT",
                title="Electric Current Through Conductors",
                created_at=now,
                updated_at=now,
            )
        )
        s.flush()
        s.add_all(
            [
                ChatMessage(
                    id="chm_t1_u",
                    session_id="chs_aarav_replay",
                    user_id="usr_hsc",
                    sender="USER",
                    content="Explain key formulas from Electric Current Through Conductors (Physics)",
                    created_at=now,
                ),
                ChatMessage(
                    id="chm_t1_a",
                    session_id="chs_aarav_replay",
                    user_id="usr_hsc",
                    sender="ASSISTANT",
                    content="Key formulas from **Electric Current Through Conductors** (**Physics XI**).",
                    created_at=now,
                ),
            ]
        )
        s.commit()

    captured_embed_queries: list[str] = []

    class _FakeFuture:
        def __init__(self, val):
            self._val = val

        def result(self, timeout=None):
            return self._val

    monkeypatch.setattr(
        orchestrator,
        "_start_embed",
        lambda q: (captured_embed_queries.append(q), _FakeFuture(_unit_vec(99)))[1],
    )
    monkeypatch.setattr(orchestrator, "_resolve_embed", lambda f: f.result())
    monkeypatch.setattr(orchestrator, "build_role_context", lambda *_a, **_kw: {"role": "STUDENT"})
    monkeypatch.setattr(orchestrator, "check_pre_llm_refusal", lambda *_a, **_kw: None)
    monkeypatch.setattr(orchestrator, "check_session_and_daily_limits", lambda *_a, **_kw: (True, "", False))
    monkeypatch.setattr(orchestrator, "_chat_keys_for_turn", lambda: ["fake-key"])

    class _FakeModels:
        def generate_content(self, **_kw):
            return SimpleNamespace(
                text="Here are the key diagrams from Electric Current Through Conductors.",
                candidates=[],
                function_calls=[],
                usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=10),
            )

    monkeypatch.setattr(
        orchestrator,
        "genai",
        SimpleNamespace(Client=lambda api_key=None: SimpleNamespace(models=_FakeModels())),
    )

    res = orchestrator.ChatOrchestrator.ask(
        current_user={"sub": "usr_hsc", "role": "STUDENT", "institute_id": "inst_hsc", "branch_id": "br_hsc_1"},
        query="Important diagrams from this chapter",
        session_id="chs_aarav_replay",
    )

    assert captured_embed_queries
    assert "Electric Current Through Conductors" in captured_embed_queries[0]

    fig_artifacts = [a for a in res.get("artifacts", []) if a.get("type") == "textbook_figure_card"]
    assert len(fig_artifacts) == 3
    assert all(a["data"]["book_title"] == "Physics XI" for a in fig_artifacts)

    with env["factory"]() as s:
        saved_msg = s.scalar(
            select(ChatMessage).where(ChatMessage.id == res["assistant_message_id"])
        )
        assert saved_msg is not None and saved_msg.artifacts_json
        parsed = json.loads(saved_msg.artifacts_json)
        assert len([a for a in parsed if a.get("type") == "textbook_figure_card"]) == 3
