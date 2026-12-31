import json
from pathlib import Path
from types import SimpleNamespace

from pydantic import BaseModel

from backend.app.gemini.ai_gateway import AiGatewayClient
from backend.app.gemini.client import GeminiGradingClient


class _DummySchema(BaseModel):
    ok: bool = True


def test_ai_gateway_interleaves_page_headers(tmp_path: Path, monkeypatch):
    p1 = tmp_path / "p1.jpg"
    p2 = tmp_path / "p2.jpg"
    p1.write_bytes(b"\xff\xd8\xff\xe0page1")
    p2.write_bytes(b"\xff\xd8\xff\xe0page2")

    captured = {}

    def fake_request(method, path, payload=None, timeout_s=None):
        captured["payload"] = payload
        return {
            "choices": [{"message": {"content": json.dumps({"ok": True})}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15, "cost": 0.0001},
        }

    client = AiGatewayClient()
    client.api_key = "test-key"
    client.model = "alibaba/qwen3.7-flash"
    client.base_url = "https://example.test/v1"

    monkeypatch.setattr(client, "_request", fake_request)
    monkeypatch.setattr(
        "backend.app.gemini.ai_gateway.PDFService.render_pdf_pages_to_images",
        lambda pdf_path, submission_id, dpi=150, reuse_if_fresh=True: [p1, p2],
    )

    parsed, usage, _ = client.grade_student_submission(
        pdf_path=tmp_path / "dummy.pdf",
        submission_id="sub_test",
        system_instruction="sys",
        prompt_text="grade this",
        response_schema=_DummySchema,
    )
    assert parsed.ok is True
    assert usage["page_count"] == 2

    user_parts = captured["payload"]["messages"][1]["content"]
    assert len(user_parts) == 5
    assert user_parts[0] == {"type": "text", "text": "--- PAGE 1 OF 2 ---"}
    assert user_parts[1]["type"] == "image_url"
    assert user_parts[2] == {"type": "text", "text": "--- PAGE 2 OF 2 ---"}
    assert user_parts[3]["type"] == "image_url"
    assert user_parts[4] == {"type": "text", "text": "grade this"}


def test_coverage_repair_prompt_includes_claimed_regions():
    prompt = GeminiGradingClient._build_coverage_repair_prompt(
        '{"questions":[{"question_id":"Q12"}]}',
        ["Q12"],
        claimed_regions=["- Page 3: Q11 [x1=50,y1=120,x2=900,y2=420]"],
    )
    assert "ALREADY-ASSIGNED REGIONS FROM PASS 1" in prompt
    assert "- Page 3: Q11 [x1=50,y1=120,x2=900,y2=420]" in prompt
    assert "DO NOT RE-USE OR OVERLAP" in prompt
    assert "Q12" in prompt


def test_coverage_repair_prompt_omits_claimed_block_when_empty():
    prompt = GeminiGradingClient._build_coverage_repair_prompt(
        '{"questions":[{"question_id":"Q12"}]}',
        ["Q12"],
        claimed_regions=[],
    )
    assert "ALREADY-ASSIGNED REGIONS" not in prompt
