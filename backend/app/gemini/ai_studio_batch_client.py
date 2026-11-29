"""
Free-tier Gemini Developer API Batch API client.

Surface: ``generativelanguage.googleapis.com`` (the same free API surface as the
realtime ``generateContent`` calls), method ``batches.create`` / ``batches.get`` /
``batches.cancel``. This is NOT the Vertex path.

Pricing note (from the Batch API docs): Batch API usage is priced at 50% of the
standard interactive API cost for the equivalent model. Per-request cost in this
project is computed by ``_batch_request_cost`` below using the same rate table as
realtime grading, then halved. The rate table itself is unchanged.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from google import genai
from google.genai import types

from backend.app.config import settings
from backend.app.gemini.pricing import (
    MODEL_PRICING_PER_M,
    _resolve_model_tier,
    calculate_paid_equivalent_cost,
    realtime_pricing_version,
    ai_studio_batch_pricing_version,
)


def _api_key() -> str:
    return settings.ai_studio_batch_effective_api_key


def _client() -> genai.Client:
    return genai.Client(api_key=_api_key())


@dataclass(frozen=True)
class AiStudioBatchSubmission:
    submission_id: str
    pdf_path: Path
    rubric_json: Dict[str, Any]


@dataclass(frozen=True)
class AiStudioBatchJobResult:
    job_name: str
    state: str
    failed_request_count: int
    responses: List[AiStudioBatchResponseRow]
    errors: List[AiStudioBatchErrorRow]


@dataclass(frozen=True)
class AiStudioBatchResponseRow:
    request_key: str
    response: Dict[str, Any]


@dataclass(frozen=True)
class AiStudioBatchErrorRow:
    request_key: str
    error: Dict[str, Any]


def _build_inline_requests(
    submissions: List[AiStudioBatchSubmission],
    *,
    model: str,
    compact_output: bool,
) -> List[Dict[str, Any]]:
    """One inline GenerateContentRequest per submission, PDF first, same prompt/schema as realtime."""

    from backend.app.gemini.prompts import (
        STUDENT_GRADING_COMPACT_OUTPUT_INSTRUCTION,
        STUDENT_GRADING_SYSTEM_INSTRUCTION,
        build_student_grading_prompt,
    )
    from backend.app.schemas import CompactStudentGradingResult, StudentGradingExtractionResult

    requests: List[Dict[str, Any]] = []
    for item in submissions:
        rubric_string = json.dumps(item.rubric_json, separators=(",", ":"), ensure_ascii=False)
        prompt_text = build_student_grading_prompt(rubric_string, compact_output=compact_output)

        system_instruction = STUDENT_GRADING_SYSTEM_INSTRUCTION
        if compact_output:
            system_instruction = f"{system_instruction}\n{STUDENT_GRADING_COMPACT_OUTPUT_INSTRUCTION}"

        response_model: type = CompactStudentGradingResult if compact_output else StudentGradingExtractionResult
        schema = types.Schema.from_json_schema(
            json_schema=types.JSONSchema.model_validate(response_model.model_json_schema()),
            api_option="GOOGLE_AI_STUDIO",
        )

        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=0.0,
            max_output_tokens=65536,
            response_mime_type="application/json",
            response_schema=schema,
        )

        requests.append(
            {
                "request": {
                    "contents": [
                        {"role": "user", "parts": [{"text": prompt_text}]},
                        {
                            "role": "user",
                            "parts": [
                                {"inline_data": {"mime_type": "application/pdf", "data": _pdf_b64(item.pdf_path)}}
                            ],
                        },
                    ],
                    "generation_config": {
                        "temperature": 0.0,
                        "max_output_tokens": 65536,
                        "response_mime_type": "application/json",
                        "response_schema": _schema_json(schema),
                    },
                },
                "metadata": {"key": item.submission_id},
            }
        )

    return requests


def _pdf_b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _schema_json(schema: types.Schema) -> Dict[str, Any]:
    raw = json.loads(json.dumps(schema._raw, default=str))
    return raw.get("schema", raw)


def create_batch_job(
    submissions: List[AiStudioBatchSubmission],
    *,
    display_name: str,
    model: Optional[str] = None,
    compact_output: bool = False,
) -> str:
    """Submit an inline batch job and return the provider job name.

    Inline requests are capped by the Batch API's 20MB total inline request size.
    """
    """Submit an inline batch job and return the provider job name.

    Inline requests are capped by the Batch API's 20MB total inline request size.
    """
    model = model or settings.AI_STUDIO_BATCH_MODEL
    inline_requests = _build_inline_requests(submissions, model=model, compact_output=compact_output)
    payload = {
        "batch": {
            "display_name": display_name,
            "input_config": {"requests": {"requests": inline_requests}},
        }
    }
    client = _client()
    job = client.batches.create(model=model, src=payload)
    if not job.name:
        raise RuntimeError("AI Studio Batch API returned a job without a resource name.")
    return job.name


def get_batch_job(job_name: str) -> Dict[str, Any]:
    client = _client()
    job = client.batches.get(name=job_name)
    return _job_dict(job)


def cancel_batch_job(job_name: str) -> None:
    client = _client()
    client.batches.cancel(name=job_name)


def _job_dict(job: Any) -> Dict[str, Any]:
    return {
        "name": getattr(job, "name", None),
        "state": _state_name(job.state) if getattr(job, "state", None) is not None else None,
        "create_time": getattr(job, "create_time", None),
        "update_time": getattr(job, "update_time", None),
        "failed_request_count": getattr(job, "failed_request_count", 0) or 0,
    }


def _state_name(state: Any) -> str:
    if state is None:
        return "UNKNOWN"
    name = getattr(state, "name", None) or str(state)
    return name.upper() if name else "UNKNOWN"


def parse_batch_output(
    job_name: str,
    request_keys: Dict[str, str],
) -> AiStudioBatchJobResult:
    """Read a completed inline batch job's responses/errors and map them back to submissions.

    Inline-mode batch output is ``batches.get(...).dest.inlined_responses`` — each element
    is either an ``inlineResponse`` with a ``response``, or an ``inlineResponse`` with an
    ``error``.
    """
    client = _client()
    job = client.batches.get(name=job_name)
    dest = getattr(job, "dest", None)

    responses: List[AiStudioBatchResponseRow] = []
    errors: List[AiStudioBatchErrorRow] = []

    if dest is not None:
        inlined = getattr(dest, "inlined_responses", None) or []
        for row in inlined:
            key = _row_request_key(row)
            if key is None:
                continue
            response = _response_from_row(row)
            if response is not None:
                responses.append(AiStudioBatchResponseRow(request_key=key, response=response))
            else:
                err = _error_from_row(row) or {}
                errors.append(AiStudioBatchErrorRow(request_key=key, error=err))

    return AiStudioBatchJobResult(
        job_name=job_name,
        state=_state_name(job.state),
        failed_request_count=len(errors),
        responses=responses,
        errors=errors,
    )


def _row_request_key(row: Any) -> Optional[str]:
    metadata = getattr(row, "metadata", None)
    if metadata is not None:
        return getattr(metadata, "key", None)
    return None


def _response_from_row(row: Any) -> Optional[Dict[str, Any]]:
    response = getattr(row, "response", None)
    if response is None:
        return None
    payload = getattr(response, "candidate", None)
    if payload is not None:
        content = getattr(payload, "content", None)
        parts = getattr(content, "parts", None) if content is not None else None
        text_parts = []
        if parts is not None:
            for part in parts:
                text = getattr(part, "text", None)
                if text is not None:
                    text_parts.append(text)
        combined = "".join(text_parts)
        try:
            return json.loads(combined)
        except json.JSONDecodeError:
            return {"raw": combined}
    return {"raw": json.dumps(_safe_dict(response), default=str)}


def _error_from_row(row: Any) -> Optional[Dict[str, Any]]:
    error = getattr(row, "error", None)
    if error is None:
        return None
    return _safe_dict(error)


def _safe_dict(obj: Any) -> Dict[str, Any]:
    if obj is None:
        return {}
    try:
        return json.loads(json.dumps(obj, default=str))
    except (TypeError, ValueError):
        return {"raw": str(obj)}


def batch_request_cost(
    input_tokens: Optional[int],
    output_tokens: Optional[int],
    thinking_tokens: Optional[int],
    cached_tokens: Optional[int],
    model_name: str,
) -> Tuple[float, str]:
    """Per-request paid-equivalent cost for the AI Studio Batch path.

    Batch API pricing is 50% of standard interactive cost (per the Batch API docs),
    so we compute the standard equivalent cost and halve it. The rate table is the same
    one used for realtime grading; only the multiplier changes.
    """
    standard = calculate_paid_equivalent_cost(
        input_tokens=input_tokens or 0,
        output_tokens=output_tokens or 0,
        thinking_tokens=thinking_tokens or 0,
        cached_tokens=cached_tokens or 0,
        model_name=model_name,
    )
    cost = round(standard * 0.5, 9)
    version = ai_studio_batch_pricing_version(model_name)
    return cost, version


def inline_payload_estimate_bytes(submissions: List[AiStudioBatchSubmission]) -> int:
    """Rough upper-bound on the inline batch payload in bytes for the 20MB budget check.

    Each inline request is roughly: system + prompt text + one base64-encoded PDF (+ JSON
    framing). PDFs dominate, so the estimate is ``sum(pdf_bytes) + framing_overhead``.
    """
    total = 0
    for item in submissions:
        total += len(item.pdf_path.read_bytes())
    # Per-request JSON framing overhead (system instruction + prompt + schema + metadata),
    # approximated generously so the budget check errs toward "not inline-safe".
    total += len(submissions) * 40_000
    return total
