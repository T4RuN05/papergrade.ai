from contextlib import contextmanager

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db.models import ApiUsageEvent
import backend.app.services.usage_service as usage_service_module
from backend.app.services.usage_service import UsageService
from backend.app.services.usage_service import usage_service
from backend.app.gemini.pricing import calculate_paid_equivalent_cost

def test_pricing_calculation():
    # 2,000 input tokens, 500 output tokens, 0 cached
    cost = calculate_paid_equivalent_cost(input_tokens=2000, output_tokens=500)
    # Verified GCP realtime Flash rates: (2000 / 1M) * 1.50 + (500 / 1M) * 7.50
    assert cost == pytest.approx(0.00675)

def test_batch_projections_40_and_50(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    ApiUsageEvent.__table__.create(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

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

    metrics = usage_service.get_usage_metrics()
    assert "projections" in metrics
    proj_40 = metrics["projections"]["batch_40"]
    proj_50 = metrics["projections"]["batch_50"]

    assert proj_40["batch_size"] == 40
    assert proj_50["batch_size"] == 50

    # Total calls include batch size + 1 setup + retries
    assert proj_40["total_calls_including_retries"] >= 41
    assert proj_50["total_calls_including_retries"] >= 51

    # Average and conservative costs exist
    assert proj_40["average_case"]["cost_usd"] > 0
    assert proj_40["conservative_case"]["cost_usd"] >= proj_40["average_case"]["cost_usd"]

    # Feasibility metrics
    assert "feasibility" in proj_40
    assert "min_pacing_minutes" in proj_40["feasibility"]
    assert proj_40["feasibility"]["min_pacing_minutes"] >= 1
    engine.dispose()
