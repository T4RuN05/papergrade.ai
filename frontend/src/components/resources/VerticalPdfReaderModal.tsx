"use client";

import React, { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  X,
  Download,
  ZoomIn,
  ZoomOut,
  Loader2,
  AlertCircle,
  BookOpen,
} from "lucide-react";
import { API_BASE, api, getAuthHeaders } from "@/lib/api";
import { pdfCache, pdfjsLib } from "@/lib/pdfCache";
import { lockPageScroll } from "@/lib/scrollLock";
import { findExcerptHighlightRects, type HighlightRect } from "@/lib/pdfTextHighlight";
import type { StudentResourceItem } from "@/lib/types";

interface VerticalPdfReaderModalProps {
  resource: StudentResourceItem | null;
  initialPage?: number;
  highlightExcerpt?: string | null;
  onClose: () => void;
}

interface VirtualPageProps {
  doc: pdfjsLib.PDFDocumentProxy;
  pageNumber: number;
  aspect: number;
  zoom: number;
  shouldRender: boolean;
  highlightExcerpt?: string | null;
  onBecameVisible?: (pageNumber: number) => void;
}

const VirtualPdfPage = React.memo(function VirtualPdfPage({
  doc,
  pageNumber,
  aspect,
  zoom,
  shouldRender,
  highlightExcerpt,
  onBecameVisible,
}: VirtualPageProps) {
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const firstHighlightRef = useRef<HTMLDivElement | null>(null);
  const [rendering, setRendering] = useState(false);
  const [highlights, setHighlights] = useState<HighlightRect[]>([]);
  const [isScanned, setIsScanned] = useState(false);

  useEffect(() => {
    const node = wrapperRef.current;
    if (!node || !onBecameVisible) return;
    const obs = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            onBecameVisible(pageNumber);
          }
        }
      },
      { threshold: 0.2 }
    );
    obs.observe(node);
    return () => obs.disconnect();
  }, [pageNumber, onBecameVisible]);

  useEffect(() => {
    if (!shouldRender) {
      const c = canvasRef.current;
      if (c) {
        c.width = 0;
        c.height = 0;
      }
      setHighlights([]);
      return;
    }

    let cancelled = false;
    let task: pdfjsLib.RenderTask | null = null;

    async function render() {
      const canvas = canvasRef.current;
      const wrapper = wrapperRef.current;
      if (!canvas || !wrapper) return;
      setRendering(true);

      try {
        const page = await doc.getPage(pageNumber);
        if (cancelled) return;

        const baseVp = page.getViewport({ scale: 1.0 });
        const dpr = Math.min(2, typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1);
        const cssWidth = Math.max(320, wrapper.clientWidth || 760);
        const scale = (cssWidth / baseVp.width) * dpr;
        const viewport = page.getViewport({ scale });

        canvas.width = Math.floor(viewport.width);
        canvas.height = Math.floor(viewport.height);
        const ctx = canvas.getContext("2d", { alpha: false });
        if (!ctx) return;

        task = page.render({ canvasContext: ctx, viewport });
        await task.promise;
        if (cancelled) return;

        if (highlightExcerpt) {
          const cssVp = page.getViewport({ scale: cssWidth / baseVp.width });
          const res = await findExcerptHighlightRects(page, cssVp, highlightExcerpt);
          if (!cancelled) {
            setHighlights(res.rects);
            setIsScanned(res.isScanned);
          }
        } else {
          setHighlights([]);
          setIsScanned(false);
        }
      } catch (err: any) {
        if (err?.name !== "RenderingCancelledException") {
          // leave page blank without crashing reader
        }
      } finally {
        if (!cancelled) setRendering(false);
      }
    }

    render();

    return () => {
      cancelled = true;
      if (task) {
        try {
          task.cancel();
        } catch {}
      }
    };
  }, [doc, pageNumber, shouldRender, zoom, highlightExcerpt]);

  useEffect(() => {
    if (highlights.length > 0 && firstHighlightRef.current) {
      firstHighlightRef.current.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, [highlights]);

  return (
    <div
      ref={wrapperRef}
      data-pdf-page={pageNumber}
      className="relative mx-auto w-full bg-white shadow-md rounded-sm overflow-hidden border border-hairline"
      style={{
        aspectRatio: `${aspect}`,
      }}
    >
      {shouldRender ? (
        <canvas
          ref={canvasRef}
          className="w-full h-full block select-none"
        />
      ) : (
        <div className="absolute inset-0 flex items-center justify-center bg-canvas-soft/40 text-[11px] font-mono text-ink-faint">
          Page {pageNumber}
        </div>
      )}

      {rendering && (
        <div className="absolute top-2 right-2 px-2 py-0.5 rounded-full bg-black/60 text-white text-[10px] flex items-center gap-1">
          <Loader2 className="h-2.5 w-2.5 animate-spin" />
          Rendering
        </div>
      )}

      {highlightExcerpt && isScanned && (
        <div className="absolute top-2 left-2 px-2.5 py-1 rounded-full bg-surface/90 border border-hairline text-[10px] text-ink-muted shadow-xs">
          Scanned page — highlight unavailable
        </div>
      )}

      {highlights.map((r, i) => (
        <div
          key={i}
          ref={i === 0 ? firstHighlightRef : undefined}
          className="absolute pointer-events-none bg-amber-300/45 ring-1 ring-amber-400/70 rounded-[2px]"
          style={{
            left: `${r.left}%`,
            top: `${r.top}%`,
            width: `${r.width}%`,
            height: `${r.height}%`,
          }}
        />
      ))}

      <span className="absolute bottom-2 right-2 px-2 py-0.5 rounded bg-black/50 text-white text-[10px] font-mono tabular-nums pointer-events-none">
        {pageNumber}
      </span>
    </div>
  );
});

export function VerticalPdfReaderModal({
  resource,
  initialPage = 1,
  highlightExcerpt = null,
  onClose,
}: VerticalPdfReaderModalProps) {
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const [mounted, setMounted] = useState(false);
  const [doc, setDoc] = useState<pdfjsLib.PDFDocumentProxy | null>(null);
  const [numPages, setNumPages] = useState(0);
  const [aspect, setAspect] = useState(0.707);
  const [currentPage, setCurrentPage] = useState(Math.max(1, initialPage));
  const [pageInput, setPageInput] = useState(String(Math.max(1, initialPage)));
  const [zoom, setZoom] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);
  const [visibleSet, setVisibleSet] = useState<Set<number>>(new Set([Math.max(1, initialPage)]));

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    if (!resource) return;
    const unlock = lockPageScroll();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      unlock();
    };
  }, [resource, onClose]);

  useEffect(() => {
    if (!resource) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    setDoc(null);
    const startPage = Math.max(1, initialPage);
    setCurrentPage(startPage);
    setPageInput(String(startPage));
    setVisibleSet(new Set([startPage, Math.max(1, startPage - 1), startPage + 1]));

    const load = async () => {
      try {
        const url = `${API_BASE}/api/resources/${encodeURIComponent(resource.id)}/file`;
        const authHeaders = Object.fromEntries(
          new Headers(getAuthHeaders()).entries()
        );
        const loaded = await pdfCache.getDocument(`res:${resource.id}`, url, {
          enableRange: true,
          authHeaders,
        });
        if (cancelled) return;
        const p1 = await loaded.getPage(1);
        if (cancelled) return;
        const vp = p1.getViewport({ scale: 1.0 });
        setAspect(vp.width / vp.height || 0.707);
        setDoc(loaded);
        setNumPages(loaded.numPages);
        setLoading(false);
      } catch (err: any) {
        if (!cancelled) {
          setError(err?.message || "Failed to load PDF document.");
          setLoading(false);
        }
      }
    };
    load();
    return () => {
      cancelled = true;
    };
  }, [resource, initialPage]);

  // Track which pages are near the scroll viewport so only visible +-1 canvases render.
  useEffect(() => {
    const root = scrollRef.current;
    if (!root || !doc || numPages === 0) return;

    const obs = new IntersectionObserver(
      (entries) => {
        setVisibleSet((prev) => {
          const next = new Set(prev);
          let changed = false;
          for (const entry of entries) {
            const p = Number((entry.target as HTMLElement).dataset.pdfPage);
            if (!p) continue;
            if (entry.isIntersecting) {
              for (let k = Math.max(1, p - 1); k <= Math.min(numPages, p + 1); k++) {
                if (!next.has(k)) {
                  next.add(k);
                  changed = true;
                }
              }
            }
          }
          return changed ? next : prev;
        });
      },
      { root, rootMargin: "800px 0px" }
    );

    const nodes = root.querySelectorAll<HTMLElement>("[data-pdf-page]");
    nodes.forEach((n) => obs.observe(n));
    return () => obs.disconnect();
  }, [doc, numPages]);

  // Scroll smoothly to initialPage once pages mount.
  useEffect(() => {
    if (!doc || numPages === 0) return;
    const clamped = Math.max(1, Math.min(numPages, initialPage));
    if (clamped <= 1) return;
    const timer = setTimeout(() => {
      const target = scrollRef.current?.querySelector<HTMLElement>(
        `[data-pdf-page="${clamped}"]`
      );
      target?.scrollIntoView({ behavior: "auto", block: "start" });
    }, 80);
    return () => clearTimeout(timer);
  }, [doc, numPages, initialPage]);

  const jumpToPage = (targetPage: number) => {
    if (!numPages) return;
    const clamped = Math.max(1, Math.min(numPages, targetPage));
    setCurrentPage(clamped);
    setPageInput(String(clamped));
    setVisibleSet((prev) => {
      const next = new Set(prev);
      for (let k = Math.max(1, clamped - 1); k <= Math.min(numPages, clamped + 1); k++) {
        next.add(k);
      }
      return next;
    });
    const el = scrollRef.current?.querySelector<HTMLElement>(
      `[data-pdf-page="${clamped}"]`
    );
    el?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const handleDownload = async () => {
    if (!resource || downloading) return;
    setDownloading(true);
    try {
      await api.downloadResourceBlob(resource.id, resource.file_name || `${resource.title}.pdf`);
    } finally {
      setDownloading(false);
    }
  };

  if (!mounted || !resource) return null;

  const maxPageWidthPx = Math.round(780 * zoom);

  return createPortal(
    <div
      className="fixed inset-0 z-[120] flex flex-col bg-canvas/95 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-label={resource.title}
    >
      {/* Top Toolbar */}
      <div className="shrink-0 h-14 px-3 sm:px-5 border-b border-hairline bg-surface flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <BookOpen className="h-4 w-4 text-primary shrink-0" />
          <div className="min-w-0">
            <h2 className="text-xs sm:text-sm font-semibold text-ink truncate">
              {resource.title}
            </h2>
            {resource.subject && (
              <p className="text-[10px] text-ink-muted truncate hidden sm:block">
                {resource.subject}
                {numPages > 0 ? ` · ${numPages} pages` : ""}
              </p>
            )}
          </div>
        </div>

        <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
          {numPages > 0 && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                const parsed = Number.parseInt(pageInput, 10);
                if (Number.isFinite(parsed)) jumpToPage(parsed);
              }}
              className="flex items-center gap-1 text-[11px] font-mono text-ink-secondary"
            >
              <input
                type="number"
                min={1}
                max={numPages}
                value={pageInput}
                onChange={(e) => setPageInput(e.target.value)}
                className="w-12 h-7 px-1.5 text-center rounded-sm border border-hairline bg-canvas-soft text-xs text-ink focus:outline-none focus:border-primary tabular-nums"
                aria-label="Go to page"
              />
              <span className="text-ink-muted">/ {numPages}</span>
            </form>
          )}

          <div className="hidden sm:flex items-center gap-0.5 border border-hairline rounded-md p-0.5 bg-canvas-soft">
            <button
              type="button"
              onClick={() => setZoom((z) => Math.max(0.75, +(z - 0.15).toFixed(2)))}
              className="p-1 rounded hover:bg-surface text-ink-secondary hover:text-ink cursor-pointer"
              aria-label="Zoom out"
            >
              <ZoomOut className="h-3.5 w-3.5" />
            </button>
            <span className="px-1.5 text-[10px] font-mono tabular-nums text-ink-secondary min-w-[38px] text-center">
              {Math.round(zoom * 100)}%
            </span>
            <button
              type="button"
              onClick={() => setZoom((z) => Math.min(2, +(z + 0.15).toFixed(2)))}
              className="p-1 rounded hover:bg-surface text-ink-secondary hover:text-ink cursor-pointer"
              aria-label="Zoom in"
            >
              <ZoomIn className="h-3.5 w-3.5" />
            </button>
          </div>

          {resource.allow_download && (
            <button
              type="button"
              onClick={handleDownload}
              disabled={downloading}
              className="notion-btn-utility min-h-0 h-8 px-2.5 text-xs disabled:opacity-50"
              title="Download PDF"
            >
              {downloading ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
              ) : (
                <Download className="h-3.5 w-3.5 shrink-0" />
              )}
              <span className="hidden sm:inline">Download</span>
            </button>
          )}

          <button
            type="button"
            onClick={onClose}
            className="p-2 rounded-md hover:bg-canvas-soft text-ink-muted hover:text-ink cursor-pointer"
            aria-label="Close reader"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* Vertical Scrollable Reader Body */}
      <div
        ref={scrollRef}
        className="flex-1 min-h-0 overflow-y-auto overflow-x-auto px-3 sm:px-6 py-5"
      >
        {loading ? (
          <div className="h-full flex flex-col items-center justify-center gap-2 text-xs text-ink-muted">
            <Loader2 className="h-6 w-6 animate-spin text-primary" />
            <span>Loading {resource.title}...</span>
          </div>
        ) : error ? (
          <div className="max-w-md mx-auto mt-16 p-5 rounded-md border border-red-500/30 bg-red-500/10 text-center space-y-2">
            <AlertCircle className="h-6 w-6 text-red-500 mx-auto" />
            <p className="text-sm font-semibold text-ink">Could not open PDF</p>
            <p className="text-xs text-ink-muted">{error}</p>
          </div>
        ) : doc ? (
          <div
            className="mx-auto space-y-4 transition-[max-width] duration-150"
            style={{ maxWidth: `${maxPageWidthPx}px` }}
          >
            {Array.from({ length: numPages }, (_, idx) => {
              const p = idx + 1;
              return (
                <VirtualPdfPage
                  key={p}
                  doc={doc}
                  pageNumber={p}
                  aspect={aspect}
                  zoom={zoom}
                  shouldRender={visibleSet.has(p)}
                  highlightExcerpt={p === initialPage ? highlightExcerpt : null}
                  onBecameVisible={(pg) => {
                    setCurrentPage(pg);
                    setPageInput(String(pg));
                  }}
                />
              );
            })}
          </div>
        ) : null}
      </div>
    </div>,
    document.body
  );
}
