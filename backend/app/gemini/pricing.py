"""
Pricing calculation for Gemini API usage.
Calculates paid-equivalent cost estimates based on published Google AI Studio pricing per model tier.

Two rate cards live here:
  * the Gemini tiers used by the real-time and Vertex Batch paths, and
  * the Vercel AI Gateway card for the OpenAI-compatible Qwen models wired through
    ``backend/app/gemini/ai_gateway.py``.
A model that is not on the Gemini card must never fall through to the default
``flash`` tier, because that silently prices a 5x-cheaper model at Gemini rates.
"""

from datetime import date, datetime
from typing import Dict, Optional, Tuple

# Model-tier pricing per million tokens (USD)
# Verified against actual GCP Billing Reports CSV (Oct–Dec 2026, ~Rs 92.8/USD):
# Gemini 3.6/3.7/3.8 Flash Global Online = $1.50 in / $7.50 out; cached input is 95% off.
MODEL_PRICING_PER_M: Dict[str, Dict[str, float]] = {
    "flash-lite": {"input": 0.30, "output": 2.50, "cached": 0.015},
    "flash": {"input": 1.50, "output": 7.50, "cached": 0.075},
    "pro": {"input": 1.250, "output": 5.000, "cached": 0.3125},
}

# Model-specific exact pricing overrides per million tokens (USD).
# Checked after AI Gateway models and before generic tier fallbacks so a
# lower-priced preview/variant model is never over-billed at the generic flash rate.
MODEL_SPECIFIC_PRICING_PER_M: Dict[str, Dict[str, float]] = {
    "gemini-3-flash-preview": {"input": 0.50, "output": 3.00, "cached": 0.05},
}

# Vercel AI Gateway rates (USD / million tokens), read from
# GET https://ai-gateway.vercel.sh/v1/models on 2026-12-02.
# These are the gateway's own per-token prices, so a ledger row priced here is
# comparable with the invoice rather than with a Gemini rate card.
AI_GATEWAY_PRICING_PER_M: Dict[str, Dict[str, float]] = {
    "alibaba/qwen3.8-flash": {"input": 0.15, "output": 0.47, "cached": 0.016},
    "alibaba/qwen3.8-omni-flash": {"input": 0.15, "output": 0.47, "cached": 0.016},
    "alibaba/qwen3.7-flash": {"input": 0.03, "output": 0.13, "cached": 0.006},
    "alibaba/qwen3.5-flash": {"input": 0.10, "output": 0.40, "cached": 0.010},
}

_AI_GATEWAY_PRICING_TABLE_VERSION = "2026-12-02"

DEFAULT_TIER = "flash"
FLASH_INPUT_PRICE_PER_M = MODEL_PRICING_PER_M[DEFAULT_TIER]["input"]
FLASH_OUTPUT_PRICE_PER_M = MODEL_PRICING_PER_M[DEFAULT_TIER]["output"]
FLASH_CACHED_PRICE_PER_M = MODEL_PRICING_PER_M[DEFAULT_TIER]["cached"]


_REALTIME_PRICING_TABLE_VERSION = "2026-12-31"


def is_ai_gateway_model(model_name: str) -> bool:
    """True when ``model_name`` is priced from the Vercel AI Gateway card."""
    return (model_name or "").strip().lower() in AI_GATEWAY_PRICING_PER_M


def _resolve_model_tier(model_name: str) -> str:
    normalized = (model_name or "").lower()
    # Match more specific tiers (flash-lite) before generic flash/pro
    for tier in ("flash-lite", "lite", "pro", "flash"):
        if tier in normalized:
            return "flash-lite" if tier == "lite" else tier
    return DEFAULT_TIER


def _resolve_model_rates(model_name: str) -> Dict[str, float]:
    normalized = (model_name or "").strip().lower()
    gateway_rates = AI_GATEWAY_PRICING_PER_M.get(normalized)
    if gateway_rates is not None:
        return gateway_rates
    specific_rates = MODEL_SPECIFIC_PRICING_PER_M.get(normalized)
    if specific_rates is not None:
        return specific_rates
    return MODEL_PRICING_PER_M[_resolve_model_tier(model_name)]


def realtime_pricing_version(model_name: str) -> str:
    """Rate-table key recorded with each realtime usage event.

    Derived from the same table that priced the row so a ledger row always
    says which rate card produced its ``estimated_cost_usd``.
    """
    normalized = (model_name or "").strip().lower()
    if is_ai_gateway_model(model_name):
        return (
            f"vercel-ai-gateway-{_AI_GATEWAY_PRICING_TABLE_VERSION}-"
            f"{normalized}"
        )
    if normalized in MODEL_SPECIFIC_PRICING_PER_M:
        return (
            f"vertex-realtime-google-{_REALTIME_PRICING_TABLE_VERSION}-"
            f"{normalized}"
        )
    return (
        f"vertex-realtime-google-{_REALTIME_PRICING_TABLE_VERSION}-"
        f"{_resolve_model_tier(model_name)}"
    )


def calculate_paid_equivalent_cost(
    input_tokens: int = 0,
    output_tokens: int = 0,
    cached_tokens: int = 0,
    thinking_tokens: int = 0,
    model_name: str = "gemini-3.8-flash"
) -> float:
    """
    Computes the estimated paid-equivalent cost in USD based on model tier.
    Returns float rounded to 6 decimal places.
    """
    rates = _resolve_model_rates(model_name)
    input_count = max(0, (input_tokens or 0) - (cached_tokens or 0))
    cached_count = max(0, cached_tokens or 0)
    if is_ai_gateway_model(model_name):
        # Gateway reasoning tokens are already counted inside completion_tokens;
        # adding them again double-bills the row.
        output_count = max(0, output_tokens or 0)
    else:
        # Thinking tokens are billed as output tokens in Gemini models
        output_count = max(0, (output_tokens or 0) + (thinking_tokens or 0))

    cost = (
        (input_count / 1_000_000.0) * rates["input"] +
        (cached_count / 1_000_000.0) * rates["cached"] +
        (output_count / 1_000_000.0) * rates["output"]
    )
    return round(cost, 6)


# Verified against actual GCP Billing Reports CSV (Oct–Dec 2026):
# Gemini 3.6/3.7/3.8 Flash online standard = $1.50 / $7.50 per 1M.
# Batch inference is 50% off real-time rates ($0.75 / $3.75 per 1M global);
# supported Gemini 3+ cached input receives a 95% total discount.
_VERTEX_BATCH_RATES_PER_M: Dict[str, Tuple[float, float]] = {
    "gemini-3.8-flash": (1.50, 7.50),
    "gemini-3.7-flash": (1.50, 7.50),
    "gemini-3.6-flash": (1.50, 7.50),
    "gemini-3.5-flash": (1.50, 9.00),
    "gemini-3-flash-preview": (0.50, 3.00),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
}
_VERTEX_INTRO_PRICING_MODELS = {
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
}
_VERTEX_BATCH_PRICING_TABLE_VERSION = "2026-12-31"


def estimate_vertex_batch_cost(
    *,
    model_name: str,
    input_tokens: Optional[int],
    output_tokens: Optional[int],
    thinking_tokens: Optional[int],
    cached_tokens: Optional[int],
    location: Optional[str],
    submitted_at: Optional[str],
) -> Tuple[Optional[float], str]:
    """Estimate a Vertex Batch request cost; unknown rates or usage remain unpriced."""
    model = (model_name or "").strip().lower()
    rates = _VERTEX_BATCH_RATES_PER_M.get(model)
    if rates is None:
        return None, "vertex-batch-unpriced-model"

    if input_tokens is None or output_tokens is None or cached_tokens is None:
        return None, "vertex-batch-usage-incomplete"
    token_counts = (input_tokens, output_tokens, thinking_tokens, cached_tokens)
    if any(
        isinstance(value, bool) or not isinstance(value, int) or value < 0
        for value in token_counts
        if value is not None
    ) or cached_tokens > input_tokens:
        return None, "vertex-batch-usage-invalid"

    if not location or not submitted_at:
        return None, "vertex-batch-pricing-context-incomplete"
    try:
        pricing_date = datetime.fromisoformat(
            submitted_at.replace("Z", "+00:00")
        ).date()
    except (TypeError, ValueError):
        return None, "vertex-batch-pricing-context-invalid"

    is_global = location.strip().lower() == "global"
    region_multiplier = 1.0 if is_global else 1.1
    input_rate, output_rate = rates
    schedule = "standard" if model in _VERTEX_INTRO_PRICING_MODELS else "listed"

    non_cached_input = input_tokens - cached_tokens
    billable_output = output_tokens + (thinking_tokens or 0)
    cost = (
        (non_cached_input * input_rate * 0.5)
        + (cached_tokens * input_rate * 0.05)
        + (billable_output * output_rate * 0.5)
    ) / 1_000_000.0 * region_multiplier
    location_label = "global" if is_global else "regional"
    pricing_version = (
        f"vertex-batch-google-{_VERTEX_BATCH_PRICING_TABLE_VERSION}-"
        f"{location_label}-{schedule}"
    )
    return round(cost, 9), pricing_version
