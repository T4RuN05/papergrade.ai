"""Shared helpers for per-question revaluation decisions.

A revaluation request stores the challenged questions as a JSON array of tokens.
Modern clients send answer-level tokens (``Q4.1``); legacy requests may carry a
parent token (``Q4``). These helpers keep matching rules identical everywhere.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence

from backend.app.config import settings


def parse_window_timestamp(value: Any) -> Optional[datetime]:
    """Parse a stored ISO timestamp into an aware UTC datetime."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def revaluation_window_closes_at(exam: Any, fallback_start: Any = None) -> Optional[datetime]:
    """Effective revaluation deadline for an exam.

    The default window is ``REVALUATION_WINDOW_DAYS`` days after publication.
    ``Exam.revaluation_window_until`` is an operational override that can reopen
    or extend the window without rewriting the historical publication timestamp.
    """
    closes: List[datetime] = []
    published = parse_window_timestamp(getattr(exam, "published_at", None))
    if published:
        closes.append(published + timedelta(days=settings.REVALUATION_WINDOW_DAYS))
    fallback = parse_window_timestamp(fallback_start)
    if fallback:
        closes.append(fallback + timedelta(days=settings.REVALUATION_WINDOW_DAYS))
    override = parse_window_timestamp(getattr(exam, "revaluation_window_until", None))
    if override:
        closes.append(override)
    return max(closes) if closes else None


def normalize_token(value: Any) -> str:
    """Case/space-insensitive canonical form of a question token."""
    return str(value or "").strip().upper().replace(" ", "")


def request_question_tokens(reval: Any) -> List[str]:
    """Return the requested question tokens for a RevaluationRequest."""
    raw = getattr(reval, "question_ids_json", None)
    if raw is None and isinstance(reval, dict):
        raw = reval.get("question_ids_json")
    if isinstance(raw, (list, tuple)):
        parsed = list(raw)
    else:
        try:
            parsed = json.loads(raw or "[]")
        except Exception:
            parsed = []
    if not isinstance(parsed, list):
        return []
    tokens: List[str] = []
    seen = set()
    for item in parsed:
        token = str(item or "").strip()
        key = normalize_token(token)
        if token and key not in seen:
            seen.add(key)
            tokens.append(token)
    return tokens


def token_matches_answer(token: Any, answer_question_id: Any) -> bool:
    """True when a requested token refers to an answer.

    Exact match first, then parent-token match on a dot boundary so ``Q4``
    covers ``Q4.1`` / ``Q4.2`` but ``Q1`` never covers ``Q11``.
    """
    t = normalize_token(token)
    a = normalize_token(answer_question_id)
    if not t or not a:
        return False
    if t == a:
        return True
    return a.startswith(t + ".")


def token_for_answer(tokens: Sequence[str], answer_question_id: Any) -> Optional[str]:
    """Return the request token that covers ``answer_question_id``."""
    for token in tokens:
        if token_matches_answer(token, answer_question_id):
            return token
    return None


def decision_for_token(decisions: Iterable[Any], token: Any) -> Optional[Any]:
    key = normalize_token(token)
    if not key:
        return None
    for decision in decisions:
        if normalize_token(getattr(decision, "question_id", None)) == key:
            return decision
    return None


def decision_for_answer(decisions: Iterable[Any], tokens: Sequence[str], answer_question_id: Any) -> Optional[Any]:
    token = token_for_answer(tokens, answer_question_id)
    return decision_for_token(decisions, token) if token else None


def resolved_tokens(decisions: Iterable[Any]) -> set:
    return {
        normalize_token(getattr(decision, "question_id", None))
        for decision in decisions
        if getattr(decision, "question_id", None)
    }


def is_fully_resolved(tokens: Sequence[str], decisions: Iterable[Any]) -> bool:
    if not tokens:
        return False
    done = resolved_tokens(decisions)
    return all(normalize_token(token) in done for token in tokens)


def aggregate_decision(decisions: Iterable[Any]) -> str:
    decisions = list(decisions)
    if any(getattr(d, "decision", None) == "MARKS_REVISED" for d in decisions):
        return "MARKS_REVISED"
    return "MARKS_UPHELD"


def serialize_decision(decision: Any) -> Dict[str, Any]:
    return {
        "id": getattr(decision, "id", None),
        "request_id": getattr(decision, "request_id", None),
        "question_id": getattr(decision, "question_id", None),
        "decision": getattr(decision, "decision", None),
        "revised_marks": getattr(decision, "revised_marks", None),
        "reviewer_notes": getattr(decision, "reviewer_notes", None),
        "delta_marks": getattr(decision, "delta_marks", None),
        "resolved_by": getattr(decision, "resolved_by", None),
        "resolved_at": getattr(decision, "resolved_at", None),
        "created_at": getattr(decision, "created_at", None),
    }


def question_progress(tokens: Sequence[str], decisions: Iterable[Any]) -> Dict[str, Any]:
    decisions = list(decisions)
    done = resolved_tokens(decisions)
    resolved_count = sum(1 for token in tokens if normalize_token(token) in done)
    return {
        "total_questions": len(tokens),
        "resolved_questions": resolved_count,
        "fully_resolved": bool(tokens) and resolved_count == len(tokens),
    }
