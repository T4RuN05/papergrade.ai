#!/usr/bin/env python3
"""
Execution Script for:
1. Extending TTL for 'Vectors lines and planes' (and 'Vectors & Integration') by +10 days.
2. Ingesting student answer sheet images from C:\\Users\\tarun\\Downloads\\12th Chem into 'Chemistry Boards' exam.
3. Updating 'Chemistry Boards' exam date to 29th November 2026.

Zero notifications are dispatched.
"""

import sys
import re
import uuid
import hashlib
import argparse
from pathlib import Path
from datetime import datetime, timezone, timedelta

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import fitz  # PyMuPDF
from sqlalchemy import select, func
from backend.app.db.session import SessionLocal
from backend.app.db.models import Exam, Student, Submission, Batch, SubmissionWindow
from backend.app.services.storage import get_storage_service

def extend_vectors_ttl(session, dry_run: bool = False):
    print("\n" + "="*60)
    print("TASK 2: EXTENDING TTL FOR VECTORS EXAM SUBMISSIONS")
    print("="*60)

    target_exam_ids = ["exam_2921de155844", "exam_31985da9a23a"]
    now_utc = datetime.now(timezone.utc)
    ten_days = timedelta(days=10)

    results = []

    for exam_id in target_exam_ids:
        exam = session.get(Exam, exam_id)
        if not exam:
            print(f"Warning: Exam {exam_id} not found.")
            continue

        print(f"\nProcessing Exam: '{exam.title}' ({exam.id})")
        old_exam_ttl = exam.retention_expires_at
        if old_exam_ttl:
            try:
                old_exam_dt = datetime.fromisoformat(old_exam_ttl.replace("Z", "+00:00"))
                new_exam_dt = max(old_exam_dt + ten_days, now_utc + ten_days)
            except Exception:
                new_exam_dt = now_utc + ten_days
            new_exam_ttl = new_exam_dt.isoformat()
        else:
            new_exam_ttl = (now_utc + ten_days).isoformat()

        print(f"  Exam retention_expires_at: {old_exam_ttl} -> {new_exam_ttl}")
        if not dry_run:
            exam.retention_expires_at = new_exam_ttl
            exam.updated_at = now_utc.isoformat()

        subs = session.query(Submission).filter_by(exam_id=exam.id).all()
        print(f"  Found {len(subs)} submissions to update.")

        for sub in subs:
            old_ttl = sub.retention_expires_at
            old_days = sub.ttl_days or 15
            new_days = old_days + 10

            if old_ttl:
                try:
                    old_dt = datetime.fromisoformat(old_ttl.replace("Z", "+00:00"))
                    new_dt = max(old_dt + ten_days, now_utc + ten_days)
                except Exception:
                    new_dt = now_utc + ten_days
                new_ttl = new_dt.isoformat()
            else:
                new_ttl = (now_utc + ten_days).isoformat()

            print(f"    Sub: {sub.id} | Roll: {sub.roll_number:12} | {sub.student_name:16} | TTL: {old_ttl} -> {new_ttl} | ttl_days: {old_days} -> {new_days}")

            if not dry_run:
                sub.retention_expires_at = new_ttl
                sub.ttl_days = new_days
                sub.updated_at = now_utc.isoformat()

            results.append({
                "sub_id": sub.id,
                "exam_title": exam.title,
                "roll": sub.roll_number,
                "student": sub.student_name,
                "old_ttl": old_ttl,
                "new_ttl": new_ttl,
                "new_days": new_days
            })

    if not dry_run:
        session.commit()
        print("\n  [SUCCESS] All submission TTLs committed to database.")
    else:
        print("\n  [DRY RUN] No changes committed.")

    return results


def seed_chemistry_boards(session, storage, dry_run: bool = False):
    print("\n" + "="*60)
    print("TASK 1: SEEDING CHEMISTRY BOARDS SUBMISSIONS")
    print("="*60)

    exam_id = "exam_ee06915f7d5d"
    batch_id = "batch_c25_12cet2"
    source_dir = Path(r"C:\Users\tarun\Downloads\12th Chem")

    exam = session.get(Exam, exam_id)
    if not exam:
        raise ValueError(f"Exam '{exam_id}' not found.")

    batch = session.get(Batch, batch_id)
    if not batch:
        raise ValueError(f"Batch '{batch_id}' not found.")

    print(f"Target Exam: '{exam.title}' ({exam.id})")
    print(f"Target Batch: '{batch.name}' ({batch.id})")
    print(f"Source Folder: {source_dir}")

    # Map all students in batch by name (case-insensitive) and roll
    students_in_batch = session.query(Student).filter_by(batch_id=batch.id).all()
    student_map_by_name = {s.full_name.strip().lower(): s for s in students_in_batch}
    print(f"Enrolled students in batch: {len(students_in_batch)}")

    # Group files in directory
    files = list(source_dir.glob("*.*"))
    grouped_files = {}

    for f in files:
        m = re.match(r"^(.*?)\s*\((\d+)\)\.[a-zA-Z]+$", f.name)
        if m:
            name_raw = m.group(1).strip()
            page_num = int(m.group(2))
            grouped_files.setdefault(name_raw, []).append((page_num, f))
        else:
            print(f"  [Skipping non-student file]: {f.name}")

    ingested_records = []

    for name_raw, page_list in sorted(grouped_files.items()):
        if name_raw.lower() == "question paper":
            print(f"\n  [Skipping Question Paper file group: {len(page_list)} pages]")
            continue

        page_list.sort(key=lambda x: x[0])
        page_nums = [p[0] for p in page_list]

        # Match student
        matched_student = student_map_by_name.get(name_raw.lower())
        if not matched_student:
            # Fuzzy match
            for s_name, s_obj in student_map_by_name.items():
                if name_raw.lower() in s_name or s_name in name_raw.lower():
                    matched_student = s_obj
                    break

        if not matched_student:
            raise ValueError(f"Could not match student name '{name_raw}' to batch roster!")

        print(f"\nProcessing Student: '{matched_student.full_name}' | Roll: {matched_student.roll_number} | ID: {matched_student.id}")
        print(f"  Pages: {len(page_list)} -> {page_nums}")

        # Assemble PDF using PyMuPDF
        doc = fitz.open()
        for page_num, img_path in page_list:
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
        dest_key = f"submissions/{exam.id}/{matched_student.roll_number}/original_{sub_id}.pdf"

        # Check existing submission
        existing = session.query(Submission).filter_by(
            exam_id=exam.id,
            roll_number=matched_student.roll_number
        ).first()

        print(f"  Compiled PDF: {len(page_list)} pages, {file_size / 1024:.1f} KB, sha256={sha256[:12]}...")
        print(f"  Destination R2 Key: {dest_key}")
        print(f"  Existing Submission: {existing.id if existing else 'None'}")
        print("  NOTIFICATION POLICY: SILENCED (0 push notifications / 0 emails dispatched)")

        # Target exam date: 2026-11-29T18:00:00+00:00
        target_timestamp = "2026-11-29T18:00:00.000000+00:00"

        if not dry_run:
            # Upload to Cloudflare R2
            storage.upload_file(pdf_bytes, dest_key, content_type="application/pdf")
            print(f"  -> Uploaded successfully to R2 bucket: {dest_key}")

            if existing:
                existing.status = "SUPERSEDED"
                existing.submission_status = "SUPERSEDED"
                existing.updated_at = target_timestamp

            new_sub = Submission(
                id=sub_id,
                batch_id=batch.id,
                exam_id=exam.id,
                student_id=matched_student.id,
                student_name=matched_student.full_name,
                roll_number=matched_student.roll_number,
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
                submitted_at=target_timestamp,
                created_at=target_timestamp,
                updated_at=target_timestamp,
            )
            session.add(new_sub)

        ingested_records.append({
            "sub_id": sub_id,
            "roll_number": matched_student.roll_number,
            "student_name": matched_student.full_name,
            "page_count": len(page_list),
            "file_size": file_size,
            "r2_key": dest_key
        })

    # Update Exam Date to 29th November 2026
    new_exam_date = "2026-11-29T17:57:07.956383+00:00"
    print(f"\nUpdating Exam Date for '{exam.title}':")
    print(f"  created_at: {exam.created_at} -> {new_exam_date}")
    if not dry_run:
        exam.created_at = new_exam_date
        exam.updated_at = new_exam_date
        session.commit()
        print("  [SUCCESS] All submissions and exam date updated in database.")
    else:
        print("  [DRY RUN] Exam date update simulated.")

    return ingested_records


def main():
    parser = argparse.ArgumentParser(description="Exam Operations Tool")
    parser.add_argument("--dry-run", action="store_true", help="Perform dry run without database writes or R2 uploads")
    parser.add_argument("--execute", action="store_true", help="Perform actual database writes and R2 uploads")
    args = parser.parse_args()

    if not args.dry_run and not args.execute:
        print("Error: Specify either --dry-run or --execute")
        sys.exit(1)

    is_dry_run = args.dry_run

    storage = get_storage_service()
    with SessionLocal() as session:
        # Step 1: Extend TTL for Vectors exam
        ttl_results = extend_vectors_ttl(session, dry_run=is_dry_run)

        # Step 2 & 3: Seed Chemistry Boards and update date
        seed_results = seed_chemistry_boards(session, storage, dry_run=is_dry_run)

    print("\n" + "="*60)
    print("SUMMARY OF OPERATIONS" + (" (DRY RUN)" if is_dry_run else " (EXECUTED)"))
    print("="*60)
    print(f"Total Vectors Submissions TTL Extended: {len(ttl_results)}")
    print(f"Total Chemistry Boards Submissions Seeded: {len(seed_results)}")
    for r in seed_results:
        print(f"  - {r['student_name']} ({r['roll_number']}): {r['page_count']} pages -> {r['sub_id']}")

if __name__ == "__main__":
    main()
