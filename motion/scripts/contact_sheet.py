"""Composite the eight scene stills into one 2x4 contact sheet for review."""
import os
import sys

from PIL import Image, ImageDraw

FRAMES = [
    ("scene1", 60, "1 · The weekend problem"),
    ("scene2", 260, "2 · The workspace"),
    ("scene3", 400, "3 · Build once"),
    ("scene4", 560, "4 · Students submit"),
    ("scene5", 900, "5 · Parallel grading"),
    ("scene6", 1010, "6 · Appeal with proof"),
    ("scene7", 1180, "7 · Publish"),
    ("scene8", 1424, "8 · Keep forever"),
]

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")

CELL_W = 640
CELL_H = 360
PAD = 16
LABEL_H = 26


def main() -> int:
    sheet_w = CELL_W * 2 + PAD * 3
    sheet_h = (CELL_H + LABEL_H) * 4 + PAD * 5
    sheet = Image.new("RGB", (sheet_w, sheet_h), "#E7E4DF")
    draw = ImageDraw.Draw(sheet)

    for i, (name, frame, label) in enumerate(FRAMES):
        path = os.path.join(OUT, f"{name}-f{frame}.png")
        if not os.path.exists(path):
            print(f"missing {path}", file=sys.stderr)
            return 1
        img = Image.open(path).convert("RGB").resize((CELL_W, CELL_H), Image.LANCZOS)
        col = i % 2
        row = i // 2
        x = PAD + col * (CELL_W + PAD)
        y = PAD + row * (CELL_H + LABEL_H + PAD)
        sheet.paste(img, (x, y))
        draw.text((x + 2, y + CELL_H + 6), label, fill="#31302E")

    dest = os.path.join(OUT, "contact-sheet.png")
    sheet.save(dest, "PNG", optimize=True)
    print(dest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
