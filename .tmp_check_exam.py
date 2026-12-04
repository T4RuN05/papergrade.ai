"""Inspect exam evaluation mode + champs submission state (read-only)."""

from sqlalchemy import func, select

from backend.app.db.models import Answer, EvaluationQueue, Exam, Submission, VertexBatchRun
from backend.app.db.session import get_session

EXAM_ID = "exam_fa39d9d9fba1"


def main() -> int:
    with get_session() as s:
        exam = s.get(Exam, EXAM_ID)
        if exam is None:
            print("exam not found")
            return 1
        print(
            "EXAM", exam.id, "evaluation_mode=", repr(exam.evaluation_mode),
            "lifecycle_status=", exam.lifecycle_status, "status=", exam.status,
            "branch_id=", exam.branch_id,
        )

        print("SUBMISSIONS:")
        for x in s.scalars(
            select(Submission).where(Submission.exam_id == EXAM_ID).order_by(Submission.roll_number.asc())
        ).all():
            acount = s.scalar(select(func.count(Answer.id)).where(Answer.submission_id == x.id))
            print(" ", x.roll_number, x.id, "status=", x.status, "answers=", acount, "err=", (x.error_message or "")[:60])

        print("RUNS:")
        for r in s.scalars(
            select(VertexBatchRun).where(VertexBatchRun.exam_id == EXAM_ID).order_by(VertexBatchRun.created_at.asc())
        ).all():
            print(" ", r.id, r.status, "err=", (r.last_error or "")[:50], "created=", r.created_at)

        print("QUEUE:")
        for q in s.scalars(
            select(EvaluationQueue).where(EvaluationQueue.exam_id == EXAM_ID).order_by(EvaluationQueue.created_at.asc())
        ).all():
            print(
                " ", q.id, q.submission_id, "status=", q.status,
                "attempts=", q.attempt_count, "worker=", getattr(q, "worker_id", None),
                "updated=", q.updated_at,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
