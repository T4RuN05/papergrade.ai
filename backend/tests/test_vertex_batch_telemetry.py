from contextlib import contextmanager
from types import SimpleNamespace

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backend.app.db.models import ApiUsageEvent
from backend.app.gemini.pricing import estimate_vertex_batch_cost
from backend.app.services.vertex_batch import extract_vertex_batch_usage_metadata
from backend.app.services.vertex_batch_telemetry import persist_vertex_batch_usage_events
from backend.app.services.usage_service import UsageService
import backend.app.services.usage_service as usage_service_module


def test_extract_batch_usage_metadata_preserves_missing_values():
    assert extract_vertex_batch_usage_metadata({"key": "test-submission"}) == {
        "input_tokens": None,
        "output_tokens": None,
        "total_tokens": None,
        "thinking_tokens": None,
        "cached_tokens": None,
    }

    usage = extract_vertex_batch_usage_metadata(
        {
            "response": {
                "usageMetadata": {
                    "promptTokenCount": 100,
                    "candidatesTokenCount": 20,
                    "totalTokenCount": 125,
                    "thoughtsTokenCount": 5,
                }
            }
        }
    )

    assert usage == {
        "input_tokens": 100,
        "output_tokens": 20,
        "total_tokens": 125,
        "thinking_tokens": 5,
        "cached_tokens": 0,
    }


def test_vertex_batch_cost_uses_batch_cache_and_regional_rates():
    common = {
        "model_name": "gemini-3.8-flash",
        "input_tokens": 100,
        "output_tokens": 20,
        "thinking_tokens": 10,
        "cached_tokens": 40,
        "submitted_at": "2026-11-29T20:00:00+00:00",
    }
    global_cost, global_version = estimate_vertex_batch_cost(
        **common,
        location="global",
    )
    regional_cost, regional_version = estimate_vertex_batch_cost(
        **common,
        location="us-central1",
    )

    assert global_cost == 0.0001605
    assert regional_cost == 0.00017655
    assert "global" in global_version
    assert "standard" in global_version
    assert "regional" in regional_version

    future_cost, future_version = estimate_vertex_batch_cost(
        **{**common, "submitted_at": "2027-01-01T00:00:00+00:00"},
        location="global",
    )
    assert future_cost == global_cost
    assert "standard" in future_version


def test_vertex_batch_usage_events_are_idempotent_and_keep_unknown_cost_null():
    engine = create_engine("sqlite:///:memory:")
    ApiUsageEvent.__table__.create(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    run = SimpleNamespace(
        id="vbr_test_01",
        exam_id="exam_test_institute_batch_telemetry",
        provider_job_name="projects/test/locations/global/batchPredictionJobs/test-job",
        model_name="gemini-3.8-flash",
        provider_location="global",
        submitted_at="2026-11-29T20:00:00+00:00",
    )
    records = [
        {
            "key": "test-submission-known",
            "response": {
                "usageMetadata": {
                    "promptTokenCount": 100,
                    "candidatesTokenCount": 20,
                    "totalTokenCount": 125,
                    "thoughtsTokenCount": 5,
                }
            },
        },
        {
            "key": "test-submission-unknown",
            "response": {"candidates": []},
        },
        {
            "key": "test-submission-failed",
            "status": {"code": 13, "message": "provider failure"},
            "response": {
                "usageMetadata": {
                    "promptTokenCount": 100,
                    "candidatesTokenCount": 20,
                    "totalTokenCount": 120,
                }
            },
        },
    ]

    with factory() as session:
        inserted = persist_vertex_batch_usage_events(
            session,
            run=run,
            records=records,
            request_mapping={
                "test-submission-known": "test-submission-known",
                "test-submission-unknown": "test-submission-unknown",
                "test-submission-failed": "test-submission-failed",
            },
        )
        session.commit()
        assert inserted == 3

        duplicates = persist_vertex_batch_usage_events(
            session,
            run=run,
            records=records,
            request_mapping={
                "test-submission-known": "test-submission-known",
                "test-submission-unknown": "test-submission-unknown",
                "test-submission-failed": "test-submission-failed",
            },
        )
        session.commit()
        assert duplicates == 0

        events = session.scalars(
            select(ApiUsageEvent).order_by(ApiUsageEvent.provider_request_key)
        ).all()

    assert len(events) == 3
    events_by_key = {event.provider_request_key: event for event in events}
    known = events_by_key["test-submission-known"]
    failed = events_by_key["test-submission-failed"]
    unknown = events_by_key["test-submission-unknown"]
    assert known.request_purpose == "STUDENT_GRADING_BATCH"
    assert known.input_tokens == 100
    assert known.output_tokens == 20
    assert known.thinking_tokens == 5
    assert known.estimated_cost_usd is not None
    assert known.provider_job_name == run.provider_job_name
    assert known.provider_location == "global"
    assert failed.success == 0
    assert failed.input_tokens == 100
    assert failed.estimated_cost_usd is None
    assert unknown.input_tokens is None
    assert unknown.estimated_cost_usd is None

    engine.dispose()


def test_usage_metrics_count_batch_cost_without_polluting_latency(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    ApiUsageEvent.__table__.create(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    with factory() as session:
        session.add_all(
            [
                ApiUsageEvent(
                    id="use_test_realtime",
                    timestamp="2026-11-29T21:00:00+00:00",
                    exam_id="exam_test_institute_batch_telemetry",
                    request_purpose="STUDENT_GRADING",
                    model_name="gemini-3.8-flash",
                    input_tokens=100,
                    output_tokens=20,
                    total_tokens=120,
                    thinking_tokens=0,
                    cached_tokens=0,
                    duration_ms=100,
                    success=1,
                    retry_attempt=0,
                    estimated_cost_usd=0.0001,
                    pricing_version="test-realtime",
                    is_mock=0,
                    is_paid_tier=1,
                ),
                ApiUsageEvent(
                    id="use_test_batch",
                    timestamp="2026-11-29T21:01:00+00:00",
                    exam_id="exam_test_institute_batch_telemetry",
                    provider_job_name="projects/test/locations/global/batchPredictionJobs/test-job",
                    provider_request_key="test-submission",
                    request_purpose="STUDENT_GRADING_BATCH",
                    model_name="gemini-3.8-flash",
                    input_tokens=100,
                    output_tokens=20,
                    total_tokens=120,
                    thinking_tokens=0,
                    cached_tokens=0,
                    duration_ms=0,
                    success=1,
                    retry_attempt=0,
                    estimated_cost_usd=None,
                    pricing_version="vertex-batch-usage-incomplete",
                    is_mock=0,
                    is_paid_tier=1,
                ),
            ]
        )
        session.commit()

    @contextmanager
    def local_session():
        with factory() as session:
            yield session

    monkeypatch.setattr(usage_service_module, "get_session", local_session)
    monkeypatch.setattr(
        UsageService,
        "get_quota_settings",
        staticmethod(
            lambda: {
                "rpm_limit": 15,
                "tpm_limit": 1_000_000,
                "rpd_limit": 1_500,
            }
        ),
    )

    metrics = UsageService.get_usage_metrics(exam_id="exam_test_institute_batch_telemetry")

    assert metrics["summary"]["total_requests"] == 2
    assert metrics["summary"]["priced_request_count"] == 1
    assert metrics["summary"]["unpriced_request_count"] == 1
    assert metrics["latency"]["average_ms"] == 100
    assert metrics["gcp_paid"]["avg_latency_ms"] == 100
    assert metrics["gcp_paid"]["unpriced_request_count"] == 1
    batch_event = next(
        event
        for event in metrics["recent_events"]
        if event["request_purpose"] == "STUDENT_GRADING_BATCH"
    )
    assert batch_event["duration_ms"] is None

    engine.dispose()


def test_usage_metrics_leave_missing_batch_tokens_and_cost_unknown(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    ApiUsageEvent.__table__.create(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    with factory() as session:
        session.add(
            ApiUsageEvent(
                id="use_test_batch_unknown",
                timestamp="2026-11-29T21:00:00+00:00",
                exam_id="exam_test_institute_batch_telemetry",
                provider_job_name="projects/test/locations/global/batchPredictionJobs/test-job",
                provider_request_key="test-submission-unknown",
                request_purpose="STUDENT_GRADING_BATCH",
                model_name="gemini-3.8-flash",
                duration_ms=0,
                success=1,
                retry_attempt=0,
                estimated_cost_usd=None,
                pricing_version="vertex-batch-usage-incomplete",
                is_mock=0,
                is_paid_tier=1,
            )
        )
        session.commit()

    @contextmanager
    def local_session():
        with factory() as session:
            yield session

    monkeypatch.setattr(usage_service_module, "get_session", local_session)
    monkeypatch.setattr(
        UsageService,
        "get_quota_settings",
        staticmethod(
            lambda: {
                "rpm_limit": 15,
                "tpm_limit": 1_000_000,
                "rpd_limit": 1_500,
            }
        ),
    )

    metrics = UsageService.get_usage_metrics(exam_id="exam_test_institute_batch_telemetry")

    assert metrics["per_paper_metrics"]["sample_count"] == 0
    assert metrics["per_paper_metrics"]["avg_input_tokens"] is None
    assert metrics["per_paper_metrics"]["avg_output_tokens"] is None
    assert metrics["per_paper_metrics"]["avg_total_tokens"] is None
    assert metrics["per_paper_metrics"]["avg_cost_usd"] is None
    assert metrics["summary"]["total_estimated_cost_usd"] == 0
    assert metrics["summary"]["unpriced_request_count"] == 1

    engine.dispose()


def test_gemini_3_flash_preview_exact_batch_and_realtime_pricing():
    from backend.app.gemini.pricing import (
        calculate_paid_equivalent_cost,
        realtime_pricing_version,
    )

    common = {
        "model_name": "gemini-3-flash-preview",
        "input_tokens": 1_000_000,
        "output_tokens": 1_000_000,
        "thinking_tokens": 0,
        "cached_tokens": 0,
        "submitted_at": "2026-12-31T10:00:00+00:00",
    }
    global_cost, global_version = estimate_vertex_batch_cost(**common, location="global")
    regional_cost, regional_version = estimate_vertex_batch_cost(
        **common, location="us-central1"
    )
    assert global_cost == 1.75  # $0.25 in + $1.50 out
    assert regional_cost == 1.925  # 1.1x regional
    assert "global-listed" in global_version
    assert "regional-listed" in regional_version

    cached_cost, _ = estimate_vertex_batch_cost(
        **{**common, "cached_tokens": 500_000, "output_tokens": 0},
        location="global",
    )
    # 500k non-cached @ $0.25/M = $0.125 + 500k cached @ $0.025/M = $0.0125
    assert cached_cost == 0.1375

    rt_cost = calculate_paid_equivalent_cost(
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        cached_tokens=0,
        thinking_tokens=0,
        model_name="gemini-3-flash-preview",
    )
    assert rt_cost == 3.5  # $0.50 in + $3.00 out
    assert realtime_pricing_version("gemini-3-flash-preview").endswith(
        "gemini-3-flash-preview"
    )

