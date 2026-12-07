"""Thread-safe round-robin & cooldown key pool for Mark AI Studio calls."""

from __future__ import annotations

import os
import threading
import time
from typing import Dict, List

from backend.app.config import settings

_LOCK = threading.Lock()
_RR_INDEX = 0
_COOLDOWN_UNTIL: Dict[str, float] = {}
_DEFAULT_COOLDOWN_SECONDS = 60.0


def get_ordered_chat_keys() -> List[str]:
    """Return configured AI Studio keys rotated round-robin, placing cooled-down keys last."""
    global _RR_INDEX
    keys: List[str] = list(getattr(settings, "configured_api_keys", None) or [])
    fallback = os.getenv("GEMINI_API_KEY") or getattr(settings, "GEMINI_API_KEY", None)
    if fallback and fallback not in keys:
        keys.insert(0, fallback)
    if not keys:
        return []

    now = time.monotonic()
    with _LOCK:
        start = _RR_INDEX % len(keys)
        _RR_INDEX = (_RR_INDEX + 1) % len(keys)
        rotated = keys[start:] + keys[:start]
        healthy = [k for k in rotated if _COOLDOWN_UNTIL.get(k, 0.0) <= now]
        cooling = [k for k in rotated if _COOLDOWN_UNTIL.get(k, 0.0) > now]
    return healthy + cooling


def mark_key_unhealthy(api_key: str, cooldown_seconds: float = _DEFAULT_COOLDOWN_SECONDS) -> None:
    """Temporarily cool down a key after 4xx/5xx/504/429 errors."""
    if not api_key:
        return
    with _LOCK:
        _COOLDOWN_UNTIL[api_key] = time.monotonic() + max(5.0, cooldown_seconds)
