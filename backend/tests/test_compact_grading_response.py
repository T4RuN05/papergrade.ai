import pytest

from backend.app.config import settings
from backend.app.gemini.client import GeminiGradingClient
from backend.app.schemas import (
    CompactStudentGradingResult,
    StudentGradingExtractionResult,
)


@pytest.fixture
def rubric():
    return {
        "questions": [
            {
                "question_id": "Q1",
                "subquestion_id": "a",
                "section_id": "Section A",
                "max_marks": 4.0,
                "criteria": [
                    {
                        "criterion_id": "C1",
                        "description": "Correct formula",
                        "marks": 2.0,
                    },
                    {
                        "criterion_id": "C2",
                        "description": "Correct substitution",
                        "marks": 2.0,
                    },
                ],
            }
        ]
    }


def test_compact_response_expands_to_canonical_grading_result(rubric):
    compact = CompactStudentGradingResult.model_validate(
        {
            "sn": "Student One",
            "rn": "R-101",
            "a": [
                {
                    "q": "Q1",
                    "p": 2,
                    "t": "F = ma",
                    "b": [{"p": 2, "x": 0.1, "y": 0.2, "w": 0.3, "h": 0.4}],
                    "c": [
                        {"i": "C1", "e": 'PASS | QUOTE: "F = ma"', "m": 2.0},
                        {"i": "C2", "e": "MISSING", "m": 0.0},
                    ],
                    "m": 2.0,
                    "g": "Formula is correct; substitution is missing.",
                    "u": 0.1,
                    "v": 0.2,
                    "n": True,
                    "w": "Substitution is missing.",
                    "x": False,
                }
            ],
        }
    )

    result = GeminiGradingClient._expand_compact_grading_result(
        compact,
        rubric,
        "submission-1",
    )

    assert result.submission_identifier == "submission-1"
    assert result.student_name_detected == "Student One"
    assert result.roll_number_detected == "R-101"
    answer = result.answers[0]
    assert answer.question_id == "Q1"
    assert answer.subquestion_id == "a"
    assert answer.section_id == "Section A"
    assert answer.max_marks == 4.0
    assert answer.awarded_marks == 2.0
    assert answer.extracted_student_answer == "F = ma"
    assert answer.regions[0].page_number == 2
    assert answer.criterion_scores[0].description == "Correct formula"
    assert answer.criterion_scores[0].max_marks == 2.0
    assert answer.criterion_scores[0].evidence == 'PASS | QUOTE: "F = ma"'
    assert answer.needs_review is True
    assert answer.review_reason == "Substitution is missing."


def test_compact_response_ignores_criterion_not_in_approved_rubric(rubric):
    compact = CompactStudentGradingResult.model_validate(
        {
            "a": [
                {
                    "q": "Q1",
                    "t": "F = ma",
                    "b": [],
                    "c": [{"i": "C99", "e": "MISSING", "m": 0.0}],
                    "m": 0.0,
                    "g": "No valid criterion returned.",
                    "x": True,
                }
            ]
        }
    )

    # A stray criterion id must not discard the paper: it is dropped and the
    # answer is sent to a teacher instead of raising.
    result = GeminiGradingClient._expand_compact_grading_result(
        compact,
        rubric,
        "submission-1",
    )

    answer = result.answers[0]
    assert answer.criterion_scores == []
    assert answer.needs_review is True
    assert "C99" in (answer.review_reason or "")
    assert "not in the approved rubric" in (answer.review_reason or "")


def test_compact_response_recovers_swapped_criterion_fields(rubric):
    evidence = 'FAIL: wrong sign | QUOTE: "x = -2"'
    compact = CompactStudentGradingResult.model_validate(
        {
            "a": [
                {
                    "q": "Q1",
                    "t": "x = -2",
                    "b": [],
                    "c": [{"i": evidence, "e": "C2", "m": 0.0}],
                    "m": 0.0,
                    "g": "g",
                }
            ]
        }
    )

    result = GeminiGradingClient._expand_compact_grading_result(
        compact, rubric, "submission-1"
    )

    criterion_score = result.answers[0].criterion_scores[0]
    # Swap must win over positional mapping (position 0 would otherwise be C1).
    assert criterion_score.criterion_id == "C2"
    assert criterion_score.evidence == evidence


def test_compact_response_recovers_criteria_by_position(rubric):
    compact = CompactStudentGradingResult.model_validate(
        {
            "a": [
                {
                    "q": "Q1",
                    "t": "F = ma",
                    "b": [],
                    "c": [
                        {"i": "", "e": 'PASS | QUOTE: "F = ma"', "m": 2.0},
                        {"i": "", "e": "MISSING", "m": 0.0},
                    ],
                    "m": 2.0,
                    "g": "g",
                }
            ]
        }
    )

    result = GeminiGradingClient._expand_compact_grading_result(
        compact, rubric, "submission-1"
    )

    scores = result.answers[0].criterion_scores
    assert [c.criterion_id for c in scores] == ["C1", "C2"]
    assert scores[0].evidence == 'PASS | QUOTE: "F = ma"'
    assert scores[1].evidence == "MISSING"


def test_compact_schema_uses_short_wire_keys():
    properties = CompactStudentGradingResult.model_json_schema()["properties"]

    assert set(properties) == {"sn", "rn", "a"}
    assert "answers" not in properties


@pytest.mark.parametrize(
    ("compact_output", "expected_schema"),
    [
        (False, StudentGradingExtractionResult),
        (True, CompactStudentGradingResult),
    ],
)
def test_grading_request_keeps_pdf_first_and_gates_compact_schema(
    tmp_path,
    monkeypatch,
    compact_output,
    expected_schema,
):
    monkeypatch.setattr(settings, "GEMINI_COMPACT_GRADING_OUTPUT", compact_output)
    client = object.__new__(GeminiGradingClient)
    client._clients = [object()]
    client._gcp_client = None
    client.get_active_models = lambda: ["test-model"]
    captured = {}
    client._execute_with_failover = lambda **kwargs: captured.update(kwargs) or (None, "event-1")

    pdf_path = tmp_path / "answer.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 test")
    client.grade_student_submission(
        exam_id="exam-1",
        batch_id=None,
        submission_id="submission-1",
        student_pdf_path=pdf_path,
        rubric_json={"questions": []},
        page_count=1,
    )

    assert captured["response_schema"] is expected_schema
    assert captured["contents"][0].inline_data.mime_type == "application/pdf"
    assert "approved rubric" in captured["contents"][1]
    assert (captured["response_adapter"] is not None) is compact_output
    if compact_output:
        assert "EXECUTION CHECKLIST" not in captured["contents"][1]
    else:
        assert "EXECUTION CHECKLIST" in captured["contents"][1]


def _enable_gateway(monkeypatch):
    monkeypatch.setattr(settings, "AI_GATEWAY_ENABLED", True)
    monkeypatch.setattr(settings, "AI_GATEWAY_API_KEY", "vck_test_key")
    monkeypatch.setattr(settings, "AI_GATEWAY_MODEL", "alibaba/qwen3.7-flash")


def _gateway_only_client(tmp_path):
    client = object.__new__(GeminiGradingClient)
    client._clients = [object()]
    client._gcp_client = None
    client.get_active_models = lambda: ["test-model"]
    client._execute_with_failover = lambda **kwargs: pytest.fail(
        "The Gemini pool must not run for the AI_GATEWAY_QWEN engine"
    )
    pdf_path = tmp_path / "answer.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 test")
    return client, pdf_path


def test_realtime_engine_routes_to_ai_gateway_without_gemini_fallback(tmp_path, monkeypatch):
    _enable_gateway(monkeypatch)
    client, pdf_path = _gateway_only_client(tmp_path)
    recorded = {}

    class _Gateway:
        model = "alibaba/qwen3.7-flash"
        is_configured = True

        def grade_student_submission(self, **kwargs):
            return (
                StudentGradingExtractionResult(
                    submission_identifier="submission-1",
                    student_name_detected=None,
                    roll_number_detected=None,
                    answers=[],
                ),
                {
                    "input_tokens": 10,
                    "output_tokens": 5,
                    "total_tokens": 15,
                    "cost_usd": 0.001,
                },
                1200,
            )

    client._ai_gateway = _Gateway()

    def _record(**kwargs):
        recorded.update(kwargs)
        return "event-1"

    client._record_usage_event = _record

    result, event_id = client.grade_student_submission(
        exam_id="exam-1",
        batch_id=None,
        submission_id="submission-1",
        student_pdf_path=pdf_path,
        rubric_json={"questions": []},
        page_count=1,
        realtime_engine="AI_GATEWAY_QWEN",
    )

    assert result.answers == []
    assert event_id == "event-1"
    assert recorded["model_name"] == "alibaba/qwen3.7-flash"
    assert recorded["actual_cost_usd"] == 0.001


def test_ai_gateway_engine_fails_loudly_instead_of_falling_back(tmp_path, monkeypatch):
    _enable_gateway(monkeypatch)
    client, pdf_path = _gateway_only_client(tmp_path)

    class _FailingGateway:
        model = "alibaba/qwen3.7-flash"
        is_configured = True

        def grade_student_submission(self, **kwargs):
            raise RuntimeError("gateway down")

    client._ai_gateway = _FailingGateway()
    client._record_usage_event = lambda **kwargs: "event-1"

    with pytest.raises(RuntimeError, match="gateway down"):
        client.grade_student_submission(
            exam_id="exam-1",
            batch_id=None,
            submission_id="submission-1",
            student_pdf_path=pdf_path,
            rubric_json={"questions": []},
            page_count=1,
            realtime_engine="AI_GATEWAY_QWEN",
        )


@pytest.fixture
def subquestion_rubric():
    return {
        "questions": [
            {
                "question_id": "Q1",
                "subquestion_id": "i",
                "section_id": "Section A",
                "max_marks": 2.0,
                "criteria": [{"criterion_id": "C1", "description": "c1", "marks": 2.0}],
            },
            {
                "question_id": "Q1",
                "subquestion_id": "ii",
                "section_id": "Section A",
                "max_marks": 2.0,
                "criteria": [{"criterion_id": "C1", "description": "c1", "marks": 2.0}],
            },
            {
                "question_id": "Q1",
                "subquestion_id": "iii",
                "section_id": "Section A",
                "max_marks": 2.0,
                "criteria": [{"criterion_id": "C1", "description": "c1", "marks": 2.0}],
            },
            {
                "question_id": "Q2",
                "subquestion_id": "i",
                "section_id": "Section B",
                "max_marks": 1.0,
                "criteria": [{"criterion_id": "C1", "description": "c1", "marks": 1.0}],
            },
        ]
    }


def test_compact_response_expands_subquestions_by_composite_key(subquestion_rubric):
    compact = CompactStudentGradingResult.model_validate(
        {
            "a": [
                {"q": "Q1", "s": "i", "t": "a", "b": [], "c": [{"i": "C1", "e": "PASS", "m": 2.0}], "m": 2.0, "g": "g"},
                {"q": "Q1", "s": "ii", "t": "b", "b": [], "c": [{"i": "C1", "e": "FAIL", "m": 0.0}], "m": 0.0, "g": "g"},
                {"q": "Q1", "s": "iii", "t": "c", "b": [], "c": [], "m": 0.0, "g": "g", "x": True},
                {"q": "Q2", "s": "i", "t": "d", "b": [], "c": [{"i": "C1", "e": "PASS", "m": 1.0}], "m": 1.0, "g": "g"},
            ]
        }
    )

    result = GeminiGradingClient._expand_compact_grading_result(
        compact, subquestion_rubric, "submission-1"
    )

    assert [(a.question_id, a.subquestion_id) for a in result.answers] == [
        ("Q1", "i"),
        ("Q1", "ii"),
        ("Q1", "iii"),
        ("Q2", "i"),
    ]
    assert [a.max_marks for a in result.answers] == [2.0, 2.0, 2.0, 1.0]
    assert result.answers[2].is_missing is True


def test_compact_response_recovers_fused_subquestion_identifier(subquestion_rubric):
    compact = CompactStudentGradingResult.model_validate(
        {
            "a": [
                {"q": "Q1.2", "t": "b", "b": [], "c": [{"i": "C1", "e": "PASS", "m": 2.0}], "m": 2.0, "g": "g"},
            ]
        }
    )

    result = GeminiGradingClient._expand_compact_grading_result(
        compact, subquestion_rubric, "submission-1"
    )

    assert result.answers[0].question_id == "Q1"
    assert result.answers[0].subquestion_id == "ii"


def test_compact_response_rejects_unknown_subquestion(subquestion_rubric):
    compact = CompactStudentGradingResult.model_validate(
        {
            "a": [
                {"q": "Q1", "s": "vii", "t": "a", "b": [], "c": [{"i": "C1", "e": "PASS", "m": 2.0}], "m": 2.0, "g": "g"},
            ]
        }
    )

    with pytest.raises(ValueError, match="Unknown question ID 'Q1'"):
        GeminiGradingClient._expand_compact_grading_result(
            compact, subquestion_rubric, "submission-1"
        )
