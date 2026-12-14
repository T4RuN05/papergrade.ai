"""Extract labeled textbook diagrams (raster + vector) from HSC PDFs to WebP + R2.

Usage:
    # Preview crops locally without uploading to R2:
    python -m backend.app.scripts.extract_kb_figures --dry-run --book "Physics XI" --max-pages 30

    # Extract all 10 textbooks and upload to Cloudflare R2 + write kb_figures_index.json:
    python -m backend.app.scripts.extract_kb_figures
"""

from __future__ import annotations

import argparse
import io
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import fitz
from PIL import Image

from backend.app.services.topic_tagging_service import _load_syllabus_index, resolve_hsc_chapter

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_RESOURCES_DIR = _PROJECT_ROOT / "resources"
_INDEX_OUT_PATH = _PROJECT_ROOT / "backend" / "app" / "data" / "kb_figures_index.json"

_CAPTION_RE = re.compile(
    r"^\s*(?:Fig(?:ure)?\.?\s*(\d+(?:\.\d+)*(?:\s*\([a-z0-9]+\))?))\s*[:.\-–]\s*(.+)",
    re.IGNORECASE,
)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _norm_fig_num(label: str) -> str:
    return re.sub(r"[\s()]+", "", label).lower()


def _x_overlap(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float], pad: float = 35.0) -> bool:
    return not (a[2] + pad < b[0] or b[2] + pad < a[0])


def _extract_page_figures(page: fitz.Page, book_title: str, subject: str, pdf_page: int) -> List[Dict[str, Any]]:
    """Find figure captions on a page and crop the diagram region directly above each caption."""
    blocks = page.get_text("blocks")  # (x0, y0, x1, y1, text, block_no, block_type)
    text_blocks = [b for b in blocks if b[6] == 0 and (b[4] or "").strip()]
    pw, ph = page.rect.width, page.rect.height

    captions: List[Dict[str, Any]] = []
    for b in text_blocks:
        lines = [ln.strip() for ln in b[4].splitlines() if ln.strip()]
        for ln in lines:
            m = _CAPTION_RE.match(ln)
            if m:
                fig_num_raw = m.group(1).strip()
                cap_text = m.group(2).strip()
                captions.append({
                    "bbox": (b[0], b[1], b[2], b[3]),
                    "fig_label": f"Fig {fig_num_raw}",
                    "fig_num": _norm_fig_num(fig_num_raw),
                    "caption": cap_text[:240],
                })
                break

    if not captions:
        return []

    img_boxes = [tuple(i["bbox"]) for i in page.get_image_info(xrefs=True) if i.get("bbox")]
    draw_boxes = [tuple(r) for r in (page.cluster_drawings() or [])]

    # Exclude table boxes so full-width tables above a column figure don't get merged
    table_rects = [
        (b[0], b[1], b[2], b[3])
        for b in text_blocks
        if re.match(r"^\s*Table\s+\d+", b[4].strip(), re.IGNORECASE)
    ]

    def _is_table_box(g: Tuple[float, float, float, float]) -> bool:
        for tr in table_rects:
            if abs(g[1] - tr[3]) < 140 and _x_overlap(g, tr, pad=20.0) and (g[2] - g[0]) > pw * 0.55:
                return True
        return False

    all_gfx = [
        g for g in (img_boxes + draw_boxes)
        if (g[2] - g[0]) >= 18
        and (g[3] - g[1]) >= 15
        and (g[3] - g[1]) < ph * 0.72
        and not _is_table_box(g)
    ]

    results: List[Dict[str, Any]] = []
    for idx, cap in enumerate(captions):
        cx0, cy0, cx1, _ = cap["bbox"]
        cap_w = max(120.0, cx1 - cx0)
        # Upper ceiling: bottom of nearest prose/table/caption block above the caption in the same column
        ceiling_y = 28.0
        for b in text_blocks:
            bx0, by0, bx1, by1, btxt = b[:5]
            if by1 <= cy0 + 2 and _x_overlap((bx0, by0, bx1, by1), (cx0, cy0, cx1, cy0), pad=18.0):
                clean_len = len(btxt.strip())
                if clean_len >= 32 or _CAPTION_RE.match(btxt.strip()) or re.match(r"^\s*Table\s+\d+", btxt.strip(), re.IGNORECASE):
                    ceiling_y = max(ceiling_y, by1 + 2)

        # Collect graphic primitives inside [ceiling_y, cy0 + 2] strictly in the caption's column
        matched_boxes: List[Tuple[float, float, float, float]] = []
        for g in all_gfx:
            gx0, gy0, gx1, gy1 = g
            gw = gx1 - gx0
            if gy0 >= ceiling_y - 6 and gy1 <= cy0 + 2:
                if _x_overlap(g, (cx0, cy0, cx1, cy0), pad=40.0) and gw <= max(cap_w * 1.9, 280.0):
                    matched_boxes.append(g)

        if not matched_boxes:
            continue

        ux0 = min(g[0] for g in matched_boxes)
        uy0 = min(g[1] for g in matched_boxes)
        ux1 = max(g[2] for g in matched_boxes)
        uy1 = max(g[3] for g in matched_boxes)

        # Include small figure labels (e.g. "r", "dθ", "A", "B") inside the graphic union
        for b in text_blocks:
            bx0, by0, bx1, by1, btxt = b[:5]
            if len(btxt.strip()) < 32 and not _CAPTION_RE.match(btxt.strip()):
                if by0 >= max(ceiling_y, uy0 - 14) and by1 <= cy0 - 2 and _x_overlap((bx0, by0, bx1, by1), (ux0, uy0, ux1, uy1), pad=16.0):
                    ux0 = min(ux0, bx0)
                    uy0 = min(uy0, by0)
                    ux1 = max(ux1, bx1)
                    uy1 = max(uy1, by1)

        pad = 4.0
        crop = fitz.Rect(
            max(0.0, ux0 - pad),
            max(ceiling_y, uy0 - pad),
            min(pw, ux1 + pad),
            min(cy0 - 1.0, uy1 + pad),
        )
        if crop.width < 45 or crop.height < 35 or crop.height > ph * 0.72:
            continue

        pix = page.get_pixmap(clip=crop, matrix=fitz.Matrix(2.0, 2.0), alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        buf = io.BytesIO()
        img.save(buf, format="WEBP", quality=85, method=4)
        webp_bytes = buf.getvalue()

        ch_info = resolve_hsc_chapter(book_title, pdf_page) or {}
        book_slug = _slug(book_title)
        fig_id = f"{book_slug}_p{pdf_page}_{idx}"
        r2_key = f"kb-figures/{book_slug}/p{pdf_page}_{idx}.webp"

        results.append({
            "id": fig_id,
            "book_title": book_title,
            "subject": subject,
            "pdf_page": pdf_page,
            "printed_page": ch_info.get("printed_page"),
            "chapter_title": ch_info.get("chapter_title"),
            "fig_label": cap["fig_label"],
            "fig_num": cap["fig_num"],
            "caption": cap["caption"],
            "r2_key": r2_key,
            "width": pix.width,
            "height": pix.height,
            "_webp_bytes": webp_bytes,
        })
    return results


def extract_all(
    *,
    book_filter: Optional[str] = None,
    max_pages: Optional[int] = None,
    dry_run: bool = False,
    out_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    idx = _load_syllabus_index() or {}
    books = idx.get("books") or []
    storage = None if dry_run else __import__("backend.app.services.storage", fromlist=["get_storage_service"]).get_storage_service()

    all_figures: List[Dict[str, Any]] = []
    for book in books:
        title = str(book.get("book_title") or "").strip()
        subject = str(book.get("subject") or "").strip()
        if book_filter and book_filter.lower() not in title.lower():
            continue
        pdf_path = _RESOURCES_DIR / f"{title}.pdf"
        if not pdf_path.exists():
            print(f"[SKIP] Missing PDF: {pdf_path}")
            continue

        doc = fitz.open(str(pdf_path))
        limit = min(len(doc), max_pages) if max_pages else len(doc)
        book_count = 0
        for pno in range(limit):
            figs = _extract_page_figures(doc[pno], title, subject, pno + 1)
            for f in figs:
                webp_bytes = f.pop("_webp_bytes")
                if dry_run:
                    if out_dir:
                        out_dir.mkdir(parents=True, exist_ok=True)
                        (out_dir / f"{f['id']}.webp").write_bytes(webp_bytes)
                else:
                    storage.upload_file(webp_bytes, f["r2_key"], content_type="image/webp")
                all_figures.append(f)
                book_count += 1
        print(f"[{title}] extracted {book_count} figures (scanned {limit}/{len(doc)} pages)")

    if not dry_run:
        _INDEX_OUT_PATH.write_text(json.dumps({"figures": all_figures}, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[DONE] Wrote {len(all_figures)} figures to {_INDEX_OUT_PATH}")
    return all_figures


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract HSC textbook figures to WebP + R2.")
    parser.add_argument("--book", type=str, default=None, help="Filter by book title substring")
    parser.add_argument("--max-pages", type=int, default=None, help="Max pages per book (testing)")
    parser.add_argument("--dry-run", action="store_true", help="Do not upload to R2 or overwrite index")
    parser.add_argument("--out-dir", type=str, default=None, help="Local dir for dry-run WebP preview")
    args = parser.parse_args()

    extract_all(
        book_filter=args.book,
        max_pages=args.max_pages,
        dry_run=args.dry_run,
        out_dir=Path(args.out_dir) if args.out_dir else None,
    )


if __name__ == "__main__":
    main()
