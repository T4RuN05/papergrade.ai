"""Unit tests for Mark AI DB-backed diagram matching (kb_figures.py)."""

from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.chat.kb_figures import get_kb_figure_by_id, match_kb_figures
from backend.app.db.base import Base, get_iso_now
from backend.app.db.models import Institute, KbDocument, KbDocumentInstitute, KbFigure


@pytest.fixture
def fig_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    now = get_iso_now()
    with factory() as s:
        s.add(Institute(id="inst_1", name="Test Inst", code="TI", created_at=now))
        s.flush()
        s.add(
            KbDocument(
                id="kbd_phy11",
                institute_id=None,
                title="Physics XI",
                doc_type="TEXTBOOK",
                subject="Physics",
                visibility="LIBRARY",
                status="READY",
                enable_embeddings=1,
                chunk_count=2,
                figure_count=2,
                created_at=now,
            )
        )
        s.flush()
        s.add(
            KbDocumentInstitute(
                document_id="kbd_phy11",
                institute_id="inst_1",
                is_student_visible=1,
                created_at=now,
            )
        )
        s.add_all(
            [
                KbFigure(
                    id="physics_xi_p12_0",
                    document_id="kbd_phy11",
                    institute_id=None,
                    pdf_page=12,
                    printed_page=2,
                    chapter_title="Units and Measurements",
                    fig_label="Fig 1.1 (a)",
                    fig_num="1.1a",
                    caption="Plane angle dθ.",
                    r2_key="kb-figures/physics_xi/p12_0.webp",
                    width=384,
                    height=112,
                    is_valid_diagram=1,
                    created_at=now,
                ),
                KbFigure(
                    id="physics_xi_p13_0",
                    document_id="kbd_phy11",
                    institute_id=None,
                    pdf_page=13,
                    printed_page=3,
                    chapter_title="Units and Measurements",
                    fig_label="Fig 1.2",
                    fig_num="1.2",
                    caption="Parallax method for determining distance of a star.",
                    r2_key="kb-figures/physics_xi/p13_0.webp",
                    width=320,
                    height=260,
                    is_valid_diagram=1,
                    created_at=now,
                ),
            ]
        )
        s.commit()
    yield factory
    engine.dispose()


def test_match_by_explicit_figure_mention(fig_db):
    with fig_db() as s, patch(
        "backend.app.chat.kb_figures.resolve_figure_image_url",
        return_value="https://r2.example.com/p13_0.webp",
    ):
        cards = match_kb_figures(
            s,
            "Explain parallax method",
            [
                {
                    "document_id": "kbd_phy11",
                    "doc_type": "TEXTBOOK",
                    "book_title": "Physics XI",
                    "page_number": 13,
                    "content": "As shown in Fig. 1.2, we can determine the distance of a star.",
                }
            ],
            institute_id="inst_1",
            role="STUDENT",
        )
    assert len(cards) == 1
    assert cards[0]["type"] == "textbook_figure_card"
    assert cards[0]["data"]["fig_label"] == "Fig 1.2"
    assert cards[0]["data"]["image_url"] == "https://r2.example.com/p13_0.webp"


def test_match_by_page_and_caption_overlap_ignores_inaccessible_doc(fig_db):
    with fig_db() as s, patch(
        "backend.app.chat.kb_figures.resolve_figure_image_url",
        return_value="https://r2.example.com/p12_0.webp",
    ):
        cards = match_kb_figures(
            s,
            "What is plane angle?",
            [
                {
                    "document_id": "kbd_other_tenant",
                    "doc_type": "TEXTBOOK",
                    "book_title": "Other Book",
                    "page_number": 12,
                    "content": "Other tenant doc should be ignored",
                },
                {
                    "document_id": "kbd_phy11",
                    "doc_type": "TEXTBOOK",
                    "book_title": "Physics XI",
                    "page_number": 12,
                    "content": "Supplementary unit radian measures plane angle.",
                },
            ],
            institute_id="inst_1",
            role="STUDENT",
        )
        assert get_kb_figure_by_id(s, "physics_xi_p12_0") is not None
        assert get_kb_figure_by_id(s, "does_not_exist") is None
    assert len(cards) == 1
    assert cards[0]["data"]["figure_id"] == "physics_xi_p12_0"
