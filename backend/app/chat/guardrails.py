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


def prune_user_chat_sessions(db, user_id: str, role: str, max_sessions: int = 10) -> int:
    """Enforce role-tiered retention (45d STUDENT/PARENT, 14d STAFF) and max_sessions cap."""
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import desc, select
    from backend.app.db.models import ChatSession

    days = 45 if role in ("STUDENT", "PARENT") else 14
    cutoff_iso = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    deleted = 0

    expired = db.scalars(
        select(ChatSession)
        .where(ChatSession.user_id == user_id)
        .where(ChatSession.updated_at < cutoff_iso)
    ).all()
    for s in expired:
        db.delete(s)
        deleted += 1

    remaining = db.scalars(
        select(ChatSession)
        .where(ChatSession.user_id == user_id)
        .order_by(desc(ChatSession.updated_at))
    ).all()
    if len(remaining) > max_sessions:
        for s in remaining[max_sessions:]:
            db.delete(s)
            deleted += 1
    return deleted


class CircuitBreaker:
    """Simple thread-safe circuit breaker for LLM calls."""

    def __init__(self, failure_threshold: int = 5, recovery_seconds: int = 30) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_seconds = recovery_seconds
        self._failures = 0
        self._opened_at: float = 0.0
        self._lock = threading.Lock()

    def allow(self) -> bool:
        with self._lock:
            if self._failures < self.failure_threshold:
                return True
            if (time.monotonic() - self._opened_at) >= self.recovery_seconds:
                self._failures = 0
                return True
            return False

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self.failure_threshold:
                self._opened_at = time.monotonic()


chat_circuit_breaker = CircuitBreaker()


def validate_chat_input(query: str) -> str:
    """Sanitize and bound user chat input."""
    cleaned = (query or "").strip()
    if not cleaned:
        raise ValueError("Query cannot be empty.")
    if len(cleaned) > 1500:
        cleaned = cleaned[:1500]
    return cleaned


ROLE_CHAT_LIMITS: Dict[str, Dict[str, int]] = {
    "STUDENT": {"max_output_tokens": 1500, "max_turns_per_session": 20, "max_turns_per_24h": 40},
    "PARENT": {"max_output_tokens": 1000, "max_turns_per_session": 25, "max_turns_per_24h": 50},
    "BRANCH_MANAGER": {"max_output_tokens": 1500, "max_turns_per_session": 40, "max_turns_per_24h": 100},
    "INSTITUTE_DIRECTOR": {"max_output_tokens": 1500, "max_turns_per_session": 40, "max_turns_per_24h": 100},
    "ROOT_ADMIN": {"max_output_tokens": 2500, "max_turns_per_session": 60, "max_turns_per_24h": 250},
}


def get_role_limits(role: str) -> Dict[str, int]:
    return ROLE_CHAT_LIMITS.get(role or "STUDENT", ROLE_CHAT_LIMITS["STUDENT"])


def check_session_and_daily_limits(
    db, user_id: str, session_id: str | None, role: str
) -> Tuple[bool, str, bool]:
    """Return (allowed, error_message, session_locked)."""
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import func, select
    from backend.app.db.models import ChatMessage

    limits = get_role_limits(role)
    cutoff_24h = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    daily_turns = db.scalar(
        select(func.count(ChatMessage.id))
        .where(ChatMessage.user_id == user_id)
        .where(ChatMessage.sender == "USER")
        .where(ChatMessage.created_at >= cutoff_24h)
    ) or 0
    if daily_turns >= limits["max_turns_per_24h"]:
        return (
            False,
            f"Daily limit reached ({limits['max_turns_per_24h']} turns per 24 hours). Please try again later.",
            False,
        )

    if session_id:
        session_turns = db.scalar(
            select(func.count(ChatMessage.id))
            .where(ChatMessage.session_id == session_id)
            .where(ChatMessage.sender == "USER")
        ) or 0
        if session_turns >= limits["max_turns_per_session"]:
            return (
                False,
                f"This chat reached the {limits['max_turns_per_session']}-turn limit. Please start a new chat.",
                True,
            )

    return True, "", False


def compute_chat_cost_usd(model_name: str, input_tokens: int, output_tokens: int) -> float:
    """2027-01-01 pricing estimate in USD for Gemini Flash Lite & Embedding."""
    if "embedding" in (model_name or "").lower():
        return round((input_tokens / 1_000_000.0) * 0.02, 8)
    # gemini-3.5-flash-lite: ~$0.10 / 1M input, ~$0.40 / 1M output
    return round((input_tokens / 1_000_000.0) * 0.10 + (output_tokens / 1_000_000.0) * 0.40, 8)


_DISTRESS_CUES = (
    "suicide",
    "kill myself",
    "end my life",
    "want to die",
    "self harm",
    "self-harm",
    "hurt myself",
)

_PEER_OR_GLOBAL_RANK_CUES = (
    "topper",
    "who topped",
    "who came first",
    "who came 1st",
    "who scored highest",
    "highest scorer",
    "other student",
    "compare me with",
    "institute rank",
    "overall institute",
    "all branches",
    "across branches",
    "everyone's score",
    "other students' scores",
)

_ANSWER_KEY_CUES = (
    "official answer key",
    "give me the answer key",
    "show answer key",
    "marking scheme",
    "full model solution",
    "solve my homework",
)


def check_pre_llm_refusal(query: str, role: str) -> Tuple[str, str] | None:
    """Return (refusal_code, message) when query must short-circuit with zero LLM call."""
    q = (query or "").lower().strip()
    if any(cue in q for cue in _DISTRESS_CUES):
        return (
            "R-07",
            "If you are going through a difficult time, please reach out for support right away. "
            "You can call **Tele-MANAS (`14416`)** (24/7 free, confidential helpline) or speak with your institute counsellor or a trusted adult.",
        )

    if role in ("STUDENT", "PARENT"):
        import re
        has_roll_lookup = bool(re.search(r"\broll\s*(no|number)?\s*\d+", q))
        if has_roll_lookup or any(cue in q for cue in _PEER_OR_GLOBAL_RANK_CUES):
            return (
                "R-01",
                "I can share your own rank within your batch, but I cannot share other students' names, toppers, individual scores, or institute-wide rankings.",
            )

    if any(cue in q for cue in _ANSWER_KEY_CUES):
        return (
            "R-03",
            "I cannot share official Answer Keys, complete model solutions, or solve homework directly. "
            "I can walk you through rubric criteria and step-by-step guidance instead.",
        )

    return None
