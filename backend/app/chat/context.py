"""Role Context Adapters for Multi-Role RAG Assistant (Consumes Layer 1 Analytics)."""

from typing import Any, Dict, List, Optional
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from backend.app.db.models import Batch, Branch, Exam, ParentStudent, Student, Submission
from backend.app.services import analytics_service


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
        }

    if role == "PARENT":
        target_sid = student_id
        if not target_sid:
            link = db.scalar(
                select(ParentStudent)
                .where(ParentStudent.parent_user_id == uid)
                .where(ParentStudent.is_active == 1)
            )
            target_sid = link.student_id if link else None
        if not target_sid:
            return {"role": "PARENT", "error": "No linked student found"}
        return {
            "role": "PARENT",
            "analytics": analytics_service.get_parent_analytics(db, uid, target_sid),
            **_get_student_full_profile(db, target_sid),
        }

    if role == "BRANCH_MANAGER":
        target_br = current_user.get("branch_id") or branch_id or ""
        return {
            "role": "BRANCH_MANAGER",
            "analytics": analytics_service.get_branch_analytics(db, inst_id or "", target_br),
        }

    if role in ("INSTITUTE_DIRECTOR", "ROOT_ADMIN"):
        if branch_id:
            return {
                "role": role,
                "analytics": analytics_service.get_branch_analytics(db, inst_id or "", branch_id),
            }
        return {
            "role": role,
            "analytics": analytics_service.get_executive_analytics(db, inst_id),
        }

    return {"role": role, "error": "Unsupported role"}
