import json
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Type

from google import genai
from google.genai import types
from pydantic import BaseModel

from backend.app.config import settings
from backend.app.gemini.prompts import (
    STUDENT_GRADING_COMPACT_OUTPUT_INSTRUCTION,
    STUDENT_GRADING_SYSTEM_INSTRUCTION,
    build_student_grading_prompt,
)
from backend.app.schemas import CompactStudentGradingResult, StudentGradingExtractionResult

@dataclass(frozen=True)
class VertexBatchSubmission:
    submission_id: str
    pdf_path: Path
    rubric_json: Dict[str, Any]


@dataclass(frozen=True)
class VertexBatchSubmissionResult:
    job_name: str
    run_id: str
    input_uri: str
    output_uri: str
    request_keys: Dict[str, str]


def _safe_object_segment(value: str) -> str:
    segment = re.sub(r"[^A-Za-z0-9._-]", "_", value).strip("._")
    return segment or uuid.uuid4().hex


def build_vertex_batch_record(
    submission_id: str,
    pdf_uri: str,
    rubric_json: Dict[str, Any],
    *,
    compact_output: Optional[bool] = None,
) -> Dict[str, Any]:
    """Build one Vertex JSONL row with the same PDF-first request semantics as online grading."""
    use_compact_output = (
        settings.GEMINI_COMPACT_GRADING_OUTPUT
        if compact_output is None
        else compact_output
    )
    rubric_string = json.dumps(rubric_json, separators=(",", ":"), ensure_ascii=False)
    prompt = build_student_grading_prompt(rubric_string, compact_output=use_compact_output)
    system_instruction = STUDENT_GRADING_SYSTEM_INSTRUCTION
    response_model: Type[BaseModel] = StudentGradingExtractionResult

    if use_compact_output:
        system_instruction = (
            f"{system_instruction}\n{STUDENT_GRADING_COMPACT_OUTPUT_INSTRUCTION}"
        )
        response_model = CompactStudentGradingResult

    response_schema = types.Schema.from_json_schema(
        json_schema=types.JSONSchema.model_validate(response_model.model_json_schema()),
        api_option="VERTEX_AI",
    )
    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        temperature=0.0,
        max_output_tokens=65536,
        thinking_config=types.ThinkingConfig(
            thinking_budget=settings.GEMINI_THINKING_BUDGET
        ),
        response_mime_type="application/json",
        response_schema=response_schema,
    )
    generation_config = config.model_dump(by_alias=True, exclude_none=True)
    generation_config.pop("systemInstruction", None)

    return {
        "key": submission_id,
        "request": {
            "systemInstruction": {"parts": [{"text": system_instruction}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {
                            "fileData": {
                                "fileUri": pdf_uri,
                                "mimeType": "application/pdf",
                            }
                        },
                        {"text": prompt},
                    ],
                }
            ],
            "generationConfig": generation_config,
        },
    }


def build_vertex_batch_jsonl(
    submissions: Iterable[VertexBatchSubmission],
    pdf_uris: Dict[str, str],
    *,
    compact_output: Optional[bool] = None,
) -> tuple[str, Dict[str, str]]:
    rows = []
    request_keys: Dict[str, str] = {}
    for submission in submissions:
        pdf_uri = pdf_uris.get(submission.submission_id)
        if not pdf_uri:
            raise ValueError(f"No staged GCS PDF URI for submission {submission.submission_id}.")
        if submission.submission_id in request_keys:
            raise ValueError(f"Duplicate submission ID in batch: {submission.submission_id}.")
        rows.append(
            build_vertex_batch_record(
                submission.submission_id,
                pdf_uri,
                submission.rubric_json,
                compact_output=compact_output,
            )
        )
        request_keys[submission.submission_id] = submission.submission_id

    if not rows:
        raise ValueError("Cannot create a Vertex batch manifest without submissions.")
    return "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows), request_keys


def parse_vertex_batch_output_record(
    record: Dict[str, Any],
    rubric_json: Dict[str, Any],
    *,
    compact_output: Optional[bool] = None,
):
    """Parse one keyed Vertex output row into the canonical grading result."""
    key = record.get("key")
    if not isinstance(key, str) or not key:
        raise ValueError("Vertex batch output row is missing its request key.")
    if record.get("status"):
        raise ValueError(f"Vertex batch request {key} failed: {record['status']}")

    response = record.get("response")
    if not isinstance(response, dict):
        raise ValueError(f"Vertex batch request {key} has no response object.")
    candidates = response.get("candidates") or []
    if not candidates or not isinstance(candidates[0], dict):
        raise ValueError(f"Vertex batch request {key} returned no candidate.")
    content = candidates[0].get("content") or {}
    parts = content.get("parts") or []
    text_parts = [part.get("text") for part in parts if isinstance(part, dict) and part.get("text")]
    if not text_parts:
        raise ValueError(f"Vertex batch request {key} returned no text content.")

    is_compact = (
        settings.GEMINI_COMPACT_GRADING_OUTPUT
        if compact_output is None
        else compact_output
    )
    response_model = CompactStudentGradingResult if is_compact else StudentGradingExtractionResult
    raw_text = "\n".join(text_parts)
    try:
        parsed = response_model.model_validate_json(raw_text)
    except Exception:
        if not is_compact:
            raise
        # Backward-compat for pre-deploy in-flight Vertex Batch jobs that emitted {p, x, y, w, h}
        payload_dict = json.loads(raw_text)
        for ans in payload_dict.get("a") or []:
            converted_regions = []
            for reg in ans.get("b") or []:
                if isinstance(reg, dict) and "box_2d" not in reg and "x" in reg and "y" in reg:
                    x = float(reg.get("x") or 0.0)
                    y = float(reg.get("y") or 0.0)
                    w = float(reg.get("w") or 0.0)
                    h = float(reg.get("h") or 0.0)
                    converted_regions.append({
                        "p": int(reg.get("p") or 1),
                        "box_2d": [
                            max(0, min(1000, round(y * 1000))),
                            max(0, min(1000, round(x * 1000))),
                            max(0, min(1000, round((y + h) * 1000))),
                            max(0, min(1000, round((x + w) * 1000))),
                        ],
                    })
                else:
                    converted_regions.append(reg)
            ans["b"] = converted_regions
        parsed = response_model.model_validate(payload_dict)
    if not is_compact:
        parsed.submission_identifier = key
        return key, parsed

    from backend.app.gemini.client import GeminiGradingClient

    expanded = GeminiGradingClient._expand_compact_grading_result(
        parsed,
        rubric_json,
        key,
    )
    return key, expanded


def extract_vertex_batch_usage_metadata(
    record: Dict[str, Any],
) -> Dict[str, Optional[int]]:
    """Read optional per-request usage counts without inventing missing token totals."""
    response = record.get("response")
    metadata = response.get("usageMetadata") if isinstance(response, dict) else None
    if not isinstance(metadata, dict):
        return {
            "input_tokens": None,
            "output_tokens": None,
            "total_tokens": None,
            "thinking_tokens": None,
            "cached_tokens": None,
        }

    def token_count(name: str, *, missing_value: Optional[int] = None) -> Optional[int]:
        value = metadata.get(name, missing_value)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return None
        return value

    return {
        "input_tokens": token_count("promptTokenCount"),
        "output_tokens": token_count("candidatesTokenCount"),
        "total_tokens": token_count("totalTokenCount"),
        "thinking_tokens": token_count("thoughtsTokenCount", missing_value=0),
        "cached_tokens": token_count("cachedContentTokenCount", missing_value=0),
    }


class VertexBatchGateway:
    """GCS staging and Vertex Batch API access for primary grading requests."""

    def __init__(self, *, genai_client=None, storage_client=None):
        self.bucket_name = settings.VERTEX_BATCH_BUCKET
        if not self.bucket_name:
            raise ValueError("VERTEX_BATCH_BUCKET must be configured before using Vertex Batch.")

        project_id = settings.GCP_PROJECT_ID
        if genai_client is None:
            import google.auth
            from google.oauth2 import service_account

            service_account_data = None
            if settings.GCP_SERVICE_ACCOUNT_JSON:
                service_account_data = json.loads(settings.GCP_SERVICE_ACCOUNT_JSON)
            elif settings.GCP_SERVICE_ACCOUNT_PATH.exists():
                with settings.GCP_SERVICE_ACCOUNT_PATH.open("r", encoding="utf-8") as file:
                    service_account_data = json.load(file)

            if service_account_data:
                vertex_credentials = service_account.Credentials.from_service_account_info(
                    service_account_data,
                    scopes=["https://www.googleapis.com/auth/cloud-platform"],
                )
                project_id = project_id or service_account_data.get("project_id")
            else:
                vertex_credentials, adc_project_id = google.auth.default(
                    scopes=["https://www.googleapis.com/auth/cloud-platform"]
                )
                project_id = project_id or adc_project_id

            if not project_id:
                raise ValueError("GCP_PROJECT_ID or a project-bearing GCP credential is required.")

            genai_client = genai.Client(
                vertexai=True,
                project=project_id,
                location=settings.GCP_LOCATION or "global",
                credentials=vertex_credentials,
            )

        if storage_client is None:
            import google.auth
            from google.oauth2 import service_account

            storage_service_account_data = None
            if settings.VERTEX_BATCH_STORAGE_SERVICE_ACCOUNT_JSON:
                storage_service_account_data = json.loads(
                    settings.VERTEX_BATCH_STORAGE_SERVICE_ACCOUNT_JSON
                )
            elif settings.VERTEX_BATCH_STORAGE_SERVICE_ACCOUNT_PATH:
                with settings.VERTEX_BATCH_STORAGE_SERVICE_ACCOUNT_PATH.open(
                    "r", encoding="utf-8"
                ) as file:
                    storage_service_account_data = json.load(file)
            else:
                # Fall back to the main GCP service account. The bucket IAM policy is
                # still the authority on what this identity may stage or read.
                if settings.GCP_SERVICE_ACCOUNT_JSON:
                    storage_service_account_data = json.loads(
                        settings.GCP_SERVICE_ACCOUNT_JSON
                    )
                elif settings.GCP_SERVICE_ACCOUNT_PATH.is_file():
                    with settings.GCP_SERVICE_ACCOUNT_PATH.open(
                        "r", encoding="utf-8"
                    ) as file:
                        storage_service_account_data = json.load(file)

            if storage_service_account_data:
                storage_credentials = service_account.Credentials.from_service_account_info(
                    storage_service_account_data,
                    scopes=["https://www.googleapis.com/auth/cloud-platform"],
                )
                project_id = project_id or storage_service_account_data.get("project_id")
            else:
                storage_credentials, adc_project_id = google.auth.default(
                    scopes=["https://www.googleapis.com/auth/cloud-platform"]
                )
                project_id = project_id or adc_project_id

            if not project_id:
                raise ValueError(
                    "GCP_PROJECT_ID or a project-bearing GCP credential is required."
                )

            from google.cloud import storage

            storage_client = storage.Client(
                project=project_id,
                credentials=storage_credentials,
            )

        self.genai_client = genai_client
        self.storage_client = storage_client

    def submit(
        self,
        submissions: list[VertexBatchSubmission],
        rubric_json: Dict[str, Any],
        *,
        run_id: Optional[str] = None,
        compact_output: Optional[bool] = None,
        model_name: Optional[str] = None,
    ) -> VertexBatchSubmissionResult:
        if not submissions:
            raise ValueError("Cannot submit an empty Vertex batch.")
        if len({item.submission_id for item in submissions}) != len(submissions):
            raise ValueError("Vertex batch submissions must have unique IDs.")

        batch_run_id = _safe_object_segment(run_id or uuid.uuid4().hex)
        bucket = self.storage_client.bucket(self.bucket_name)
        pdf_uris: Dict[str, str] = {}
        for item in submissions:
            if not item.pdf_path.is_file():
                raise FileNotFoundError(f"Submission PDF not found: {item.pdf_path}")
            object_name = (
                f"{settings.VERTEX_BATCH_INPUT_PREFIX}/{batch_run_id}/pdfs/"
                f"{_safe_object_segment(item.submission_id)}.pdf"
            )
            bucket.blob(object_name).upload_from_filename(
                str(item.pdf_path),
                content_type="application/pdf",
            )
            pdf_uris[item.submission_id] = f"gs://{self.bucket_name}/{object_name}"

        manifest, request_keys = build_vertex_batch_jsonl(
            [
                VertexBatchSubmission(
                    submission_id=item.submission_id,
                    pdf_path=item.pdf_path,
                    rubric_json=rubric_json,
                )
                for item in submissions
            ],
            pdf_uris,
            compact_output=compact_output,
        )
        input_name = (
            f"{settings.VERTEX_BATCH_INPUT_PREFIX}/{batch_run_id}/requests.jsonl"
        )
        output_name = (
            f"{settings.VERTEX_BATCH_OUTPUT_PREFIX}/{batch_run_id}/"
        )
        bucket.blob(input_name).upload_from_string(
            manifest,
            content_type="application/json",
        )
        input_uri = f"gs://{self.bucket_name}/{input_name}"
        output_uri = f"gs://{self.bucket_name}/{output_name}"
        resolved_model = (model_name or settings.VERTEX_BATCH_MODEL).strip()
        job = self.genai_client.batches.create(
            model=resolved_model,
            src=input_uri,
            config=types.CreateBatchJobConfig(
                display_name=f"papergrade-{batch_run_id}",
                dest=output_uri,
            ),
        )
        if not job.name:
            raise RuntimeError("Vertex Batch API returned a job without a resource name.")
        return VertexBatchSubmissionResult(
            job_name=job.name,
            run_id=batch_run_id,
            input_uri=input_uri,
            output_uri=output_uri,
            request_keys=request_keys,
        )

    def get_job(self, job_name: str):
        if not job_name:
            raise ValueError("Vertex batch job name is required.")
        return self.genai_client.batches.get(name=job_name)

    def cancel(self, job_name: str):
        """Request provider cancellation. Completed rows remain available for reconciliation."""
        if not job_name:
            raise ValueError("Vertex batch job name is required.")
        self.genai_client.batches.cancel(name=job_name)

    def read_output_records(self, output_uri: str) -> list[Dict[str, Any]]:
        prefix = output_uri.removeprefix(f"gs://{self.bucket_name}/")
        if prefix == output_uri:
            raise ValueError("Output URI must point to the configured batch bucket.")
        blobs = self.storage_client.list_blobs(self.bucket_name, prefix=prefix)
        records = []
        for blob in blobs:
            if not blob.name.endswith(".jsonl"):
                continue
            for line_number, line in enumerate(blob.download_as_text().splitlines(), start=1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as error:
                    raise ValueError(
                        f"Invalid Vertex output JSON at {blob.name}:{line_number}."
                    ) from error
                if not isinstance(record, dict):
                    raise ValueError(
                        f"Unexpected Vertex output row at {blob.name}:{line_number}."
                    )
                records.append(record)
        return records

    def cleanup_run(
        self,
        *,
        input_uri: Optional[str] = None,
        output_uri: Optional[str] = None,
    ):
        prefixes = []
        if input_uri:
            input_prefix = self._bucket_object_prefix(input_uri)
            if not input_prefix.endswith("/requests.jsonl"):
                raise ValueError("Input URI does not point to the batch requests manifest.")
            prefixes.append(input_prefix.rsplit("/", 1)[0] + "/")
        if output_uri:
            output_prefix = self._bucket_object_prefix(output_uri)
            prefixes.append(output_prefix.rstrip("/") + "/")
        if not prefixes:
            raise ValueError("At least one persisted GCS batch URI is required for cleanup.")
        for prefix in prefixes:
            for blob in self.storage_client.list_blobs(self.bucket_name, prefix=prefix):
                blob.delete()

    def _bucket_object_prefix(self, uri: str) -> str:
        prefix = uri.removeprefix(f"gs://{self.bucket_name}/")
        if prefix == uri:
            raise ValueError("GCS URI must point to the configured batch bucket.")
        return prefix
