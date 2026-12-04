"""Inspect the champs re-grade run outcome + per-submission answers (read-only)."""

import json

from sqlalchemy import func, select

from backend.app.db.models import Answer, Submission, VertexBatchRun
from backend.app.db.session import get_session

EXAM_ID = "exam_fa39d9d9fba1"
RUN_ID = "vbr_645d746bae9443c6"


def main() -> int:
    with get_session() as s:
        run = s.get(VertexBatchRun, RUN_ID)
        if run is None:
            print("RUN", RUN_ID, "not found")
        else:
            try:
                n = len(json.loads(run.request_keys_json or "{}"))
            except Exception:
                n = "?"
            print(
                "RUN", run.id, "status=", run.status,
                "requests=", n,
                "compact=", run.compact_output,
                "provider=", run.provider_job_name,
            )
            print("  last_error=", run.last_error)
            keys = None
            try:
                keys = json.loads(run.request_keys_json or "{}")
            except Exception:
                pass
            if keys:
                print("  request_keys:")
                for k, v in keys.items():
                    print("   ", k, "->", v)

        print("SUBMISSIONS:")
        subs = s.scalars(
            select(Submission)
            .where(Submission.exam_id == EXAM_ID)
            .order_by(Submission.roll_number.asc())
        ).all()
        for x in subs:
            acount = s.scalar(
                select(func.count(Answer.id)).where(Answer.submission_id == x.id)
            )
            print(
                " ", x.roll_number, x.id,
                "status=", x.status,
                "answers=", acount,
                "total=", x.total_awarded_marks, "/", x.max_marks,
                "retry=", x.retry_count,
            )
            if x.error_message:
                print("    error_message=", x.error_message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
