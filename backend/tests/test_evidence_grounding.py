"""Regression tests for the criterion evidence-grounding kill-switch.

A PASS/PARTIAL verdict is only paid when its QUOTE can be found in the OCR
transcript. Model quotes frequently join several fragments with an ASCII
ellipsis ("..."), so the multi-segment splitter must treat that as a
separator; when it does not, the whole quote fails the substring test and the
criterion silently collapses to 0 marks.
"""
from backend.app.services.grading_service import _enforce_evidence_grounding_and_verdict

TRANSCRIPT = (
    "B0 = \\mu0 n I ---> I\n"
    "The intensity of magnetic field H = nI ---> II\n"
    "B0 = \\mu0 H ---> III\n"
    "B = B0 + Bm\n"
    "B = \\mu0 (H+M)"
)


def _score(evidence: str, max_marks: float = 1.0) -> float:
    return _enforce_evidence_grounding_and_verdict(
        awarded_marks=max_marks,
        max_marks=max_marks,
        evidence=evidence,
        extracted_student_answer=TRANSCRIPT,
        grading_rationale="",
    )


def test_ascii_ellipsis_separated_quote_grounds():
    assert _score('PASS | QUOTE: "B0 = \\mu0 n I ... H = n I ... B0 = \\mu0 H"') == 1.0


def test_comma_and_newline_separated_quotes_ground():
    assert _score('PASS | QUOTE: "B0 = \\mu0 n I, H = n I"') == 1.0
    assert _score('PASS | QUOTE: "B0 = \\mu0 n I\nH = n I"') == 1.0


def test_fabricated_quote_still_scores_zero():
    assert _score('PASS | QUOTE: "totally different working here"') == 0.0


def test_fail_verdict_scores_zero():
    assert _score('FAIL: no derivation | QUOTE: "B0 = \\mu0 n I"') == 0.0
