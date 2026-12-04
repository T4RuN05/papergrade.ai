"""Read the audit trail for the champs exam (read-only)."""

from sqlalchemy import select

from backend.app.db.models import AuditLog
from backend.app.db.session import get_session

EXAM_ID = "exam_fa39d9d9fba1"


def main() -> int:
    with get_session() as s:
        rows = s.scalars(
            select(AuditLog)
            .where(AuditLog.resource_id == EXAM_ID)
            .order_by(AuditLog.created_at.asc())
        ).all()
        print("AUDIT for", EXAM_ID)
        for r in rows:
            print(" ", r.created_at, r.action, "user=", r.user_id, r.details_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
