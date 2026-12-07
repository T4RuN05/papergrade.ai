"""Thread-safe round-robin + cooldown API key pool for Mark chat & embeddings."""

from __future__ import annotations

import os
import threading
import time
from typing import Dict, List

from backend.app.config import settings

_lock = threading.Lock()
_rr_index = 0
_unhealthy_until: Dict[str, float] = {}


def get_ordered_chat_keys() -> List[str]:
    """Return configured AI Studio keys in round-robin order, healthy keys first."""
    global _rr_index

    keys: List[str] = []
    seen = set()

    # Primary: all keys configured in settings.configured_api_keys
    for k in getattr(settings, "configured_api_keys", []) or []:
        k_clean = (k or "").strip()
        if k_clean and k_clean not in seen:
            seen.add(k_clean)
            keys.append(k_clean)

    # Fallback: env GEMINI_API_KEY / settings.GEMINI_API_KEY
    env_key = (os.getenv("GEMINI_API_KEY") or getattr(settings, "GEMINI_API_KEY", None) or "").strip()
    if env_key and env_key not in seen:
        seen.add(env_key)
        keys.append(env_key)

    if not keys:
        return []

    now = time.monotonic()
    with _lock:
        start = _rr_index % len(keys)
        _rr_index = (_rr_index + 1) % len(keys)
        rotated = keys[start:] + keys[:start]
        healthy = [k for k in rotated if _unhealthy_until.get(k, 0.0) <= now]
        cooling = [k for k in rotated if _unhealthy_until.get(k, 0.0) > now]
        return healthy + cooling


def mark_key_unhealthy(api_key: str, cooldown_seconds: float = 60.0) -> None:
    """Put a failing key on cooldown so subsequent requests try healthy keys first."""
    if not api_key:
        return
    with _lock:
        _unhealthy_until[api_key] = time.monotonic() + cooldown_seconds
