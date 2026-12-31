"""Multi-tenant DB-backed KB figure/diagram matcher & artifact builder ($0.00 LLM cost).

Queries `kb_figures` joined to `kb_documents` with the exact same 3-tier visibility
isolation (`GLOBAL` | `LIBRARY` via `kb_document_institutes` | `INSTITUTE` + `branch_id`)
used by `search_kb()`. Zero board-specific hardcoding and zero static JSON runtime reads.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from backend.app.db.models import KbDocument, KbDocumentInstitute, KbFigure
from backend.app.services.storage import get_storage_service

_FIG_MENTION_RE = re.compile(
    r"\bfig(?:ure)?\.?\s*(\d+(?:\.\d+)*(?:\s*\([a-z0-9]+\))?)",
    re.IGNORECASE,
)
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


def _tokens(text: str) -> Set[str]:
    return {w for w in _WORD_RE.findall((text or "").lower()) if w not in _STOP}


def _parse_keywords(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(k) for k in parsed if k]
    except Exception:
        pass
    return []


def _get_accessible_docs(
    db: Session,
    institute_id: Optional[str],
    branch_id: Optional[str],
    role: str,
) -> Dict[str, Dict[str, Any]]:
    """Return `{doc_id: meta}` enforcing identical 3-tier visibility rules as `search_kb()`."""
    filters = [KbDocument.visibility == "GLOBAL"]

    if institute_id:
        inst_clauses = [
            KbDocument.visibility == "INSTITUTE",
            KbDocument.institute_id == institute_id,
        ]
        if branch_id:
            inst_clauses.append(
                or_(KbDocument.branch_id.is_(None), KbDocument.branch_id == branch_id)
            )
        from sqlalchemy import and_

        filters.append(and_(*inst_clauses))
        filters.append(
            and_(
                KbDocument.visibility == "LIBRARY",
                KbDocument.id.in_(
                    select(KbDocumentInstitute.document_id).where(
                        KbDocumentInstitute.institute_id == institute_id
                    )
                ),
            )
        )
    elif role == "ROOT_ADMIN":
        filters.append(KbDocument.visibility == "LIBRARY")

    rows = db.execute(
        select(
            KbDocument.id,
            KbDocument.title,
            KbDocument.subject,
            KbDocument.doc_type,
            KbDocument.visibility,
        ).where(
            KbDocument.status == "READY",
            KbDocument.enable_embeddings == 1,
            or_(*filters),
        )
    ).all()

    return {
        str(r[0]): {
            "id": str(r[0]),
            "title": str(r[1] or ""),
            "subject": str(r[2] or ""),
            "doc_type": str(r[3] or ""),
            "visibility": str(r[4] or ""),
        }
        for r in rows
    }


def _row_to_fig_dict(fig: KbFigure, doc_meta: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": fig.id,
        "document_id": fig.document_id,
        "book_title": doc_meta.get("title") or "Document",
        "subject": doc_meta.get("subject") or "",
        "pdf_page": int(fig.pdf_page),
        "printed_page": fig.printed_page,
        "chapter_title": fig.chapter_title,
        "fig_label": fig.fig_label,
        "fig_num": fig.fig_num,
        "caption": fig.caption or "",
        "semantic_caption": fig.semantic_caption or "",
        "keywords": _parse_keywords(fig.keywords_json),
        "r2_key": fig.r2_key,
        "width": fig.width,
        "height": fig.height,
        "is_valid_diagram": bool(fig.is_valid_diagram),
    }


def get_kb_figure_by_id(db: Session, fig_id: str) -> Optional[Dict[str, Any]]:
    row = db.execute(
        select(KbFigure, KbDocument)
        .join(KbDocument, KbDocument.id == KbFigure.document_id)
        .where(KbFigure.id == fig_id)
    ).first()
    if not row:
        return None
    fig, doc = row
    return _row_to_fig_dict(
        fig,
        {
            "id": doc.id,
            "title": doc.title or "",
            "subject": doc.subject or "",
            "doc_type": doc.doc_type or "",
            "visibility": doc.visibility or "",
        },
    )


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
    db: Session,
    query: str,
    kb_hits: List[Dict[str, Any]],
    *,
    institute_id: Optional[str],
    branch_id: Optional[str] = None,
    role: str = "STUDENT",
    max_figures: int = 2,
    explicit_diagram: Optional[bool] = None,
) -> List[Dict[str, Any]]:
    """Return `textbook_figure_card` artifacts strictly from caller's accessible DB docs."""
    accessible_docs = _get_accessible_docs(db, institute_id, branch_id, role)
    if not accessible_docs:
        return []

    explicit_diagram = (
        has_diagram_intent(query) if explicit_diagram is None else bool(explicit_diagram)
    )
    eff_max = max(max_figures, 3) if explicit_diagram else max_figures
    q_toks = _tokens(query)
    q_subj = _detect_query_subject(query)

    # Pre-collect document IDs, explicit Fig X.Y mentions, and (doc_id, page_number) pairs from RAG hits
    hit_doc_ids: Set[str] = set()
    doc_mentioned: Dict[str, Set[str]] = {}
    all_mentioned: Set[str] = set()
    doc_pages: Set[Tuple[str, int]] = set()
    hits_by_doc_page: Dict[Tuple[str, int], List[Dict[str, Any]]] = {}
    hits_by_doc: Dict[str, List[Dict[str, Any]]] = {}

    for hit in kb_hits or []:
        doc_id = str(hit.get("document_id") or "").strip()
        if not doc_id or doc_id not in accessible_docs:
            continue
        hit_doc_ids.add(doc_id)
        hits_by_doc.setdefault(doc_id, []).append(hit)
        content = str(hit.get("content") or "")
        mentioned = {_norm_fig(m.group(1)) for m in _FIG_MENTION_RE.finditer(content)}
        if mentioned:
            doc_mentioned.setdefault(doc_id, set()).update(mentioned)
            all_mentioned.update(mentioned)
        page_num = hit.get("page_number")
        if isinstance(page_num, int) or (isinstance(page_num, str) and page_num.isdigit()):
            p_int = int(page_num)
            doc_pages.add((doc_id, p_int))
            hits_by_doc_page.setdefault((doc_id, p_int), []).append(hit)

    scored: List[Tuple[int, Dict[str, Any]]] = []
    seen_ids: Set[str] = set()

    # Tier 1: Explicit Fig X.Y mention in retrieved KB chunks (exact document_id + fig_num)
    if doc_mentioned and all_mentioned:
        tier1_rows = db.scalars(
            select(KbFigure).where(
                KbFigure.document_id.in_(list(doc_mentioned.keys())),
                KbFigure.fig_num.in_(list(all_mentioned)),
                KbFigure.is_valid_diagram == 1,
            )
        ).all()
        for row in tier1_rows:
            if row.id in seen_ids:
                continue
            if row.fig_num not in doc_mentioned.get(row.document_id, set()):
                continue
            fig = _row_to_fig_dict(row, accessible_docs[row.document_id])
            best_hit_score = max(
                float(h.get("score") or h.get("cos_sim") or 0.5)
                for h in hits_by_doc.get(row.document_id, [{}])
            )
            rag_bonus = int(min(1.0, max(0.0, best_hit_score)) * 40)
            cap_toks = _tokens(_fig_search_text(fig))
            q_overlap = len(q_toks & cap_toks)
            scored.append((70 + rag_bonus + q_overlap * 18, fig))
            seen_ids.add(row.id)

    # Tier 2: Same (document_id, pdf_page) for ANY accessible doc (TEXTBOOK, NOTES, INSTITUTE, etc.)
    if doc_pages:
        page_doc_ids = list({dp[0] for dp in doc_pages})
        page_nums = list({dp[1] for dp in doc_pages})
        tier2_rows = db.scalars(
            select(KbFigure).where(
                KbFigure.document_id.in_(page_doc_ids),
                KbFigure.pdf_page.in_(page_nums),
                KbFigure.is_valid_diagram == 1,
            )
        ).all()
        by_dp: Dict[Tuple[str, int], List[KbFigure]] = {}
        for row in tier2_rows:
            key = (row.document_id, int(row.pdf_page))
            if key in doc_pages:
                by_dp.setdefault(key, []).append(row)

        for key, page_figs in by_dp.items():
            for row in page_figs:
                if row.id in seen_ids:
                    continue
                fig = _row_to_fig_dict(row, accessible_docs[row.document_id])
                cap_toks = _tokens(_fig_search_text(fig))
                q_overlap = len(q_toks & cap_toks)
                min_q = 1 if len(q_toks) <= 2 else 2

                best_score = -1
                for h in hits_by_doc_page.get(key, []):
                    c_toks = _tokens(str(h.get("content") or ""))
                    c_overlap = len(c_toks & cap_toks)
                    hit_score = float(h.get("score") or h.get("cos_sim") or 0.5)
                    rag_bonus = int(min(1.0, max(0.0, hit_score)) * 40)
                    if q_overlap >= min_q or (
                        len(page_figs) == 1
                        and q_overlap >= 1
                        and c_overlap >= 4
                        and len(q_toks) >= 4
                    ):
                        cand = 35 + rag_bonus + q_overlap * 18 + c_overlap * 2
                        if cand > best_score:
                            best_score = cand
                if best_score >= 0:
                    scored.append((best_score, fig))
                    seen_ids.add(row.id)

    # Tier 3: Explicit diagram-intent fallback strictly across caller's accessible docs
    if explicit_diagram and len(scored) < eff_max and q_toks:
        candidate_doc_ids = [
            doc_id
            for doc_id, meta in accessible_docs.items()
            if not q_subj
            or not meta.get("subject")
            or q_subj in meta["subject"].lower()
            or meta["subject"].lower() in q_subj
            or (q_subj == "maths" and meta["subject"].lower().startswith("math"))
        ]
        if candidate_doc_ids:
            tier3_rows = db.scalars(
                select(KbFigure).where(
                    KbFigure.document_id.in_(candidate_doc_ids),
                    KbFigure.is_valid_diagram == 1,
                )
            ).all()

            chapter_scored: List[Tuple[int, Dict[str, Any]]] = []
            for row in tier3_rows:
                if row.id in seen_ids:
                    continue
                doc_meta = accessible_docs[row.document_id]
                fig = _row_to_fig_dict(row, doc_meta)
                ch_toks = _tokens(str(fig.get("chapter_title") or ""))
                cap_toks = _tokens(_fig_search_text(fig))
                cap_overlap = len(q_toks & cap_toks)
                ch_overlap = len(ch_toks & q_toks) if ch_toks else 0

                matched = False
                if ch_toks:
                    ratio = ch_overlap / len(ch_toks)
                    matched = (len(ch_toks) == 1 and ch_overlap == 1) or (
                        ch_overlap >= 2 and ratio >= 0.5
                    )
                if not matched:
                    # Generic fallback for PDFs without TOC chapter bookmarks (or strong caption match)
                    min_cap = 1 if len(q_toks) <= 2 else 2
                    if cap_overlap >= min_cap:
                        matched = True

                if not matched:
                    continue

                f_subj = doc_meta.get("subject", "").lower()
                subj_bonus = (
                    8
                    if (q_subj and f_subj and (q_subj in f_subj or f_subj in q_subj))
                    else 0
                )
                hit_bonus = 10 if row.document_id in hit_doc_ids else 0
                score = 50 + ch_overlap * 14 + cap_overlap * 10 + 20 + subj_bonus + hit_bonus
                chapter_scored.append((score, fig))

            chapter_scored.sort(key=lambda x: x[0], reverse=True)
            seen_base_figs = {
                (str(f.get("document_id") or ""), _base_fig_num(f.get("fig_num")))
                for _sc, f in scored
            }
            overflow: List[Tuple[int, Dict[str, Any]]] = []
            for sc, fig in chapter_scored:
                bkey = (str(fig.get("document_id") or ""), _base_fig_num(fig.get("fig_num")))
                if bkey[1] and bkey in seen_base_figs:
                    overflow.append((sc, fig))
                    continue
                scored.append((sc, fig))
                seen_ids.add(fig["id"])
                if bkey[1]:
                    seen_base_figs.add(bkey)
                if len(scored) >= eff_max * 2:
                    break
            if len(scored) < eff_max and overflow:
                for sc, fig in overflow:
                    scored.append((sc, fig))
                    seen_ids.add(fig["id"])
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
        book = fig.get("book_title") or "Document"
        p_page = fig.get("printed_page") or fig.get("pdf_page")
        fig_lbl = fig.get("fig_label") or "Diagram"
        disp_cap = _display_caption(fig)
        artifacts.append(
            {
                "id": f"fig_{fig['id']}",
                "type": "textbook_figure_card",
                "title": f"{fig_lbl}: {disp_cap[:64]}".rstrip(": "),
                "subtitle": f"{book} • Page {p_page}"
                + (f" • {fig['chapter_title']}" if fig.get("chapter_title") else ""),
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
            }
        )
    return artifacts
