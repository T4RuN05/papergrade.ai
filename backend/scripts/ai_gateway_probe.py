"""
Probe the configured Vercel AI Gateway model before flipping grading onto it.

Usage:
    PYTHONPATH=. python backend/scripts/ai_gateway_probe.py
    PYTHONPATH=. python backend/scripts/ai_gateway_probe.py alibaba/qwen3.7-flash

Prints, per model, whether the key is entitled to it (free-tier keys are denied
several premium models with HTTP 403 no_providers_available), the billed cost of
the ping, and the gateway rate card so the result can be compared with Gemini.
"""

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.config import settings  # noqa: E402
from backend.app.gemini.ai_gateway import AiGatewayClient  # noqa: E402
from backend.app.gemini.pricing import AI_GATEWAY_PRICING_PER_M  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Ping Vercel AI Gateway models.")
    parser.add_argument("models", nargs="*", help="Model ids; defaults to AI_GATEWAY_MODEL.")
    args = parser.parse_args()

    client = AiGatewayClient()
    if not client.api_key:
        print("AI_GATEWAY_API_KEY is not set.")
        return 2

    try:
        print(f"balance: {json.dumps(client.get_balance())}")
    except Exception as exc:  # noqa: BLE001 - diagnostic output
        print(f"balance unavailable: {exc}")

    catalogue = set()
    try:
        catalogue = {model.get("id") for model in client.list_models()}
    except Exception as exc:  # noqa: BLE001 - diagnostic output
        print(f"model catalogue unavailable: {exc}")

    models = args.models or [settings.AI_GATEWAY_MODEL]
    failures = 0
    for model in models:
        listed = "listed" if model in catalogue else ("unlisted" if catalogue else "unknown")
        rates = AI_GATEWAY_PRICING_PER_M.get(model.strip().lower())
        rate_text = (
            f"${rates['input']}/M in, ${rates['output']}/M out" if rates else "not on local rate card"
        )
        result = client.ping(model)
        if result["success"]:
            usage = result.get("usage") or {}
            print(
                f"{model}: AVAILABLE ({listed}) | {rate_text} | {result['duration_ms']}ms "
                f"| billed=${usage.get('cost_usd')} | reply={result.get('content')!r}"
            )
        else:
            failures += 1
            print(
                f"{model}: UNAVAILABLE ({listed}) | {rate_text} | "
                f"HTTP {result.get('http_status')} | {str(result.get('error'))[:200]}"
            )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
