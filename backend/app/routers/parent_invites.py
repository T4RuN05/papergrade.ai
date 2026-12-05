"""WhatsApp-ready PDF directory of parent portal invite links for a batch.

Every student row carries a full-width link annotation so tapping anywhere on
the row on a budget Android device opens the parent login with the roll number
already filled in.
"""

from typing import Any, Dict

import fitz
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select

from backend.app.config import settings
from backend.app.db.models import Batch, Branch, Student
from backend.app.db.session import get_db
from backend.app.services.auth import require_branch_manager
from backend.app.services.authorization import verify_staff_exam_scope
from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/exports", tags=["Exports"])

PAGE_W, PAGE_H = 595, 842
MARGIN = 40
ROW_H = 42
ROW_TOP = 170
BOTTOM_LIMIT = PAGE_H - 70


def _draw_header(page: "fitz.Page", institute_name: str, branch_name: str, batch_name: str):
    page.insert_text((MARGIN, 60), "PaperGrade AI", fontsize=10, fontname="hebo", color=(0.35, 0.35, 0.35))
    page.insert_text((MARGIN, 90), "Parent Portal Invites", fontsize=22, fontname="hebo", color=(0.06, 0.06, 0.06))
    subtitle = " · ".join(part for part in [institute_name, branch_name, batch_name] if part)
    page.insert_text((MARGIN, 112), subtitle[:110], fontsize=10, fontname="helv", color=(0.35, 0.35, 0.35))
    page.insert_text(
        (MARGIN, 136),
        "Tap your child's row below and enter your registered mobile number to view test marks & checked answer sheets.",
        fontsize=9,
        fontname="helv",
        color=(0.25, 0.25, 0.25),
    )
    page.draw_line(fitz.Point(MARGIN, 150), fitz.Point(PAGE_W - MARGIN, 150), color=(0.82, 0.80, 0.78), width=0.8)


def _draw_footer(page: "fitz.Page"):
    page.draw_line(
        fitz.Point(MARGIN, PAGE_H - 56), fitz.Point(PAGE_W - MARGIN, PAGE_H - 56), color=(0.85, 0.84, 0.82), width=0.6
    )
    page.insert_text(
        (MARGIN, PAGE_H - 38),
        "If tapping doesn't open, visit www.papergradeai.in/parent/login and enter your child's Roll Number + your Mobile Number.",
        fontsize=8,
        fontname="helv",
        color=(0.4, 0.4, 0.4),
    )


def _draw_row(page: "fitz.Page", y: float, index: int, name: str, roll: str):
    row_rect = fitz.Rect(MARGIN, y, PAGE_W - MARGIN, y + ROW_H)
    if index % 2 == 0:
        page.draw_rect(row_rect, color=None, fill=(0.973, 0.969, 0.965))

    page.insert_text((MARGIN + 8, y + 26), str(index + 1), fontsize=9, fontname="helv", color=(0.5, 0.5, 0.5))
    page.insert_text((MARGIN + 34, y + 26), name[:42], fontsize=11, fontname="hebo", color=(0.06, 0.06, 0.06))
    page.insert_text((MARGIN + 250, y + 26), roll[:26], fontsize=9, fontname="cour", color=(0.3, 0.3, 0.3))

    pill = fitz.Rect(PAGE_W - MARGIN - 118, y + 11, PAGE_W - MARGIN - 8, y + 31)
    page.draw_rect(pill, color=None, fill=(0.14, 0.35, 0.85))
    page.insert_text((pill.x0 + 16, pill.y0 + 14), "Open Portal \u2192", fontsize=8.5, fontname="hebo", color=(1, 1, 1))

    page.draw_line(
        fitz.Point(MARGIN, y + ROW_H), fitz.Point(PAGE_W - MARGIN, y + ROW_H), color=(0.9, 0.89, 0.87), width=0.5
    )


@router.get("/parent-invites-pdf/{batch_id}")
def download_parent_invites_pdf(
    batch_id: str,
    current_user: Dict[str, Any] = Depends(require_branch_manager),
    db: Session = Depends(get_db),
):
    """Generate an alphabetically sorted, full-row clickable parent invite PDF."""
    batch = db.scalar(select(Batch).where(Batch.id == batch_id))
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")

    branch = db.scalar(select(Branch).where(Branch.id == batch.branch_id)) if batch.branch_id else None
    verify_staff_exam_scope(
        current_user,
        branch.institute_id if branch else None,
        batch.branch_id,
    )

    students = db.scalars(
        select(Student).where(Student.batch_id == batch_id).order_by(Student.full_name.asc())
    ).all()

    base_url = (settings.FRONTEND_URL or "https://www.papergradeai.in").rstrip("/")
    doc = fitz.open()
    page = None
    y = ROW_TOP
    row_index = 0

    for student in students:
        if page is None or y + ROW_H > BOTTOM_LIMIT:
            if page is not None:
                _draw_footer(page)
            page = doc.new_page(width=PAGE_W, height=PAGE_H)
            _draw_header(
                page,
                branch.institute.name if branch and getattr(branch, "institute", None) else "",
                branch.name if branch else "",
                batch.name,
            )
            y = ROW_TOP

        _draw_row(page, y, row_index, student.full_name or "Student", student.roll_number or "")

        url = f"{base_url}/parent/login?roll={student.roll_number or ''}"
        page.insert_link(
            {
                "kind": fitz.LINK_URI,
                "from": fitz.Rect(MARGIN, y, PAGE_W - MARGIN, y + ROW_H),
                "uri": url,
            }
        )

        if not student.parent_phone:
            page.insert_text(
                (PAGE_W - MARGIN - 118, y + 39),
                "Phone pending",
                fontsize=6.5,
                fontname="helv",
                color=(0.72, 0.35, 0.15),
            )

        y += ROW_H
        row_index += 1

    if page is None:
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        _draw_header(page, "", branch.name if branch else "", batch.name)
        page.insert_text(
            (MARGIN, ROW_TOP + 20), "No students in this batch yet.", fontsize=11, fontname="helv", color=(0.35, 0.35, 0.35)
        )
    _draw_footer(page)

    pdf_bytes = doc.tobytes()
    doc.close()

    safe_batch = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in (batch.name or batch_id))
    filename = f"{safe_batch}_Parent_Invites.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )
