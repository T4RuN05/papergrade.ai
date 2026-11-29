"""
Pricing calculation for Gemini API usage.
Calculates paid-equivalent cost estimates based on published Google AI Studio pricing per model tier.
"""

from datetime import date, datetime
from typing import Dict, Optional, Tuple

# Model-tier pricing per million tokens (USD)
# Vertex AI realtime Model Garden rates (USD / million tokens), checked 2026-11-29.
# Gemini 3.6/3.7/3.8 Flash intro input/output; cached input is a 95% discount.
MODEL_PRICING_PER_M: Dict[str, Dict[str, float]] = {
    "flash-lite": {"input": 0.30, "output": 2.50, "cached": 0.015},
    "flash": {"input": 0.75, "output": 3.75, "cached": 0.0375},
    "pro": {"input": 1.250, "output": 5.000, "cached": 0.3125},
}

DEFAULT_TIER = "flash"
FLASH_INPUT_PRICE_PER_M = MODEL_PRICING_PER_M[DEFAULT_TIER]["input"]
FLASH_OUTPUT_PRICE_PER_M = MODEL_PRICING_PER_M[DEFAULT_TIER]["output"]
FLASH_CACHED_PRICE_PER_M = MODEL_PRICING_PER_M[DEFAULT_TIER]["cached"]


_REALTIME_PRICING_TABLE_VERSION = "2026-11-29"


def _resolve_model_tier(model_name: str) -> str:
    normalized = (model_name or "").lower()
    # Match more specific tiers (flash-lite) before generic flash/pro
    for tier in ("flash-lite", "lite", "pro", "flash"):
        if tier in normalized:
            return "flash-lite" if tier == "lite" else tier
    return DEFAULT_TIER


def resolve_model_rates(model_name: str) -> Dict[str, float]:
    """Public accessor for the tier rate card (USD per million tokens)."""
    return _resolve_model_rates(model_name)


def _resolve_model_rates(model_name: str) -> Dict[str, float]:
    return MODEL_PRICING_PER_M[_resolve_model_tier(model_name)]


def realtime_pricing_version(model_name: str) -> str:
    """Rate-table key recorded with each realtime usage event.

    Derived from the same table that priced the row so a ledger row always
    says which rate card produced its ``estimated_cost_usd``.
    """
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
    # Thinking tokens are billed as output tokens in Gemini models
    output_count = max(0, (output_tokens or 0) + (thinking_tokens or 0))

    cost = (
        (input_count / 1_000_000.0) * rates["input"] +
        (cached_count / 1_000_000.0) * rates["cached"] +
        (output_count / 1_000_000.0) * rates["output"]
    )
    return round(cost, 6)


# Google Cloud Model Garden pricing, checked 2026-11-29. Batch inference is 50% off
# real-time rates; supported Gemini 3+ cached input receives a 95% total discount.
_VERTEX_BATCH_RATES_PER_M: Dict[str, Tuple[float, float]] = {
    "gemini-3.8-flash": (0.75, 3.75),
    "gemini-3.7-flash": (0.75, 3.75),
    "gemini-3.6-flash": (0.75, 3.75),
    "gemini-3.5-flash": (1.50, 9.00),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
}
_VERTEX_INTRO_PRICING_MODELS = {
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
}
_VERTEX_BATCH_PRICING_TABLE_VERSION = "2026-11-29"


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
    if model in _VERTEX_INTRO_PRICING_MODELS and pricing_date >= date(2027, 1, 1):
        input_rate *= 2
        output_rate *= 2
        schedule = "standard"
    elif model in _VERTEX_INTRO_PRICING_MODELS:
        schedule = "intro"
    else:
        schedule = "listed"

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


# Gemini Developer API batch pricing, checked 2026-11-29. ``batchGenerateContent``
# bills the same model tier at 50% of interactive rates; cached input keeps its
# 95% discount on top.
_AI_STUDIO_BATCH_PRICING_TABLE_VERSION = "2026-11-29"
_AI_STUDIO_BATCH_DISCOUNT = 0.5


def ai_studio_batch_pricing_version(model_name: str) -> str:
    """Rate-table key recorded with each AI Studio batch usage event."""
    return (
        f"ai-studio-batch-google-{_AI_STUDIO_BATCH_PRICING_TABLE_VERSION}-"
        f"{_resolve_model_tier(model_name)}"
    )


def estimate_ai_studio_batch_cost(
    *,
    model_name: str,
    input_tokens: Optional[int],
    output_tokens: Optional[int],
    thinking_tokens: Optional[int] = None,
    cached_tokens: Optional[int] = None,
) -> Tuple[Optional[float], str]:
    """Estimate one AI Studio batch request at 50% of the tier's interactive rate.

    Unknown models or incomplete usage stay explicitly unpriced instead of
    silently recording a zero cost with a real pricing version.
    """
    version = ai_studio_batch_pricing_version(model_name)
    if input_tokens is None or output_tokens is None:
        return None, "ai-studio-batch-usage-incomplete"
    counts = (input_tokens, output_tokens, thinking_tokens or 0, cached_tokens or 0)
    if any(
        isinstance(value, bool) or not isinstance(value, int) or value < 0
        for value in counts
    ) or (cached_tokens or 0) > input_tokens:
        return None, "ai-studio-batch-usage-invalid"

    rates = _resolve_model_rates(model_name)
    non_cached_input = input_tokens - (cached_tokens or 0)
    billable_output = output_tokens + (thinking_tokens or 0)
    cost = (
        (non_cached_input / 1_000_000.0) * rates["input"] * _AI_STUDIO_BATCH_DISCOUNT
        + ((cached_tokens or 0) / 1_000_000.0) * rates["cached"] * _AI_STUDIO_BATCH_DISCOUNT
        + (billable_output / 1_000_000.0) * rates["output"] * _AI_STUDIO_BATCH_DISCOUNT
    )
    return round(cost, 9), version
