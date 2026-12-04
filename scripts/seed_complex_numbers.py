#!/usr/bin/env python3
"""
Seed student answer sheets from C:\\Users\\tarun\\Downloads\\11th Maths
into the 'Complex Numbers' exam (exam_209943247490) for 11th CET batch (batch_5899fa035758),
and set exam date to 29th November 2026.

Zero notifications are dispatched.
"""

import sys
import re
import uuid
import hashlib
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import fitz  # PyMuPDF
from backend.app.db.session import SessionLocal
from backend.app.db.models import Exam, Student, Submission, Batch
from backend.app.services.storage import get_storage_service

EXAM_ID = "exam_209943247490"
BATCH_ID = "batch_5899fa035758"
SOURCE_DIR = Path(r"C:\Users\tarun\Downloads\11th Maths")

# Explicit mapping from folder file prefix (lowercased) to Student roll_number in 11th CET
NAME_TO_ROLL = {
    "aarush shetty": "C25-BVI-087",
    "aayush mishra": "C25-BVI-094",
    "anushka": "C25-BVI-082",
    "aryan shigvan": "C25-BVI-090",
    "aryan singh": "C25-BVI-108",
    "ayush karbele": "C25-BVI-109",
    "doshi vivin": "C25-BVI-098",
    "jayeeta kamble": "C25-BVI-079",
    "kavya gohil": "C25-BVI-092",
    "laukik jadhav": "C25-BVI-115",
    "mitansh mojavia": "C25-BVI-102",
    "nidhesh dalvi": "C25-BVI-100",
    "saransh kasdalkar": "C25-BVI-106",
    "shravani more": "C25-BVI-119",
    "tanish jade": "C25-BVI-099",
    "tanishq kashelkar": "C25-BVI-110",
    "tanmay martul": "C25-BVI-095",
    "tanmay.a. more": "C25-BVI-093",
    "tanuja suthar": "C25-BVI-120",
    "vedika patil": "C25-BVI-085",
}


def main():
    parser = argparse.ArgumentParser(description="Seed Complex Numbers Exam Submissions")
    parser.add_argument("--dry-run", action="store_true", help="Dry run without DB writes or R2 uploads")
    parser.add_argument("--execute", action="store_true", help="Execute DB writes and R2 uploads")
    args = parser.parse_args()

    if not args.dry_run and not args.execute:
        print("Error: Specify --dry-run or --execute")
        sys.exit(1)

    is_dry_run = args.dry_run
    storage = get_storage_service()

    with SessionLocal() as session:
        exam = session.get(Exam, EXAM_ID)
        if not exam:
            raise ValueError(f"Exam {EXAM_ID} not found.")
        batch = session.get(Batch, BATCH_ID)
        if not batch:
            raise ValueError(f"Batch {BATCH_ID} not found.")

        print(f"Target Exam: '{exam.title}' ({exam.id})")
        print(f"Target Batch: '{batch.name}' ({batch.id})")
        print(f"Source Dir: {SOURCE_DIR}")

        students = session.query(Student).filter_by(batch_id=batch.id).all()
        by_roll = {s.roll_number: s for s in students}

        files = sorted(SOURCE_DIR.glob("*.*"), key=lambda p: p.name)
        grouped = {}
        for f in files:
            m = re.match(r"^(.*?)\s*\((\d+)\)\s*\.[a-zA-Z]+$", f.name)
            if not m:
                raise ValueError(f"Unmatched filename format: {f.name}")
            name_key = m.group(1).strip().lower()
            page_num = int(m.group(2))
            grouped.setdefault(name_key, []).append((page_num, f.name, f))

        target_sub_ts = "2026-11-29T08:25:00.000000+00:00"
        target_exam_ts = "2026-11-29T08:22:12.608166+00:00"
        seeded = []

        for name_key, page_list in sorted(grouped.items()):
            roll = NAME_TO_ROLL.get(name_key)
            if not roll or roll not in by_roll:
                raise ValueError(f"Could not map '{name_key}' to a student in batch {BATCH_ID}")
            student = by_roll[roll]

            # Sort by numeric page number, then filename (so '(8) .jpeg' precedes '(8).jpeg' deterministically)
            page_list.sort(key=lambda x: (x[0], x[1]))
            page_nums = [p[0] for p in page_list]

            doc = fitz.open()
            for _, _, img_path in page_list:
                img_doc = fitz.open(img_path)
                pdf_bytes_page = img_doc.convert_to_pdf()
                img_doc.close()
                page_doc = fitz.open("pdf", pdf_bytes_page)
                doc.insert_pdf(page_doc)
                page_doc.close()

            pdf_bytes = doc.tobytes()
            doc.close()

            file_size = len(pdf_bytes)
            sha256 = hashlib.sha256(pdf_bytes).hexdigest()
            sub_id = f"sub_{uuid.uuid4().hex[:12]}"
            dest_key = f"submissions/{exam.id}/{student.roll_number}/original_{sub_id}.pdf"

            existing = session.query(Submission).filter_by(
                exam_id=exam.id,
                roll_number=student.roll_number,
            ).first()

            print(
                f"  [{student.roll_number}] {student.full_name:18} <- '{name_key}' | "
                f"{len(page_list):2d} pages {page_nums} | {file_size / 1024:6.1f} KB | "
                f"existing={existing.id if existing else 'None'}"
            )

            if not is_dry_run:
                storage.upload_file(pdf_bytes, dest_key, content_type="application/pdf")
                if existing:
                    existing.status = "SUPERSEDED"
                    existing.submission_status = "SUPERSEDED"
                    existing.updated_at = target_sub_ts

                new_sub = Submission(
                    id=sub_id,
                    batch_id=batch.id,
                    exam_id=exam.id,
                    student_id=student.id,
                    student_name=student.full_name,
                    roll_number=student.roll_number,
                    original_file_path=dest_key,
                    canonical_pdf_path=dest_key,
                    page_count=len(page_list),
                    file_size_bytes=file_size,
                    sha256_hash=sha256,
                    submission_status="SUBMITTED",
                    status="UPLOADED",
                    publication_status="UNPUBLISHED",
                    max_marks=exam.total_marks or 0.0,
                    is_document_purged=0,
                    submitted_at=target_sub_ts,
                    created_at=target_sub_ts,
                    updated_at=target_sub_ts,
                )
                session.add(new_sub)

            seeded.append((student.full_name, student.roll_number, len(page_list), file_size, sub_id, dest_key))

        print(f"\nUpdating Exam Date: {exam.created_at} -> {target_exam_ts}")
        if not is_dry_run:
            exam.created_at = target_exam_ts
            exam.updated_at = target_exam_ts
            session.commit()
            print(f"[SUCCESS] Seeded {len(seeded)} submissions and updated exam date (0 notifications sent).")
        else:
            print(f"[DRY RUN] Would seed {len(seeded)} submissions and update exam date.")


if __name__ == "__main__":
    main()
