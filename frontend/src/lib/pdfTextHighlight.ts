import * as pdfjsLib from "pdfjs-dist";

export interface HighlightRect {
  /** Percentage of page width [0..100]. */
  left: number;
  /** Percentage of page height [0..100]. */
  top: number;
  /** Percentage of page width [0..100]. */
  width: number;
  /** Percentage of page height [0..100]. */
  height: number;
}

interface TextItemLike {
  str: string;
  transform: number[];
  width: number;
  height: number;
}

function tokenize(text: string): string[] {
  return (text || "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .split(/\s+/)
    .filter((t) => t.length >= 2);
}

function isTextItem(item: unknown): item is TextItemLike {
  if (!item || typeof item !== "object") return false;
  const candidate = item as Partial<TextItemLike>;
  return (
    typeof candidate.str === "string" &&
    Array.isArray(candidate.transform) &&
    candidate.transform.length >= 6
  );
}

function mergeLineRects(rects: HighlightRect[]): HighlightRect[] {
  if (rects.length <= 1) return rects;
  const sorted = [...rects].sort((a, b) =>
    Math.abs(a.top - b.top) < 1.3 ? a.left - b.left : a.top - b.top
  );
  const merged: HighlightRect[] = [];
  for (const r of sorted) {
    const prev = merged[merged.length - 1];
    if (
      prev &&
      Math.abs(prev.top - r.top) < 1.3 &&
      r.left <= prev.left + prev.width + 2.5
    ) {
      const right = Math.max(prev.left + prev.width, r.left + r.width);
      const bottom = Math.max(prev.top + prev.height, r.top + r.height);
      prev.left = Math.min(prev.left, r.left);
      prev.top = Math.min(prev.top, r.top);
      prev.width = right - prev.left;
      prev.height = bottom - prev.top;
    } else {
      merged.push({ ...r });
    }
  }
  return merged;
}

/**
 * Locate the cited passage excerpt inside a PDF.js page text layer and return
 * percentage-based highlight boxes aligned with `viewport`.
 * Gracefully returns `{ rects: [], isScanned: true }` on image-only PDFs.
 */
export async function findExcerptHighlightRects(
  page: pdfjsLib.PDFPageProxy,
  viewport: pdfjsLib.PageViewport,
  excerpt: string
): Promise<{ rects: HighlightRect[]; isScanned: boolean }> {
  const tc = await page.getTextContent();
  const items = tc.items.reduce<TextItemLike[]>((acc, item) => {
    if (isTextItem(item) && item.str.trim().length > 0) {
      acc.push(item);
    }
    return acc;
  }, []);
  if (items.length < 3) {
    return { rects: [], isScanned: true };
  }

  const queryTokens = tokenize(excerpt);
  if (queryTokens.length < 2) {
    return { rects: [], isScanned: false };
  }
  const querySet = new Set(queryTokens);

  const pageTokens: { tok: string; itemIdx: number }[] = [];
  items.forEach((it, idx) => {
    for (const tok of tokenize(it.str)) {
      pageTokens.push({ tok, itemIdx: idx });
    }
  });
  if (pageTokens.length < 2) {
    return { rects: [], isScanned: true };
  }

  const windowSize = Math.min(pageTokens.length, Math.max(10, Math.min(60, queryTokens.length + 10)));
  let bestScore = 0;
  let bestStart = -1;
  let bestEnd = -1;

  for (let start = 0; start <= pageTokens.length - Math.min(4, pageTokens.length); start++) {
    const end = Math.min(pageTokens.length, start + windowSize);
    const matchedIndices: number[] = [];
    const seen = new Set<string>();
    for (let i = start; i < end; i++) {
      const t = pageTokens[i].tok;
      if (querySet.has(t)) {
        matchedIndices.push(i);
        seen.add(t);
      }
    }
    const minRequired = Math.min(3, querySet.size);
    if (seen.size < minRequired) continue;
    const score = seen.size * 2 + matchedIndices.length * 0.25;
    if (score > bestScore) {
      bestScore = score;
      bestStart = matchedIndices[0];
      bestEnd = matchedIndices[matchedIndices.length - 1];
    }
  }

  if (bestStart === -1 || bestEnd < bestStart) {
    return { rects: [], isScanned: false };
  }

  const highlightedItemIndices = new Set<number>();
  for (let i = bestStart; i <= bestEnd; i++) {
    highlightedItemIndices.add(pageTokens[i].itemIdx);
  }

  const rawRects: HighlightRect[] = [];
  const vpW = viewport.width || 1;
  const vpH = viewport.height || 1;

  highlightedItemIndices.forEach((idx) => {
    const it = items[idx];
    const tx = pdfjsLib.Util.transform(viewport.transform, it.transform);
    const fontHeight = Math.hypot(tx[2], tx[3]) || Math.abs(it.height * viewport.scale) || 10;
    const itemWidth = Math.max(4, (it.width || 0) * viewport.scale);
    const x = tx[4];
    const y = tx[5] - fontHeight * 0.88;
    const h = fontHeight * 1.18;

    const left = Math.max(0, Math.min(100, (x / vpW) * 100));
    const top = Math.max(0, Math.min(100, (y / vpH) * 100));
    const width = Math.max(0, Math.min(100 - left, (itemWidth / vpW) * 100));
    const height = Math.max(0, Math.min(100 - top, (h / vpH) * 100));
    if (width > 0.2 && height > 0.2) {
      rawRects.push({ left, top, width, height });
    }
  });

  return { rects: mergeLineRects(rawRects), isScanned: false };
}
