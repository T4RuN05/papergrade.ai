"""Batch 4 regression tests: trends must show the whole series, not two endpoints."""

from backend.app.chat.artifacts import _parent_trend, _student_trend
from backend.app.chat.orchestrator import _card_numbers


def _traj(values):
    return [
        {"exam_title": f"Test {index + 1}", "percentage": value}
        for index, value in enumerate(values)
    ]


def test_student_trend_flags_a_non_monotonic_series():
    card = _student_trend(_traj([68.0, 74.0, 62.0, 80.0, 70.0, 68.8]))
    assert card is not None
    caveat = (card.get("meta") or {}).get("caveat") or ""
    assert "62" in caveat and "80" in caveat
    assert "did not move in one direction" in caveat
    subtitle = card.get("subtitle") or ""
    assert "range 62%" in subtitle and "80%" in subtitle


def test_student_trend_has_no_volatility_caveat_when_monotonic():
    card = _student_trend(_traj([50.0, 55.0, 60.0, 65.0]))
    assert card is not None
    assert (card.get("meta") or {}).get("caveat") is None
    assert "range 50%" in (card.get("subtitle") or "")


def test_parent_trend_keeps_the_dip_in_the_caveat():
    ctx = {
        "analytics": {
            "trajectory": _traj([68.0, 74.0, 62.0, 80.0, 70.0, 68.8]),
        }
    }
    card = _parent_trend(ctx)
    assert card is not None
    caveat = (card.get("meta") or {}).get("caveat") or ""
    assert "62" in caveat and "80" in caveat
    assert "first and last points alone" in caveat


def test_card_numbers_describe_volatility_not_just_endpoints():
    card = {
        "type": "trend_line_chart",
        "title": "Your score trend",
        "data": {
            "y_unit": "%",
            "series": [
                {
                    "label": "You",
                    "points": [
                        {"x": f"Test {i + 1}", "y": value}
                        for i, value in enumerate([68.0, 74.0, 62.0, 80.0, 70.0, 68.8])
                    ],
                }
            ],
        },
    }
    text = _card_numbers(card)
    assert "range 62-80" in text
    assert "not a straight line" in text
    assert "describe the dip" in text
