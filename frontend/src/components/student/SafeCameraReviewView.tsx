"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  Camera,
  Check,
  ChevronLeft,
  ChevronRight,
  Crop,
  Plus,
  Trash2,
} from "lucide-react";
import type { SafeCameraShot } from "./SafeCameraCropView";

interface SafeCameraReviewViewProps {
  shots: SafeCameraShot[];
  activeShotId: number | null;
  onSelectShot: (shotId: number) => void;
  slotsLeft: number;
  onOpenCrop: (shotId: number) => void;
  onReorderShots: (orderedIds: number[]) => void;
  onDeleteShot: (shotId: number) => void;
  onBackToCamera: () => void;
  onDone: () => void;
}

/**
 * WhatsApp-style Stage 2 Review view inside the Safe Camera 75dvh drawer.
 * - Clean photo viewer with NO crop grid active — zero scroll/swipe friction.
 * - Supports horizontal touch drag/swipe between pages (+ Prev/Next buttons).
 * - Explicit Crop button opens Stage 3 (focused single-image Crop & Rotate).
 * - Curved horizontal SortableJS drag-and-drop filmstrip with smooth easing & right fade.
 */
export function SafeCameraReviewView({
  shots,
  activeShotId,
  onSelectShot,
  slotsLeft,
  onOpenCrop,
  onReorderShots,
  onDeleteShot,
  onBackToCamera,
  onDone,
}: SafeCameraReviewViewProps) {
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [swipeDx, setSwipeDx] = useState(0);
  const [isSwiping, setIsSwiping] = useState(false);

  const swipeStartRef = useRef<{ x: number; y: number; active: boolean } | null>(null);
  const filmstripRef = useRef<HTMLDivElement | null>(null);
  const sortableRef = useRef<any>(null);
  const onReorderRef = useRef(onReorderShots);
  onReorderRef.current = onReorderShots;

  const foundIndex = shots.findIndex((s) => s.id === activeShotId);
  const safeIndex = foundIndex >= 0 ? foundIndex : Math.max(0, shots.length - 1);
  const activeShot = shots[safeIndex] ?? null;

  // Manage single object URL for the currently viewed full photo (revoked on switch/unmount)
  useEffect(() => {
    if (!activeShot) {
      setPreviewUrl(null);
      return;
    }
    const url = URL.createObjectURL(activeShot.file);
    setPreviewUrl(url);
    return () => {
      URL.revokeObjectURL(url);
    };
  }, [activeShot]);

  // Smooth horizontal drag-and-drop filmstrip reordering with subtle dock curve
  useEffect(() => {
    const container = filmstripRef.current;
    if (!container || shots.length <= 1) return;

    const getItems = () =>
      Array.from(
        filmstripRef.current?.querySelectorAll<HTMLElement>(".safe-cam-thumb-item") ?? []
      );

    const clearDockCurve = () => {
      for (const node of getItems()) {
        node.style.transform = "";
        node.style.zIndex = "";
      }
    };

    const applyDockCurve = (peakIdx: number) => {
      const items = getItems();
      items.forEach((node, idx) => {
        if (node.classList.contains("safe-cam-thumb-ghost")) {
          node.style.transform = "";
          return;
        }
        const dist = Math.abs(idx - peakIdx);
        const scale = dist === 0 ? 1.11 : dist === 1 ? 1.06 : dist === 2 ? 0.99 : 0.94;
        const liftY = dist === 0 ? -6 : dist === 1 ? -3 : dist === 2 ? -1 : 0;
        node.style.transform = `translate3d(0, ${liftY}px, 0) scale(${scale})`;
        node.style.zIndex = String(Math.max(1, 10 - dist));
        const badge = node.querySelector<HTMLElement>(".safe-cam-thumb-num");
        if (badge) {
          badge.textContent = String(idx + 1);
        }
      });
    };

    let cancelled = false;
    let curveRaf: number | null = null;
    import("sortablejs").then(({ default: Sortable }) => {
      if (cancelled || !filmstripRef.current) return;
      if (sortableRef.current) {
        sortableRef.current.destroy();
        sortableRef.current = null;
      }
      sortableRef.current = new Sortable(filmstripRef.current, {
        animation: 220,
        easing: "cubic-bezier(0.22, 1, 0.36, 1)",
        delay: 150,
        delayOnTouchOnly: true,
        touchStartThreshold: 4,
        preventOnFilter: false,
        draggable: ".safe-cam-thumb-item",
        ghostClass: "safe-cam-thumb-ghost",
        chosenClass: "safe-cam-thumb-chosen",
        dragClass: "safe-cam-thumb-drag",
        forceFallback: true,
        fallbackClass: "safe-cam-thumb-fallback",
        fallbackOnBody: true,
        swapThreshold: 0.65,
        invertSwap: false,
        onChoose: (evt) => {
          try {
            navigator.vibrate?.(15);
          } catch {}
          if (typeof evt.oldIndex === "number") applyDockCurve(evt.oldIndex);
        },
        onChange: (evt) => {
          if (typeof evt.newIndex !== "number") return;
          if (curveRaf !== null) cancelAnimationFrame(curveRaf);
          const idx = evt.newIndex;
          curveRaf = requestAnimationFrame(() => {
            curveRaf = null;
            applyDockCurve(idx);
          });
        },
        onUnchoose: () => {
          if (curveRaf !== null) {
            cancelAnimationFrame(curveRaf);
            curveRaf = null;
          }
          clearDockCurve();
        },
        onEnd: () => {
          if (curveRaf !== null) {
            cancelAnimationFrame(curveRaf);
            curveRaf = null;
          }
          clearDockCurve();
          const el = filmstripRef.current;
          if (!el) return;
          const orderedIds = Array.from(el.querySelectorAll<HTMLElement>(".safe-cam-thumb-item"))
            .map((node) => Number(node.dataset.shotId))
            .filter((n) => Number.isFinite(n));
          if (orderedIds.length > 0) {
            onReorderRef.current(orderedIds);
          }
        },
      });
    });

    return () => {
      cancelled = true;
      if (curveRaf !== null) cancelAnimationFrame(curveRaf);
      clearDockCurve();
      if (sortableRef.current) {
        sortableRef.current.destroy();
        sortableRef.current = null;
      }
    };
  }, [shots.length]);

  const handleSwipeStart = (e: React.PointerEvent<HTMLDivElement>) => {
    if (shots.length <= 1) return;
    swipeStartRef.current = { x: e.clientX, y: e.clientY, active: true };
    setIsSwiping(true);
  };

  const handleSwipeMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const s = swipeStartRef.current;
    if (!s || !s.active) return;
    const dx = e.clientX - s.x;
    const dy = e.clientY - s.y;
    if (Math.abs(dx) > Math.abs(dy)) {
      // Gentle rubber-band resistance at the first/last page
      const atStart = safeIndex === 0 && dx > 0;
      const atEnd = safeIndex === shots.length - 1 && dx < 0;
      setSwipeDx(atStart || atEnd ? dx * 0.25 : dx);
    }
  };

  const handleSwipeEnd = () => {
    const s = swipeStartRef.current;
    if (!s || !s.active) return;
    swipeStartRef.current = null;
    setIsSwiping(false);

    if (swipeDx < -55 && safeIndex < shots.length - 1) {
      onSelectShot(shots[safeIndex + 1].id);
    } else if (swipeDx > 55 && safeIndex > 0) {
      onSelectShot(shots[safeIndex - 1].id);
    }
    setSwipeDx(0);
  };

  if (!activeShot) return null;

  return (
    <div
      className="flex flex-col h-full w-full bg-surface text-ink select-none"
      data-testid="safe-cam-review-view"
    >
      {/* Clean WhatsApp-style Top Bar: Camera · Counter · Crop · Delete */}
      <div className="shrink-0 px-3 pt-2.5 pb-2 flex items-center justify-between gap-2 border-b border-hairline bg-surface">
        <button
          type="button"
          onClick={onBackToCamera}
          aria-label="Back to camera"
          className="inline-flex items-center gap-1.5 h-8 px-2.5 rounded-full bg-canvas-soft hover:bg-canvas-hover border border-hairline text-xs font-medium text-ink cursor-pointer transition-colors"
        >
          <Camera className="h-3.5 w-3.5" />
          <span>Camera</span>
        </button>

        <span
          className="text-xs font-semibold text-ink tabular-nums"
          data-testid="safe-cam-review-counter"
        >
          {safeIndex + 1} / {shots.length}
        </span>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => onOpenCrop(activeShot.id)}
            aria-label="Crop and rotate page"
            data-testid="safe-cam-open-crop-btn"
            className="inline-flex items-center gap-1 h-8 px-2.5 rounded-full bg-canvas-soft hover:bg-canvas-hover border border-hairline text-xs font-medium text-ink cursor-pointer transition-colors"
          >
            <Crop className="h-3.5 w-3.5" />
            <span>Crop</span>
          </button>
          <button
            type="button"
            onClick={() => onDeleteShot(activeShot.id)}
            aria-label="Delete photo"
            className="h-8 w-8 rounded-full bg-red-500/10 hover:bg-red-500/20 border border-red-500/25 text-red-600 dark:text-red-400 flex items-center justify-center cursor-pointer"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Main Clean Swipeable Photo Viewer (NO crop grid) */}
      <div
        onPointerDown={handleSwipeStart}
        onPointerMove={handleSwipeMove}
        onPointerUp={handleSwipeEnd}
        onPointerCancel={handleSwipeEnd}
        style={{ touchAction: "pan-y" }}
        className="relative flex-1 min-h-0 flex items-center justify-center bg-canvas-soft dark:bg-zinc-950 p-3 overflow-hidden"
      >
        {previewUrl && (
          <img
            src={previewUrl}
            alt={`Page ${safeIndex + 1}`}
            draggable={false}
            style={{
              transform: `translate3d(${swipeDx}px, 0, 0)`,
              transition: isSwiping ? "none" : "transform 220ms cubic-bezier(0.22, 1, 0.36, 1)",
            }}
            className="max-w-full max-h-full w-auto h-auto object-contain rounded-lg shadow-md will-change-transform pointer-events-none"
          />
        )}

        {shots.length > 1 && safeIndex > 0 && (
          <button
            type="button"
            onClick={() => onSelectShot(shots[safeIndex - 1].id)}
            aria-label="Previous photo"
            className="absolute left-2 top-1/2 -translate-y-1/2 h-9 w-9 rounded-full bg-surface/90 hover:bg-surface border border-hairline text-ink shadow-md flex items-center justify-center cursor-pointer z-10"
          >
            <ChevronLeft className="h-5 w-5" />
          </button>
        )}
        {shots.length > 1 && safeIndex < shots.length - 1 && (
          <button
            type="button"
            onClick={() => onSelectShot(shots[safeIndex + 1].id)}
            aria-label="Next photo"
            className="absolute right-2 top-1/2 -translate-y-1/2 h-9 w-9 rounded-full bg-surface/90 hover:bg-surface border border-hairline text-ink shadow-md flex items-center justify-center cursor-pointer z-10"
          >
            <ChevronRight className="h-5 w-5" />
          </button>
        )}
      </div>

      {/* Bottom Curved Drag-and-Drop Filmstrip + Right Fade + Done (✓) */}
      <div className="shrink-0 px-3 pt-2.5 pb-[max(0.85rem,env(safe-area-inset-bottom))] bg-surface border-t border-hairline flex items-center gap-2">
        <div className="relative flex-1 min-w-0">
          <div
            ref={filmstripRef}
            className="flex items-end gap-1.5 overflow-x-auto overflow-y-visible pt-2 pb-1 pr-6 scrollbar-none"
          >
            {shots.map((s, idx) => {
              const active = idx === safeIndex;
              return (
                <button
                  key={s.id}
                  data-shot-id={s.id}
                  type="button"
                  onClick={() => onSelectShot(s.id)}
                  aria-label={`Select photo ${idx + 1}`}
                  aria-pressed={active}
                  className={`safe-cam-thumb-item relative shrink-0 h-12 w-10 rounded-md overflow-hidden border-2 cursor-grab active:cursor-grabbing select-none transition-transform duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] will-change-transform ${
                    active
                      ? "border-emerald-500 scale-105 shadow-sm"
                      : "border-hairline opacity-80 hover:opacity-100"
                  }`}
                >
                  {s.thumbDataUrl && (
                    <img
                      src={s.thumbDataUrl}
                      alt=""
                      draggable={false}
                      className="h-full w-full object-cover pointer-events-none"
                    />
                  )}
                  <span className="safe-cam-thumb-num absolute bottom-0 right-0 px-1 text-[9px] font-bold bg-black/70 text-white leading-tight rounded-tl pointer-events-none tabular-nums">
                    {idx + 1}
                  </span>
                </button>
              );
            })}

            {slotsLeft > 0 && (
              <button
                type="button"
                onClick={onBackToCamera}
                aria-label="Add more photos"
                className="shrink-0 h-12 w-10 rounded-md border border-dashed border-hairline bg-canvas-soft hover:bg-canvas-hover flex items-center justify-center text-ink-muted cursor-pointer"
              >
                <Plus className="h-4 w-4" />
              </button>
            )}
          </div>

          {/* Soft right-edge fade shadow */}
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-y-0 right-0 w-8 bg-gradient-to-l from-surface via-surface/85 to-transparent"
          />
        </div>

        <button
          type="button"
          onClick={onDone}
          aria-label="Done capturing"
          className="relative z-10 shrink-0 h-11 w-11 rounded-full bg-emerald-500 hover:bg-emerald-400 text-white flex items-center justify-center shadow-lg active:scale-95 transition-transform cursor-pointer"
        >
          <Check className="h-5 w-5" strokeWidth={2.5} />
        </button>
      </div>
    </div>
  );
}
