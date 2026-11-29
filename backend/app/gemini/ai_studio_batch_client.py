"""Gemini Developer API (AI Studio) batch client for free-tier grading.

Deliberately separate from ``backend.app.services.vertex_batch``: this path uses
the shared Gemini API key against ``batchGenerateContent`` and never touches GCP
credentials, Cloud Storage, or the ``vertex_batch_runs`` table.

Requests are built with the SDK's own ``types.InlinedRequest``, so an invalid
payload fails locally instead of at the provider. Results are read from
``BatchJob.dest.inlined_responses`` (``InlinedResponse.response / metadata /
error``) which is the only shape the API returns.
"""

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from google import genai
from google.genai import types

from backend.app.config import settings
from backend.app.gemini.client import GeminiGradingClient
from backend.app.gemini.prompts import (
    STUDENT_GRADING_COMPACT_OUTPUT_INSTRUCTION,
    STUDENT_GRADING_SYSTEM_INSTRUCTION,
    build_student_grading_prompt,
)
from backend.app.schemas import CompactStudentGradingResult, StudentGradingExtractionResult

logger = logging.getLogger(__name__)

REQUEST_KEY_METADATA_FIELD = "key"


class AIStudioBatchError(RuntimeError):
    """Raised when the AI Studio batch surface cannot be used or parsed."""


def _grading_system_instruction(compact_output: bool) -> str:
    if compact_output:
        return f"{STUDENT_GRADING_SYSTEM_INSTRUCTION}\n{STUDENT_GRADING_COMPACT_OUTPUT_INSTRUCTION}"
    return STUDENT_GRADING_SYSTEM_INSTRUCTION


def build_grading_config(
    rubric_json: Dict[str, Any],
    *,
    compact_output: Optional[bool] = None,
) -> types.GenerateContentConfig:
    """Mirror the realtime grading config so batch and realtime grade identically."""
    compact = bool(settings.GEMINI_COMPACT_GRADING_OUTPUT) if compact_output is None else bool(compact_output)
    response_schema = CompactStudentGradingResult if compact else StudentGradingExtractionResult
    return types.GenerateContentConfig(
        system_instruction=_grading_system_instruction(compact),
        temperature=0.0,
        max_output_tokens=65536,
        thinking_config=types.ThinkingConfig(thinking_budget=settings.GEMINI_THINKING_BUDGET),
        response_mime_type="application/json",
        response_schema=response_schema,
    )


def build_grading_prompt(rubric_json: Dict[str, Any], *, compact_output: Optional[bool] = None) -> str:
    compact = bool(settings.GEMINI_COMPACT_GRADING_OUTPUT) if compact_output is None else bool(compact_output)
    rubric_str = json.dumps(rubric_json, separators=(",", ":"), ensure_ascii=False)
    return build_student_grading_prompt(rubric_str, compact_output=compact)


def build_inlined_request(
    *,
    submission_id: str,
    pdf_path: Path,
    rubric_json: Dict[str, Any],
    model_name: str,
    compact_output: Optional[bool] = None,
) -> types.InlinedRequest:
    """Build one inline grading request; the SDK validates the shape immediately."""
    pdf_bytes = pdf_path.read_bytes()
    return types.InlinedRequest(
        model=model_name,
        contents=[
            types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"),
            build_grading_prompt(rubric_json, compact_output=compact_output),
        ],
        metadata={REQUEST_KEY_METADATA_FIELD: submission_id},
        config=build_grading_config(rubric_json, compact_output=compact_output),
    )


def _response_text(response: Any) -> str:
    if response is None:
        return ""
    text = getattr(response, "text", None)
    if isinstance(text, str) and text.strip():
        return text
    if isinstance(response, dict):
        for candidate in response.get("candidates") or []:
            for part in ((candidate or {}).get("content") or {}).get("parts") or []:
                value = (part or {}).get("text")
                if isinstance(value, str) and value.strip():
                    return value
    return ""


def _response_usage(response: Any) -> Dict[str, Optional[int]]:
    usage = getattr(response, "usage_metadata", None)
    if usage is None and isinstance(response, dict):
        usage = response.get("usage_metadata")
    if usage is None:
        return {"input_tokens": None, "output_tokens": None, "total_tokens": None,
                "thinking_tokens": None, "cached_tokens": None}
    get = (lambda k: usage.get(k)) if isinstance(usage, dict) else (lambda k: getattr(usage, k, None))
    return {
        "input_tokens": get("prompt_token_count"),
        "output_tokens": get("candidates_token_count"),
        "total_tokens": get("total_token_count"),
        "thinking_tokens": get("thoughts_token_count"),
        "cached_tokens": get("cached_content_token_count"),
    }


def parse_grading_response(
    response: Any,
    *,
    submission_id: str,
    rubric_json: Dict[str, Any],
    compact_output: Optional[bool] = None,
) -> StudentGradingExtractionResult:
    """Parse one provider response into the canonical grading result."""
    raw_text = _response_text(response)
    if not raw_text.strip():
        raise AIStudioBatchError(
            f"AI Studio batch returned no content for submission {submission_id}."
        )

    compact = bool(settings.GEMINI_COMPACT_GRADING_OUTPUT) if compact_output is None else bool(compact_output)
    response_schema = CompactStudentGradingResult if compact else StudentGradingExtractionResult
    try:
        parsed = response_schema.model_validate_json(raw_text)
    except Exception:
        repaired = GeminiGradingClient._repair_truncated_json(raw_text)
        if not repaired:
            raise
        parsed = response_schema.model_validate_json(repaired)

    if compact:
        return GeminiGradingClient._expand_compact_grading_result(
            parsed, rubric_json, submission_id
        )
    return parsed


def extract_inline_records(job: types.BatchJob) -> List[Dict[str, Any]]:
    """Flatten provider inlined responses into keyed records.

    ``BatchJob.dest.inlined_responses`` is the only result surface for inline
    batch jobs; a missing destination means the job produced nothing usable.
    """
    destination = getattr(job, "dest", None)
    responses = getattr(destination, "inlined_responses", None) or []
    records: List[Dict[str, Any]] = []
    for item in responses:
        metadata = getattr(item, "metadata", None) or {}
        key = metadata.get(REQUEST_KEY_METADATA_FIELD) if isinstance(metadata, dict) else None
        records.append(
            {
                "key": key,
                "response": getattr(item, "response", None),
                "error": getattr(item, "error", None),
                "usage": _response_usage(getattr(item, "response", None)),
            }
        )
    return records


def result_error_text(record: Dict[str, Any]) -> Optional[str]:
    error = record.get("error")
    if not error:
        return None
    if isinstance(error, str):
        return error[:500]
    message = getattr(error, "message", None) or getattr(error, "status", None)
    return (str(message) if message else json.dumps(error, default=str))[:500]


class AIStudioBatchClient:
    """Thin wrapper over ``genai.Client().batches`` for the free-tier surface."""

    def __init__(self, api_key: Optional[str] = None, model_name: Optional[str] = None):
        self.api_key = api_key or settings.ai_studio_batch_api_key_value
        self.model_name = model_name or settings.AI_STUDIO_BATCH_MODEL
        self._client: Optional[genai.Client] = None
        self._http_options = types.HttpOptions(timeout=settings.GEMINI_REQUEST_TIMEOUT_MS)

    @property
    def client(self) -> genai.Client:
        if not self.api_key:
            raise AIStudioBatchError(
                "No Gemini API key is configured for the AI Studio batch path."
            )
        if self._client is None:
            self._client = genai.Client(api_key=self.api_key, http_options=self._http_options)
        return self._client

    def submit(
        self,
        requests: List[types.InlinedRequest],
        *,
        display_name: Optional[str] = None,
    ) -> types.BatchJob:
        if not requests:
            raise AIStudioBatchError("Refusing to submit an empty AI Studio batch.")
        job = self.client.batches.create(
            model=self.model_name,
            src=requests,
            config=types.CreateBatchJobConfig(display_name=display_name) if display_name else None,
        )
        if not getattr(job, "name", None):
            raise AIStudioBatchError("Provider accepted the batch but returned no job name.")
        return job

    def get_job(self, job_name: str) -> types.BatchJob:
        if not job_name:
            raise AIStudioBatchError("Cannot poll an AI Studio batch without a job name.")
        return self.client.batches.get(name=job_name)

    def cancel(self, job_name: str) -> None:
        self.client.batches.cancel(name=job_name)

    def results(self, job_name: str) -> Tuple[types.BatchJob, List[Dict[str, Any]]]:
        job = self.get_job(job_name)
        return job, extract_inline_records(job)


def provider_state(job: types.BatchJob) -> str:
    state = getattr(job, "state", None)
    return getattr(state, "value", None) or str(state or "")


def ensure_configured() -> None:
    if not settings.is_ai_studio_batch_configured:
        raise AIStudioBatchError(
            "AI_STUDIO_BATCH_ENABLED is false or no Gemini API key is available."
        )
