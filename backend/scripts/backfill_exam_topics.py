"""One-time / idempotent CLI backfill script for Stage 1 question-to-topic tagging.

By default strictly targets `TEST INSTITUTE` (`inst_test_institute`) per tenancy
safety rules. Pass `--all-published` explicitly only when intending to backfill
other institutes' published exams as well.
"""

from __future__ import annotations

import argparse
import os
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from dotenv import load_dotenv

load_dotenv(os.path.join(ROOT_DIR, "backend", ".env"))

from sqlalchemy import func, select
from backend.app.db.models import Exam, ExamQuestionTopic
from backend.app.db.session import get_session
from backend.app.services.topic_tagging_service import tag_exam_questions


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill exam_question_topics for published exams.")
    parser.add_argument("--institute-id", default="inst_test_institute", help="Target institute ID (default: inst_test_institute)")
    parser.add_argument("--all-published", action="store_true", help="Process all published exams across institutes")
    parser.add_argument("--exam-id", default=None, help="Specific exam_id to tag")
    parser.add_argument("--force", action="store_true", help="Re-tag non-manual questions even if already tagged")
    parser.add_argument("--dry-run", action="store_true", help="List candidate exams without calling Gemini or writing DB")
    args = parser.parse_args()

    with get_session() as db:
        q = select(Exam)
        if args.exam_id:
            q = q.where(Exam.id == args.exam_id)
        else:
            q = q.where(Exam.status == "PUBLISHED")
            if not args.all_published:
                q = q.where(Exam.institute_id == args.institute_id)
        exams = db.scalars(q.order_by(Exam.created_at.desc())).all()

        print(f"Found {len(exams)} candidate exam(s).")
        for ex in exams:
            existing_cnt = db.scalar(
                select(func.count(ExamQuestionTopic.id)).where(ExamQuestionTopic.exam_id == ex.id)
            ) or 0
            if existing_cnt > 0 and not args.force and not args.exam_id:
                print(f"  [SKIP] {ex.id} | {ex.title} ({existing_cnt} topics already tagged)")
                continue
            if args.dry_run:
                print(f"  [DRY-RUN] Would tag {ex.id} | {ex.institute_id} | {ex.subject} | {ex.title}")
                continue
            saved = tag_exam_questions(db, ex.id, force=args.force)
            db.commit()
            chapters = sorted({s["chapter_name"] for s in saved})
            print(f"  [TAGGED] {ex.id} | {ex.title} -> {len(saved)} Qs | chapters={chapters}")


if __name__ == "__main__":
    main()
