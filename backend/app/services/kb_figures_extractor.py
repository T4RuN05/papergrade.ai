"""Generic, board-agnostic PDF figure/diagram extractor ($0.00 LLM cost).

Works for any PDF (HSC, CBSE/NCERT, ICSE, coaching notes, formula sheets, etc.).
Extracts labeled figures (`Fig X.Y` / `Figure X.Y`), resolves chapter titles from
the PDF's embedded Table of Contents (`doc.get_toc()`), and encodes crops as WebP.
"""

from __future__ import annotations

import io
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import fitz
from PIL import Image

logger = logging.getLogger(__name__)

MAX_FIGURES_PER_DOCUMENT = 250

_CAPTION_RE = re.compile(
    r"^\s*(?:Fig(?:ure)?\.?\s*(\d+(?:\.\d+)*(?:\s*\([a-z0-9]+\))?))\s*[:.\-–]\s*(.+)",
    re.IGNORECASE,
)


def _norm_fig_num(label: str) -> str:
    return re.sub(r"[\s()]+", "", label or "").lower()


def _x_overlap(
    a: Tuple[float, float, float, float],
    b: Tuple[float, float, float, float],
    pad: float = 35.0,
) -> bool:
    return not (a[2] + pad < b[0] or b[2] + pad < a[0])


def build_kb_figure_prefix(
    visibility: str,
    institute_id: Optional[str],
    doc_id: str,
) -> str:
    """Return the isolated R2 prefix for a KB document's extracted figures."""
    vis = str(visibility or "INSTITUTE").upper()
    if vis == "GLOBAL":
        scope = "global"
    elif vis == "LIBRARY":
        scope = "library"
    else:
        scope = institute_id or "unscoped"
    return f"kb/{scope}/{doc_id}/figures/"


def build_kb_figure_key(
    visibility: str,
    institute_id: Optional[str],
    doc_id: str,
    pdf_page: int,
    idx: int,
) -> str:
    return f"{build_kb_figure_prefix(visibility, institute_id, doc_id)}p{pdf_page}_{idx}.webp"


def _build_toc_chapter_entries(doc: fitz.Document) -> List[Tuple[int, str]]:
    """Build sorted (start_page_1idx, title) list from embedded PDF bookmarks."""
    try:
        toc = doc.get_toc(simple=True) or []
    except Exception:
        return []
    entries: List[Tuple[int, str]] = []
    for item in toc:
        if len(item) < 3:
            continue
        _level, title, page_num = item[0], item[1], item[2]
        clean = re.sub(r"\s+", " ", str(title or "")).strip()
        if clean and isinstance(page_num, int) and page_num >= 1:
            entries.append((page_num, clean[:180]))
    entries.sort(key=lambda pair: pair[0])
    return entries


def _resolve_toc_chapter(entries: List[Tuple[int, str]], pdf_page: int) -> Optional[str]:
    if not entries:
        return None
    chosen: Optional[str] = None
    for start_page, title in entries:
        if start_page <= pdf_page:
            chosen = title
        else:
            break
    return chosen


def _extract_page_figures(
    page: fitz.Page,
    *,
    pdf_page: int,
    chapter_title: Optional[str],
    visibility: str,
    institute_id: Optional[str],
    doc_id: str,
    remaining_cap: int,
) -> List[Dict[str, Any]]:
    """Find figure captions on a page and crop the diagram region above each caption."""
    if remaining_cap <= 0:
        return []

    blocks = page.get_text("blocks")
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
                captions.append(
                    {
                        "bbox": (b[0], b[1], b[2], b[3]),
                        "fig_label": f"Fig {fig_num_raw}",
                        "fig_num": _norm_fig_num(fig_num_raw),
                        "caption": cap_text[:240],
                    }
                )
                break

    if not captions:
        return []

    img_boxes = [tuple(i["bbox"]) for i in page.get_image_info(xrefs=True) if i.get("bbox")]
    draw_boxes = [tuple(r) for r in (page.cluster_drawings() or [])]

    table_rects = [
        (b[0], b[1], b[2], b[3])
        for b in text_blocks
        if re.match(r"^\s*Table\s+\d+", b[4].strip(), re.IGNORECASE)
    ]

    def _is_table_box(g: Tuple[float, float, float, float]) -> bool:
        for tr in table_rects:
            if (
                abs(g[1] - tr[3]) < 140
                and _x_overlap(g, tr, pad=20.0)
                and (g[2] - g[0]) > pw * 0.55
            ):
                return True
        return False

    all_gfx = [
        g
        for g in (img_boxes + draw_boxes)
        if (g[2] - g[0]) >= 18
        and (g[3] - g[1]) >= 15
        and (g[3] - g[1]) < ph * 0.72
        and not _is_table_box(g)
    ]

    results: List[Dict[str, Any]] = []
    for idx, cap in enumerate(captions):
        if len(results) >= remaining_cap:
            break
        cx0, cy0, cx1, _ = cap["bbox"]
        cap_w = max(120.0, cx1 - cx0)

        ceiling_y = 28.0
        for b in text_blocks:
            bx0, by0, bx1, by1, btxt = b[:5]
            if by1 <= cy0 + 2 and _x_overlap((bx0, by0, bx1, by1), (cx0, cy0, cx1, cy0), pad=18.0):
                clean_len = len(btxt.strip())
                if (
                    clean_len >= 32
                    or _CAPTION_RE.match(btxt.strip())
                    or re.match(r"^\s*Table\s+\d+", btxt.strip(), re.IGNORECASE)
                ):
                    ceiling_y = max(ceiling_y, by1 + 2)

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

        for b in text_blocks:
            bx0, by0, bx1, by1, btxt = b[:5]
            if len(btxt.strip()) < 32 and not _CAPTION_RE.match(btxt.strip()):
                if (
                    by0 >= max(ceiling_y, uy0 - 14)
                    and by1 <= cy0 - 2
                    and _x_overlap((bx0, by0, bx1, by1), (ux0, uy0, ux1, uy1), pad=16.0)
                ):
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

        results.append(
            {
                "pdf_page": pdf_page,
                "printed_page": None,
                "chapter_title": chapter_title,
                "fig_label": cap["fig_label"],
                "fig_num": cap["fig_num"],
                "caption": cap["caption"],
                "r2_key": build_kb_figure_key(visibility, institute_id, doc_id, pdf_page, idx),
                "width": int(pix.width),
                "height": int(pix.height),
                "webp_bytes": buf.getvalue(),
            }
        )
    return results


def extract_pdf_figures(
    file_bytes: bytes,
    *,
    visibility: str,
    institute_id: Optional[str],
    doc_id: str,
    max_figures: int = MAX_FIGURES_PER_DOCUMENT,
) -> List[Dict[str, Any]]:
    """Extract labeled diagrams from PDF bytes as WebP crops with generic TOC chapters."""
    if not file_bytes:
        return []

    doc = fitz.open(stream=file_bytes, filetype="pdf")
    try:
        toc_entries = _build_toc_chapter_entries(doc)
        extracted: List[Dict[str, Any]] = []
        for pno in range(len(doc)):
            remaining = max_figures - len(extracted)
            if remaining <= 0:
                break
            pdf_page = pno + 1
            chapter_title = _resolve_toc_chapter(toc_entries, pdf_page)
            try:
                page_figs = _extract_page_figures(
                    doc[pno],
                    pdf_page=pdf_page,
                    chapter_title=chapter_title,
                    visibility=visibility,
                    institute_id=institute_id,
                    doc_id=doc_id,
                    remaining_cap=remaining,
                )
                extracted.extend(page_figs)
            except Exception as exc:
                logger.debug(
                    "Skipping figure extraction on doc %s page %d: %s",
                    doc_id,
                    pdf_page,
                    exc,
                )
        return extracted
    finally:
        doc.close()
