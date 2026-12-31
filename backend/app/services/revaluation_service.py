"""Shared helpers for per-question revaluation decisions.

A revaluation request stores the challenged questions as a JSON array of tokens.
Modern clients send answer-level tokens (``Q4.1``); legacy requests may carry a
parent token (``Q4``). These helpers keep matching rules identical everywhere.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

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


def revaluation_window_closes_at(
    exam: Any,
    fallback_start: Any = None,
    window_days: Optional[int] = None,
) -> Optional[datetime]:
    """Effective revaluation deadline for an exam.

    The default window is ``window_days`` (or ``REVALUATION_WINDOW_DAYS``) days
    after publication. ``Exam.revaluation_window_until`` is an operational
    override that can reopen or extend the window without rewriting the
    historical publication timestamp.
    """
    eff_days = (
        int(window_days)
        if window_days is not None
        else settings.REVALUATION_WINDOW_DAYS
    )
    closes: List[datetime] = []
    published = parse_window_timestamp(getattr(exam, "published_at", None))
    if published:
        closes.append(published + timedelta(days=eff_days))
    fallback = parse_window_timestamp(fallback_start)
    if fallback:
        closes.append(fallback + timedelta(days=eff_days))
    override = parse_window_timestamp(getattr(exam, "revaluation_window_until", None))
    if override:
        closes.append(override)
    return max(closes) if closes else None


def normalize_token(value: Any) -> str:
    """Case/space-insensitive canonical form of a question token."""
    return str(value or "").strip().upper().replace(" ", "")


def _clean_subquestion_part(base: Any, sub: Any) -> str:
    """Strip a redundant parent question prefix from a sub-question token."""
    base_token = normalize_token(base)
    raw = str(sub or "").strip()
    if not raw:
        return ""
    if not base_token:
        return normalize_token(raw)
    upper = raw.upper()
    if upper == base_token:
        return ""
    if upper.startswith(base_token + "("):
        raw = raw[len(base_token):].strip()
    elif upper.startswith(base_token + ".") or upper.startswith(base_token + "-") \
            or upper.startswith(base_token + "_") or upper.startswith(base_token + " "):
        raw = raw[len(base_token):].lstrip(" .-_/").strip()
    elif upper.startswith(base_token):
        # Fused suffix like ``Q1a`` is redundant, but keep ``Q10`` distinct.
        rest = raw[len(base_token):]
        if rest and not rest[0].isdigit():
            raw = rest.strip()
    if raw.startswith("(") and raw.endswith(")"):
        raw = raw[1:-1].strip()
    return normalize_token(raw)


_DUP_SUFFIX_RE = re.compile(r"#\s*(\d+)\s*$")
_TEXT_SEPARATOR_RE = re.compile(r"[._\-\s]+")
_DIGIT_LETTER_BOUNDARY_RE = re.compile(r"(?<=[0-9])(?=[A-Z])")


def _lex_token_parts(raw: str) -> List[Tuple[str, str]]:
    """Split a token into leading/interstitial text and parenthesised groups."""
    parts: List[Tuple[str, str]] = []
    index = 0
    length = len(raw)
    while index < length:
        if raw[index] == "(":
            close = raw.find(")", index + 1)
            if close == -1:
                tail = raw[index + 1:]
                if tail.strip():
                    parts.append(("text", tail))
                break
            parts.append(("group", raw[index + 1:close]))
            index = close + 1
        else:
            next_open = raw.find("(", index)
            if next_open == -1:
                text = raw[index:]
                index = length
            else:
                text = raw[index:next_open]
                index = next_open
            if text.strip():
                parts.append(("text", text))
    return parts


def _text_token_segments(text: str) -> List[str]:
    segments: List[str] = []
    for chunk in _TEXT_SEPARATOR_RE.split(text.strip()):
        if not chunk:
            continue
        # Legacy fused forms such as ``Q1A_1`` or ``Q2_1a`` represent the same
        # path as ``Q1 (A.1)`` / ``Q2 (1) (a)``.
        for piece in _DIGIT_LETTER_BOUNDARY_RE.sub(" ", chunk).split():
            if piece:
                segments.append(piece)
    return segments


def _parse_token_segments(raw: str, collect_suffix: bool = True) -> Tuple[List[str], str]:
    raw = str(raw or "").strip().upper()
    suffix = ""
    if collect_suffix:
        match = _DUP_SUFFIX_RE.search(raw)
        if match:
            suffix = f"#{int(match.group(1))}"
            raw = raw[: match.start()].strip()
    if not raw:
        return [], suffix

    segments: List[str] = []
    for kind, content in _lex_token_parts(raw):
        if kind == "text":
            segments.extend(_text_token_segments(content))
            continue

        group_segments, _ = _parse_token_segments(content, collect_suffix=False)
        if not group_segments:
            continue

        # Strip a redundant parent prefix (``Q1 (Q1a)`` / ``Q1 (Q1.1)``).
        if segments:
            if group_segments == segments:
                continue
            if (
                len(group_segments) > len(segments)
                and group_segments[: len(segments)] == segments
            ):
                group_segments = group_segments[len(segments):]
            if not group_segments:
                continue

        # Collapse a repeated sub-question suffix appended to an already
        # composite answer identity (``Q1(A)(1) (1)`` and ``Q7_2 (2)``).
        if len(segments) >= len(group_segments) and segments[-len(group_segments):] == group_segments:
            continue
        segments.extend(group_segments)

    return segments, suffix


def canonical_token(value: Any) -> str:
    """Canonical key for dot/underscore/parenthesised legacy token forms."""
    segments, suffix = _parse_token_segments(str(value or ""))
    if not segments:
        return ""
    return ".".join(segments) + suffix


def tokens_overlap(left: Any, right: Any) -> bool:
    """True when two request tokens refer to the same or a parent/child question."""
    left_segments, left_suffix = _parse_token_segments(str(left or ""))
    right_segments, right_suffix = _parse_token_segments(str(right or ""))
    if not left_segments or not right_segments:
        return False
    if left_suffix and right_suffix and left_suffix != right_suffix:
        return False
    shorter = min(len(left_segments), len(right_segments))
    return left_segments[:shorter] == right_segments[:shorter]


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
        key = canonical_token(token)
        if token and key not in seen:
            seen.add(key)
            tokens.append(token)
    return tokens


def answer_identity_tokens(
    question_id: Any, subquestion_id: Any = None
) -> List[str]:
    """Candidate token forms for an answer row.

    Answers may store a bare question (``Q1``) with a separate sub-question
    (``A.2``) while requests store the composite token ``Q1 (A.2)``. They may
    also carry already-composite legacy tokens in either column.
    """
    raw_qid = str(question_id or "").strip()
    if not raw_qid:
        return []
    candidates = [raw_qid]
    raw_sub = str(subquestion_id or "").strip()
    if raw_sub:
        cleaned = _clean_subquestion_part(raw_qid, raw_sub)
        if cleaned:
            candidate = f"{raw_qid} ({cleaned})"
            if canonical_token(candidate) != canonical_token(raw_qid):
                candidates.append(candidate)
    return candidates


def token_matches_answer(
    token: Any,
    answer_question_id: Any,
    answer_subquestion_id: Any = None,
) -> bool:
    """True when a requested token covers an answer's question identity.

    Exact match first, then parent-token match on a dot boundary so ``Q4``
    covers ``Q4.1`` but ``Q1`` never covers ``Q11``. Composite request tokens
    (``Q1 (A.2)``) also match answers whose sub-question lives in
    ``subquestion_id``; a child token never matches an unqualified parent.
    """
    request_segments, _request_suffix = _parse_token_segments(str(token or ""))
    if not request_segments:
        return False
    for candidate in answer_identity_tokens(
        answer_question_id, answer_subquestion_id
    ):
        candidate_segments, _ = _parse_token_segments(candidate)
        if len(candidate_segments) < len(request_segments):
            continue
        if candidate_segments[: len(request_segments)] == request_segments:
            return True
    return False


def token_for_answer(
    tokens: Sequence[str],
    answer_question_id: Any,
    answer_subquestion_id: Any = None,
) -> Optional[str]:
    """Return the request token that covers an answer row."""
    for token in tokens:
        if token_matches_answer(token, answer_question_id, answer_subquestion_id):
            return token
    return None


def decision_for_token(decisions: Iterable[Any], token: Any) -> Optional[Any]:
    key = canonical_token(token)
    if not key:
        return None
    for decision in decisions:
        if canonical_token(getattr(decision, "question_id", None)) == key:
            return decision
    return None


def decision_for_answer(
    decisions: Iterable[Any],
    tokens: Sequence[str],
    answer_question_id: Any,
    answer_subquestion_id: Any = None,
) -> Optional[Any]:
    token = token_for_answer(tokens, answer_question_id, answer_subquestion_id)
    return decision_for_token(decisions, token) if token else None


def resolved_tokens(decisions: Iterable[Any]) -> set:
    return {
        canonical_token(getattr(decision, "question_id", None))
        for decision in decisions
        if getattr(decision, "question_id", None)
    }


def is_fully_resolved(tokens: Sequence[str], decisions: Iterable[Any]) -> bool:
    if not tokens:
        return False
    done = resolved_tokens(decisions)
    return all(canonical_token(token) in done for token in tokens)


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


def _row_field(row: Any, name: str, default: Any = None) -> Any:
    if isinstance(row, dict):
        return row.get(name, default)
    return getattr(row, name, default)


def resolved_question_tokens(
    requests: Iterable[Any],
    decisions_by_request: Optional[Dict[str, Iterable[Any]]] = None,
) -> List[str]:
    """Tokens for questions already finalized by faculty.

    Every per-question decision locks its question even when the parent request
    is still ``UNDER_REVIEW`` (partially resolved). Legacy ``RESOLVED`` requests
    created before per-question decision rows existed have no decisions, so all
    of their requested tokens are locked as well.
    """
    by_request = decisions_by_request or {}
    output: List[str] = []
    seen = set()

    def add(token: Any) -> None:
        raw = str(token or "").strip()
        key = canonical_token(raw)
        if not raw or not key or key in seen:
            return
        seen.add(key)
        output.append(raw)

    for request in requests:
        request_id = str(_row_field(request, "id") or "")
        decisions = list(by_request.get(request_id, []))
        if not decisions:
            embedded = _row_field(request, "question_decisions")
            if isinstance(embedded, (list, tuple)):
                decisions = list(embedded)
        for decision in decisions:
            add(_row_field(decision, "question_id"))
        if str(_row_field(request, "status") or "").strip().upper() == "RESOLVED":
            for token in request_question_tokens(request):
                add(token)
    return output


def overlapping_tokens(requested: Sequence[str], existing: Sequence[str]) -> List[str]:
    """Requested tokens that collide with existing tokens (same/parent/child)."""
    existing_list = [str(token or "").strip() for token in existing if str(token or "").strip()]
    if not existing_list:
        return []
    conflicts: List[str] = []
    seen = set()
    for token in requested:
        key = canonical_token(token)
        if not key or key in seen:
            continue
        seen.add(key)
        if any(tokens_overlap(token, other) for other in existing_list):
            conflicts.append(str(token))
    return conflicts


def is_finalized_revaluation_request(
    request: Any, decisions: Optional[Iterable[Any]] = None
) -> bool:
    """True when a request is resolved or has at least one question decision."""
    if str(getattr(request, "status", "") or "").strip().upper() == "RESOLVED":
        return True
    if decisions is None:
        decisions = getattr(request, "question_decisions", None) or []
    return any(
        getattr(decision, "question_id", None)
        or (isinstance(decision, dict) and decision.get("question_id"))
        for decision in decisions
    )


def select_preferred_revaluation_requests(
    requests: Sequence[Any],
    decisions_by_request: Optional[Dict[str, Iterable[Any]]] = None,
) -> List[Any]:
    """One request per submission, preferring finalized/decided verdicts.

    ``requests`` is expected newest-first; within the same preference tier the
    newest request wins. A finalized request must not be hidden by a newer open
    duplicate for the same question.
    """
    by_request = decisions_by_request or {}
    selected: Dict[str, Any] = {}
    for request in requests:
        submission_id = str(getattr(request, "submission_id", "") or "")
        if not submission_id:
            continue
        existing = selected.get(submission_id)
        if existing is None:
            selected[submission_id] = request
            continue
        candidate_final = is_finalized_revaluation_request(
            request, by_request.get(str(getattr(request, "id", "") or ""), [])
        )
        existing_final = is_finalized_revaluation_request(
            existing, by_request.get(str(getattr(existing, "id", "") or ""), [])
        )
        if candidate_final and not existing_final:
            selected[submission_id] = request
    return list(selected.values())


def question_progress(tokens: Sequence[str], decisions: Iterable[Any]) -> Dict[str, Any]:
    decisions = list(decisions)
    done = resolved_tokens(decisions)
    resolved_count = sum(1 for token in tokens if canonical_token(token) in done)
    return {
        "total_questions": len(tokens),
        "resolved_questions": resolved_count,
        "fully_resolved": bool(tokens) and resolved_count == len(tokens),
    }
