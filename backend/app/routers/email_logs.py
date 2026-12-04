"""
Root Admin — Email Audit Log
GET /api/email-logs  — paginated list with summary counts
"""

import logging
from typing import Dict, Any, Optional
from fastapi import APIRouter, Depends
from sqlalchemy import select, func
from backend.app.db.session import get_session
from backend.app.db.models import EmailLog
from backend.app.services.auth import require_root_admin

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Email Audit Log"])


@router.get("")
def list_email_logs(
    direction: Optional[str] = None,
    email_type: Optional[str] = None,
    status: Optional[str] = None,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
    current_user: Dict[str, Any] = Depends(require_root_admin),
):
    """Paginated email audit log with summary counts. Root Admin only."""
    page = max(1, page)
    page_size = max(1, min(200, page_size))

    with get_session() as db:
        # Summary counts (always unfiltered except direction/type)
        type_rows = db.execute(
            select(EmailLog.email_type, func.count(EmailLog.id))
            .group_by(EmailLog.email_type)
        ).all()
        type_counts = {t: c for t, c in type_rows}

        status_rows = db.execute(
            select(EmailLog.status, func.count(EmailLog.id))
            .group_by(EmailLog.status)
        ).all()
        status_counts = {s: c for s, c in status_rows}

        total_all = sum(status_counts.values())

        # Today counts
        from backend.app.db.base import get_iso_now
        today_prefix = get_iso_now()[:10]  # YYYY-MM-DD
        today_sent = db.scalar(
            select(func.count(EmailLog.id))
            .where(EmailLog.created_at.startswith(today_prefix))
            .where(EmailLog.status == "SENT")
        ) or 0
        today_failed = db.scalar(
            select(func.count(EmailLog.id))
            .where(EmailLog.created_at.startswith(today_prefix))
            .where(EmailLog.status == "FAILED")
        ) or 0

        # Build filtered query
        stmt = select(EmailLog)
        if direction and direction.upper() != "ALL":
            stmt = stmt.where(EmailLog.direction == direction.upper())
        if email_type and email_type.upper() != "ALL":
            stmt = stmt.where(EmailLog.email_type == email_type.upper())
        if status and status.upper() != "ALL":
            stmt = stmt.where(EmailLog.status == status.upper())
        if search:
            q = f"%{search.lower()}%"
            from sqlalchemy import or_
            stmt = stmt.where(
                or_(
                    func.lower(EmailLog.to_email).like(q),
                    func.lower(EmailLog.subject).like(q),
                    func.lower(EmailLog.to_name).like(q),
                )
            )

        total_filtered = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0

        stmt = stmt.order_by(EmailLog.created_at.desc())
        stmt = stmt.offset((page - 1) * page_size).limit(page_size)
        rows = db.scalars(stmt).all()
        db.expunge_all()

    logs = [
        {
            "id": r.id,
            "direction": r.direction,
            "email_type": r.email_type,
            "to_email": r.to_email,
            "to_name": r.to_name,
            "from_email": r.from_email,
            "subject": r.subject,
            "status": r.status,
            "brevo_status_code": r.brevo_status_code,
            "error_detail": r.error_detail,
            "related_user_id": r.related_user_id,
            "related_resource_type": r.related_resource_type,
            "related_resource_id": r.related_resource_id,
            "institute_name": r.institute_name,
            "branch_name": r.branch_name,
            "created_at": r.created_at,
        }
        for r in rows
    ]

    return {
        "summary": {
            "total": total_all,
            "today_sent": today_sent,
            "today_failed": today_failed,
            "by_type": type_counts,
            "by_status": status_counts,
        },
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total_filtered,
            "total_pages": max(1, (total_filtered + page_size - 1) // page_size),
        },
        "logs": logs,
    }
