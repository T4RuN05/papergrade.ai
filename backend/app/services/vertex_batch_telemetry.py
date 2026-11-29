"""Idempotent per-request usage telemetry for Vertex Batch output records."""

import hashlib
import json
from typing import Any, Dict, Iterable, Optional

from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from backend.app.db.base import get_iso_now
from backend.app.db.models import ApiUsageEvent, VertexBatchRun
from backend.app.gemini.pricing import estimate_vertex_batch_cost
from backend.app.services.vertex_batch import extract_vertex_batch_usage_metadata


def persist_vertex_batch_usage_events(
    session: Session,
    *,
    run: VertexBatchRun,
    records: Iterable[Dict[str, Any]],
    request_mapping: Dict[str, str],
) -> int:
    """Insert one idempotent usage event per provider output row."""
    if not run.provider_job_name:
        raise ValueError(f"Vertex Batch run {run.id} has no provider job name.")

    dialect = session.get_bind().dialect.name
    if dialect == "sqlite":
        insert = sqlite_insert
        chunk_size = 30
    elif dialect == "postgresql":
        insert = postgresql_insert
        chunk_size = 1_000
    else:
        raise RuntimeError(f"Unsupported database dialect for Batch telemetry: {dialect}.")

    chunk = []
    inserted_count = 0
    for output_index, record in enumerate(records):
        raw_request_key = record.get("key")
        request_key = (
            raw_request_key
            if isinstance(raw_request_key, str) and raw_request_key
            else f"__unkeyed_output_{output_index}"
        )

        usage = extract_vertex_batch_usage_metadata(record)
        response = record.get("response")
        is_success = not record.get("status") and isinstance(response, dict)
        estimated_cost, pricing_version = estimate_vertex_batch_cost(
            model_name=run.model_name,
            input_tokens=usage["input_tokens"],
            output_tokens=usage["output_tokens"],
            thinking_tokens=usage["thinking_tokens"],
            cached_tokens=usage["cached_tokens"],
            location=run.provider_location,
            submitted_at=run.submitted_at,
        )
        if not is_success:
            estimated_cost = None

        status = record.get("status")
        if status:
            error_code = (
                status[:500]
                if isinstance(status, str)
                else json.dumps(status, ensure_ascii=False, default=str)[:500]
            )
        elif not isinstance(response, dict):
            error_code = "MISSING_RESPONSE"
        else:
            error_code = None

        event_key = f"{run.provider_job_name}\0{request_key}"
        event_id = f"use_vb_{hashlib.sha256(event_key.encode('utf-8')).hexdigest()[:24]}"
        chunk.append(
            {
                "id": event_id,
                "timestamp": get_iso_now(),
                "exam_id": run.exam_id,
                "submission_id": request_mapping.get(raw_request_key)
                if isinstance(raw_request_key, str)
                else None,
                "provider_job_name": run.provider_job_name,
                "provider_request_key": request_key,
                "provider_location": run.provider_location,
                "request_purpose": "STUDENT_GRADING_BATCH",
                "model_name": run.model_name,
                "api_key_masked": "GCP Paid - Vertex Batch",
                "input_tokens": usage["input_tokens"],
                "output_tokens": usage["output_tokens"],
                "total_tokens": usage["total_tokens"],
                "thinking_tokens": usage["thinking_tokens"],
                "cached_tokens": usage["cached_tokens"],
                "duration_ms": 0,
                "success": int(is_success),
                "error_code": error_code,
                "retry_attempt": 0,
                "estimated_cost_usd": estimated_cost,
                "pricing_version": pricing_version,
                "is_mock": 0,
                "is_paid_tier": 1,
            }
        )
        if len(chunk) == chunk_size:
            statement = insert(ApiUsageEvent).values(chunk).on_conflict_do_nothing()
            result = session.execute(statement)
            inserted_count += max(result.rowcount or 0, 0)
            chunk.clear()

    if chunk:
        statement = insert(ApiUsageEvent).values(chunk).on_conflict_do_nothing()
        result = session.execute(statement)
        inserted_count += max(result.rowcount or 0, 0)
    return inserted_count
