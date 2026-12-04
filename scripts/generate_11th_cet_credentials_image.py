#!/usr/bin/env python3
"""
Generate a clean, high-resolution PNG onboarding credentials sheet
for the 11th CET batch (batch_5899fa035758) matching the reference format.
"""

import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.app.db.session import SessionLocal
from backend.app.db.models import Student


def load_font(paths, size):
    for p in paths:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def wrap_text(draw, text, font, max_width):
    words = text.split(" ")
    lines = []
    current = ""
    for w in words:
        test = f"{current} {w}".strip()
        bbox = draw.textbbox((0, 0), test, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current = test
        else:
            if current:
                lines.append(current)
            current = w
    if current:
        lines.append(current)
    return lines


def main():
    with SessionLocal() as s:
        students = (
            s.query(Student)
            .filter_by(batch_id="batch_5899fa035758")
            .order_by(Student.roll_number)
            .all()
        )

    rows = []
    for idx, st in enumerate(students, 1):
        status = "Claimed" if st.account_claimed else "Ready to claim"
        rows.append((str(idx), st.full_name, st.roll_number, status))

    # Fonts (Windows Segoe UI & Consolas)
    font_bold_paths = [
        r"C:\Windows\Fonts\segoeuib.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
    ]
    font_reg_paths = [
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arial.ttf",
    ]
    font_semi_paths = [
        r"C:\Windows\Fonts\seguisb.ttf",
        r"C:\Windows\Fonts\segoeuib.ttf",
    ]
    font_mono_paths = [
        r"C:\Windows\Fonts\consola.ttf",
        r"C:\Windows\Fonts\cour.ttf",
    ]

    f_title = load_font(font_bold_paths, 34)
    f_sub = load_font(font_semi_paths, 22)
    f_note = load_font(font_reg_paths, 19)
    f_note_bold = load_font(font_semi_paths, 19)
    f_dist = load_font(font_semi_paths, 19)
    f_th = load_font(font_bold_paths, 19)
    f_td = load_font(font_reg_paths, 19)
    f_mono = load_font(font_mono_paths, 19)
    f_badge = load_font(font_semi_paths, 17)

    # Layout dimensions
    W = 1400
    PAD_X = 64
    PAD_Y = 56
    CONTENT_W = W - 2 * PAD_X

    # Dummy draw for text measurement
    tmp_img = Image.new("RGB", (W, 400), "white")
    tmp_draw = ImageDraw.Draw(tmp_img)

    note_text = (
        "Important: Account activation is conducted using the student\u2019s Roll Number only. "
        "Students go to /auth/claim on the portal, enter their Roll Number to verify their identity, "
        "and set their personal login password."
    )
    note_lines = wrap_text(tmp_draw, note_text, f_note, CONTENT_W - 40)

    dist_text = (
        f"Prepared for distribution: {len(rows)} student accounts. "
        "Students must complete one-time account activation before signing in."
    )
    dist_lines = wrap_text(tmp_draw, dist_text, f_dist, CONTENT_W)

    ROW_H = 44
    HEADER_ROW_H = 48
    NOTE_PAD_Y = 18
    NOTE_LINE_H = 28
    NOTE_H = NOTE_PAD_Y * 2 + len(note_lines) * NOTE_LINE_H

    # Calculate total height
    y_cursor = PAD_Y
    y_cursor += 44  # Title
    y_cursor += 10
    y_cursor += 30  # Subtitle
    y_cursor += 22
    y_cursor += NOTE_H
    y_cursor += 18
    y_cursor += len(dist_lines) * 28
    y_cursor += 24
    table_top = y_cursor
    table_h = HEADER_ROW_H + len(rows) * ROW_H
    y_cursor += table_h + PAD_Y
    H = y_cursor

    # Colors
    BG = "#FFFFFF"
    INK = "#111827"
    INK_MUTED = "#4B5563"
    PRIMARY = "#1D4ED8"
    NOTE_BG = "#F8FAFC"
    NOTE_BORDER = "#CBD5E1"
    TH_BG = "#1E293B"
    TH_FG = "#FFFFFF"
    ROW_EVEN = "#FFFFFF"
    ROW_ODD = "#F8FAFC"
    BORDER = "#E2E8F0"
    BADGE_BG = "#ECFDF5"
    BADGE_BORDER = "#A7F3D0"
    BADGE_FG = "#047857"

    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)

    # Top accent bar
    draw.rectangle([0, 0, W, 8], fill=PRIMARY)

    y = PAD_Y
    # Title
    draw.text((PAD_X, y), "PaperGrade AI \u2014 Student Onboarding Credentials", font=f_title, fill=INK)
    y += 44 + 10

    # Subtitle
    draw.text((PAD_X, y), "CATCH 25 | Borivali | 11th CET | Academic Year 2026", font=f_sub, fill=PRIMARY)
    y += 30 + 22

    # Note callout box
    draw.rounded_rectangle(
        [PAD_X, y, PAD_X + CONTENT_W, y + NOTE_H],
        radius=10,
        fill=NOTE_BG,
        outline=NOTE_BORDER,
        width=1,
    )
    draw.rectangle([PAD_X, y + 8, PAD_X + 5, y + NOTE_H - 8], fill=PRIMARY)
    ny = y + NOTE_PAD_Y
    for line in note_lines:
        draw.text((PAD_X + 20, ny), line, font=f_note, fill=INK_MUTED)
        ny += NOTE_LINE_H
    y += NOTE_H + 18

    # Distribution summary
    for line in dist_lines:
        draw.text((PAD_X, y), line, font=f_dist, fill=INK)
        y += 28
    y += 24

    # Table columns: No., Student Name, Roll Number, Status
    col_widths = [90, 560, 340, CONTENT_W - 90 - 560 - 340]
    col_x = [PAD_X]
    for w in col_widths[:-1]:
        col_x.append(col_x[-1] + w)

    # Table Header
    draw.rounded_rectangle(
        [PAD_X, y, PAD_X + CONTENT_W, y + HEADER_ROW_H + 8],
        radius=8,
        fill=TH_BG,
    )
    draw.rectangle([PAD_X, y + HEADER_ROW_H - 6, PAD_X + CONTENT_W, y + HEADER_ROW_H], fill=TH_BG)

    headers = ["No.", "Student Name", "Roll Number", "Status"]
    for i, h_text in enumerate(headers):
        draw.text((col_x[i] + 18, y + 13), h_text, font=f_th, fill=TH_FG)
    y += HEADER_ROW_H

    # Table Rows
    for idx, (num, name, roll, status) in enumerate(rows):
        row_bg = ROW_ODD if idx % 2 == 1 else ROW_EVEN
        draw.rectangle([PAD_X, y, PAD_X + CONTENT_W, y + ROW_H], fill=row_bg)
        # Bottom border
        draw.line([PAD_X, y + ROW_H, PAD_X + CONTENT_W, y + ROW_H], fill=BORDER, width=1)

        # Text cells
        ty = y + 11
        draw.text((col_x[0] + 18, ty), num, font=f_td, fill=INK_MUTED)
        draw.text((col_x[1] + 18, ty), name, font=f_td, fill=INK)
        draw.text((col_x[2] + 18, ty), roll, font=f_mono, fill=INK)

        # Status pill
        bx = col_x[3] + 18
        by = y + 8
        bw = 148
        bh = 28
        draw.rounded_rectangle(
            [bx, by, bx + bw, by + bh],
            radius=14,
            fill=BADGE_BG,
            outline=BADGE_BORDER,
            width=1,
        )
        tb = draw.textbbox((0, 0), status, font=f_badge)
        tw = tb[2] - tb[0]
        draw.text((bx + (bw - tw) // 2, by + 4), status, font=f_badge, fill=BADGE_FG)

        y += ROW_H

    # Outer table border
    draw.rounded_rectangle(
        [PAD_X, table_top, PAD_X + CONTENT_W, table_top + table_h],
        radius=8,
        outline=NOTE_BORDER,
        width=1,
    )

    out_downloads = Path(r"C:\Users\tarun\Downloads\11th_CET_Student_Onboarding_Credentials.png")
    out_artifact = Path(
        r"C:\Users\tarun\.gemini\antigravity\brain\86d6a65d-9e2b-49e9-9c59-1b5a7e9ad7d9\11th_CET_Student_Onboarding_Credentials.png"
    )
    img.save(out_downloads, format="PNG", optimize=True)
    img.save(out_artifact, format="PNG", optimize=True)
    print(f"Saved PNG ({W}x{H}) to:\n  {out_downloads}\n  {out_artifact}")


if __name__ == "__main__":
    main()
