"""Aggressive regression tests for Mark AI KB figure matching, mid-page recovery, and follow-up RAG context.

Replays Aarav Mehta's exact 3-turn session (`Electric Current Through Conductors`) plus
multi-tenant isolation, mid-page boundary recovery, subject disambiguation, and end-to-end
`ChatOrchestrator.ask()` / `_ask_stream_impl()` persistence.
"""

from contextlib import contextmanager
import json
from types import SimpleNamespace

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
    Student,
    User,
)
from backend.app.services import institute_settings_service as iss


def _unit_vec(idx: int = 0) -> list[float]:
    v = [0.0] * 768
    v[idx % 768] = 1.0
    return v


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_file = tmp_path / "kb_figures_pipeline.db"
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
                Institute(id="inst_cbse", name="CBSE No HSC", code="CBSE", created_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                Branch(id="br_hsc", institute_id="inst_hsc", name="HSC Main", code="HM", city="Mumbai", created_at=now),
                Branch(id="br_cbse", institute_id="inst_cbse", name="CBSE Main", code="CM", city="Delhi", created_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                Batch(id="bat_hsc", branch_id="br_hsc", name="12th Sci", academic_year="2026", created_at=now, updated_at=now),
                Batch(id="bat_cbse", branch_id="br_cbse", name="12th CBSE", academic_year="2026", created_at=now, updated_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                User(id="usr_hsc", email="hsc@test.local", full_name="Aarav Test", role="STUDENT", institute_id="inst_hsc", branch_id="br_hsc", password_hash="x", is_active=1, token_version=1, created_at=now),
                User(id="usr_cbse", email="cbse@test.local", full_name="CBSE Student", role="STUDENT", institute_id="inst_cbse", branch_id="br_cbse", password_hash="x", is_active=1, token_version=1, created_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                Student(id="stu_hsc", user_id="usr_hsc", batch_id="bat_hsc", student_id_num="200001", full_name="Aarav Test", roll_number="HM-001", created_at=now),
                Student(id="stu_cbse", user_id="usr_cbse", batch_id="bat_cbse", student_id_num="200002", full_name="CBSE Student", roll_number="CM-001", created_at=now),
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
                    created_at=now,
                ),
            ]
        )
        s.flush()
        s.add_all(
            [
                KbDocumentInstitute(
                    document_id="kbd_phy11",
                    institute_id="inst_hsc",
                    is_student_visible=1,
                    created_at=now,
                ),
                KbChunk(
                    id="kbc_0",
                    document_id="kbd_phy11",
                    institute_id=None,
                    chunk_index=0,
                    content="Plain intro with no page tag at all.",
                    embedding=_unit_vec(1),
                    created_at=now,
                ),
                KbChunk(
                    id="kbc_1",
                    document_id="kbd_phy11",
                    institute_id=None,
                    chunk_index=1,
                    content="[Page 217] Drift of electrons. [Page 218] Electric Current Through Conductors Fig 11.2 Free electrons in random motion.",
                    embedding=_unit_vec(2),
                    created_at=now,
                ),
                KbChunk(
                    id="kbc_2",
                    document_id="kbd_phy11",
                    institute_id=None,
                    chunk_index=2,
                    content="Electric Current Through Conductors continued formulas drift velocity current density Ohm law.",
                    embedding=_unit_vec(0),
                    created_at=now,
                ),
                KbChunk(
                    id="kbc_3",
                    document_id="kbd_phy11",
                    institute_id=None,
                    chunk_index=3,
                    content="Further derivation without any page tag three chunks after page 218.",
                    embedding=_unit_vec(3),
                    created_at=now,
                ),
            ]
        )
        s.commit()

    iss.invalidate_institute_settings_cache()
    yield {"factory": factory}
    iss.invalidate_institute_settings_cache()
    engine.dispose()


def test_mid_page_number_recovery_and_edge_cases(env):
    with env["factory"]() as s:
        # Mid-page chunk (idx=2) has NO [Page N]; preceding chunk (idx=1) ends on [Page 218]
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

        # `_dedup_kb_sources` now yields a clickable PDF citation chip
        sources = orchestrator._dedup_kb_sources(hits, role="STUDENT")
        assert sources[0]["page_number"] == 218
        assert sources[0]["can_open_pdf"] is True

        # Chunk idx=3 (multi-chunk gap after idx=1) also recovers 218
        hits_gap = vector_store.search_kb(s, "inst_hsc", _unit_vec(3), top_k=2, query="")
        assert hits_gap[0]["page_number"] == 218

        # Chunk idx=0 with no page tag stays None cleanly
        hits_zero = vector_store.search_kb(s, "inst_hsc", _unit_vec(1), top_k=2, query="")
        assert hits_zero[0]["page_number"] is None


def test_aarav_mehta_three_turn_replay_returns_chapter_11_diagrams(env):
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

    # Turn 2 with ZERO KB hits still returns 3 valid distinct Physics XI Ch 11 diagrams
    cards_t2 = kb_figures.match_kb_figures(
        rag_q2,
        [],
        max_figures=2,
        allow_hsc_chapter_fallback=True,
    )
    assert len(cards_t2) == 3
    for c in cards_t2:
        assert c["type"] == "textbook_figure_card"
        assert c["data"]["book_title"] == "Physics XI"
        assert "Electric Current Through Conductors" in (c["data"]["chapter_title"] or "")
        assert c["data"]["image_url"].startswith("https://r2.example.invalid/")

    # Turn 3 anchors past Turn 2 ("Important diagrams from this chapter") back to Turn 1's topic
    prior_after_t2 = prior_after_t1 + [
        {"role": "user", "text": turn2_q},
        {"role": "model", "text": "Here are diagrams from **Electric Current Through Conductors**."},
    ]
    rag_q3 = orchestrator._build_effective_rag_query(turn3_q, prior_after_t2)
    assert "Electric Current Through Conductors" in rag_q3
    want_diag_t3 = orchestrator._followup_has_diagram_intent(turn3_q, prior_after_t2)
    assert want_diag_t3 is True

    cards_t3 = kb_figures.match_kb_figures(
        rag_q3,
        [],
        max_figures=2,
        allow_hsc_chapter_fallback=True,
        explicit_diagram=want_diag_t3,
    )
    assert len(cards_t3) == 3
    assert all(c["data"]["book_title"] == "Physics XI" for c in cards_t3)


def test_multi_tenant_isolation_and_subject_guards():
    # Institute WITHOUT HSC library grant gets ZERO diagrams even on explicit chapter diagram query
    assert kb_figures.match_kb_figures(
        "Important diagrams from Electric Current Through Conductors (Physics)",
        [],
        allow_hsc_chapter_fallback=False,
    ) == []

    # Private INSTITUTE textbook titled "Physics XI" never triggers HSC R2 figures
    assert kb_figures.match_kb_figures(
        "Important diagrams from Electric Current Through Conductors (Physics)",
        [
            {
                "doc_type": "TEXTBOOK",
                "visibility": "INSTITUTE",
                "title": "Physics XI",
                "page_number": 218,
                "content": "Fig 11.2 free electrons",
                "score": 0.99,
            }
        ],
        allow_hsc_chapter_fallback=False,
    ) == []

    # Non-diagram question with empty KB hits does NOT spam figure cards
    assert kb_figures.match_kb_figures(
        "What is the formula for drift velocity in Electric Current Through Conductors?",
        [],
        allow_hsc_chapter_fallback=True,
    ) == []

    # Chemistry chapter diagram request returns Chemistry XII only (never Physics/Biology)
    chem_cards = kb_figures.match_kb_figures(
        "Show diagrams from Electrochemistry Chemistry",
        [],
        allow_hsc_chapter_fallback=True,
    )
    assert len(chem_cards) >= 1
    assert all(c["data"]["subject"] == "Chemistry" for c in chem_cards)
    assert all("Electrochemistry" in (c["data"]["chapter_title"] or "") for c in chem_cards)


def test_orchestrator_ask_persists_figures_on_followup_turn(env, monkeypatch):
    # Pre-seed Turn 1 in a session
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

    # Stub embed & Gemini LLM calls so test is 100% deterministic and offline
    captured_embed_queries: list[str] = []

    def _fake_embed(q: str):
        captured_embed_queries.append(q)
        return _unit_vec(99)  # intentionally orthogonal -> 0 KB hits

    class _FakeFuture:
        def __init__(self, val):
            self._val = val

        def result(self, timeout=None):
            return self._val

    monkeypatch.setattr(orchestrator, "_start_embed", lambda q: _FakeFuture(_fake_embed(q)))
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
        current_user={"sub": "usr_hsc", "role": "STUDENT", "institute_id": "inst_hsc", "branch_id": "br_hsc"},
        query="Important diagrams from this chapter",
        session_id="chs_aarav_replay",
    )

    # Follow-up embedding carried the active chapter topic
    assert captured_embed_queries
    assert "Electric Current Through Conductors" in captured_embed_queries[0]

    # Response AND persisted ChatMessage.artifacts_json contain 3 Physics XI figure cards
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
