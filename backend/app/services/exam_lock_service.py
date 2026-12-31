"""Student Exam-Window Lockout Service for Mark AI.

Locks Mark (chat + streaming + voice transcription) strictly for STUDENT
accounts whenever ANY active submission window (including grace period) targets
their batch, and keeps it locked until the entire exam window closes.
Parents, Branch Managers, Institute Directors, and Root Admins are unaffected.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import Batch, Exam, ExamBatch, Student, SubmissionWindow
from backend.app.services.authorization import parse_iso_utc

_LOCK_CACHE_TTL_SEC = 15.0
_lock_cache: Dict[Tuple[str, str], Tuple[float, Optional[Dict[str, Any]]]] = {}
_cache_lock = threading.Lock()


def invalidate_branch_lock_cache(branch_id: Optional[str]) -> None:
    """Called whenever a submission window opens, extends, reopens, or closes."""
    if not branch_id:
        with _cache_lock:
            _lock_cache.clear()
        return
    with _cache_lock:
        for key in list(_lock_cache.keys()):
            if key[0] == branch_id:
                _lock_cache.pop(key, None)


def _exam_batch_ids(exam: Exam, eb_map: Dict[str, Set[str]]) -> Set[str]:
    bids: Set[str] = set(eb_map.get(exam.id, set()))
    if getattr(exam, "batch_ids", None):
        try:
            parsed = json.loads(exam.batch_ids)
            if isinstance(parsed, list):
                bids.update(str(b).strip() for b in parsed if str(b).strip())
        except Exception:
            bids.update(b.strip() for b in str(exam.batch_ids).split(",") if b.strip())
    return bids


def get_student_active_exam_lock(
    db: Session,
    current_user: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Return active exam lock info for a STUDENT, or None when unlocked."""
    if not current_user or current_user.get("role") != "STUDENT":
        return None

    uid = current_user.get("sub") or current_user.get("user_id") or current_user.get("id")
    batch_id = current_user.get("batch_id")
    branch_id = current_user.get("branch_id")

    if not batch_id and uid:
        stu = db.scalar(select(Student).where(Student.user_id == uid))
        if stu:
            batch_id = stu.batch_id
    if batch_id and not branch_id:
        branch_id = db.scalar(select(Batch.branch_id).where(Batch.id == batch_id))

    if not branch_id:
        return None

    from backend.app.services.institute_settings_service import (
        get_institute_settings,
        resolve_institute_id_for_branch,
    )

    inst_id = current_user.get("institute_id") or resolve_institute_id_for_branch(db, branch_id)
    if not get_institute_settings(inst_id, db=db).mark_ai_lock_during_exam_window:
        return None

    cache_key = (str(branch_id), str(batch_id or ""))
    now_mono = time.monotonic()
    with _cache_lock:
        cached = _lock_cache.get(cache_key)
        if cached and cached[0] > now_mono:
            payload = cached[1]
            if payload is None:
                return None
            # Verify cached unlock timestamp hasn't just elapsed
            unlocks_dt = parse_iso_utc(payload.get("unlocks_at"))
            if unlocks_dt and datetime.now(timezone.utc) <= unlocks_dt:
                return dict(payload)
            _lock_cache.pop(cache_key, None)

    # Single query across OPEN submission windows in this branch
    rows = db.execute(
        select(SubmissionWindow, Exam)
        .join(Exam, SubmissionWindow.exam_id == Exam.id)
        .where(Exam.branch_id == branch_id)
        .where(SubmissionWindow.status.in_(("OPEN", "GRACE")))
    ).all()

    now_utc = datetime.now(timezone.utc)
    active_pairs: List[Tuple[SubmissionWindow, Exam, datetime]] = []
    for win, ex in rows:
        grace_dt = parse_iso_utc(win.grace_deadline_at) or parse_iso_utc(win.deadline_at)
        if not grace_dt or now_utc > grace_dt:
            continue
        active_pairs.append((win, ex, grace_dt))

    lock_result: Optional[Dict[str, Any]] = None
    if active_pairs:
        ex_ids = [ex.id for _, ex, _ in active_pairs]
        eb_rows = db.execute(
            select(ExamBatch.exam_id, ExamBatch.batch_id).where(ExamBatch.exam_id.in_(ex_ids))
        ).all()
        eb_map: Dict[str, Set[str]] = {}
        for eid, bid in eb_rows:
            eb_map.setdefault(eid, set()).add(bid)

        # Pick the active window targeting this student's batch with latest unlock time
        best_grace: Optional[datetime] = None
        for win, ex, grace_dt in active_pairs:
            scoped_batches = _exam_batch_ids(ex, eb_map)
            scope_str = (getattr(ex, "batch_scope", None) or "ALL").upper()
            targets_student = (
                (scope_str == "ALL" and not scoped_batches)
                or (batch_id and batch_id in scoped_batches)
            )
            if not targets_student:
                continue
            if best_grace is None or grace_dt > best_grace:
                best_grace = grace_dt
                unlocks_iso = win.grace_deadline_at or win.deadline_at
                lock_result = {
                    "locked": True,
                    "reason": "EXAM_WINDOW_LOCKED",
                    "exam_id": ex.id,
                    "exam_title": ex.title or "Active Exam",
                    "unlocks_at": unlocks_iso,
                    "message": (
                        f"Mark is paused during the active submission window for "
                        f"'{ex.title or 'this exam'}' and will unlock once the window closes."
                    ),
                }

    with _cache_lock:
        _lock_cache[cache_key] = (now_mono + _LOCK_CACHE_TTL_SEC, lock_result)

    return dict(lock_result) if lock_result else None
