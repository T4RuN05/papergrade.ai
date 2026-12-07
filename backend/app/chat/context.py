"""Role Context Adapters for Multi-Role RAG Assistant (Consumes Layer 1 Analytics)."""

from typing import Any, Dict, List, Optional
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from backend.app.db.models import (
    ApiUsageEvent,
    Batch,
    Branch,
    EvaluationQueue,
    Exam,
    Institute,
    ParentStudent,
    RevaluationRequest,
    Student,
    Submission,
    User,
)
from backend.app.services import analytics_service


def _get_student_extras(db: Session, student_id: str, batch_id: Optional[str]) -> Dict[str, Any]:
    """Load missed/upcoming exams and revaluation requests for a student."""
    missed_or_upcoming: List[Dict[str, Any]] = []
    if batch_id:
        batch = db.get(Batch, batch_id)
        if batch and batch.branch_id:
            batch_exams = db.scalars(
                select(Exam).where(Exam.branch_id == batch.branch_id).order_by(desc(Exam.created_at)).limit(25)
            ).all()
            submitted_exam_ids = set(
                db.scalars(select(Submission.exam_id).where(Submission.student_id == student_id)).all()
            )
            for ex in batch_exams:
                if ex.id not in submitted_exam_ids:
                    if ex.batch_scope == "SELECTED_BATCHES" and ex.batch_ids and batch_id not in str(ex.batch_ids):
                        continue
                    missed_or_upcoming.append({
                        "exam_id": ex.id,
                        "title": ex.title,
                        "subject": ex.subject,
                        "status": ex.status,
                    })
                    if len(missed_or_upcoming) >= 15:
                        break

    revals = db.execute(
        select(RevaluationRequest, Submission.exam_id)
        .join(Submission, Submission.id == RevaluationRequest.submission_id)
        .where(Submission.student_id == student_id)
        .order_by(desc(RevaluationRequest.requested_at))
        .limit(5)
    ).all()
    revaluation_requests = [
        {"id": r.id, "exam_id": eid, "status": r.status, "reason": r.student_reason}
        for r, eid in revals
    ]
    return {
        "missed_or_upcoming_exams": missed_or_upcoming,
        "revaluation_requests": revaluation_requests,
    }


def _get_scoped_entity_lookup(
    db: Session,
    query: str,
    institute_id: Optional[str] = None,
    branch_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Shared exam, student, and batch roster lookup scoped by institute/branch."""
    q_lower = (query or "").lower().strip()
    if not q_lower:
        return {}

    targeted: Dict[str, Any] = {}
    q_words = [w for w in q_lower.split() if len(w) >= 3]

    # 1. Exam rankings + rubric summary
    exam_stmt = select(Exam).order_by(desc(Exam.created_at)).limit(25)
    if branch_id:
        exam_stmt = select(Exam).where(Exam.branch_id == branch_id).order_by(desc(Exam.created_at)).limit(25)
    elif institute_id:
        exam_stmt = select(Exam).where(Exam.institute_id == institute_id).order_by(desc(Exam.created_at)).limit(25)
    exams = db.scalars(exam_stmt).all()

    matched_exams = [e for e in exams if e.title and e.title.lower() in q_lower]
    if not matched_exams and q_words:
        matched_exams = [e for e in exams if e.title and any(w in e.title.lower() for w in q_words)][:2]
    if matched_exams:
        exam_rankings = []
        for ex in matched_exams[:2]:
            top_subs = db.execute(
                select(Submission, Student.full_name, Student.roll_number)
                .join(Student, Student.id == Submission.student_id)
                .where(Submission.exam_id == ex.id)
                .order_by(desc(Submission.total_awarded_marks))
                .limit(10)
            ).all()
            exam_rankings.append({
                "exam_id": ex.id,
                "title": ex.title,
                "subject": ex.subject,
                "route": f"/exams/{ex.id}",
                "rubric_summary": str(ex.rubric_json)[:1200] if getattr(ex, "rubric_json", None) else None,
                "top_scorers": [
                    {
                        "student_id": s.student_id,
                        "name": name,
                        "roll_number": roll,
                        "awarded_marks": s.total_awarded_marks,
                        "max_marks": s.max_marks,
                        "percentage": s.percentage,
                        "status": s.publication_status,
                    }
                    for s, name, roll in top_subs
                ],
            })
        targeted["matched_exam_rankings"] = exam_rankings

    # 2. Student lookup
    if q_words:
        stu_stmt = select(Student).limit(200)
        if branch_id:
            stu_stmt = select(Student).join(Batch, Batch.id == Student.batch_id).where(Batch.branch_id == branch_id).limit(200)
        elif institute_id:
            stu_stmt = select(Student).join(Batch, Batch.id == Student.batch_id).join(Branch, Branch.id == Batch.branch_id).where(Branch.institute_id == institute_id).limit(200)
        all_students = db.scalars(stu_stmt).all()
        matched_students = [
            s for s in all_students
            if (s.full_name and any(w in s.full_name.lower() for w in q_words))
            or (s.roll_number and s.roll_number.lower() in q_lower)
        ][:3]
        if matched_students:
            targeted["matched_students"] = [
                _get_student_full_profile(db, s.id) for s in matched_students
            ]

    # 3. Batch roster lookup
    batch_stmt = select(Batch).limit(25)
    if branch_id:
        batch_stmt = select(Batch).where(Batch.branch_id == branch_id).limit(25)
    elif institute_id:
        batch_stmt = select(Batch).join(Branch, Branch.id == Batch.branch_id).where(Branch.institute_id == institute_id).limit(25)
    batches = db.scalars(batch_stmt).all()
    matched_batches = [b for b in batches if b.name and b.name.lower() in q_lower][:2]
    if matched_batches:
        rosters = []
        for b in matched_batches:
            b_students = db.scalars(select(Student).where(Student.batch_id == b.id).limit(30)).all()
            rosters.append({
                "batch_id": b.id,
                "batch_name": b.name,
                "academic_year": b.academic_year,
                "students": [{"id": s.id, "name": s.full_name, "roll_number": s.roll_number} for s in b_students],
            })
        targeted["matched_batch_rosters"] = rosters

    return targeted


def _get_root_admin_system_snapshot(db: Session, query: str = "") -> Dict[str, Any]:
    """Compact system-wide snapshot + targeted entity lookup for ROOT_ADMIN."""
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import func

    institutes = db.scalars(select(Institute).limit(10)).all()
    branches = db.scalars(select(Branch).limit(25)).all()
    batches = db.scalars(select(Batch).order_by(desc(Batch.created_at)).limit(25)).all()
    exams = db.scalars(select(Exam).order_by(desc(Exam.created_at)).limit(15)).all()

    cutoff_24h = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    telemetry_rows = db.execute(
        select(
            ApiUsageEvent.request_purpose,
            func.count(ApiUsageEvent.id),
            func.coalesce(func.sum(ApiUsageEvent.input_tokens), 0),
            func.coalesce(func.sum(ApiUsageEvent.output_tokens), 0),
        )
        .where(ApiUsageEvent.timestamp >= cutoff_24h)
        .group_by(ApiUsageEvent.request_purpose)
    ).all()

    queue_counts = db.execute(
        select(EvaluationQueue.status, func.count(EvaluationQueue.id))
        .group_by(EvaluationQueue.status)
    ).all()

    staff_users = db.scalars(
        select(User).where(User.role.in_(("ROOT_ADMIN", "INSTITUTE_DIRECTOR", "BRANCH_MANAGER"))).limit(25)
    ).all()

    targeted = _get_scoped_entity_lookup(db, query=query)

    return {
        "system_snapshot": {
            "institutes": [{"id": i.id, "name": i.name} for i in institutes],
            "branches": [{"id": b.id, "name": b.name, "code": b.code, "city": b.city} for b in branches],
            "batches": [
                {
                    "id": b.id,
                    "name": b.name,
                    "academic_year": b.academic_year,
                    "branch_id": b.branch_id,
                    "route": f"/batches/{b.id}",
                }
                for b in batches
            ],
            "recent_exams": [{"id": e.id, "title": e.title, "subject": e.subject, "status": e.status, "route": f"/exams/{e.id}"} for e in exams],
            "staff_directory": [{"id": u.id, "name": u.full_name, "role": u.role, "branch_id": u.branch_id} for u in staff_users],
            "telemetry_24h": [
                {"purpose": p, "calls": int(c), "input_tokens": int(it), "output_tokens": int(ot)}
                for p, c, it, ot in telemetry_rows
            ],
            "evaluation_queue": {str(st): int(cnt) for st, cnt in queue_counts},
            "admin_routes": {
                "overview": "/overview",
                "batches_and_students": "/batches",
                "exams": "/exams",
                "marks": "/marks",
                "grading": "/grading",
                "revaluation": "/revaluation",
                "academic_analytics": "/academic-analytics",
                "telemetry": "/telemetry",
                "institutes_and_branches": "/admin/tenancy",
                "issue_reports": "/admin/reports",
                "email_logs": "/admin/email-logs",
                "campaigns": "/admin/campaigns",
                "settings": "/settings",
                "help": "/help",
            },
        },
        **targeted,
    }


def _get_student_full_profile(db: Session, student_id: str) -> Dict[str, Any]:
    stu = db.scalar(select(Student).where(Student.id == student_id))
    if not stu:
        return {}
    batch = db.scalar(select(Batch).where(Batch.id == stu.batch_id)) if stu.batch_id else None
    branch = db.scalar(select(Branch).where(Branch.id == batch.branch_id)) if (batch and batch.branch_id) else None

    subs = db.execute(
        select(Submission, Exam.title, Exam.subject)
        .join(Exam, Exam.id == Submission.exam_id)
        .where(Submission.student_id == student_id)
        .where(Submission.publication_status == "PUBLISHED")
        .order_by(desc(Submission.graded_at))
        .limit(5)
    ).all()

    question_details: List[Dict[str, Any]] = []
    for sub, exam_title, subject in subs:
        question_details.append({
            "exam_title": exam_title,
            "subject": subject,
            "awarded_marks": sub.total_awarded_marks,
            "max_marks": sub.max_marks,
            "percentage": sub.percentage,
            "graded_at": sub.graded_at,
            "question_breakdown": sub.stage1_extraction_json,
        })

    return {
        "student_profile": {
            "id": stu.id,
            "full_name": stu.full_name,
            "roll_number": stu.roll_number,
            "student_id_num": stu.student_id_num,
            "email": stu.email,
            "phone": stu.phone,
            "parent_phone": stu.parent_phone,
            "batch_name": batch.name if batch else None,
            "academic_year": batch.academic_year if batch else None,
            "branch_name": branch.name if branch else None,
            "branch_code": branch.code if branch else None,
            "branch_city": branch.city if branch else None,
        },
        "recent_published_submissions": question_details,
    }


def build_role_context(
    db: Session,
    current_user: Dict[str, Any],
    student_id: Optional[str] = None,
    branch_id: Optional[str] = None,
    query: str = "",
) -> Dict[str, Any]:
    """Load strictly role-scoped Layer 1 analytics into a plain dict (no DB session held across I/O)."""
    role = current_user.get("role")
    uid = current_user.get("sub") or current_user.get("user_id") or current_user.get("id")
    inst_id = current_user.get("institute_id")

    if role == "STUDENT":
        stu = db.scalar(select(Student).where(Student.user_id == uid))
        if not stu:
            return {"role": "STUDENT", "error": "Student profile not found"}
        return {
            "role": "STUDENT",
            "analytics": analytics_service.get_student_analytics(db, stu.id),
            **_get_student_full_profile(db, stu.id),
            **_get_student_extras(db, stu.id, stu.batch_id),
        }

    if role == "PARENT":
        links = db.scalars(
            select(ParentStudent)
            .where(ParentStudent.parent_user_id == uid)
            .where(ParentStudent.is_active == 1)
        ).all()
        target_sid = student_id or (links[0].student_id if links else None)
        if not target_sid:
            return {"role": "PARENT", "error": "No linked student found"}
        target_stu = db.scalar(select(Student).where(Student.id == target_sid))
        linked_children = [
            {"student_id": s.id, "name": s.full_name, "roll_number": s.roll_number}
            for s in db.scalars(select(Student).where(Student.id.in_([l.student_id for l in links]))).all()
        ] if links else []
        return {
            "role": "PARENT",
            "linked_children": linked_children,
            "analytics": analytics_service.get_parent_analytics(db, uid, target_sid),
            **_get_student_full_profile(db, target_sid),
            **_get_student_extras(db, target_sid, target_stu.batch_id if target_stu else None),
        }

    if role == "BRANCH_MANAGER":
        target_br = current_user.get("branch_id") or branch_id or ""
        return {
            "role": "BRANCH_MANAGER",
            "analytics": analytics_service.get_branch_analytics(db, inst_id or "", target_br),
            **_get_scoped_entity_lookup(db, query=query, institute_id=inst_id, branch_id=target_br),
        }

    if role in ("INSTITUTE_DIRECTOR", "ROOT_ADMIN"):
        if role == "ROOT_ADMIN":
            extra = _get_root_admin_system_snapshot(db, query=query)
        else:
            extra = _get_scoped_entity_lookup(db, query=query, institute_id=inst_id, branch_id=branch_id)
        if branch_id:
            return {
                "role": role,
                "analytics": analytics_service.get_branch_analytics(db, inst_id or "", branch_id),
                **extra,
            }
        return {
            "role": role,
            "analytics": analytics_service.get_executive_analytics(db, inst_id),
            **extra,
        }

    return {"role": role, "error": "Unsupported role"}
