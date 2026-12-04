"""Re-enqueue the single failed champs paper via the real start_evaluation endpoint."""

from sqlalchemy import select

from backend.app.db.models import Submission
from backend.app.db.session import SessionLocal
from backend.app.routers.exams import start_evaluation

EXAM_ID = "exam_fa39d9d9fba1"


def snapshot(db, label):
    subs = db.scalars(
        select(Submission)
        .where(Submission.exam_id == EXAM_ID)
        .order_by(Submission.roll_number.asc())
    ).all()
    print(f"--- {label} ---")
    for x in subs:
        print(" ", x.roll_number, x.id, "status=", x.status, "err=", (x.error_message or "")[:40])


def main() -> int:
    db = SessionLocal()
    try:
        snapshot(db, "BEFORE")
        result = start_evaluation(EXAM_ID, current_user={"sub": "system_regrade"}, db=db)
        print("ENDPOINT RESULT:", result)
        snapshot(db, "AFTER")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
