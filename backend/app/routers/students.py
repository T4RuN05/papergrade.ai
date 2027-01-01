"""
Student Portal Router - Consolidated High-Performance Endpoints.

Provides a unified portal-state endpoint (GET /api/v1/student/portal-state)
that replaces 10+ fragmented HTTP calls with 1 fast, non-blocking query.
Includes 4-second in-memory window caching to prevent DB connection pool starvation
during high-traffic student upload bursts.
Migrated to SQLAlchemy 2.0 ORM.
"""

import time
import json
import asyncio
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any, List, Set
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select, or_, func, update
from sqlalchemy.orm import defer

from backend.app.config import settings
from backend.app.db.base import get_iso_now
from backend.app.services.portal_cache import PortalStateEpochManager, register_window_cache_invalidator
from backend.app.services.authorization import parse_iso_utc
from backend.app.utils.phone import normalize_phone_number

from backend.app.db.session import get_session
from backend.app.db.models import (
    User,
    Student,
    Batch,
    Exam,
    ExamBatch,
    SubmissionWindow,
    Submission,
    RevaluationRequest,
    RevaluationQuestionDecision,
    Answer,
    AuditLog,
    ParentStudent,
)
from backend.app.db.models.byos import PublishedDocumentArchive
from backend.app.services.auth import get_current_user
from backend.app.services.retention_service import RetentionService
from backend.app.services.revaluation_service import (
    question_progress,
    request_question_tokens,
    select_preferred_revaluation_requests,
    serialize_decision,
)

router = APIRouter(prefix="/api/student", tags=["Student Portal"])

# Lightweight in-memory window cache (4-second TTL) to protect DB pool during bursts
_window_cache: Dict[str, Any] = {}
_branch_window_next_expiry: Dict[str, float] = {}
_cache_lock = threading.Lock()
CACHE_TTL_SECONDS = 4.0

def invalidate_window_cache():
    with _cache_lock:
        _window_cache.clear()
        _branch_window_next_expiry.clear()


register_window_cache_invalidator(invalidate_window_cache)


def parse_iso(iso_str: str) -> datetime:
    return parse_iso_utc(iso_str) or datetime.now(timezone.utc)

def _compute_window_status(window_row: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not window_row:
        return {
            "has_window": False,
            "status": "NOT_OPENED",
            "is_active": False,
            "seconds_remaining": 0,
            "is_in_grace": False,
            "is_expired": True,
            "closed_at": None,
            "seconds_since_closed": None,
            "seconds_until_card_expires": 0,
            "should_display": False
        }
    
    now = datetime.now(timezone.utc)
    deadline = parse_iso(window_row["deadline_at"])
    grace_deadline = parse_iso(window_row["grace_deadline_at"])
    
    is_in_window = now <= deadline
    is_in_grace = deadline < now <= grace_deadline
    is_active = (is_in_window or is_in_grace) and window_row.get("status") == "OPEN"
    seconds_remaining = max(0, int((deadline - now).total_seconds()))
    grace_seconds_remaining = max(0, int((grace_deadline - now).total_seconds()))

    closed_at_iso = window_row.get("grace_deadline_at") or window_row.get("deadline_at")
    closed_at_dt = parse_iso(closed_at_iso)
    seconds_since_closed = None
    seconds_until_card_expires = 0
    TWO_HOURS_SECONDS = 2 * 3600

    if not is_active:
        diff = (now - closed_at_dt).total_seconds()
        seconds_since_closed = max(0, int(diff))
        seconds_until_card_expires = max(0, int(TWO_HOURS_SECONDS - seconds_since_closed))

    should_display = is_active or (seconds_since_closed is not None and seconds_since_closed <= TWO_HOURS_SECONDS)
    
    return {
        "has_window": True,
        "window_id": window_row.get("id"),
        "window_number": window_row.get("window_number", 1),
        "status": window_row.get("status"),
        "reopen_scope": window_row.get("reopen_scope"),
        "reopen_reason": window_row.get("reopen_reason"),
        "opened_at": window_row.get("opened_at"),
        "deadline_at": window_row.get("deadline_at"),
        "grace_deadline_at": window_row.get("grace_deadline_at"),
        "closed_at": closed_at_iso,
        "seconds_since_closed": seconds_since_closed,
        "seconds_until_card_expires": seconds_until_card_expires,
        "is_active": is_active,
        "is_in_window": is_in_window,
        "is_in_grace": is_in_grace,
        "is_expired": now > grace_deadline,
        "seconds_remaining": seconds_remaining,
        "grace_seconds_remaining": grace_seconds_remaining,
        "should_display": should_display
    }

def _parse_allowed_batch_ids(raw_bids: Optional[str]) -> Set[str]:
    """Robustly parse batch IDs from JSON list, Python set str, or comma-separated string."""
    if not raw_bids:
        return set()
    s = str(raw_bids).strip()
    if not s:
        return set()
    try:
        parsed = json.loads(s)
        if isinstance(parsed, list):
            return set(str(b).strip().strip("'\"") for b in parsed if str(b).strip())
    except Exception:
        pass
    cleaned = s.strip("{}[]()").replace("'", "").replace('"', "")
    return set(b.strip() for b in cleaned.split(",") if b.strip())


def _fetch_portal_state_sync(user_id: str, user_role: str) -> Dict[str, Any]:
    now_ts = time.time()
    
    with get_session() as session:
        # 1. Fetch user & student profile
        u = session.scalar(select(User).where(User.id == user_id))
        if not u:
            raise HTTPException(status_code=404, detail="User not found")
        
        user_dict = {
            "id": u.id,
            "role": u.role,
            "email": u.email,
            "full_name": u.full_name,
            "name": u.full_name,
            "institute_id": u.institute_id,
            "branch_id": u.branch_id
        }
        
        # Lookup student record if enrolled
        st = session.scalar(
            select(Student)
            .where(Student.user_id == user_id)
            .order_by(Student.claimed_at.desc())
            .limit(1)
        )
        
        roll_number = None
        student_id = None
        batch_id = None
        branch_id = u.branch_id
        
        if st:
            roll_number = st.roll_number
            student_id = st.id
            batch_id = st.batch_id
            user_dict["student_id"] = st.id
            user_dict["roll_number"] = st.roll_number
            user_dict["batch_id"] = st.batch_id
            user_dict["student"] = {
                "student_id": st.id,
                "roll_number": st.roll_number,
                "batch_id": st.batch_id
            }
            if not branch_id and batch_id:
                b_row = session.scalar(select(Batch).where(Batch.id == batch_id))
                if b_row:
                    branch_id = b_row.branch_id
                    user_dict["branch_id"] = branch_id

        # 2. Fetch Exams visible to this student (strict composite multi-tenant scoping)
        exam_stmt = select(Exam)
        user_inst = u.institute_id or user_dict.get("institute_id")
        if user_inst:
            exam_stmt = exam_stmt.where(Exam.institute_id == user_inst)
        if branch_id:
            exam_stmt = exam_stmt.where(Exam.branch_id == branch_id)
        else:
            exam_stmt = exam_stmt.where(Exam.branch_id.is_(None))
        exam_stmt = exam_stmt.order_by(Exam.created_at.desc())

        raw_exams = session.scalars(exam_stmt).all()
        raw_exam_rows = [
            {
                "id": ex.id,
                "title": ex.title,
                "subject": ex.subject,
                "total_marks": ex.total_marks,
                "status": ex.status,
                "lifecycle_status": ex.lifecycle_status,
                "is_published": ex.is_published,
                "published_at": ex.published_at,
                "branch_id": ex.branch_id,
                "batch_scope": ex.batch_scope,
                "batch_ids": ex.batch_ids,
                "created_at": ex.created_at
            }
            for ex in raw_exams
        ]

        # Filter exams by batch scoping:
        # D-03: Pre-fetch scoped exam batches in 1 bulk query to eliminate N+1 loops
        scoped_ex_ids = [
            ex["id"] for ex in raw_exam_rows
            if (ex.get("batch_scope") or "ALL").upper() not in ("ALL", "") and not _parse_allowed_batch_ids(ex.get("batch_ids"))
        ]
        batch_ids_by_exam: Dict[str, set] = {}
        if scoped_ex_ids:
            eb_rows = session.execute(
                select(ExamBatch.exam_id, ExamBatch.batch_id).where(ExamBatch.exam_id.in_(scoped_ex_ids))
            ).all()
            for eid, bid in eb_rows:
                if bid:
                    batch_ids_by_exam.setdefault(eid, set()).add(bid)

        exam_rows = []
        for ex in raw_exam_rows:
            scope = (ex.get("batch_scope") or "ALL").upper()
            if scope in ("ALL", ""):
                exam_rows.append(ex)
            else:
                allowed_bids = _parse_allowed_batch_ids(ex.get("batch_ids"))
                if not allowed_bids:
                    allowed_bids = batch_ids_by_exam.get(ex["id"], set())

                if batch_id and str(batch_id) in allowed_bids:
                    exam_rows.append(ex)

        first_opened_by_exam: Dict[str, str] = {}
        if exam_rows:
            first_open_rows = session.execute(
                select(SubmissionWindow.exam_id, func.min(SubmissionWindow.opened_at))
                .where(SubmissionWindow.exam_id.in_([ex["id"] for ex in exam_rows]))
                .group_by(SubmissionWindow.exam_id)
            ).all()
            first_opened_by_exam = {eid: op for eid, op in first_open_rows if op}
            for ex in exam_rows:
                ex["exam_date"] = first_opened_by_exam.get(ex["id"]) or ex.get("created_at")

        # 3. Check Windows for these exams (keyed per exam to eliminate cross-cohort collisions)
        windows_by_exam = {}
        missing_exam_ids = []
        with _cache_lock:
            for ex in exam_rows:
                e_id = ex["id"]
                cached = _window_cache.get(f"window_exam_{e_id}")
                if cached and (now_ts - cached["time"]) < CACHE_TTL_SECONDS:
                    if cached["data"] is not None:
                        windows_by_exam[e_id] = cached["data"]
                else:
                    missing_exam_ids.append(e_id)

        if missing_exam_ids:
            windows = session.scalars(
                select(SubmissionWindow)
                .where(SubmissionWindow.exam_id.in_(missing_exam_ids))
                .order_by(SubmissionWindow.created_at.desc())
            ).all()
            with _cache_lock:
                for w in windows:
                    ex_id = w.exam_id
                    if ex_id not in windows_by_exam:
                        w_data = {
                            "id": w.id,
                            "exam_id": w.exam_id,
                            "window_number": w.window_number,
                            "status": w.status,
                            "reopen_scope": w.reopen_scope,
                            "reopen_reason": w.reopen_reason,
                            "opened_at": w.opened_at,
                            "deadline_at": w.deadline_at,
                            "grace_deadline_at": w.grace_deadline_at,
                        }
                        windows_by_exam[ex_id] = w_data
                        _window_cache[f"window_exam_{ex_id}"] = {"time": now_ts, "data": w_data}
                # Also cache None for exams that have no window yet
                for e_id in missing_exam_ids:
                    if e_id not in windows_by_exam:
                        _window_cache[f"window_exam_{e_id}"] = {"time": now_ts, "data": None}

        # Match active exam windows
        active_windows = []
        recently_closed_candidates = []
        
        for ex in exam_rows:
            w_row = windows_by_exam.get(ex["id"])
            w_stat = _compute_window_status(w_row)
            if w_stat.get("is_active"):
                active_windows.append({
                    "exam": ex,
                    "window_status": w_stat
                })
            elif w_stat.get("should_display"):
                recently_closed_candidates.append({
                    "exam": ex,
                    "window_status": w_stat,
                    "seconds_since_closed": w_stat.get("seconds_since_closed", 999999)
                })
        
        # Sort recently closed candidates by most recently closed first
        recently_closed_candidates.sort(key=lambda item: item["seconds_since_closed"])

        # Track earliest upcoming natural expiry for this branch so ETag bumps automatically once it passes
        if branch_id:
            upcoming_ts: Optional[float] = None
            for item in active_windows:
                ws = item.get("window_status") or {}
                for field in ("deadline_at", "grace_deadline_at"):
                    iso_val = ws.get(field)
                    if not iso_val:
                        continue
                    try:
                        ts_val = parse_iso_utc(iso_val).timestamp()
                    except Exception:
                        continue
                    if ts_val > now_ts and (upcoming_ts is None or ts_val < upcoming_ts):
                        upcoming_ts = ts_val
            with _cache_lock:
                if upcoming_ts is not None:
                    _branch_window_next_expiry[branch_id] = upcoming_ts
                else:
                    _branch_window_next_expiry.pop(branch_id, None)

        displayable_windows = active_windows if active_windows else recently_closed_candidates[:1]
        active_exam = displayable_windows[0]["exam"] if displayable_windows else None
        active_window_status = displayable_windows[0]["window_status"] if displayable_windows else None

        # 4. Fetch Submissions for this student
        submissions = []
        sub_filters = []
        if student_id:
            sub_filters.append(Submission.student_id == student_id)
        if roll_number:
            sub_filters.append(func.upper(Submission.roll_number) == roll_number.upper())
        if not sub_filters:
            sub_filters.append(Submission.student_id == user_id)

        sub_stmt = (
            select(Submission, Exam)
            .options(
                # Legacy large TEXT blob the portal never renders; deferring it
                # removes it from the wire on every portal poll. page_hashes_json
                # and integrity_flags_json hold nothing, so they stay as they are.
                defer(Submission.stage1_extraction_json),
            )
            .join(Exam, Submission.exam_id == Exam.id)
            .where(or_(*sub_filters), Submission.submission_status == 'SUBMITTED')
        )
        # D-22: Strict multi-tenant isolation — scope submissions by institute and branch
        if user_inst:
            sub_stmt = sub_stmt.where(Exam.institute_id == user_inst)
        if branch_id:
            sub_stmt = sub_stmt.where(or_(Exam.branch_id == branch_id, Exam.branch_id.is_(None)))

        sub_stmt = sub_stmt.order_by(Submission.created_at.desc())
        sub_exam_rows = session.execute(sub_stmt).all()

        # Deduplicate submissions by exam_id (keep only newest active submission per exam)
        seen_exam_ids = set()
        deduped_sub_pairs = []
        for s, ex in sub_exam_rows:
            if s.exam_id not in seen_exam_ids:
                seen_exam_ids.add(s.exam_id)
                deduped_sub_pairs.append((s, ex))

        # D-03: Bulk pre-fetch RevaluationRequests and Answers in 2 queries total
        published_sub_ids = []
        for s, ex in deduped_sub_pairs:
            exam_is_pub = bool(ex.is_published == 1 or ex.status == "PUBLISHED" or ex.lifecycle_status == "PUBLISHED")
            is_pub = bool(s.publication_status == "PUBLISHED" or exam_is_pub)
            if user_role != "STUDENT" or is_pub:
                published_sub_ids.append(s.id)

        reval_by_sub_id: Dict[str, Dict[str, Any]] = {}
        answers_by_sub_id: Dict[str, List[Dict[str, Any]]] = {}

        if published_sub_ids:
            reval_records = session.scalars(
                select(RevaluationRequest)
                .where(RevaluationRequest.submission_id.in_(published_sub_ids))
                .order_by(RevaluationRequest.requested_at.desc())
            ).all()
            reval_ids = [r.id for r in reval_records]
            reval_decisions: Dict[str, List[RevaluationQuestionDecision]] = {}
            if reval_ids:
                for d in session.scalars(
                    select(RevaluationQuestionDecision)
                    .where(RevaluationQuestionDecision.request_id.in_(reval_ids))
                    .order_by(RevaluationQuestionDecision.resolved_at.asc())
                ).all():
                    reval_decisions.setdefault(d.request_id, []).append(d)
            for r in select_preferred_revaluation_requests(
                reval_records, reval_decisions
            ):
                if r.submission_id not in reval_by_sub_id:
                    decisions = reval_decisions.get(r.id, [])
                    progress = question_progress(request_question_tokens(r), decisions)
                    reval_by_sub_id[r.submission_id] = {
                        "id": r.id,
                        "submission_id": r.submission_id,
                        "student_id": r.student_id,
                        "exam_id": r.exam_id,
                        "status": r.status,
                        "question_ids_json": r.question_ids_json,
                        "student_reason": r.student_reason,
                        "student_remark": r.student_reason,
                        "decision": r.decision,
                        "reviewer_notes": r.reviewer_notes,
                        "teacher_feedback": r.reviewer_notes,
                        "resolved_by": r.resolved_by,
                        "requested_at": r.requested_at,
                        "resolved_at": r.resolved_at,
                        "expires_at": r.expires_at,
                        "question_decisions": [serialize_decision(d) for d in decisions],
                        "resolved_question_count": progress["resolved_questions"],
                        "total_question_count": progress["total_questions"],
                        "fully_resolved": progress["fully_resolved"],
                    }

        # D-28: Answers are intentionally stripped from portal-state overview summary cards to reduce
        # payload size by 80% and eliminate heavy relational over-fetching. Detailed answer criteria
        # and bounding boxes are loaded on-demand when student opens /student/submissions/[id].

        # Track earliest submission per exam in the CURRENT window (across SUBMITTED & SUPERSEDED)
        # so the student's 7-minute replacement grace clock is anchored to their first upload.
        active_window_exam_ids = [item["exam"]["id"] for item in active_windows if item.get("exam")]
        if active_window_exam_ids:
            first_sub_rows = session.execute(
                select(Submission.exam_id, Submission.submitted_at)
                .where(
                    Submission.exam_id.in_(active_window_exam_ids),
                    or_(*sub_filters),
                    Submission.submission_status.in_(["SUBMITTED", "SUPERSEDED"]),
                    Submission.submitted_at.isnot(None),
                )
            ).all()
            from backend.app.services.institute_settings_service import get_institute_settings

            inst_cfg = get_institute_settings(user_inst, db=session)
            grace_minutes = max(0, int(inst_cfg.student_replacement_grace_minutes))
            now_utc = datetime.now(timezone.utc)
            for item in active_windows:
                ex_id = item["exam"]["id"]
                ws = item.get("window_status") or {}
                opened_at = ws.get("opened_at")
                opened_dt = None
                if opened_at:
                    try:
                        opened_dt = parse_iso_utc(opened_at)
                    except Exception:
                        opened_dt = None
                earliest_dt = None
                earliest_iso = None
                for row_eid, row_sub_at in first_sub_rows:
                    if row_eid != ex_id or not row_sub_at:
                        continue
                    try:
                        dt = parse_iso_utc(row_sub_at)
                    except Exception:
                        continue
                    if opened_dt is not None and dt < opened_dt:
                        continue
                    if earliest_dt is None or dt < earliest_dt:
                        earliest_dt = dt
                        earliest_iso = row_sub_at
                if earliest_dt is not None:
                    if grace_minutes == 0:
                        ws["first_submitted_at"] = earliest_iso
                        ws["replace_deadline_at"] = earliest_iso
                        ws["replace_seconds_remaining"] = 0
                        ws["replace_grace_minutes"] = 0
                        ws["can_replace"] = False
                        continue
                    replace_deadline_dt = earliest_dt + timedelta(minutes=grace_minutes)
                    if ws.get("deadline_at"):
                        try:
                            win_deadline_dt = parse_iso_utc(ws["deadline_at"])
                            if win_deadline_dt < replace_deadline_dt:
                                replace_deadline_dt = win_deadline_dt
                        except Exception:
                            pass
                    rem_sec = max(0, int((replace_deadline_dt - now_utc).total_seconds()))
                    ws["first_submitted_at"] = earliest_iso
                    ws["replace_deadline_at"] = replace_deadline_dt.isoformat()
                    ws["replace_seconds_remaining"] = rem_sec
                    ws["replace_grace_minutes"] = grace_minutes
                    ws["can_replace"] = rem_sec > 0
                    ws["replace_grace_minutes"] = grace_minutes
                    ws["can_replace"] = rem_sec > 0

        # Attach revaluation, artifact, and retention info
        for s, ex in deduped_sub_pairs:
            sub = {
                "id": s.id,
                "exam_id": s.exam_id,
                "batch_id": s.batch_id,
                "student_id": s.student_id,
                "roll_number": s.roll_number,
                "student_name": s.student_name,
                "submission_status": s.submission_status,
                "status": s.status,
                "total_awarded_marks": s.total_awarded_marks,
                "max_marks": s.max_marks,
                "percentage": s.percentage,
                "total_pages": s.page_count,
                "storage_path": s.original_file_path,
                "created_at": s.created_at,
                "updated_at": s.updated_at,
                "publication_status": s.publication_status,
                "is_document_purged": bool(s.is_document_purged),
                "purged_at": s.purged_at,
                "graded_at": s.graded_at,
                "retention_expires_at": s.retention_expires_at,
                "exam_title": ex.title,
                "exam_subject": ex.subject,
                "exam_total_marks": ex.total_marks,
                "exam_created_at": ex.created_at,
                "exam_date": first_opened_by_exam.get(s.exam_id) or ex.created_at,
                "exam_is_published": 1 if bool(ex.is_published == 1 or ex.status == "PUBLISHED" or ex.lifecycle_status == "PUBLISHED") else 0,
                "exam_status": ex.status,
                "exam_lifecycle_status": ex.lifecycle_status,
                "exam_question_paper_path": ex.question_paper_path,
                "exam_answer_key_path": ex.answer_key_path,
                "exam_is_document_purged": bool(ex.is_document_purged)
            }

            is_pub = bool(sub.get("publication_status") == "PUBLISHED" or sub["exam_is_published"] == 1)
            sub["is_published"] = is_pub
            exam_purged = bool(ex.is_document_purged)
            sub["exam_published_at"] = ex.published_at
            sub["exam_revaluation_window_until"] = ex.revaluation_window_until
            sub["has_question_paper"] = bool(is_pub and ex.question_paper_path and not exam_purged)
            sub["has_answer_key"] = bool(is_pub and ex.answer_key_path and not exam_purged)
            sub["exam_is_document_purged"] = exam_purged

            if user_role == "STUDENT" and not is_pub:
                # Strictly decouple and mask internal AI grading marks and answers before official publication!
                sub["total_awarded_marks"] = None
                sub["percentage"] = None
                sub["answers"] = []
                sub["revaluation"] = None
                sub["publication_status"] = "UNPUBLISHED"
                sub["student_status"] = (
                    "Under Evaluation"
                    if s.status in ["QUEUED", "PROCESSING", "GRADED", "COMPLETED", "NEEDS_REVIEW", "PAUSED_QUOTA"]
                    else "Submitted"
                )
                sub["days_remaining"] = None
                sub["seconds_remaining"] = None
                sub["retention_expires_at"] = None
                sub["retention"] = {
                    "days_remaining": None,
                    "retention_expires_at": None,
                    "is_active": False
                }
            else:
                from backend.app.services.institute_settings_service import get_institute_settings

                ex_inst_cfg = get_institute_settings(ex.institute_id or user_inst, db=session)
                sub["retention"] = RetentionService.get_retention_info(
                    sub,
                    revaluation_window_days=ex_inst_cfg.revaluation_window_days,
                    revaluation_enabled=ex_inst_cfg.revaluation_enabled,
                )
                sub["days_remaining"] = sub["retention"].get("days_remaining")
                sub["student_status"] = "Results Published" if is_pub else "Under Evaluation"
                sub["revaluation"] = reval_by_sub_id.get(s.id)
                sub["answers"] = []

            submissions.append(sub)

        # Reconcile absent exams: only if submission window closed OR exam officially published
        for ex in exam_rows:
            if ex["id"] not in seen_exam_ids:
                w_row = windows_by_exam.get(ex["id"])
                w_stat = _compute_window_status(w_row)
                is_pub_ex = bool(ex.get("is_published") == 1 or ex.get("status") == "PUBLISHED" or ex.get("lifecycle_status") == "PUBLISHED")
                is_closed = (w_row is not None and not w_stat.get("is_active")) or is_pub_ex
                if is_closed and (w_row is not None or is_pub_ex):
                    sub = {
                        "id": f"absent_{ex['id']}_{student_id or user_id}",
                        "exam_id": ex["id"],
                        "batch_id": batch_id,
                        "student_id": student_id,
                        "roll_number": roll_number or "",
                        "student_name": user_dict.get("full_name", "Student"),
                        "submission_status": "ABSENT",
                        "status": "ABSENT",
                        "is_absent": True,
                        "total_awarded_marks": 0.0,
                        "max_marks": ex.get("total_marks", 25.0),
                        "percentage": 0.0,
                        "total_pages": 0,
                        "storage_path": "",
                        "created_at": ex.get("created_at"),
                        "updated_at": ex.get("created_at"),
                        "publication_status": "PUBLISHED" if ex.get("is_published") else "UNPUBLISHED",
                        "is_document_purged": False,
                        "exam_title": ex["title"],
                        "exam_subject": ex["subject"],
                        "exam_total_marks": ex["total_marks"],
                        "exam_created_at": ex.get("created_at"),
                        "exam_date": ex.get("exam_date") or ex.get("created_at"),
                        "exam_is_published": ex.get("is_published"),
                        "exam_question_paper_path": ex.get("question_paper_path"),
                        "exam_answer_key_path": ex.get("answer_key_path"),
                        "exam_is_document_purged": False,
                        "is_published": bool(ex.get("is_published")),
                        "student_status": "Absent",
                        "has_question_paper": bool(ex.get("is_published") and ex.get("question_paper_path")),
                        "has_answer_key": bool(ex.get("is_published") and ex.get("answer_key_path")),
                        "answers": [],
                        "revaluation": None,
                        "days_remaining": None,
                        "retention": {"days_remaining": None, "is_active": False}
                    }
                    submissions.append(sub)

        return {
            "user": user_dict,
            "active_exam": active_exam,
            "window_status": active_window_status,
            "active_windows": displayable_windows,
            "exams": exam_rows,
            "submissions": submissions
        }

@router.get("/portal-state")
async def get_student_portal_state(
    request: Request,
    response: Response,
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    """
    Consolidated high-performance student portal endpoint with sub-millisecond ETag / 304 fast-path.
    Retrieves student identity, branch exams, active submission windows,
    and submission history in a single non-blocking thread execution.
    Returns 304 Not Modified immediately with zero database queries when RAM epoch has not changed.
    """
    user_id = current_user.get("sub") or current_user.get("id")
    user_role = current_user.get("role", "STUDENT")
    branch_id = current_user.get("branch_id")

    # If a tracked window for this branch has just crossed its natural deadline/grace expiry,
    # bump the branch epoch once so clients don't stay stuck on a stale 304 Not Modified.
    if branch_id:
        should_bump_expired = False
        with _cache_lock:
            next_exp = _branch_window_next_expiry.get(branch_id)
            if next_exp is not None and time.time() >= next_exp:
                _branch_window_next_expiry.pop(branch_id, None)
                should_bump_expired = True
        if should_bump_expired:
            PortalStateEpochManager.bump_branch(branch_id)

    # Without a trusted branch scope the ETag cannot track the affected branch's
    # window epoch. Always return a fresh payload instead of a stale 304.
    current_etag = (
        PortalStateEpochManager.get_etag(branch_id=branch_id, user_id=user_id)
        if branch_id
        else None
    )
    if_none_match = request.headers.get("if-none-match")
    if current_etag and if_none_match and if_none_match.strip() == current_etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED)

    data = await asyncio.to_thread(_fetch_portal_state_sync, user_id, user_role)
    if current_etag:
        response.headers["ETag"] = current_etag
    response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return data


def _fetch_past_submissions_sync(
    user_id: str,
    user_role: str,
    page: int = 1,
    limit: int = 5,
    search: Optional[str] = None,
    subject: Optional[str] = None,
    status: Optional[str] = None,
) -> Dict[str, Any]:
    with get_session() as session:
        user_row = session.scalar(select(User).where(User.id == user_id))
        if not user_row:
            return {"items": [], "total": 0, "page": page, "limit": limit, "has_more": False}

        stu_filter = [Student.user_id == user_id]
        if user_row.email:
            stu_filter.append(Student.email == user_row.email)
        student_row = session.scalar(
            select(Student)
            .where(or_(*stu_filter))
            .order_by(Student.claimed_at.desc())
            .limit(1)
        )
        student_id = student_row.id if student_row else None
        roll_number = student_row.roll_number if student_row else None
        batch_id = student_row.batch_id if student_row else getattr(user_row, "batch_id", None)

        branch_id = user_row.branch_id
        if not branch_id and batch_id:
            b_row = session.scalar(select(Batch).where(Batch.id == batch_id))
            if b_row:
                branch_id = b_row.branch_id

        # 1. Fetch exams assigned to the student's batch or scoped to ALL for their branch/institute
        exam_rows: List[Dict[str, Any]] = []
        exam_stmt = select(Exam)
        user_inst = user_row.institute_id
        if user_inst:
            exam_stmt = exam_stmt.where(Exam.institute_id == user_inst)
        if branch_id:
            exam_stmt = exam_stmt.where(Exam.branch_id == branch_id)
        else:
            exam_stmt = exam_stmt.where(Exam.branch_id.is_(None))
        exam_stmt = exam_stmt.order_by(Exam.created_at.desc())

        raw_exams = session.scalars(exam_stmt).all()

        # D-03: Pre-fetch scoped exam batches in 1 bulk query to eliminate N+1 loops (HIGH-04)
        scoped_ex_ids = [
            ex.id for ex in raw_exams
            if (ex.batch_scope or "ALL").upper() not in ("ALL", "") and not _parse_allowed_batch_ids(ex.batch_ids)
        ]
        batch_ids_by_exam: Dict[str, set] = {}
        if scoped_ex_ids:
            eb_rows = session.execute(
                select(ExamBatch.exam_id, ExamBatch.batch_id).where(ExamBatch.exam_id.in_(scoped_ex_ids))
            ).all()
            for eid, bid in eb_rows:
                if bid:
                    batch_ids_by_exam.setdefault(eid, set()).add(bid)

        for ex in raw_exams:
            scope = (ex.batch_scope or "ALL").upper()
            is_visible = False
            if scope in ("ALL", ""):
                is_visible = True
            else:
                allowed_bids = _parse_allowed_batch_ids(ex.batch_ids)
                if not allowed_bids:
                    allowed_bids = batch_ids_by_exam.get(ex.id, set())
                if batch_id and str(batch_id) in allowed_bids:
                    is_visible = True

            if is_visible:
                exam_rows.append({
                    "id": ex.id,
                    "title": ex.title,
                    "subject": ex.subject,
                    "total_marks": ex.total_marks,
                    "is_published": 1 if bool(ex.is_published == 1 or ex.status == "PUBLISHED" or ex.lifecycle_status == "PUBLISHED") else 0,
                    "status": ex.status,
                    "lifecycle_status": ex.lifecycle_status,
                    "created_at": ex.created_at,
                    "question_paper_path": ex.question_paper_path,
                    "answer_key_path": ex.answer_key_path,
                    "is_document_purged": bool(ex.is_document_purged)
                })

        # 2. Fetch submissions for this student
        sub_filters = []
        if student_id:
            sub_filters.append(Submission.student_id == student_id)
        if roll_number:
            sub_filters.append(func.upper(Submission.roll_number) == roll_number.upper())
        if not sub_filters:
            sub_filters.append(Submission.student_id == user_id)

        sub_stmt = (
            select(Submission, Exam)
            .options(
                # Legacy large TEXT blob the portal never renders; deferring it
                # removes it from the wire on every portal poll. page_hashes_json
                # and integrity_flags_json hold nothing, so they stay as they are.
                defer(Submission.stage1_extraction_json),
            )
            .join(Exam, Submission.exam_id == Exam.id)
            .where(or_(*sub_filters), Submission.submission_status == 'SUBMITTED')
        )
        # D-22: Strict multi-tenant isolation — scope submissions by institute and branch
        if user_inst:
            sub_stmt = sub_stmt.where(Exam.institute_id == user_inst)
        if branch_id:
            sub_stmt = sub_stmt.where(or_(Exam.branch_id == branch_id, Exam.branch_id.is_(None)))

        sub_stmt = sub_stmt.order_by(Submission.created_at.desc())
        sub_exam_rows = session.execute(sub_stmt).all()

        # Deduplicate submissions by exam_id (keep only newest active submission per exam)
        seen_exam_ids = set()
        deduped_sub_pairs = []
        for s, ex in sub_exam_rows:
            if s.exam_id not in seen_exam_ids:
                seen_exam_ids.add(s.exam_id)
                deduped_sub_pairs.append((s, ex))

        all_candidate_subs = []
        for s, ex in deduped_sub_pairs:
            is_pub = bool(s.publication_status == "PUBLISHED" or ex.is_published == 1 or ex.status == "PUBLISHED" or ex.lifecycle_status == "PUBLISHED")
            all_candidate_subs.append({
                "raw_sub": s,
                "raw_exam": ex,
                "id": s.id,
                "exam_id": s.exam_id,
                "exam_title": ex.title,
                "exam_subject": ex.subject,
                "is_published": is_pub,
                "status": s.status,
                "created_at": s.created_at,
                "is_absent": False,
            })

        # Reconcile absent exams strictly for officially published exams
        for ex in exam_rows:
            if ex["id"] not in seen_exam_ids:
                is_pub = bool(ex.get("is_published"))
                if is_pub:
                    all_candidate_subs.append({
                        "raw_sub": None,
                        "raw_exam": ex,
                        "id": f"absent_{ex['id']}_{student_id or user_id}",
                        "exam_id": ex["id"],
                        "exam_title": ex["title"],
                        "exam_subject": ex["subject"],
                        "is_published": is_pub,
                        "status": "ABSENT",
                        "created_at": ex.get("created_at"),
                        "is_absent": True,
                    })

        # Apply filtering (Search, Subject, Status)
        filtered = []
        for item in all_candidate_subs:
            # Search filter
            if search and search.strip():
                q = search.strip().lower()
                title_match = q in (item["exam_title"] or "").lower()
                subject_match = q in (item["exam_subject"] or "").lower()
                if not title_match and not subject_match:
                    continue

            # Subject filter
            if subject and subject.strip().upper() != "ALL":
                if (item["exam_subject"] or "").lower() != subject.strip().lower():
                    continue

            # Status filter
            if status and status.strip().upper() != "ALL":
                st_up = status.strip().upper()
                if st_up == "PUBLISHED" and not item["is_published"]:
                    continue
                if st_up in ["IN_PROGRESS", "UNDER_EVALUATION"] and item["is_published"]:
                    continue

            filtered.append(item)

        total = len(filtered)
        offset = max(0, (page - 1) * limit)
        page_slice = filtered[offset : offset + limit]

        # D-03: Bulk pre-fetch Revaluations and Answers for the current page slice in 2 queries total
        slice_published_sub_ids = [
            item["raw_sub"].id for item in page_slice
            if item.get("raw_sub") and (user_role != "STUDENT" or item.get("is_published"))
        ]
        slice_reval_map: Dict[str, Dict[str, Any]] = {}
        slice_answers_map: Dict[str, List[Dict[str, Any]]] = {}
        slice_archive_map: Dict[str, Dict[str, Any]] = {}
        slice_exam_ids = list({item["exam_id"] for item in page_slice if item.get("exam_id")})
        slice_first_opened_map: Dict[str, str] = {}
        if slice_exam_ids:
            open_rows = session.execute(
                select(SubmissionWindow.exam_id, func.min(SubmissionWindow.opened_at))
                .where(SubmissionWindow.exam_id.in_(slice_exam_ids))
                .group_by(SubmissionWindow.exam_id)
            ).all()
            slice_first_opened_map = {eid: op for eid, op in open_rows if op}

        if slice_published_sub_ids:
            archive_records = session.scalars(
                select(PublishedDocumentArchive)
                .where(PublishedDocumentArchive.submission_id.in_(slice_published_sub_ids))
            ).all()
            for arc in archive_records:
                slice_archive_map[arc.submission_id] = {
                    "id": arc.id,
                    "submission_id": arc.submission_id,
                    "archive_status": arc.archive_status,
                    "drive_file_id": arc.drive_file_id,
                    "drive_web_view_link": arc.drive_web_view_link,
                    "exported_at": arc.exported_at,
                }

            reval_records = session.scalars(
                select(RevaluationRequest)
                .where(RevaluationRequest.submission_id.in_(slice_published_sub_ids))
                .order_by(RevaluationRequest.requested_at.desc())
            ).all()
            slice_reval_ids = [r.id for r in reval_records]
            slice_reval_decisions: Dict[str, List[RevaluationQuestionDecision]] = {}
            if slice_reval_ids:
                for d in session.scalars(
                    select(RevaluationQuestionDecision)
                    .where(RevaluationQuestionDecision.request_id.in_(slice_reval_ids))
                    .order_by(RevaluationQuestionDecision.resolved_at.asc())
                ).all():
                    slice_reval_decisions.setdefault(d.request_id, []).append(d)
            for r in select_preferred_revaluation_requests(
                reval_records, slice_reval_decisions
            ):
                if r.submission_id not in slice_reval_map:
                    decisions = slice_reval_decisions.get(r.id, [])
                    progress = question_progress(request_question_tokens(r), decisions)
                    slice_reval_map[r.submission_id] = {
                        "id": r.id,
                        "submission_id": r.submission_id,
                        "student_id": r.student_id,
                        "exam_id": r.exam_id,
                        "status": r.status,
                        "question_ids_json": r.question_ids_json,
                        "student_reason": r.student_reason,
                        "student_remark": r.student_reason,
                        "decision": r.decision,
                        "reviewer_notes": r.reviewer_notes,
                        "teacher_feedback": r.reviewer_notes,
                        "resolved_by": r.resolved_by,
                        "requested_at": r.requested_at,
                        "resolved_at": r.resolved_at,
                        "expires_at": r.expires_at,
                        "question_decisions": [serialize_decision(d) for d in decisions],
                        "resolved_question_count": progress["resolved_questions"],
                        "total_question_count": progress["total_questions"],
                        "fully_resolved": progress["fully_resolved"],
                    }

            all_answers = session.scalars(
                select(Answer)
                .where(Answer.submission_id.in_(slice_published_sub_ids))
                .order_by(Answer.question_id.asc())
            ).all()
            for a in all_answers:
                slice_answers_map.setdefault(a.submission_id, []).append({
                    "id": a.id,
                    "submission_id": a.submission_id,
                    "question_id": a.question_id,
                    "subquestion_id": a.subquestion_id,
                    "section_id": a.section_id,
                    "awarded_marks": a.awarded_marks,
                    "max_marks": a.max_marks,
                    "extracted_text": a.extracted_text,
                    "grading_rationale": a.grading_rationale,
                    "feedback": a.grading_rationale,
                    "needs_review": a.needs_review,
                    "review_reason": a.review_reason,
                    "page_number": a.page_number,
                    "confidence_score": round(1.0 - (a.grading_uncertainty or 0.0), 2),
                    "is_manually_edited": a.is_manual_override,
                    "is_manual_override": a.is_manual_override,
                    "override_reason": a.override_reason,
                    "is_extra_attempt": a.is_extra_attempt,
                    "is_missing": a.is_missing,
                })

        # For ONLY the paginated items, fully hydrate answers, revaluations, and retention
        hydrated_items = []
        for item in page_slice:
            s = item["raw_sub"]
            ex = item["raw_exam"]
            if item["is_absent"] or s is None:
                # Reconciled absent exam
                hydrated_items.append({
                    "id": item["id"],
                    "exam_id": item["exam_id"],
                    "batch_id": batch_id,
                    "student_id": student_id,
                    "roll_number": roll_number or "",
                    "student_name": getattr(user_row, "full_name", "Student"),
                    "submission_status": "ABSENT",
                    "status": "ABSENT",
                    "is_absent": True,
                    "total_awarded_marks": 0.0,
                    "max_marks": ex["total_marks"] if isinstance(ex, dict) else ex.total_marks,
                    "percentage": 0.0,
                    "total_pages": 0,
                    "storage_path": "",
                    "created_at": item["created_at"],
                    "updated_at": item["created_at"],
                    "publication_status": "PUBLISHED" if item["is_published"] else "UNPUBLISHED",
                    "is_document_purged": False,
                    "exam_title": item["exam_title"],
                    "exam_subject": item["exam_subject"],
                    "exam_total_marks": ex["total_marks"] if isinstance(ex, dict) else ex.total_marks,
                    "exam_created_at": item.get("created_at"),
                    "exam_date": slice_first_opened_map.get(item["exam_id"]) or item.get("created_at"),
                    "exam_is_published": 1 if item["is_published"] else 0,
                    "exam_question_paper_path": ex.get("question_paper_path") if isinstance(ex, dict) else ex.question_paper_path,
                    "exam_answer_key_path": ex.get("answer_key_path") if isinstance(ex, dict) else ex.answer_key_path,
                    "exam_is_document_purged": False,
                    "is_published": item["is_published"],
                    "student_status": "Absent",
                    "has_question_paper": bool(item["is_published"] and (ex.get("question_paper_path") if isinstance(ex, dict) else ex.question_paper_path)),
                    "has_answer_key": bool(item["is_published"] and (ex.get("answer_key_path") if isinstance(ex, dict) else ex.answer_key_path)),
                    "answers": [],
                    "revaluation": None,
                    "drive_archive": None,
                    "days_remaining": None,
                    "retention": {"days_remaining": None, "is_active": False}
                })
            else:
                exam_is_pub = 1 if bool(ex.is_published == 1 or ex.status == "PUBLISHED" or ex.lifecycle_status == "PUBLISHED") else 0
                is_pub = bool(s.publication_status == "PUBLISHED" or exam_is_pub == 1)
                exam_purged = bool(ex.is_document_purged)

                sub_dict = {
                    "id": s.id,
                    "exam_id": s.exam_id,
                    "batch_id": s.batch_id,
                    "student_id": s.student_id,
                    "roll_number": s.roll_number,
                    "student_name": s.student_name,
                    "submission_status": s.submission_status,
                    "status": s.status,
                    "total_awarded_marks": s.total_awarded_marks if (user_role != "STUDENT" or is_pub) else None,
                    "max_marks": s.max_marks,
                    "percentage": s.percentage if (user_role != "STUDENT" or is_pub) else None,
                    "total_pages": s.page_count,
                    "storage_path": s.original_file_path,
                    "created_at": s.created_at,
                    "updated_at": s.updated_at,
                    "publication_status": s.publication_status if is_pub else "UNPUBLISHED",
                    "is_document_purged": bool(s.is_document_purged),
                    "exam_title": ex.title,
                    "exam_subject": ex.subject,
                    "exam_total_marks": ex.total_marks,
                    "exam_created_at": ex.created_at,
                    "exam_date": slice_first_opened_map.get(s.exam_id) or ex.created_at,
                    "exam_published_at": ex.published_at,
                    "exam_revaluation_window_until": ex.revaluation_window_until,
                    "exam_is_published": exam_is_pub,
                    "exam_status": ex.status,
                    "exam_lifecycle_status": ex.lifecycle_status,
                    "exam_question_paper_path": ex.question_paper_path,
                    "exam_answer_key_path": ex.answer_key_path,
                    "exam_is_document_purged": exam_purged,
                    "is_published": is_pub,
                    "has_question_paper": bool(is_pub and ex.question_paper_path and not exam_purged),
                    "has_answer_key": bool(is_pub and ex.answer_key_path and not exam_purged),
                    "student_status": "Results Published" if is_pub else ("Under Evaluation" if s.status in ["QUEUED", "PROCESSING", "GRADED", "COMPLETED", "NEEDS_REVIEW", "PAUSED_QUOTA"] else "Submitted"),
                    "answers": [],
                    "revaluation": None,
                    "retention": {"days_remaining": None, "is_active": False},
                    "days_remaining": None,
                }

                if user_role != "STUDENT" or is_pub:
                    from backend.app.services.institute_settings_service import (
                        get_institute_settings,
                        resolve_institute_id_for_branch,
                    )

                    ex_inst_id = ex.institute_id or resolve_institute_id_for_branch(
                        db, ex.branch_id
                    )
                    ex_inst_cfg = get_institute_settings(ex_inst_id, db=db)
                    sub_dict["retention"] = RetentionService.get_retention_info(
                        sub_dict,
                        revaluation_window_days=ex_inst_cfg.revaluation_window_days,
                        revaluation_enabled=ex_inst_cfg.revaluation_enabled,
                    )
                    sub_dict["days_remaining"] = sub_dict["retention"].get("days_remaining")
                    sub_dict["revaluation"] = slice_reval_map.get(s.id)
                    sub_dict["answers"] = slice_answers_map.get(s.id, [])
                    sub_dict["drive_archive"] = slice_archive_map.get(s.id)

                hydrated_items.append(sub_dict)

        return {
            "items": hydrated_items,
            "total": total,
            "page": page,
            "limit": limit,
            "has_more": (offset + len(hydrated_items)) < total
        }


@router.get("/past-submissions")
async def get_student_past_submissions(
    page: int = Query(1, ge=1),
    limit: int = Query(5, ge=1, le=50),
    search: Optional[str] = Query(None),
    subject: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Paginated past exams endpoint for student portal infinite scrolling.
    Fetches submissions in lightweight batches of 4-5 items, hydrating full
    answers breakdown and revaluations only for the requested batch.
    """
    user_id = current_user.get("sub") or current_user.get("id")
    user_role = current_user.get("role", "STUDENT")
    return await asyncio.to_thread(
        _fetch_past_submissions_sync,
        user_id,
        user_role,
        page,
        limit,
        search,
        subject,
        status,
    )


# --- Parent onboarding: student self-service guardian number -----------------

_phone_edit_log: Dict[str, List[float]] = {}
_phone_edit_lock = threading.Lock()
PHONE_EDIT_DAILY_CAP = 3


class ParentPhoneUpdateRequest(BaseModel):
    parent_phone: str = Field(..., min_length=1, max_length=20)


@router.patch("/me/parent-phone")
def update_my_parent_phone(
    req: ParentPhoneUpdateRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Let a claimed student correct the guardian mobile used by the Parent Portal.

    This is the recovery path behind the app-open banner: the branch may have
    linked a wrong number, and re-entering it at the branch is slow. Changing the
    number immediately deactivates the old read-only parent link so an outdated
    guardian cannot keep access.
    """
    user_id = current_user.get("sub") or current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")

    clean = normalize_phone_number(req.parent_phone)
    if not clean:
        raise HTTPException(
            status_code=422,
            detail="Enter a valid 10-digit Indian mobile number.",
        )

    now_ts = time.time()
    with _phone_edit_lock:
        attempts = [t for t in _phone_edit_log.get(user_id, []) if now_ts - t < 86400]
        if len(attempts) >= PHONE_EDIT_DAILY_CAP:
            raise HTTPException(
                status_code=429,
                detail="Too many parent number changes today. Contact your branch.",
            )
        attempts.append(now_ts)
        _phone_edit_log[user_id] = attempts

    with get_session() as session:
        from backend.app.services.institute_settings_service import (
            get_institute_settings,
            resolve_institute_id_for_user,
        )

        inst_id = resolve_institute_id_for_user(session, current_user)
        if not get_institute_settings(inst_id, db=session).student_can_edit_parent_phone:
            raise HTTPException(
                status_code=403,
                detail="Updating parent mobile number is managed by your branch administrator.",
            )

        student = session.scalar(
            select(Student)
            .where(Student.user_id == user_id)
            .order_by(Student.claimed_at.desc())
            .limit(1)
        )
        if not student:
            raise HTTPException(status_code=404, detail="Student profile not found")

        old_phone = student.parent_phone
        if old_phone == clean:
            return {
                "status": "success",
                "changed": False,
                "parent_phone": clean,
            }

        if old_phone:
            session.execute(
                update(ParentStudent)
                .where(ParentStudent.student_id == student.id)
                .values(is_active=0)
            )

        student.parent_phone = clean
        try:
            from backend.app.services.banner_service import (
                mark_parent_phone_banners_completed,
            )

            mark_parent_phone_banners_completed(session, user_id)
        except Exception:
            pass
        session.add(
            AuditLog(
                id=f"audit_{uuid.uuid4().hex[:12]}",
                user_id=user_id,
                field_name="parent_phone",
                old_value=old_phone,
                new_value=clean,
                action="STUDENT_PARENT_PHONE_UPDATE",
                resource_type="STUDENT",
                resource_id=student.id,
                details_json=json.dumps({"source": "student_banner"}),
                created_at=get_iso_now(),
            )
        )
        session.commit()

        branch_id = None
        if student.batch_id:
            branch_id = session.scalar(
                select(Batch.branch_id).where(Batch.id == student.batch_id)
            )
        if branch_id:
            PortalStateEpochManager.bump_branch(branch_id)

    return {
        "status": "success",
        "changed": True,
        "parent_phone": clean,
    }
