"""One-time offline Vertex AI Vision enrichment for bare-caption textbook diagrams in R2.

Downloads bare-caption WebPs from R2, pairs each with its textbook page text,
and generates `semantic_caption`, `keywords`, `is_valid_diagram`, and `fig_label_fixed`
in `backend/app/data/kb_figures_index.json` (resumable, checkpointed every 50 items).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List

import fitz
from google.genai import types

from backend.app.chat.orchestrator import _get_vertex_chat_client
from backend.app.services.storage import get_storage_service

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_INDEX_PATH = _PROJECT_ROOT / "backend" / "app" / "data" / "kb_figures_index.json"
_RESOURCES_DIR = _PROJECT_ROOT / "resources"
_WORD_RE = re.compile(r"[a-z]{3,}", re.I)

_PROMPT_TEMPLATE = """You are indexing an HSC (Std XI/XII) textbook diagram for student doubt-solving retrieval.
Book: {book_title} ({subject})
Chapter: {chapter_title}
Raw label/caption: {fig_label} | {caption}

Surrounding textbook page text:
{page_text}

Return strict JSON with these exact keys:
- "is_valid_diagram": boolean (false ONLY if the image is a tiny decorative icon, blank box, or unreadable garbled fragment; true for any real graph, geometry figure, circuit, ray diagram, chemical structure, or biology diagram)
- "semantic_caption": string (1 clear, concise sentence <= 160 chars describing what the diagram depicts and its key labels/axes)
- "keywords": array of 6 to 10 lowercase single-word or 2-word exam search terms students would ask about this diagram
- "fig_label_fixed": string (clean figure label like "Fig 6.6 (a)" or "Fig 7.7", keeping original if already clean)
"""


def _needs_enrichment(fig: Dict[str, Any], *, force: bool = False) -> bool:
    if not force and fig.get("enriched"):
        return False
    cap = (fig.get("caption") or "").strip()
    words = [w for w in _WORD_RE.findall(cap) if w.lower() not in ("fig", "figure")]
    return force or len(words) < 3


def main() -> None:
    parser = argparse.ArgumentParser(description="Enrich bare-caption R2 textbook figures via Vertex Vision.")
    parser.add_argument("--all", action="store_true", help="Enrich all figures, not just bare-caption ones")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of figures to enrich")
    parser.add_argument("--workers", type=int, default=8, help="Concurrent Vertex calls")
    args = parser.parse_args()

    raw = json.loads(_INDEX_PATH.read_text(encoding="utf-8"))
    figs: List[Dict[str, Any]] = raw.get("figures") or []
    targets = [f for f in figs if _needs_enrichment(f, force=args.all)]
    if args.limit:
        targets = targets[: args.limit]
    print(f"Found {len(targets)} figures to enrich (out of {len(figs)} total).", flush=True)
    if not targets:
        return

    client = _get_vertex_chat_client()
    if client is None:
        raise RuntimeError("Vertex AI client not initialized!")
    storage = get_storage_service()
    model_name = os.getenv("CHAT_MODEL", "gemini-3.5-flash-lite")

    # Pre-cache page texts per PDF so workers don't re-open PDFs
    page_texts: Dict[str, List[str]] = {}
    for book_title in {f["book_title"] for f in targets}:
        pdf_path = _RESOURCES_DIR / f"{book_title}.pdf"
        if pdf_path.exists():
            doc = fitz.open(str(pdf_path))
            page_texts[book_title] = [(doc[i].get_text() or "").strip()[:1400] for i in range(len(doc))]

    lock = threading.Lock()
    done_cnt = 0
    err_cnt = 0

    def _enrich_one(fig: Dict[str, Any]) -> None:
        nonlocal done_cnt, err_cnt
        webp_bytes = storage.download_file(fig["r2_key"])
        pages = page_texts.get(fig["book_title"]) or []
        p_idx = int(fig.get("pdf_page") or 1) - 1
        p_txt = pages[p_idx] if 0 <= p_idx < len(pages) else ""

        prompt = _PROMPT_TEMPLATE.format(
            book_title=fig.get("book_title") or "",
            subject=fig.get("subject") or "",
            chapter_title=fig.get("chapter_title") or "",
            fig_label=fig.get("fig_label") or "",
            caption=fig.get("caption") or "",
            page_text=p_txt,
        )
        resp = client.models.generate_content(
            model=model_name,
            contents=[
                types.Part.from_bytes(data=webp_bytes, mime_type="image/webp"),
                prompt,
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
                max_output_tokens=300,
            ),
        )
        data = json.loads((resp.text or "{}").strip())
        if isinstance(data, list):
            data = data[0] if data and isinstance(data[0], dict) else {}
        with lock:
            fig["is_valid_diagram"] = bool(data.get("is_valid_diagram", True))
            sem = str(data.get("semantic_caption") or "").strip()
            if sem:
                fig["semantic_caption"] = sem[:240]
            kws = [str(k).strip().lower() for k in (data.get("keywords") or []) if str(k).strip()]
            if kws:
                fig["keywords"] = kws[:12]
            lbl = str(data.get("fig_label_fixed") or "").strip()
            if lbl and lbl.lower().startswith("fig"):
                fig["fig_label"] = lbl
            fig["enriched"] = True
            done_cnt += 1
            if done_cnt % 50 == 0:
                _INDEX_PATH.write_text(json.dumps({"figures": figs}, indent=2, ensure_ascii=False), encoding="utf-8")
                print(f"[CHECKPOINT] enriched {done_cnt}/{len(targets)} (errors={err_cnt})", flush=True)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [pool.submit(_enrich_one, f) for f in targets]
        for fut in as_completed(futs):
            try:
                fut.result()
            except Exception as exc:
                with lock:
                    err_cnt += 1
                print(f"[WARN] enrich failed: {exc}", flush=True)

    _INDEX_PATH.write_text(json.dumps({"figures": figs}, indent=2, ensure_ascii=False), encoding="utf-8")
    invalid_cnt = sum(1 for f in figs if f.get("is_valid_diagram") is False)
    print(f"[DONE] Enriched {done_cnt}/{len(targets)} figures (errors={err_cnt}, filtered_invalid={invalid_cnt})", flush=True)


if __name__ == "__main__":
    main()
