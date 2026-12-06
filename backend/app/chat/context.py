"""Role Context Adapters for Multi-Role RAG Assistant (Consumes Layer 1 Analytics)."""

from typing import Any, Dict, Optional
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import ParentStudent, Student
from backend.app.services import analytics_service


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
        return {"role": "STUDENT", "analytics": analytics_service.get_student_analytics(db, stu.id)}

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
        return {"role": "PARENT", "analytics": analytics_service.get_parent_analytics(db, uid, target_sid)}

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
