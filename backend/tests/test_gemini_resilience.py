import pytest
from types import SimpleNamespace

from backend.app.gemini.client import (
    GeminiGradingClient,
    is_deadline_or_timeout_error,
)


class _DeadlineError(Exception):
    code = 504


class _ResponseSchema:
    @classmethod
    def model_validate_json(cls, raw_text):
        return {"raw": raw_text}


class _FakeClient:
    def __init__(self, outcome):
        self.outcome = outcome
        self.models = self

    def generate_content(self, **kwargs):
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return SimpleNamespace(text=self.outcome, usage_metadata=None)


def test_deadline_errors_are_detected_for_failover():
    assert is_deadline_or_timeout_error(_DeadlineError("deadline exceeded"))
    assert is_deadline_or_timeout_error(RuntimeError("read timeout"))
    assert not is_deadline_or_timeout_error(RuntimeError("invalid request"))


def test_explicit_grading_model_override_disables_model_fallbacks():
    models = GeminiGradingClient._candidate_models(
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash",
        "development",
    )

    assert models == ["gemini-3.5-flash-lite"]


def test_explicit_grading_model_override_is_rejected_in_production():
    with pytest.raises(ValueError, match="only permitted outside production"):
        GeminiGradingClient._candidate_models(
            "gemini-3.5-flash-lite",
            "gemini-3.8-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash",
            "production",
        )


def test_default_grading_cascade_is_unchanged_without_override():
    models = GeminiGradingClient._candidate_models(
        "",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash",
        "development",
    )

    assert models == ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash"]


def test_deadline_moves_to_next_model_without_repeating_same_model():
    client = object.__new__(GeminiGradingClient)
    client._keys = ["key-1"]
    client._gcp_client = None
    client._cooldowns = []
    client._calls = []
    client._events = []

    clients = {
        "model-a": _FakeClient(_DeadlineError("504 DEADLINE_EXCEEDED")),
        "model-b": _FakeClient("{}"),
    }

    def get_current_client(worker_id=0, model_name=None):
        client._calls.append(model_name)
        return "key-1", clients[model_name]

    client.get_current_client = get_current_client
    client.mark_model_cooldown = lambda model_name, cooldown_seconds: client._cooldowns.append(model_name)
    client.clear_model_cooldown = lambda *args, **kwargs: None
    client.rotate_to_next_key = lambda *args, **kwargs: "key-1"
    client._record_usage_event = lambda **kwargs: client._events.append(kwargs) or "event-1"

    parsed, event_id = client._execute_with_failover(
        models_to_try=["model-a", "model-b"],
        response_schema=_ResponseSchema,
        contents=[],
        config=None,
        request_purpose="STUDENT_GRADING",
        exam_id="exam-1",
        batch_id="batch-1",
        submission_id="sub-1",
        page_count=1,
        file_size_bytes=100,
        response_adapter=lambda parsed: {"adapted": parsed},
    )

    assert parsed == {"adapted": {"raw": "{}"}}
    assert event_id == "event-1"
    assert client._calls == ["model-a", "model-b"]
    assert client._cooldowns == ["model-a"]
    assert client._events[-1]["success"] is True
    assert client._events[-1]["http_status"] == 200
