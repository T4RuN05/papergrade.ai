"""Read-only, DB-backed Gemini function-calling tools for ROOT_ADMIN Mark.

Every tool opens a short-lived chat DB session, runs bounded read-only queries,
and closes the session immediately before returning JSON-serializable data.
Strictly invoked only when current_user['role'] == 'ROOT_ADMIN'.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from google.genai import types
from sqlalchemy import desc, func, or_, select

from backend.app.db.session import get_chat_session
from backend.app.db.models import (
    Answer,
    ApiUsageEvent,
    Batch,
    Branch,
    CriterionScore,
    EvaluationQueue,
    Exam,
    ExamBatch,
    Institute,
    ParentStudent,
    RevaluationRequest,
    RubricVersion,
    Student,
    Submission,
    SubmissionWindow,
    TechnicalReport,
    User,
    UserSession,
)
from backend.app.db.models.auth import PasswordResetRequest
from backend.app.db.models.grading import VertexBatchRun

logger = logging.getLogger(__name__)


ROOT_ADMIN_FUNCTION_DECLARATIONS: List[types.FunctionDeclaration] = [
    types.FunctionDeclaration(
        name="root_query_users",
        description=(
            "Search or list users across ALL roles (ROOT_ADMIN, INSTITUTE_DIRECTOR, "
            "BRANCH_MANAGER, STUDENT, PARENT). Returns user identity, role, institute/branch, "
            "active status, last session activity, and linked children for parents."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "role": types.Schema(
                    type=types.Type.STRING,
                    description="Optional role filter: ROOT_ADMIN, INSTITUTE_DIRECTOR, BRANCH_MANAGER, STUDENT, or PARENT.",
                ),
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="Optional name, email, phone, or roll number search string.",
                ),
                "institute_id": types.Schema(type=types.Type.STRING),
                "branch_id": types.Schema(type=types.Type.STRING),
                "limit": types.Schema(type=types.Type.INTEGER, description="Max rows (default 25, max 60)."),
            },
        ),
    ),
    types.FunctionDeclaration(
        name="root_inspect_student",
        description=(
            "Deep-inspect any student across ALL institutes, branches, and batches by name, "
            "roll number, or student_id. Returns full student profile, parent phone and linked "
            "parent account(s) with last activity, individual analytics (average, accuracy, "
            "attempt rate, lost-marks autopsy), ALL exam submissions (published, evaluated, "
            "evaluating, uploaded, failed, absent) with question-level marks, criterion verdicts/evidence, "
            "and revaluation history."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="Student full name, partial/fuzzy name, roll number (e.g. C25-BVI-087), or student_id.",
                ),
                "include_question_details": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="Include per-question marks and criterion verdicts for recent exams (default false; set true only when asked about question-level details).",
                ),
            },
            required=["query"],
        ),
    ),
    types.FunctionDeclaration(
        name="root_query_roster",
        description=(
            "Query student roster counts, portal account claim status (claimed vs unclaimed), "
            "parent phone coverage, and student lists across ALL institutes, branches, and batches "
            "(reads from the Student roster table, including unclaimed students who do not yet have User accounts)."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "institute": types.Schema(
                    type=types.Type.STRING,
                    description="Optional institute ID, code, or name (e.g. 'CATCH 25', 'C25', 'inst_e1eeda3473c3').",
                ),
                "branch": types.Schema(
                    type=types.Type.STRING,
                    description="Optional branch ID, code, or name (e.g. 'Kandivali (E)', 'Kandivali East', 'KVIE', 'Borivali').",
                ),
                "batch": types.Schema(
                    type=types.Type.STRING,
                    description="Optional batch ID or name substring (e.g. '11th CET', '12th CET-1').",
                ),
                "claimed": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="Optional filter: true for portal-claimed students only, false for unclaimed only.",
                ),
                "has_parent_phone": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="Optional filter: true if parent phone is set, false if missing.",
                ),
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="Optional student name or roll number substring.",
                ),
                "include_students": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="Include individual student rows (default false for counts; automatically included if <=25 students match or set true).",
                ),
            },
        ),
    ),
    types.FunctionDeclaration(
        name="root_inspect_exam",
        description=(
            "Search, list, or deep-inspect exams across ALL institutes, branches, and batches "
            "(any status: PUBLISHED, EVALUATED, EVALUATING, UPLOADED, CREATED, RUBRIC_APPROVED, draft). "
            "Supports filtering by institute (ID, code, or name like 'CATCH 25'), branch (ID, code, or name like 'Borivali'), "
            "status, is_published (true/false), and sort_order ('newest' or 'oldest' for first/earliest exam). "
            "For a single matched exam, returns full metadata, scoped batches, submission status counts, "
            "class stats, submission windows, Vertex Batch runs, ALL rubric versions, and student marks."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="Optional exam title, subject, or exam_id (e.g. '11th Physics Sound'). Leave empty when filtering by institute/branch/status/is_published.",
                ),
                "institute": types.Schema(
                    type=types.Type.STRING,
                    description="Optional institute ID, code, or name (e.g. 'CATCH 25', 'C25', 'inst_e1eeda3473c3').",
                ),
                "branch": types.Schema(
                    type=types.Type.STRING,
                    description="Optional branch ID, code, or name (e.g. 'Borivali', 'BVI', 'Kandivali', 'br_c25_acbdd4d8').",
                ),
                "status": types.Schema(
                    type=types.Type.STRING,
                    description="Optional exam status filter: PUBLISHED, EVALUATED, EVALUATING, CREATED, RUBRIC_APPROVED, UPLOADED.",
                ),
                "is_published": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="Optional publication filter: false for all unpublished exams, true for published only.",
                ),
                "sort_order": types.Schema(
                    type=types.Type.STRING,
                    description="Sort by created_at: 'newest' (default) or 'oldest' (use 'oldest' to find the first/earliest exam).",
                ),
                "include_submissions": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="Include student-by-student marks & statuses for a single matched exam (default true).",
                ),
                "include_rubric_criteria": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="Include full question-by-question rubric criteria text (default false; set true when asked about rubric details).",
                ),
            },
        ),
    ),
    types.FunctionDeclaration(
        name="root_query_revaluations",
        description=(
            "List and inspect revaluation/appeal requests system-wide across all institutes, "
            "branches, and exams. Filter optionally by status (SUBMITTED, UNDER_REVIEW, RESOLVED, REJECTED) "
            "or exam_id."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "status": types.Schema(type=types.Type.STRING),
                "exam_id": types.Schema(type=types.Type.STRING),
                "limit": types.Schema(type=types.Type.INTEGER, description="Max rows (default 25, max 50)."),
            },
        ),
    ),
    types.FunctionDeclaration(
        name="root_query_technical_reports",
        description=(
            "List and inspect technical/issue reports submitted by students, parents, or staff "
            "across the entire platform. Filter optionally by status (OPEN, IN_PROGRESS, RESOLVED, CLOSED) "
            "or category."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "status": types.Schema(type=types.Type.STRING),
                "category": types.Schema(type=types.Type.STRING),
                "limit": types.Schema(type=types.Type.INTEGER, description="Max rows (default 20, max 50)."),
            },
        ),
    ),
    types.FunctionDeclaration(
        name="root_query_telemetry",
        description=(
            "Query system-wide API usage telemetry, token consumption (input, output, thinking, cached), "
            "estimated USD/INR cost, error rates, latency, EvaluationQueue health, recent VertexBatchRuns, "
            "and pending PasswordResetRequests."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "days": types.Schema(
                    type=types.Type.INTEGER,
                    description="Lookback window in days (default 7, min 1, max 90).",
                ),
                "group_by": types.Schema(
                    type=types.Type.STRING,
                    description="Breakdown dimension: 'purpose' (default), 'model', or 'exam'.",
                ),
            },
        ),
    ),
    types.FunctionDeclaration(
        name="root_query_analytics",
        description=(
            "Run live academic analytics for any institute or branch (batch comparisons, "
            "score bands, top performers, at-risk students, latest exam stats, and parent adoption)."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "institute": types.Schema(
                    type=types.Type.STRING,
                    description="Optional institute ID, code, or name (e.g. 'CATCH 25', 'TEST INSTITUTE').",
                ),
                "institute_id": types.Schema(type=types.Type.STRING),
                "branch": types.Schema(
                    type=types.Type.STRING,
                    description="Optional branch ID, code, or name (e.g. 'Borivali', 'Test Branch - Borivali').",
                ),
                "branch_id": types.Schema(type=types.Type.STRING),
                "batch_id": types.Schema(type=types.Type.STRING),
            },
        ),
    ),
]

ROOT_ADMIN_TOOL_NAMES = {d.name for d in ROOT_ADMIN_FUNCTION_DECLARATIONS}


def _norm_loc_name(val: Optional[str]) -> str:
    """Normalize branch/location text so 'kandivali east' matches 'Kandivali (E)'."""
    s = (val or "").lower().strip()
    s = s.replace("(e)", " east ").replace("(w)", " west ").replace("(n)", " north ").replace("(s)", " south ")
    return " ".join("".join(ch if ch.isalnum() or ch.isspace() else " " for ch in s).split())


def _institute_matches(inst: Institute, filter_str: str) -> bool:
    fl = filter_str.strip().lower()
    if not fl:
        return True
    if inst.id == filter_str.strip() or (inst.code or "").lower() == fl:
        return True
    return _norm_loc_name(fl) in _norm_loc_name(inst.name)


def _branch_matches(br: Branch, filter_str: str) -> bool:
    fl = filter_str.strip().lower()
    if not fl:
        return True
    if br.id == filter_str.strip() or (br.code or "").lower() == fl:
        return True
    nf = _norm_loc_name(fl)
    nb = _norm_loc_name(br.name)
    nc = _norm_loc_name(br.city)
    return bool(nf and (nf in nb or nb in nf or nf == nc))


def _resolve_branches(branches: List[Branch], filter_str: str) -> List[Branch]:
    """Resolve branches by exact ID/code/name first, then specific substring, then city."""
    raw = filter_str.strip()
    fl = raw.lower()
    nf = _norm_loc_name(raw)
    if not nf and not fl:
        return list(branches)
    exact = [
        b for b in branches
        if b.id == raw or (b.code or "").lower() == fl or (nf and _norm_loc_name(b.name) == nf)
    ]
    if exact:
        return exact
    containing = [b for b in branches if nf and nf in _norm_loc_name(b.name)]
    if containing:
        return containing
    return [
        b for b in branches
        if nf and (_norm_loc_name(b.name) in nf or _norm_loc_name(b.city) == nf)
    ]


def _clamp_limit(val: Any, default: int = 25, maximum: int = 60) -> int:
    try:
        n = int(val)
        return max(1, min(n, maximum))
    except (TypeError, ValueError):
        return default


def _tool_query_users(args: Dict[str, Any]) -> Dict[str, Any]:
    role = (args.get("role") or "").strip().upper() or None
    q = (args.get("query") or "").strip()
    institute_id = (args.get("institute_id") or "").strip() or None
    branch_id = (args.get("branch_id") or "").strip() or None
    limit = _clamp_limit(args.get("limit"), 25, 60)

    with get_chat_session() as db:
        role_counts = {
            str(r): int(c)
            for r, c in db.execute(select(User.role, func.count(User.id)).group_by(User.role)).all()
        }
        stmt = select(User)
        if role:
            stmt = stmt.where(User.role == role)
        if institute_id:
            stmt = stmt.where(User.institute_id == institute_id)
        if branch_id:
            stmt = stmt.where(User.branch_id == branch_id)
        if q:
            like = f"%{q}%"
            stmt = stmt.where(
                or_(
                    User.full_name.ilike(like),
                    User.email.ilike(like),
                    User.phone_number.ilike(like),
                    User.id == q,
                )
            )
        users = db.scalars(stmt.order_by(desc(User.created_at)).limit(limit)).all()
        user_ids = [u.id for u in users]

        last_active: Dict[str, str] = {}
        if user_ids:
            for uid, ts in db.execute(
                select(UserSession.user_id, func.max(UserSession.last_active_at))
                .where(UserSession.user_id.in_(user_ids))
                .group_by(UserSession.user_id)
            ).all():
                if ts:
                    last_active[uid] = ts

        parent_children: Dict[str, List[Dict[str, str]]] = {}
        parent_ids = [u.id for u in users if u.role == "PARENT"]
        if parent_ids:
            rows = db.execute(
                select(ParentStudent.parent_user_id, Student.full_name, Student.roll_number, ParentStudent.is_active)
                .join(Student, Student.id == ParentStudent.student_id)
                .where(ParentStudent.parent_user_id.in_(parent_ids))
            ).all()
            for p_uid, s_name, s_roll, active in rows:
                parent_children.setdefault(p_uid, []).append(
                    {"student_name": s_name, "roll_number": s_roll, "link_active": bool(active)}
                )

        inst_map = {i.id: i.name for i in db.scalars(select(Institute)).all()}
        br_map = {b.id: b.name for b in db.scalars(select(Branch)).all()}

        items = []
        for u in users:
            entry: Dict[str, Any] = {
                "id": u.id,
                "full_name": u.full_name,
                "email": u.email,
                "phone": getattr(u, "phone_number", None),
                "role": u.role,
                "is_active": bool(getattr(u, "is_active", 1)),
                "institute": inst_map.get(u.institute_id) if u.institute_id else None,
                "branch": br_map.get(u.branch_id) if u.branch_id else None,
                "last_active_at": last_active.get(u.id),
                "created_at": u.created_at,
            }
            if u.role == "PARENT":
                entry["linked_students"] = parent_children.get(u.id, [])
            items.append(entry)

        return {
            "total_users_by_role": role_counts,
            "returned_count": len(items),
            "users": items,
        }


def _tool_inspect_student(args: Dict[str, Any]) -> Dict[str, Any]:
    q = (args.get("query") or "").strip()
    if not q:
        return {"error": "Provide a student name, roll number, or student_id."}
    include_q = bool(args.get("include_question_details", False))

    from backend.app.chat.context import _student_match_score, format_criterion_verdict
    from backend.app.services.analytics_service import get_student_analytics

    with get_chat_session() as db:
        stu = db.scalar(
            select(Student).where(
                or_(
                    Student.id == q,
                    func.upper(Student.roll_number) == q.upper(),
                )
            )
        )
        candidates: List[Student] = []
        if stu:
            candidates = [stu]
        else:
            all_stus = db.scalars(select(Student)).all()
            ql = q.lower()
            direct = [s for s in all_stus if ql in (s.full_name or "").lower() or ql in (s.roll_number or "").lower()]
            if direct:
                candidates = direct[:5]
            else:
                q_words = [w for w in ql.split() if len(w) >= 2]
                scored_stus = sorted(
                    ((_student_match_score(s, ql, q_words), s) for s in all_stus),
                    key=lambda x: x[0],
                    reverse=True,
                )
                candidates = [s for sc, s in scored_stus[:5] if sc > 0]

        if not candidates:
            return {"found": False, "message": f"No student matched '{q}' across any institute or branch."}

        batch_map = {b.id: b for b in db.scalars(select(Batch)).all()}
        branch_map = {b.id: b for b in db.scalars(select(Branch)).all()}
        inst_map = {i.id: i for i in db.scalars(select(Institute)).all()}

        # If multiple ambiguous matches, return compact list + full detail for the best match
        target = candidates[0]
        others = [
            {
                "student_id": s.id,
                "full_name": s.full_name,
                "roll_number": s.roll_number,
                "batch": batch_map[s.batch_id].name if s.batch_id in batch_map else None,
            }
            for s in candidates[1:]
        ]

        bt = batch_map.get(target.batch_id)
        br = branch_map.get(bt.branch_id) if bt else None
        inst = inst_map.get(br.institute_id) if br else None

        # Parent details
        parent_links = db.execute(
            select(ParentStudent, User)
            .join(User, User.id == ParentStudent.parent_user_id)
            .where(ParentStudent.student_id == target.id)
        ).all()
        parents = []
        for ps, pu in parent_links:
            p_last = db.scalar(
                select(func.max(UserSession.last_active_at)).where(UserSession.user_id == pu.id)
            )
            parents.append({
                "parent_user_id": pu.id,
                "full_name": pu.full_name,
                "email": pu.email,
                "phone": getattr(pu, "phone_number", None),
                "link_active": bool(ps.is_active),
                "last_active_at": p_last,
            })

        # Individual analytics
        analytics_summary: Dict[str, Any] = {}
        try:
            raw_a = get_student_analytics(db, target.id)
            analytics_summary = {
                "average_pct": raw_a.get("average_pct"),
                "accuracy_pct": raw_a.get("accuracy_pct"),
                "attempt_rate_pct": raw_a.get("attempt_rate_pct"),
                "consistency_score": raw_a.get("consistency_score"),
                "exams_count": raw_a.get("exams_count"),
                "lost_marks_autopsy": raw_a.get("lost_marks_autopsy"),
                "top_recovery_opportunities": (raw_a.get("top_recovery_opportunities") or [])[:5],
                "top_weak_topics": (raw_a.get("top_weak_topics") or [])[:5],
            }
        except Exception as exc:
            logger.debug("root_inspect_student analytics fallback: %s", exc)

        # All submissions across EVERY status (up to 100 so earliest exams are never dropped)
        subs = db.scalars(
            select(Submission)
            .where(Submission.student_id == target.id)
            .order_by(desc(Submission.submitted_at), desc(Submission.created_at))
            .limit(100)
        ).all()
        exam_ids = list({s.exam_id for s in subs if s.exam_id})
        exams_by_id = {
            e.id: e for e in db.scalars(select(Exam).where(Exam.id.in_(exam_ids))).all()
        } if exam_ids else {}
        topic_maps_by_exam: Dict[str, Dict[str, Any]] = {}
        if exam_ids and include_q:
            from backend.app.db.models import ExamQuestionTopic
            for qt in db.scalars(
                select(ExamQuestionTopic).where(ExamQuestionTopic.exam_id.in_(exam_ids))
            ).all():
                topic_maps_by_exam.setdefault(qt.exam_id, {})[qt.question_id] = qt

        sub_items = []
        for idx, sub in enumerate(subs):
            ex = exams_by_id.get(sub.exam_id)
            max_m = sub.max_marks or (ex.total_marks if ex else None)
            pct = sub.percentage
            score_display = (
                f"{sub.total_awarded_marks} / {max_m} ({pct}%)"
                if sub.total_awarded_marks is not None and max_m
                else (str(sub.total_awarded_marks) if sub.total_awarded_marks is not None else None)
            )
            entry: Dict[str, Any] = {
                "submission_id": sub.id,
                "exam_id": sub.exam_id,
                "exam_title": ex.title if ex else None,
                "subject": ex.subject if ex else None,
                "exam_status": ex.status if ex else None,
                "exam_created_at": ex.created_at if ex else None,
                "status": sub.status,
                "publication_status": sub.publication_status,
                "awarded_marks": sub.total_awarded_marks,
                "max_marks": max_m,
                "percentage": pct,
                "score_display": score_display,
                "page_count": sub.page_count,
                "submitted_at": sub.submitted_at,
                "created_at": sub.created_at,
                "graded_at": sub.graded_at,
                "error_message": sub.error_message,
                "route": f"/grading/{sub.id}",
            }
            if include_q and idx < 3 and sub.status in ("COMPLETED", "GRADED", "REVIEWED", "NEEDS_REVIEW"):
                answers = db.scalars(
                    select(Answer)
                    .where(Answer.submission_id == sub.id)
                    .order_by(Answer.question_id.asc())
                ).all()
                ans_ids = [a.id for a in answers]
                crits_by_ans: Dict[str, List[CriterionScore]] = {}
                if ans_ids:
                    for cs in db.scalars(
                        select(CriterionScore).where(CriterionScore.answer_id.in_(ans_ids))
                    ).all():
                        crits_by_ans.setdefault(cs.answer_id, []).append(cs)
                from backend.app.services.topic_tagging_service import lookup_topic_for_answer
                ex_tmap = topic_maps_by_exam.get(sub.exam_id, {})
                q_entries = []
                for a in answers:
                    q_row: Dict[str, Any] = {
                        "q": a.question_id,
                        "awarded": a.awarded_marks,
                        "max": a.max_marks,
                        "rationale": (a.grading_rationale or "")[:220],
                        "criteria": [
                            format_criterion_verdict(c, detail_level="FULL")
                            for c in crits_by_ans.get(a.id, [])
                        ],
                    }
                    t_row = lookup_topic_for_answer(ex_tmap, a.question_id, a.subquestion_id)
                    if t_row:
                        tb = " · ".join(p for p in (t_row.book_title, t_row.textbook_pages) if p) or None
                        q_row["topic"] = {
                            "chapter": t_row.chapter_name,
                            "subtopic": t_row.subtopic or None,
                            "textbook": tb,
                        }
                    q_entries.append(q_row)
                entry["questions"] = q_entries
            sub_items.append(entry)

        def _chron_key(item: Dict[str, Any]) -> str:
            return str(item.get("submitted_at") or item.get("exam_created_at") or item.get("created_at") or "")

        def _brief_sub(item: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
            if not item:
                return None
            return {
                "submission_id": item["submission_id"],
                "exam_id": item["exam_id"],
                "exam_title": item["exam_title"],
                "subject": item["subject"],
                "submitted_at": item["submitted_at"],
                "exam_created_at": item["exam_created_at"],
                "awarded_marks": item["awarded_marks"],
                "max_marks": item["max_marks"],
                "percentage": item["percentage"],
                "score_display": item["score_display"],
                "status": item["status"],
                "publication_status": item["publication_status"],
                "route": item["route"],
            }

        chron_sorted = sorted(sub_items, key=_chron_key)
        first_ever_sub = _brief_sub(chron_sorted[0]) if chron_sorted else None
        latest_sub = _brief_sub(chron_sorted[-1]) if chron_sorted else None
        graded_items = [
            it for it in sub_items
            if it.get("status") in ("COMPLETED", "GRADED", "REVIEWED", "NEEDS_REVIEW")
            and it.get("percentage") is not None
        ]
        highest_graded = _brief_sub(max(graded_items, key=lambda x: float(x["percentage"]))) if graded_items else None
        lowest_graded = _brief_sub(min(graded_items, key=lambda x: float(x["percentage"]))) if graded_items else None

        # Revaluation history
        revals = db.scalars(
            select(RevaluationRequest)
            .where(RevaluationRequest.student_id == target.id)
            .order_by(desc(RevaluationRequest.requested_at))
            .limit(10)
        ).all()

        return {
            "found": True,
            "student": {
                "id": target.id,
                "full_name": target.full_name,
                "roll_number": target.roll_number,
                "email": target.email,
                "phone": target.phone,
                "parent_phone": target.parent_phone,
                "account_claimed": bool(target.account_claimed),
                "claimed_at": target.claimed_at,
                "batch": bt.name if bt else None,
                "branch": br.name if br else None,
                "institute": inst.name if inst else None,
            },
            "linked_parents": parents,
            "analytics": analytics_summary,
            "first_ever_submission": first_ever_sub,
            "latest_submission": latest_sub,
            "highest_graded_submission": highest_graded,
            "lowest_graded_submission": lowest_graded,
            "submissions_count": len(sub_items),
            "submissions": sub_items,
            "revaluations": [
                {
                    "id": r.id,
                    "exam_id": r.exam_id,
                    "status": r.status,
                    "decision": r.decision,
                    "reason": (r.student_reason or "")[:200],
                    "reviewer_notes": (r.reviewer_notes or "")[:200],
                    "requested_at": r.requested_at,
                    "resolved_at": r.resolved_at,
                }
                for r in revals
            ],
            "other_matching_students": others,
        }


def _tool_query_roster(args: Dict[str, Any]) -> Dict[str, Any]:
    inst_filter = (args.get("institute") or args.get("institute_id") or "").strip()
    branch_filter = (args.get("branch") or args.get("branch_id") or "").strip()
    batch_filter = (args.get("batch") or args.get("batch_id") or "").strip()
    claimed_filter = args.get("claimed")
    has_parent_phone_filter = args.get("has_parent_phone")
    q = (args.get("query") or "").strip()
    include_students_arg = args.get("include_students")

    with get_chat_session() as db:
        all_insts = db.scalars(select(Institute)).all()
        all_branches = db.scalars(select(Branch)).all()
        all_batches = db.scalars(select(Batch)).all()

        inst_map = {i.id: i for i in all_insts}
        br_map = {b.id: b for b in all_branches}

        matched_inst_ids = (
            {i.id for i in all_insts if _institute_matches(i, inst_filter)}
            if inst_filter
            else None
        )
        if matched_inst_ids is not None and not matched_inst_ids:
            return {"found": False, "total_students": 0, "message": f"No institute matched '{inst_filter}'."}

        matched_branch_ids = (
            {b.id for b in _resolve_branches(all_branches, branch_filter)}
            if branch_filter
            else None
        )
        if matched_branch_ids is not None and not matched_branch_ids:
            return {"found": False, "total_students": 0, "message": f"No branch matched '{branch_filter}'."}

        bl = batch_filter.lower()
        target_batches = []
        for bt in all_batches:
            br = br_map.get(bt.branch_id)
            if matched_inst_ids is not None and (not br or br.institute_id not in matched_inst_ids):
                continue
            if matched_branch_ids is not None and bt.branch_id not in matched_branch_ids:
                continue
            if batch_filter and bt.id != batch_filter and bl not in (bt.name or "").lower():
                continue
            target_batches.append(bt)

        if not target_batches:
            return {
                "found": False,
                "total_students": 0,
                "message": f"No batches matched filters (institute='{inst_filter}', branch='{branch_filter}', batch='{batch_filter}').",
            }

        target_batch_ids = [bt.id for bt in target_batches]
        bt_map = {bt.id: bt for bt in target_batches}

        stmt = select(Student).where(Student.batch_id.in_(target_batch_ids))
        if claimed_filter is not None:
            stmt = stmt.where(Student.account_claimed == (1 if bool(claimed_filter) else 0))
        if has_parent_phone_filter is not None:
            if bool(has_parent_phone_filter):
                stmt = stmt.where(Student.parent_phone.isnot(None), Student.parent_phone != "")
            else:
                stmt = stmt.where(or_(Student.parent_phone.is_(None), Student.parent_phone == ""))
        if q:
            like = f"%{q}%"
            stmt = stmt.where(or_(Student.full_name.ilike(like), Student.roll_number.ilike(like)))

        students = db.scalars(stmt.order_by(Student.roll_number.asc())).all()
        stu_ids = [s.id for s in students]
        linked_stu_ids = set(
            db.scalars(
                select(ParentStudent.student_id).where(
                    ParentStudent.student_id.in_(stu_ids),
                    ParentStudent.is_active == 1,
                )
            ).all()
        ) if stu_ids else set()

        total = len(students)
        claimed_cnt = sum(1 for s in students if s.account_claimed)
        unclaimed_cnt = total - claimed_cnt
        parent_phone_cnt = sum(1 for s in students if (s.parent_phone or "").strip())
        parent_reg_cnt = len(linked_stu_ids)

        by_batch_acc: Dict[str, Dict[str, Any]] = {}
        for bt in target_batches:
            br = br_map.get(bt.branch_id)
            inst = inst_map.get(br.institute_id) if br else None
            by_batch_acc[bt.id] = {
                "batch_id": bt.id,
                "batch_name": bt.name,
                "branch_name": br.name if br else None,
                "institute_name": inst.name if inst else None,
                "academic_year": bt.academic_year,
                "total_students": 0,
                "claimed_count": 0,
                "unclaimed_count": 0,
                "parent_phone_set_count": 0,
                "route": f"/batches/{bt.id}",
            }

        for s in students:
            acc = by_batch_acc.get(s.batch_id)
            if not acc:
                continue
            acc["total_students"] += 1
            if s.account_claimed:
                acc["claimed_count"] += 1
            else:
                acc["unclaimed_count"] += 1
            if (s.parent_phone or "").strip():
                acc["parent_phone_set_count"] += 1

        show_students = bool(include_students_arg) if include_students_arg is not None else (total <= 25)
        student_rows = []
        if show_students:
            for s in students[:60]:
                bt = bt_map.get(s.batch_id)
                br = br_map.get(bt.branch_id) if bt else None
                student_rows.append({
                    "id": s.id,
                    "full_name": s.full_name,
                    "roll_number": s.roll_number,
                    "batch": bt.name if bt else None,
                    "branch": br.name if br else None,
                    "account_claimed": bool(s.account_claimed),
                    "parent_phone": s.parent_phone,
                    "parent_registered": s.id in linked_stu_ids,
                })

        return {
            "found": True,
            "total_students": total,
            "claimed_count": claimed_cnt,
            "unclaimed_count": unclaimed_cnt,
            "parent_phone_set_count": parent_phone_cnt,
            "parent_registered_count": parent_reg_cnt,
            "by_batch": list(by_batch_acc.values()),
            "students": student_rows,
        }


def _tool_inspect_exam(args: Dict[str, Any]) -> Dict[str, Any]:
    q = (args.get("query") or "").strip()
    inst_filter = (args.get("institute") or args.get("institute_id") or "").strip()
    branch_filter = (args.get("branch") or args.get("branch_id") or "").strip()
    status_filter = (args.get("status") or "").strip().upper() or None
    is_published_filter = args.get("is_published")
    sort_order = (args.get("sort_order") or "newest").strip().lower()
    include_subs = args.get("include_submissions")
    include_rubric_criteria = bool(args.get("include_rubric_criteria", False))

    with get_chat_session() as db:
        all_insts = db.scalars(select(Institute)).all()
        all_branches = db.scalars(select(Branch)).all()
        inst_map = {i.id: i.name for i in all_insts}
        br_map = {b.id: b.name for b in all_branches}
        batch_map = {b.id: b.name for b in db.scalars(select(Batch)).all()}

        matched_inst_ids: Optional[List[str]] = None
        if inst_filter:
            matched_inst_ids = [i.id for i in all_insts if _institute_matches(i, inst_filter)]
        matched_branch_ids: Optional[List[str]] = None
        if branch_filter:
            matched_branch_ids = [b.id for b in _resolve_branches(all_branches, branch_filter)]

        # Gracefully detect institute or branch names passed in `query` instead of `institute`/`branch`
        if q and not inst_filter and not branch_filter:
            inst_hits = [i.id for i in all_insts if _institute_matches(i, q)]
            br_hits = [b.id for b in _resolve_branches(all_branches, q)]
            if inst_hits and not db.scalar(select(Exam.id).where(or_(Exam.title.ilike(f"%{q}%"), Exam.subject.ilike(f"%{q}%"))).limit(1)):
                matched_inst_ids = inst_hits
                q = ""
            elif br_hits and not db.scalar(select(Exam.id).where(or_(Exam.title.ilike(f"%{q}%"), Exam.subject.ilike(f"%{q}%"))).limit(1)):
                matched_branch_ids = br_hits
                q = ""

        stmt = select(Exam)
        if matched_inst_ids is not None:
            if not matched_inst_ids:
                return {"found": False, "count": 0, "exams": [], "message": f"No institute matched '{inst_filter}'."}
            stmt = stmt.where(Exam.institute_id.in_(matched_inst_ids))
        if matched_branch_ids is not None:
            if not matched_branch_ids:
                return {"found": False, "count": 0, "exams": [], "message": f"No branch matched '{branch_filter}'."}
            stmt = stmt.where(Exam.branch_id.in_(matched_branch_ids))
        if status_filter:
            stmt = stmt.where(or_(Exam.status == status_filter, Exam.lifecycle_status == status_filter))
        if is_published_filter is not None:
            stmt = stmt.where(Exam.is_published == (1 if bool(is_published_filter) else 0))
        if q:
            like = f"%{q}%"
            stmt = stmt.where(
                or_(Exam.id == q, Exam.title.ilike(like), Exam.subject.ilike(like))
            )

        order_clause = Exam.created_at.asc() if sort_order in ("oldest", "asc") else desc(Exam.created_at)
        exams = db.scalars(stmt.order_by(order_clause).limit(60)).all()
        if not exams:
            return {
                "found": False,
                "count": 0,
                "exams": [],
                "message": f"No exams matched filters (query='{q}', institute='{inst_filter}', branch='{branch_filter}', status='{status_filter}', is_published={is_published_filter}).",
            }

        # If multiple exams matched and no specific single-exam query, return list with status & counts
        if len(exams) > 1 and not q:
            ex_ids = [e.id for e in exams]
            sub_counts: Dict[str, Dict[str, int]] = {}
            for eid, st, cnt in db.execute(
                select(Submission.exam_id, Submission.status, func.count(Submission.id))
                .where(Submission.exam_id.in_(ex_ids))
                .group_by(Submission.exam_id, Submission.status)
            ).all():
                sub_counts.setdefault(eid, {})[str(st)] = int(cnt)
            rub_counts = {
                eid: int(cnt)
                for eid, cnt in db.execute(
                    select(RubricVersion.exam_id, func.count(RubricVersion.id))
                    .where(RubricVersion.exam_id.in_(ex_ids))
                    .group_by(RubricVersion.exam_id)
                ).all()
            }
            return {
                "found": True,
                "count": len(exams),
                "sort_order": "oldest" if sort_order in ("oldest", "asc") else "newest",
                "exams": [
                    {
                        "id": e.id,
                        "title": e.title,
                        "subject": e.subject,
                        "institute": inst_map.get(e.institute_id),
                        "branch": br_map.get(e.branch_id),
                        "status": e.status,
                        "lifecycle_status": e.lifecycle_status,
                        "is_published": bool(e.is_published),
                        "total_marks": e.total_marks,
                        "evaluation_mode": e.evaluation_mode,
                        "submission_counts": sub_counts.get(e.id, {}),
                        "rubric_versions_count": rub_counts.get(e.id, 0),
                        "created_at": e.created_at,
                        "route": f"/exams/{e.id}",
                    }
                    for e in exams
                ],
            }

        target = exams[0]
        eb_ids = db.scalars(select(ExamBatch.batch_id).where(ExamBatch.exam_id == target.id)).all()

        subs = db.scalars(
            select(Submission)
            .where(Submission.exam_id == target.id)
            .order_by(desc(Submission.total_awarded_marks), Submission.roll_number.asc())
        ).all()
        status_breakdown: Dict[str, int] = {}
        scored = []
        for s in subs:
            st = str(s.status or "UNKNOWN")
            status_breakdown[st] = status_breakdown.get(st, 0) + 1
            if s.total_awarded_marks is not None and st in ("COMPLETED", "GRADED", "REVIEWED", "NEEDS_REVIEW"):
                scored.append(s)

        avg_marks = round(sum(float(s.total_awarded_marks) for s in scored) / len(scored), 2) if scored else None
        avg_pct = round(sum(float(s.percentage or 0) for s in scored) / len(scored), 1) if scored else None

        windows = db.scalars(
            select(SubmissionWindow)
            .where(SubmissionWindow.exam_id == target.id)
            .order_by(desc(SubmissionWindow.window_number))
            .limit(5)
        ).all()

        v_runs = db.scalars(
            select(VertexBatchRun)
            .where(VertexBatchRun.exam_id == target.id)
            .order_by(desc(VertexBatchRun.created_at))
            .limit(5)
        ).all()

        rubrics = db.scalars(
            select(RubricVersion)
            .where(RubricVersion.exam_id == target.id)
            .order_by(desc(RubricVersion.version_num))
        ).all()
        rubric_items = []
        for rv in rubrics:
            parsed_q = []
            try:
                rdata = json.loads(rv.rubric_data or "{}")
                qs = rdata.get("questions") if isinstance(rdata, dict) else (rdata if isinstance(rdata, list) else [])
                for q_obj in qs or []:
                    if not isinstance(q_obj, dict):
                        continue
                    q_entry: Dict[str, Any] = {
                        "q": q_obj.get("question_number") or q_obj.get("id"),
                        "max_marks": q_obj.get("max_marks"),
                        "criteria_count": len(q_obj.get("criteria") or []),
                    }
                    if include_rubric_criteria:
                        q_entry["question_text"] = (q_obj.get("question_text") or "")[:180]
                        q_entry["criteria"] = [
                            {
                                "desc": (c.get("description") or "")[:160],
                                "marks": c.get("marks"),
                            }
                            for c in (q_obj.get("criteria") or [])
                            if isinstance(c, dict)
                        ]
                    parsed_q.append(q_entry)
            except Exception:
                pass
            rubric_items.append({
                "id": rv.id,
                "version_num": rv.version_num,
                "is_approved": bool(rv.is_approved),
                "is_current": rv.id == target.current_rubric_version_id,
                "approved_by": rv.approved_by,
                "approved_at": rv.approved_at,
                "created_at": rv.created_at,
                "questions_count": len(parsed_q),
                "questions": parsed_q,
            })

        show_subs = True if include_subs is None else bool(include_subs)
        sub_rows = [
            {
                "submission_id": s.id,
                "roll_number": s.roll_number,
                "student_name": s.student_name,
                "status": s.status,
                "publication_status": s.publication_status,
                "awarded_marks": s.total_awarded_marks,
                "max_marks": s.max_marks or target.total_marks,
                "percentage": s.percentage,
                "error_message": s.error_message,
            }
            for s in subs[:60]
        ] if show_subs else []

        return {
            "found": True,
            "exam": {
                "id": target.id,
                "title": target.title,
                "subject": target.subject,
                "institute": inst_map.get(target.institute_id),
                "branch": br_map.get(target.branch_id),
                "batches": [batch_map.get(bid, bid) for bid in eb_ids],
                "total_marks": target.total_marks,
                "status": target.status,
                "lifecycle_status": target.lifecycle_status,
                "is_published": bool(target.is_published),
                "published_at": target.published_at,
                "evaluation_mode": target.evaluation_mode,
                "realtime_engine": target.realtime_engine,
                "has_question_paper": bool(target.question_paper_path),
                "has_answer_key": bool(target.answer_key_path),
                "created_at": target.created_at,
                "route": f"/exams/{target.id}",
            },
            "submission_summary": {
                "total": len(subs),
                "by_status": status_breakdown,
                "graded_count": len(scored),
                "average_marks": avg_marks,
                "average_pct": avg_pct,
                "highest_marks": scored[0].total_awarded_marks if scored else None,
                "lowest_marks": scored[-1].total_awarded_marks if scored else None,
            },
            "rubric_versions": rubric_items,
            "submission_windows": [
                {
                    "window_number": w.window_number,
                    "status": w.status,
                    "opened_at": w.opened_at,
                    "deadline_at": w.deadline_at,
                }
                for w in windows
            ],
            "vertex_batch_runs": [
                {
                    "id": r.id,
                    "status": r.status,
                    "model_name": r.model_name,
                    "submitted_at": r.submitted_at,
                    "completed_at": r.completed_at,
                    "last_error": r.last_error,
                }
                for r in v_runs
            ],
            "submissions": sub_rows,
            "other_matching_exams": [
                {"id": e.id, "title": e.title, "status": e.status, "branch": br_map.get(e.branch_id)}
                for e in exams[1:8]
            ],
        }


def _tool_query_revaluations(args: Dict[str, Any]) -> Dict[str, Any]:
    status_f = (args.get("status") or "").strip().upper() or None
    exam_id = (args.get("exam_id") or "").strip() or None
    limit = _clamp_limit(args.get("limit"), 25, 50)

    with get_chat_session() as db:
        counts = {
            str(st): int(c)
            for st, c in db.execute(
                select(RevaluationRequest.status, func.count(RevaluationRequest.id)).group_by(RevaluationRequest.status)
            ).all()
        }
        stmt = select(RevaluationRequest)
        if status_f:
            stmt = stmt.where(RevaluationRequest.status == status_f)
        if exam_id:
            stmt = stmt.where(RevaluationRequest.exam_id == exam_id)
        rows = db.scalars(stmt.order_by(desc(RevaluationRequest.requested_at)).limit(limit)).all()

        stu_ids = list({r.student_id for r in rows if r.student_id})
        ex_ids = list({r.exam_id for r in rows if r.exam_id})
        stus = {s.id: s for s in db.scalars(select(Student).where(Student.id.in_(stu_ids))).all()} if stu_ids else {}
        exs = {e.id: e for e in db.scalars(select(Exam).where(Exam.id.in_(ex_ids))).all()} if ex_ids else {}
        brs = {b.id: b.name for b in db.scalars(select(Branch)).all()}

        return {
            "counts_by_status": counts,
            "returned_count": len(rows),
            "revaluations": [
                {
                    "id": r.id,
                    "status": r.status,
                    "decision": r.decision,
                    "student_name": stus[r.student_id].full_name if r.student_id in stus else None,
                    "roll_number": stus[r.student_id].roll_number if r.student_id in stus else None,
                    "exam_title": exs[r.exam_id].title if r.exam_id in exs else None,
                    "branch": brs.get(exs[r.exam_id].branch_id) if r.exam_id in exs else None,
                    "reason": (r.student_reason or "")[:240],
                    "reviewer_notes": (r.reviewer_notes or "")[:240],
                    "requested_at": r.requested_at,
                    "resolved_at": r.resolved_at,
                    "route": "/revaluation",
                }
                for r in rows
            ],
        }


def _tool_query_technical_reports(args: Dict[str, Any]) -> Dict[str, Any]:
    status_f = (args.get("status") or "").strip().upper() or None
    cat_f = (args.get("category") or "").strip() or None
    limit = _clamp_limit(args.get("limit"), 20, 50)

    with get_chat_session() as db:
        counts = {
            str(st): int(c)
            for st, c in db.execute(
                select(TechnicalReport.status, func.count(TechnicalReport.id)).group_by(TechnicalReport.status)
            ).all()
        }
        stmt = select(TechnicalReport)
        if status_f:
            stmt = stmt.where(TechnicalReport.status == status_f)
        if cat_f:
            stmt = stmt.where(TechnicalReport.category.ilike(f"%{cat_f}%"))
        rows = db.scalars(stmt.order_by(desc(TechnicalReport.created_at)).limit(limit)).all()
        brs = {b.id: b.name for b in db.scalars(select(Branch)).all()}

        return {
            "counts_by_status": counts,
            "returned_count": len(rows),
            "reports": [
                {
                    "id": r.id,
                    "status": r.status,
                    "category": r.category,
                    "subcategory": r.subcategory,
                    "subject": r.subject,
                    "description": (r.description or "")[:260],
                    "reporter_name": r.user_name,
                    "reporter_email": r.user_email,
                    "reporter_role": r.user_role,
                    "reporter_roll": r.user_roll,
                    "branch": brs.get(r.branch_id),
                    "admin_notes": (r.admin_notes or "")[:180],
                    "created_at": r.created_at,
                    "resolved_at": r.resolved_at,
                    "route": "/admin/reports",
                }
                for r in rows
            ],
        }


def _tool_query_telemetry(args: Dict[str, Any]) -> Dict[str, Any]:
    try:
        days = max(1, min(int(args.get("days") or 7), 90))
    except (TypeError, ValueError):
        days = 7
    group_by = (args.get("group_by") or "purpose").strip().lower()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    usd_to_inr = 85.0

    with get_chat_session() as db:
        group_col = (
            ApiUsageEvent.model_name
            if group_by == "model"
            else (ApiUsageEvent.exam_id if group_by == "exam" else ApiUsageEvent.request_purpose)
        )
        rows = db.execute(
            select(
                group_col,
                func.count(ApiUsageEvent.id),
                func.coalesce(func.sum(ApiUsageEvent.input_tokens), 0),
                func.coalesce(func.sum(ApiUsageEvent.output_tokens), 0),
                func.coalesce(func.sum(ApiUsageEvent.thinking_tokens), 0),
                func.coalesce(func.sum(ApiUsageEvent.cached_tokens), 0),
                func.coalesce(func.sum(ApiUsageEvent.estimated_cost_usd), 0.0),
                func.coalesce(func.avg(ApiUsageEvent.duration_ms), 0.0),
            )
            .where(ApiUsageEvent.timestamp >= cutoff)
            .group_by(group_col)
            .order_by(desc(func.count(ApiUsageEvent.id)))
            .limit(25)
        ).all()

        err_count = int(
            db.scalar(
                select(func.count(ApiUsageEvent.id))
                .where(ApiUsageEvent.timestamp >= cutoff, ApiUsageEvent.success == 0)
            )
            or 0
        )

        queue_counts = {
            str(st): int(c)
            for st, c in db.execute(
                select(EvaluationQueue.status, func.count(EvaluationQueue.id)).group_by(EvaluationQueue.status)
            ).all()
        }
        recent_runs = db.scalars(
            select(VertexBatchRun).order_by(desc(VertexBatchRun.created_at)).limit(10)
        ).all()
        pending_resets = int(
            db.scalar(select(func.count(PasswordResetRequest.id)).where(PasswordResetRequest.status == "PENDING")) or 0
        )

        breakdown = []
        tot_calls = tot_in = tot_out = 0
        tot_usd = 0.0
        for key, calls, in_t, out_t, th_t, ca_t, usd, avg_ms in rows:
            calls_i = int(calls or 0)
            in_i = int(in_t or 0)
            out_i = int(out_t or 0)
            usd_f = float(usd or 0.0)
            tot_calls += calls_i
            tot_in += in_i
            tot_out += out_i
            tot_usd += usd_f
            breakdown.append({
                group_by: key or "unknown",
                "calls": calls_i,
                "input_tokens": in_i,
                "output_tokens": out_i,
                "thinking_tokens": int(th_t or 0),
                "cached_tokens": int(ca_t or 0),
                "cost_usd": round(usd_f, 4),
                "cost_inr": round(usd_f * usd_to_inr, 2),
                "avg_duration_ms": round(float(avg_ms or 0.0), 1),
            })

        return {
            "window_days": days,
            "totals": {
                "calls": tot_calls,
                "errors": err_count,
                "input_tokens": tot_in,
                "output_tokens": tot_out,
                "cost_usd": round(tot_usd, 4),
                "cost_inr": round(tot_usd * usd_to_inr, 2),
            },
            "breakdown": breakdown,
            "evaluation_queue": queue_counts,
            "recent_vertex_batch_runs": [
                {
                    "id": r.id,
                    "exam_id": r.exam_id,
                    "status": r.status,
                    "model_name": r.model_name,
                    "submitted_at": r.submitted_at,
                    "completed_at": r.completed_at,
                    "last_error": r.last_error,
                }
                for r in recent_runs
            ],
            "pending_password_resets": pending_resets,
            "route": "/telemetry",
        }


def _tool_query_analytics(args: Dict[str, Any]) -> Dict[str, Any]:
    inst_filter = (args.get("institute") or args.get("institute_id") or "").strip()
    br_filter = (args.get("branch") or args.get("branch_id") or "").strip()
    batch_id = (args.get("batch_id") or "").strip() or None

    from backend.app.services.analytics_service import get_branch_analytics, get_executive_analytics

    with get_chat_session() as db:
        all_insts = db.scalars(select(Institute)).all()
        matched_inst_id: Optional[str] = None
        if inst_filter:
            inst_match = next((i for i in all_insts if _institute_matches(i, inst_filter)), None)
            if not inst_match:
                return {"error": f"No institute matched '{inst_filter}'."}
            matched_inst_id = inst_match.id

        if br_filter:
            all_branches = db.scalars(select(Branch)).all()
            br_candidates = _resolve_branches(all_branches, br_filter)
            if matched_inst_id:
                br_candidates = [b for b in br_candidates if b.institute_id == matched_inst_id] or br_candidates
            if not br_candidates:
                return {"error": f"No branch matched '{br_filter}'."}
            br = br_candidates[0]
            data = get_branch_analytics(db, br.institute_id or "", br.id, batch_id=batch_id, include_weak_topics=True)
            return {
                "scope": f"branch:{br.id} ({br.name})",
                "institute_id": br.institute_id,
                "branch_id": br.id,
                "total_students": data.get("total_students"),
                "published_exams_count": data.get("published_exams_count"),
                "latest_exam": data.get("latest_exam"),
                "batches": data.get("batches"),
                "score_bands": data.get("score_bands"),
                "top_performers": (data.get("top_performers") or [])[:10],
                "at_risk_students": (data.get("at_risk_students") or [])[:15],
                "parent_adoption_pct": data.get("parent_adoption_pct"),
                "parent_linked_students": data.get("parent_linked_students"),
                "drive_connected_students": data.get("drive_connected_students"),
                "top_weak_topics": data.get("top_weak_topics", []),
                "window_basis": data.get("window_basis"),
                "route": "/academic-analytics",
            }

        data = get_executive_analytics(db, institute_id=matched_inst_id, include_weak_topics=True)
        return {
            "scope": f"institute:{matched_inst_id or 'all'}",
            "institute_id": data.get("institute_id"),
            "branches": data.get("branches"),
            "top_weak_topics": data.get("top_weak_topics", []),
            "route": "/academic-analytics",
        }


_DISPATCH = {
    "root_query_users": _tool_query_users,
    "root_inspect_student": _tool_inspect_student,
    "root_query_roster": _tool_query_roster,
    "root_inspect_exam": _tool_inspect_exam,
    "root_query_revaluations": _tool_query_revaluations,
    "root_query_technical_reports": _tool_query_technical_reports,
    "root_query_telemetry": _tool_query_telemetry,
    "root_query_analytics": _tool_query_analytics,
}


def execute_root_admin_tool(name: str, args: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Execute a read-only ROOT_ADMIN tool safely and return JSON-serializable data."""
    fn = _DISPATCH.get(name)
    if not fn:
        return {"error": f"Unknown tool: {name}"}
    try:
        return fn(args or {})
    except Exception as exc:
        logger.exception("Root admin tool '%s' failed: %s", name, exc)
        return {"error": f"Tool '{name}' failed: {exc}"}
