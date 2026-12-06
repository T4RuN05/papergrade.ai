"""VPS Memory & Concurrency Guardrails for Multi-Role RAG Assistant.

Enforces:
1. ModeController (NORMAL | LIMITED | DEGRADED) based on process RSS via psutil
   (1100 MB -> LIMITED, 1400 MB -> DEGRADED) and PersistentQueueWorker state.
2. Per-user sliding-window rate limiter.
"""

import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Literal, Tuple

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None  # type: ignore

ChatMode = Literal["NORMAL", "LIMITED", "DEGRADED"]

RSS_LIMITED_MB = 1100.0
RSS_DEGRADED_MB = 1400.0


class ModeController:
    """Evaluates current VPS health to determine chat operating mode."""

    @staticmethod
    def get_rss_mb() -> float:
        if psutil is None:
            return 0.0
        try:
            proc = psutil.Process()
            return proc.memory_info().rss / (1024.0 * 1024.0)
        except Exception:
            return 0.0

    @staticmethod
    def is_grading_active() -> bool:
        try:
            from backend.app.services.queue_worker import PersistentQueueWorker

            worker = getattr(PersistentQueueWorker, "_instance", None)
            if worker is not None:
                return bool(getattr(worker, "_running", False) and not getattr(worker, "_dormant", True))
        except Exception:
            pass
        return False

    @classmethod
    def get_mode(cls) -> Tuple[ChatMode, float, bool]:
        rss_mb = cls.get_rss_mb()
        grading_active = cls.is_grading_active()
        if rss_mb >= RSS_DEGRADED_MB or grading_active:
            return "DEGRADED", round(rss_mb, 1), grading_active
        if rss_mb >= RSS_LIMITED_MB:
            return "LIMITED", round(rss_mb, 1), grading_active
        return "NORMAL", round(rss_mb, 1), grading_active


class SlidingWindowRateLimiter:
    """Thread-safe per-user sliding-window rate limiter."""

    def __init__(self, window_seconds: int = 60) -> None:
        self.window_seconds = window_seconds
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check_and_record(self, user_id: str, max_requests: int) -> Tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            q = self._hits[user_id]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= max_requests:
                retry_after = max(1, int(self.window_seconds - (now - q[0])) + 1)
                return False, retry_after
            q.append(now)
            return True, 0


chat_rate_limiter = SlidingWindowRateLimiter(window_seconds=60)
