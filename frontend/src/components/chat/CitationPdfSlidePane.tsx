"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  Loader2,
  ZoomIn,
  ZoomOut,
  AlertCircle,
} from "lucide-react";
import { api } from "@/lib/api";
import { pdfjsLib } from "@/lib/pdfCache";
import { findExcerptHighlightRects, type HighlightRect } from "@/lib/pdfTextHighlight";

export interface CitationSlideSource {
  title: string;
  doc_type?: string;
  document_id?: string | null;
  page_number?: number | null;
  page_count?: number | null;
  citation_excerpt?: string | null;
  can_open_pdf?: boolean;
}

interface CitationPdfSlidePaneProps {
  citation: CitationSlideSource | null;
  canOpenFullResources: boolean;
  onClose: () => void;
  onOpenFullReader: (href: string) => void;
}

export function CitationPdfSlidePane({
  citation,
  canOpenFullResources,
  onClose,
  onOpenFullReader,
}: CitationPdfSlidePaneProps) {
  const isOpen = Boolean(citation && citation.document_id && citation.page_number);
  const [displayCitation, setDisplayCitation] = useState<CitationSlideSource | null>(citation);
  const [currentPage, setCurrentPage] = useState(1);
  const [totalPages, setTotalPages] = useState<number | null>(null);
  const [zoom, setZoom] = useState(1);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [aspect, setAspect] = useState(0.707);
  const [highlights, setHighlights] = useState<HighlightRect[]>([]);
  const [isScanned, setIsScanned] = useState(false);

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const scrollContainerRef = useRef<HTMLDivElement | null>(null);
  const firstHighlightRef = useRef<HTMLDivElement | null>(null);
  const touchStartRef = useRef<{ x: number; y: number } | null>(null);

  // Preserve citation metadata briefly during right-to-left exit animation.
  useEffect(() => {
    if (citation && citation.document_id && citation.page_number) {
      setDisplayCitation(citation);
      setCurrentPage(Math.max(1, citation.page_number));
      setTotalPages(citation.page_count ?? null);
      setZoom(1);
      setError(null);
    } else {
      const t = setTimeout(() => setDisplayCitation(null), 300);
      return () => clearTimeout(t);
    }
  }, [citation]);

  const docId = displayCitation?.document_id || null;
  const initialCitedPage = displayCitation?.page_number || null;
  const excerpt = displayCitation?.citation_excerpt || null;

  useEffect(() => {
    if (!isOpen || !docId) return;
    let cancelled = false;
    let loadingTask: pdfjsLib.PDFDocumentLoadingTask | null = null;
    let renderTask: pdfjsLib.RenderTask | null = null;
    let loadedDoc: pdfjsLib.PDFDocumentProxy | null = null;

    async function loadAndRender() {
      setLoading(true);
      setError(null);
      setHighlights([]);
      setIsScanned(false);

      try {
        const { bytes, totalPages: headerTotal } = await api.fetchResourcePagePdf(
          docId!,
          currentPage
        );
        if (cancelled) return;
        if (headerTotal) setTotalPages(headerTotal);

        loadingTask = pdfjsLib.getDocument({
          data: bytes,
          cMapUrl: "/cmaps/",
          cMapPacked: true,
        });
        loadedDoc = await loadingTask.promise;
        if (cancelled) {
          loadedDoc.destroy();
          return;
        }

        const page = await loadedDoc.getPage(1);
        if (cancelled) return;

        const baseVp = page.getViewport({ scale: 1.0 });
        setAspect(baseVp.width / baseVp.height || 0.707);

        const containerW = scrollContainerRef.current?.clientWidth || 360;
        const cssWidth = Math.max(260, (containerW - 24) * zoom);
        const dpr = Math.min(2, typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1);
        const renderScale = (cssWidth / baseVp.width) * dpr;
        const viewport = page.getViewport({ scale: renderScale });

        const canvas = canvasRef.current;
        if (!canvas) return;
        canvas.width = Math.floor(viewport.width);
        canvas.height = Math.floor(viewport.height);
        const ctx = canvas.getContext("2d", { alpha: false });
        if (!ctx) return;

        renderTask = page.render({ canvasContext: ctx, viewport });
        await renderTask.promise;
        if (cancelled) return;

        if (excerpt && currentPage === initialCitedPage) {
          const cssVp = page.getViewport({ scale: cssWidth / baseVp.width });
          const res = await findExcerptHighlightRects(page, cssVp, excerpt);
          if (!cancelled) {
            setHighlights(res.rects);
            setIsScanned(res.isScanned);
          }
        }
      } catch (err: any) {
        if (err?.name !== "RenderingCancelledException" && !cancelled) {
          setError(err?.message || "Failed to load cited page.");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    loadAndRender();

    return () => {
      cancelled = true;
      if (renderTask) {
        try {
          renderTask.cancel();
        } catch {}
      }
      if (loadedDoc) {
        try {
          loadedDoc.destroy();
        } catch {}
      } else if (loadingTask) {
        try {
          loadingTask.destroy();
        } catch {}
      }
    };
  }, [isOpen, docId, currentPage, zoom, excerpt, initialCitedPage]);

  useEffect(() => {
    if (highlights.length > 0 && firstHighlightRef.current) {
      const t = setTimeout(() => {
        firstHighlightRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
      }, 120);
      return () => clearTimeout(t);
    }
  }, [highlights]);

  const handleTouchStart = (e: React.TouchEvent) => {
    const touch = e.touches[0];
    if (touch) {
      touchStartRef.current = { x: touch.clientX, y: touch.clientY };
    }
  };

  const handleTouchEnd = (e: React.TouchEvent) => {
    const start = touchStartRef.current;
    touchStartRef.current = null;
    if (!start || zoom > 1.01) return;
    const touch = e.changedTouches[0];
    if (!touch) return;
    const dx = touch.clientX - start.x;
    const dy = touch.clientY - start.y;
    if (dx > 60 && Math.abs(dx) > Math.abs(dy) * 1.5) {
      onClose();
    }
  };

  const canPrev = currentPage > 1;
  const canNext = totalPages ? currentPage < totalPages : true;

  return (
    <div
      className={`absolute inset-0 z-20 flex flex-col bg-surface transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] ${
        isOpen ? "translate-x-0" : "translate-x-full pointer-events-none"
      }`}
      aria-hidden={!isOpen}
      onTouchStart={handleTouchStart}
      onTouchEnd={handleTouchEnd}
    >
      {/* Top Bar */}
      <div className="shrink-0 flex items-center justify-between gap-2 px-3 py-2 border-b border-hairline bg-canvas-soft/40">
        <button
          type="button"
          onClick={onClose}
          className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs font-medium text-ink-secondary hover:text-ink hover:bg-canvas-soft cursor-pointer shrink-0"
          aria-label="Back to chat"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          <span>Back</span>
        </button>

        <div className="min-w-0 flex-1 text-center">
          <p className="text-[11px] font-semibold text-ink truncate">
            {displayCitation?.title || "Document"}
          </p>
          <p className="text-[10px] font-mono text-ink-muted tabular-nums">
            p. {currentPage}
            {totalPages ? ` / ${totalPages}` : ""}
          </p>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          <button
            type="button"
            onClick={() => setZoom((z) => Math.max(1, +(z - 0.25).toFixed(2)))}
            className="p-1 rounded hover:bg-canvas-soft text-ink-muted hover:text-ink cursor-pointer"
            aria-label="Zoom out"
          >
            <ZoomOut className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setZoom((z) => Math.min(2, +(z + 0.25).toFixed(2)))}
            className="p-1 rounded hover:bg-canvas-soft text-ink-muted hover:text-ink cursor-pointer"
            aria-label="Zoom in"
          >
            <ZoomIn className="h-3.5 w-3.5" />
          </button>
          {canOpenFullResources && docId && (
            <button
              type="button"
              onClick={() =>
                onOpenFullReader(
                  `/student/resources?doc=${encodeURIComponent(docId)}&page=${currentPage}`
                )
              }
              className="p-1 rounded hover:bg-canvas-soft text-primary cursor-pointer"
              title="Open full book in Study Resources"
              aria-label="Open full book"
            >
              <ExternalLink className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Vertical PDF Canvas Viewport */}
      <div
        ref={scrollContainerRef}
        className="flex-1 min-h-0 overflow-y-auto overflow-x-auto overscroll-contain bg-canvas-soft/40 p-3"
      >
        {isScanned && currentPage === initialCitedPage && !loading && !error && (
          <div className="mb-2 px-2.5 py-1 rounded-md bg-surface border border-hairline text-[10px] text-ink-muted text-center">
            Scanned PDF — text highlight unavailable
          </div>
        )}

        {error ? (
          <div className="h-full flex flex-col items-center justify-center text-center p-4 gap-2">
            <AlertCircle className="h-5 w-5 text-red-500" />
            <p className="text-xs font-medium text-ink">Could not open page</p>
            <p className="text-[11px] text-ink-muted">{error}</p>
          </div>
        ) : (
          <div
            className="relative mx-auto bg-white shadow-sm border border-hairline rounded-sm overflow-hidden"
            style={{
              width: `${Math.round(zoom * 100)}%`,
              aspectRatio: `${aspect}`,
            }}
          >
            {loading && (
              <div className="absolute inset-0 z-10 flex flex-col items-center justify-center bg-canvas-soft/70 gap-1.5 text-[11px] text-ink-muted">
                <Loader2 className="h-5 w-5 animate-spin text-primary" />
                <span>Loading page {currentPage}...</span>
              </div>
            )}
            <canvas ref={canvasRef} className="w-full h-full block select-none" />
            {highlights.map((r, idx) => (
              <div
                key={idx}
                ref={idx === 0 ? firstHighlightRef : undefined}
                className="absolute pointer-events-none bg-amber-300/45 ring-1 ring-amber-400/70 rounded-[2px]"
                style={{
                  left: `${r.left}%`,
                  top: `${r.top}%`,
                  width: `${r.width}%`,
                  height: `${r.height}%`,
                }}
              />
            ))}
          </div>
        )}
      </div>

      {/* Footer Pagination */}
      <div className="shrink-0 flex items-center justify-between gap-2 px-3 py-2 border-t border-hairline bg-surface">
        <button
          type="button"
          disabled={!canPrev || loading}
          onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
          className="notion-btn-utility min-h-0 h-7 px-2.5 text-[11px] disabled:opacity-40"
        >
          <ChevronLeft className="h-3.5 w-3.5" />
          <span>Prev</span>
        </button>

        <span className="text-[10px] font-mono text-ink-muted tabular-nums">
          Page {currentPage}
          {totalPages ? ` of ${totalPages}` : ""}
        </span>

        <button
          type="button"
          disabled={!canNext || loading}
          onClick={() => setCurrentPage((p) => p + 1)}
          className="notion-btn-utility min-h-0 h-7 px-2.5 text-[11px] disabled:opacity-40"
        >
          <span>Next</span>
          <ChevronRight className="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  );
}
