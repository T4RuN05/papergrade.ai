"""Regression tests for criterion evidence grounding.

A PASS/PARTIAL verdict is only paid as a full PASS when its QUOTE can be located
in the OCR transcript. Two failure modes matter:

1. Model quotes join several fragments with an ASCII ellipsis ("..."), or elide
   the middle of an equation (``n1 = 2n`` for ``n1 = v/l = 2n``). Both must still
   ground, otherwise a correct criterion silently collapses to 0 marks.
2. A quote that genuinely cannot be located must NOT be silently zeroed. The
   model's marks are kept, the stored evidence is prefixed ``UNVERIFIED:`` and
   the answer is flagged for teacher review, so the card can never render
   ``PASS`` next to ``0``.
"""
from backend.app.services.grading_service import (
    UNVERIFIED_EVIDENCE_PREFIX,
    _enforce_evidence_grounding_and_verdict,
    _evaluate_criterion,
)

TRANSCRIPT = (
    "B0 = \\mu0 n I ---> I\n"
    "The intensity of magnetic field H = nI ---> II\n"
    "B0 = \\mu0 H ---> III\n"
    "B = B0 + Bm\n"
    "B = \\mu0 (H+M)"
)

# Student writes "n1 = v/l = 2n"; the model cites the conclusion "n1 = 2n".
ELIDED_TRANSCRIPT = (
    "v = sqrt(T/m). we know that v = n lambda. for fundamental l = lambda/2 -> lambda = 2l. "
    "from (1), (2) & (3) n = 1/2l sqrt(T/m). for 1st overtone l = lambda. n1 = v/l = 2n. "
    "for 2nd overtone l = 3lambda/2 -> lambda = 2l/3. n2 = 3/2l sqrt(T/m) = 3n."
)


def _score(evidence: str, max_marks: float = 1.0, transcript: str = TRANSCRIPT) -> float:
    return _enforce_evidence_grounding_and_verdict(
        awarded_marks=max_marks,
        max_marks=max_marks,
        evidence=evidence,
        extracted_student_answer=transcript,
        grading_rationale="",
    )


def _evaluate(evidence: str, max_marks: float = 1.0, awarded: float = None, transcript: str = TRANSCRIPT):
    return _evaluate_criterion(
        awarded_marks=max_marks if awarded is None else awarded,
        max_marks=max_marks,
        evidence=evidence,
        extracted_student_answer=transcript,
        grading_rationale="",
    )


def test_ascii_ellipsis_separated_quote_grounds():
    assert _score('PASS | QUOTE: "B0 = \\mu0 n I ... H = n I ... B0 = \\mu0 H"') == 1.0


def test_comma_and_newline_separated_quotes_ground():
    assert _score('PASS | QUOTE: "B0 = \\mu0 n I, H = n I"') == 1.0
    assert _score('PASS | QUOTE: "B0 = \\mu0 n I\nH = n I"') == 1.0


def test_elided_equation_quote_grounds_via_token_subsequence():
    assert _score('PASS | QUOTE: "n1 = 2n"', transcript=ELIDED_TRANSCRIPT) == 1.0
    assert _score('PASS | QUOTE: "n2 = 3n"', transcript=ELIDED_TRANSCRIPT) == 1.0


def test_unlocatable_quote_keeps_model_marks_and_flags_review():
    marks, evidence, needs_review = _evaluate(
        'PASS | QUOTE: "totally different working here"', max_marks=1.0, awarded=0.5
    )
    assert marks == 0.5
    assert needs_review is True
    assert evidence.startswith(UNVERIFIED_EVIDENCE_PREFIX)
    # The model's own verdict is preserved after the prefix, so a teacher can judge it.
    assert 'PASS | QUOTE: "totally different working here"' in evidence


def test_empty_quote_is_unverified_not_zero():
    marks, evidence, needs_review = _evaluate("PASS | QUOTE: ", max_marks=1.0, awarded=1.0)
    assert (marks, needs_review) == (1.0, True)
    assert evidence.startswith(UNVERIFIED_EVIDENCE_PREFIX)


def test_fail_verdict_scores_zero_without_review():
    assert _score('FAIL: no derivation | QUOTE: "B0 = \\mu0 n I"') == 0.0
    marks, evidence, needs_review = _evaluate('FAIL: no derivation | QUOTE: "B0 = \\mu0 n I"')
    assert (marks, needs_review) == (0.0, False)
    assert not evidence.startswith(UNVERIFIED_EVIDENCE_PREFIX)


def test_grounded_pass_still_pays_full_marks():
    marks, evidence, needs_review = _evaluate('PASS | QUOTE: "B0 = \\mu0 n I"', awarded=0.5)
    assert (marks, needs_review) == (1.0, False)
    assert evidence == 'PASS | QUOTE: "B0 = \\mu0 n I"'


def test_unverified_partial_keeps_model_marks_and_flags_review():
    marks, _evidence, needs_review = _evaluate(
        'PARTIAL: sign error | QUOTE: "unrelated sentence entirely"', max_marks=2.0, awarded=1.5
    )
    assert (marks, needs_review) == (1.5, True)
