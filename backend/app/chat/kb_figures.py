"""Runtime textbook diagram matcher & artifact builder ($0.00 LLM cost).

Loads `backend/app/data/kb_figures_index.json` once into RAM and matches
extracted Cloudflare R2 textbook diagrams to `search_kb` textbook hits.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.app.services.storage import get_storage_service

_INDEX_PATH = Path(__file__).resolve().parent.parent / "data" / "kb_figures_index.json"
_FIG_MENTION_RE = re.compile(r"\bfig(?:ure)?\.?\s*(\d+(?:\.\d+)*(?:\s*\([a-z0-9]+\))?)", re.IGNORECASE)
_DIAGRAM_INTENT_RE = re.compile(
    r"\b(diagrams?|figures?|figs?|illustrations?|sketches?|graphs?|circuits?|drawings?|chitra|akriti)\b",
    re.IGNORECASE,
)
_WORD_RE = re.compile(r"[a-z0-9]{3,}")
_STOP = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "what", "how", "why",
    "explain", "show", "diagram", "diagrams", "figure", "figures", "draw",
    "between", "into", "about", "each", "one", "all", "them", "these", "those",
    "chapter", "topic", "textbook", "book", "important", "key", "board", "exam",
    "exams", "concepts", "formulas", "physics", "chemistry", "biology", "maths",
    "math", "mathematics", "please", "give", "list",
})
_SUBJECT_HINTS = {
    "physics": "physics",
    "phy": "physics",
    "chemistry": "chemistry",
    "chem": "chemistry",
    "biology": "biology",
    "bio": "biology",
    "maths": "maths",
    "math": "maths",
    "mathematics": "maths",
}


def has_diagram_intent(query: str) -> bool:
    """True when the user explicitly asks for diagrams, figures, graphs, or circuits."""
    return bool(_DIAGRAM_INTENT_RE.search(query or ""))


def _base_fig_num(fig_num: Optional[str]) -> str:
    return re.sub(r"\(?[a-z]+\)?$", "", str(fig_num or "").strip().lower()).strip()


def _detect_query_subject(query: str) -> Optional[str]:
    words = _WORD_RE.findall((query or "").lower())
    for w in words:
        if w in _SUBJECT_HINTS:
            return _SUBJECT_HINTS[w]
    return None


def _norm_fig(val: str) -> str:
    return re.sub(r"[\s()]+", "", val or "").lower()


def _tokens(text: str) -> set:
    return {w for w in _WORD_RE.findall((text or "").lower()) if w not in _STOP}


@lru_cache(maxsize=1)
def _load_figures_index() -> Tuple[List[Dict[str, Any]], Dict[Tuple[str, int], List[Dict[str, Any]]], Dict[str, Dict[str, Any]]]:
    if not _INDEX_PATH.exists():
        return [], {}, {}
    try:
        raw = json.loads(_INDEX_PATH.read_text(encoding="utf-8"))
        figs = raw.get("figures") or []
    except Exception:
        return [], {}, {}

    by_book_page: Dict[Tuple[str, int], List[Dict[str, Any]]] = {}
    by_id: Dict[str, Dict[str, Any]] = {}
    for f in figs:
        fid = str(f.get("id") or "")
        book = str(f.get("book_title") or "").strip().lower()
        page = f.get("pdf_page")
        if fid:
            by_id[fid] = f
        if book and page is not None:
            by_book_page.setdefault((book, int(page)), []).append(f)
    return figs, by_book_page, by_id


def get_kb_figure_by_id(fig_id: str) -> Optional[Dict[str, Any]]:
    _, _, by_id = _load_figures_index()
    return by_id.get(fig_id)


def resolve_figure_image_url(fig: Dict[str, Any]) -> Optional[str]:
    r2_key = str(fig.get("r2_key") or "").strip()
    if not r2_key:
        return None
    try:
        storage = get_storage_service()
        url = storage.generate_presigned_download_url(r2_key, expires_in=3600)
        if url and url.startswith("http"):
            return url
    except Exception:
        pass
    return None


def _fig_search_text(fig: Dict[str, Any]) -> str:
    kws = " ".join(fig.get("keywords") or [])
    return f"{fig.get('caption') or ''} {fig.get('semantic_caption') or ''} {kws}"


def _display_caption(fig: Dict[str, Any]) -> str:
    sem = str(fig.get("semantic_caption") or "").strip()
    raw = str(fig.get("caption") or "").strip()
    raw_words = [w for w in _WORD_RE.findall(raw) if w.lower() not in ("fig", "figure")]
    if sem and len(raw_words) < 3:
        return sem
    return raw or sem


def match_kb_figures(
    query: str,
    kb_hits: List[Dict[str, Any]],
    *,
    max_figures: int = 2,
    allow_hsc_chapter_fallback: bool = False,
    explicit_diagram: Optional[bool] = None,
) -> List[Dict[str, Any]]:
    """Return `textbook_figure_card` artifacts grounded in retrieved `kb_hits` or HSC chapter intent."""
    if not kb_hits and not allow_hsc_chapter_fallback:
        return []
    all_figs, by_book_page, _ = _load_figures_index()
    if not all_figs:
        return []

    explicit_diagram = (
        has_diagram_intent(query) if explicit_diagram is None else bool(explicit_diagram)
    )
    eff_max = max(max_figures, 3) if explicit_diagram else max_figures
    q_toks = _tokens(query)
    q_subj = _detect_query_subject(query)
    scored: List[Tuple[int, Dict[str, Any]]] = []
    seen_ids: set = set()

    for hit in kb_hits or []:
        doc_type = str(hit.get("doc_type") or "").upper()
        if doc_type and doc_type != "TEXTBOOK":
            continue
        if str(hit.get("visibility") or "").upper() == "INSTITUTE":
            continue
        book_raw = str(hit.get("title") or hit.get("book_title") or hit.get("source_file") or "").strip()
        book_norm = re.sub(r"\.pdf$", "", book_raw, flags=re.I).strip().lower()
        if not book_norm:
            continue
        content = str(hit.get("content") or "")
        page_num = hit.get("page_number")
        hit_score = float(hit.get("score") or hit.get("cos_sim") or 0.5)
        rag_bonus = int(min(1.0, max(0.0, hit_score)) * 40)

        # 1. Explicit Fig X.Y mention in retrieved textbook chunk (weighted by RAG score + caption overlap)
        mentioned = {_norm_fig(m.group(1)) for m in _FIG_MENTION_RE.finditer(content)}
        if mentioned:
            for f in all_figs:
                if f["id"] in seen_ids or f.get("is_valid_diagram") is False:
                    continue
                if str(f.get("book_title") or "").strip().lower() == book_norm and f.get("fig_num") in mentioned:
                    cap_toks = _tokens(_fig_search_text(f))
                    q_overlap = len(q_toks & cap_toks)
                    scored.append((70 + rag_bonus + q_overlap * 18, f))
                    seen_ids.add(f["id"])

        # 2. Same (book_title, pdf_page) figure with query-caption/keyword overlap
        if page_num is not None:
            page_figs = by_book_page.get((book_norm, int(page_num)), [])
            c_toks = _tokens(content)
            for f in page_figs:
                if f["id"] in seen_ids or f.get("is_valid_diagram") is False:
                    continue
                cap_toks = _tokens(_fig_search_text(f))
                q_overlap = len(q_toks & cap_toks)
                c_overlap = len(c_toks & cap_toks)
                min_q = 1 if len(q_toks) <= 2 else 2
                if q_overlap >= min_q or (len(page_figs) == 1 and q_overlap >= 1 and c_overlap >= 4 and len(q_toks) >= 4):
                    scored.append((35 + rag_bonus + q_overlap * 18 + c_overlap * 2, f))
                    seen_ids.add(f["id"])

    # 3. Chapter-level fallback over HSC index strictly when caller has HSC library access
    # and user explicitly asked for diagrams/figures.
    if allow_hsc_chapter_fallback and explicit_diagram and len(scored) < eff_max and q_toks:
        chapter_scored: List[Tuple[int, Dict[str, Any]]] = []
        for f in all_figs:
            fid = f.get("id")
            if not fid or fid in seen_ids or f.get("is_valid_diagram") is False:
                continue
            f_subj = str(f.get("subject") or "").strip().lower()
            if q_subj and f_subj and q_subj not in f_subj and f_subj not in q_subj:
                if not (q_subj == "maths" and f_subj.startswith("math")):
                    continue
            ch_toks = _tokens(str(f.get("chapter_title") or ""))
            if not ch_toks:
                continue
            ch_overlap = len(ch_toks & q_toks)
            ratio = ch_overlap / len(ch_toks)
            matched = (
                (len(ch_toks) == 1 and ch_overlap == 1)
                or (ch_overlap >= 2 and ratio >= 0.5)
            )
            if not matched:
                continue
            cap_toks = _tokens(_fig_search_text(f))
            cap_overlap = len(q_toks & cap_toks)
            subj_bonus = 8 if (q_subj and f_subj and (q_subj in f_subj or f_subj in q_subj)) else 0
            valid_bonus = 20 if f.get("is_valid_diagram") is True else 0
            chapter_scored.append((50 + ch_overlap * 14 + cap_overlap * 10 + valid_bonus + subj_bonus, f))

        chapter_scored.sort(key=lambda x: x[0], reverse=True)
        seen_base_figs = {
            (str(f.get("book_title") or "").strip().lower(), _base_fig_num(f.get("fig_num")))
            for _sc, f in scored
        }
        overflow: List[Tuple[int, Dict[str, Any]]] = []
        for sc, f in chapter_scored:
            bkey = (str(f.get("book_title") or "").strip().lower(), _base_fig_num(f.get("fig_num")))
            if bkey[1] and bkey in seen_base_figs:
                overflow.append((sc, f))
                continue
            scored.append((sc, f))
            seen_ids.add(f["id"])
            if bkey[1]:
                seen_base_figs.add(bkey)
            if len(scored) >= eff_max * 2:
                break
        if len(scored) < eff_max and overflow:
            for sc, f in overflow:
                scored.append((sc, f))
                seen_ids.add(f["id"])
                if len(scored) >= eff_max:
                    break

    if not scored:
        return []

    scored.sort(key=lambda x: x[0], reverse=True)
    top_score = scored[0][0]
    selected: List[Dict[str, Any]] = []
    for idx, (sc, fig) in enumerate(scored[:eff_max]):
        if explicit_diagram:
            if sc < 45:
                continue
        elif idx > 0 and sc < max(75, top_score - 25):
            continue
        selected.append(fig)

    artifacts: List[Dict[str, Any]] = []
    for fig in selected:
        img_url = resolve_figure_image_url(fig)
        if not img_url:
            continue
        book = fig.get("book_title") or "HSC Textbook"
        p_page = fig.get("printed_page") or fig.get("pdf_page")
        fig_lbl = fig.get("fig_label") or "Diagram"
        disp_cap = _display_caption(fig)
        artifacts.append({
            "id": f"fig_{fig['id']}",
            "type": "textbook_figure_card",
            "title": f"{fig_lbl}: {disp_cap[:64]}".rstrip(": "),
            "subtitle": f"{book} • Page {p_page}" + (f" • {fig['chapter_title']}" if fig.get("chapter_title") else ""),
            "meta": {"source": "snapshot", "sample_n": None, "caveat": None},
            "data": {
                "figure_id": fig["id"],
                "fig_label": fig_lbl,
                "caption": disp_cap,
                "book_title": book,
                "subject": fig.get("subject") or "",
                "printed_page": fig.get("printed_page"),
                "pdf_page": fig.get("pdf_page"),
                "chapter_title": fig.get("chapter_title"),
                "image_url": img_url,
                "width": fig.get("width"),
                "height": fig.get("height"),
            },
        })
    return artifacts
