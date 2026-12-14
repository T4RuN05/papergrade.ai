"""Unit tests for Mark AI textbook diagram matching (kb_figures.py)."""

from unittest.mock import patch
from backend.app.chat.kb_figures import match_kb_figures


_SAMPLE_FIGS = [
    {
        "id": "physics_xi_p12_0",
        "book_title": "Physics XI",
        "subject": "Physics",
        "pdf_page": 12,
        "printed_page": 2,
        "chapter_title": "Units and Measurements",
        "fig_label": "Fig 1.1 (a)",
        "fig_num": "1.1a",
        "caption": "Plane angle dθ.",
        "r2_key": "kb-figures/physics_xi/p12_0.webp",
        "width": 384,
        "height": 112,
    },
    {
        "id": "physics_xi_p13_0",
        "book_title": "Physics XI",
        "subject": "Physics",
        "pdf_page": 13,
        "printed_page": 3,
        "chapter_title": "Units and Measurements",
        "fig_label": "Fig 1.2",
        "fig_num": "1.2",
        "caption": "Parallax method for determining distance of a star.",
        "r2_key": "kb-figures/physics_xi/p13_0.webp",
        "width": 320,
        "height": 260,
    },
]


def _fake_index():
    by_bp = {
        ("physics xi", 12): [_SAMPLE_FIGS[0]],
        ("physics xi", 13): [_SAMPLE_FIGS[1]],
    }
    by_id = {f["id"]: f for f in _SAMPLE_FIGS}
    return _SAMPLE_FIGS, by_bp, by_id


def test_match_by_explicit_figure_mention():
    with patch("backend.app.chat.kb_figures._load_figures_index", side_effect=_fake_index), patch(
        "backend.app.chat.kb_figures.resolve_figure_image_url",
        return_value="https://r2.example.com/p13_0.webp",
    ):
        cards = match_kb_figures(
            "Explain parallax method",
            [
                {
                    "doc_type": "TEXTBOOK",
                    "book_title": "Physics XI",
                    "page_number": 13,
                    "content": "As shown in Fig. 1.2, we can determine the distance of a star.",
                }
            ],
        )
    assert len(cards) == 1
    assert cards[0]["type"] == "textbook_figure_card"
    assert cards[0]["data"]["fig_label"] == "Fig 1.2"
    assert cards[0]["data"]["image_url"] == "https://r2.example.com/p13_0.webp"


def test_match_by_page_and_caption_overlap_ignores_non_textbook():
    with patch("backend.app.chat.kb_figures._load_figures_index", side_effect=_fake_index), patch(
        "backend.app.chat.kb_figures.resolve_figure_image_url",
        return_value="https://r2.example.com/p12_0.webp",
    ):
        cards = match_kb_figures(
            "What is plane angle?",
            [
                {
                    "doc_type": "MANUAL",
                    "book_title": "Physics XI",
                    "page_number": 12,
                    "content": "Manual doc should be ignored",
                },
                {
                    "doc_type": "TEXTBOOK",
                    "book_title": "Physics XI",
                    "page_number": 12,
                    "content": "Supplementary unit radian measures plane angle.",
                },
            ],
        )
    assert len(cards) == 1
    assert cards[0]["data"]["figure_id"] == "physics_xi_p12_0"
