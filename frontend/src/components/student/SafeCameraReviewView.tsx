"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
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
 * - Native GPU-composited horizontal scroll-snap carousel (0 React re-renders per drag pixel,
 *   supports fast multi-photo flings with zero glitch or flash).
 * - Stable per-shot object URL cache (never revokes/re-decodes neighbor images while sliding).
 * - Renders decoded <img> only for the 3-photo window (prev | active | next) to stay low-RAM.
 * - Instant thumbnail highlight updated as soon as swipe crosses midpoint.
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
  const [, bumpUrlVersion] = useState(0);
  const urlCacheRef = useRef<Map<number, { file: File; url: string }>>(new Map());

  const carouselRef = useRef<HTMLDivElement | null>(null);
  const trackRef = useRef<HTMLDivElement | null>(null);
  const lastAnimatedIndexRef = useRef<number>(-1);
  const dragRef = useRef<{
    active: boolean;
    pointerId: number;
    horizontal: boolean;
    startX: number;
    startY: number;
    lastX: number;
    lastTs: number;
    velocity: number; // px/ms
    width: number;
    startIndex: number;
    dx: number;
  }>({
    active: false,
    pointerId: -1,
    horizontal: false,
    startX: 0,
    startY: 0,
    lastX: 0,
    lastTs: 0,
    velocity: 0,
    width: 0,
    startIndex: 0,
    dx: 0,
  });

  const filmstripRef = useRef<HTMLDivElement | null>(null);
  const sortableRef = useRef<any>(null);
  const onReorderRef = useRef(onReorderShots);
  onReorderRef.current = onReorderShots;
  const onSelectRef = useRef(onSelectShot);
  onSelectRef.current = onSelectShot;
  const shotsRef = useRef(shots);
  shotsRef.current = shots;

  const foundIndex = shots.findIndex((s) => s.id === activeShotId);
  const safeIndex = foundIndex >= 0 ? foundIndex : Math.max(0, shots.length - 1);
  const activeShot = shots[safeIndex] ?? null;

  // Sync stable per-shot object URL cache (create once per file identity; revoke ONLY on delete/edit/unmount)
  useEffect(() => {
    const cache = urlCacheRef.current;
    const liveIds = new Set(shots.map((s) => s.id));
    let changed = false;

    for (const [id, entry] of Array.from(cache.entries())) {
      if (!liveIds.has(id)) {
        URL.revokeObjectURL(entry.url);
        cache.delete(id);
        changed = true;
      }
    }

    for (const shot of shots) {
      const existing = cache.get(shot.id);
      if (!existing) {
        cache.set(shot.id, { file: shot.file, url: URL.createObjectURL(shot.file) });
        changed = true;
      } else if (existing.file !== shot.file) {
        URL.revokeObjectURL(existing.url);
        cache.set(shot.id, { file: shot.file, url: URL.createObjectURL(shot.file) });
        changed = true;
      }
    }

    if (changed) bumpUrlVersion((v) => v + 1);
  }, [shots]);

  // Revoke all cached URLs on unmount
  useEffect(() => {
    const cache = urlCacheRef.current;
    return () => {
      cache.forEach((entry) => {
        URL.revokeObjectURL(entry.url);
      });
      cache.clear();
    };
  }, []);

  const applyTrackTransform = useCallback((offsetPx: number, durationMs: number) => {
    const track = trackRef.current;
    if (!track) return;
    track.style.transition =
      durationMs > 0
        ? `transform ${durationMs}ms cubic-bezier(0.22, 1, 0.36, 1)`
        : "none";
    track.style.transform = `translate3d(${offsetPx}px, 0, 0)`;
  }, []);

  const goToIndex = useCallback(
    (idx: number, durationMs = 175) => {
      const clamped = Math.max(0, Math.min(shotsRef.current.length - 1, idx));
      const target = shotsRef.current[clamped];
      const w = carouselRef.current?.clientWidth || 0;
      // Record before calling onSelect so the safeIndex effect does NOT kill the active transition
      lastAnimatedIndexRef.current = clamped;
      if (w > 0) {
        applyTrackTransform(-clamped * w, durationMs);
      }
      if (target) {
        onSelectRef.current(target.id);
      }
    },
    [applyTrackTransform]
  );

  // Sync track position ONLY on initial mount, external index change (delete/reorder), or resize.
  // Never overwrite an in-flight goToIndex() slide transition with transition: none!
  useEffect(() => {
    const el = carouselRef.current;
    if (!el || dragRef.current.active) return;

    if (lastAnimatedIndexRef.current !== safeIndex) {
      const w = el.clientWidth;
      if (w > 0) {
        lastAnimatedIndexRef.current = safeIndex;
        applyTrackTransform(-safeIndex * w, 0);
      }
    }

    let lastWidth = el.clientWidth;
    const onResize = () => {
      const w = el.clientWidth;
      if (w > 0 && w !== lastWidth && !dragRef.current.active) {
        lastWidth = w;
        applyTrackTransform(-safeIndex * w, 0);
      }
    };
    if (typeof ResizeObserver === "undefined") {
      window.addEventListener("resize", onResize);
      return () => window.removeEventListener("resize", onResize);
    }
    const ro = new ResizeObserver(onResize);
    ro.observe(el);
    return () => ro.disconnect();
  }, [safeIndex, applyTrackTransform]);

  const scrollToIndex = useCallback(
    (idx: number, allowSmooth = false) => {
      const dist = Math.abs(idx - safeIndex);
      // Adjacent slides glide snappily (170ms); distant filmstrip jumps snap immediately
      const durationMs = allowSmooth && dist === 1 ? 170 : 0;
      goToIndex(idx, durationMs);
    },
    [safeIndex, goToIndex]
  );

  const handleCarouselPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (shotsRef.current.length <= 1) return;
    if (e.pointerType === "mouse" && e.button !== 0) return;
    const w = carouselRef.current?.clientWidth || 0;
    if (w <= 0) return;
    const now = performance.now();
    dragRef.current = {
      active: true,
      pointerId: e.pointerId,
      horizontal: false,
      startX: e.clientX,
      startY: e.clientY,
      lastX: e.clientX,
      lastTs: now,
      velocity: 0,
      width: w,
      startIndex: safeIndex,
      dx: 0,
    };
  };

  const handleCarouselPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag.active || e.pointerId !== drag.pointerId) return;
    const dx = e.clientX - drag.startX;
    const dy = e.clientY - drag.startY;
    if (!drag.horizontal) {
      if (Math.abs(dy) > Math.abs(dx) && Math.abs(dy) > 8) {
        drag.active = false;
        return;
      }
      if (Math.abs(dx) < 5) return;
      drag.horizontal = true;
      try {
        e.currentTarget.setPointerCapture(e.pointerId);
      } catch {
        /* best-effort capture */
      }
    }
    const now = performance.now();
    const dt = Math.max(1, now - drag.lastTs);
    const instantV = (e.clientX - drag.lastX) / dt;
    drag.velocity = drag.velocity * 0.4 + instantV * 0.6;
    drag.lastX = e.clientX;
    drag.lastTs = now;
    drag.dx = dx;

    const maxIdx = shotsRef.current.length - 1;
    const atEdge = (drag.startIndex === 0 && dx > 0) || (drag.startIndex === maxIdx && dx < 0);
    const dampedDx = atEdge ? dx * 0.28 : dx;
    applyTrackTransform(-drag.startIndex * drag.width + dampedDx, 0);
  };

  const handleCarouselPointerEnd = (e: React.PointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag.active || e.pointerId !== drag.pointerId) return;
    drag.active = false;
    if (!drag.horizontal) return;

    const { dx, width, startIndex, velocity } = drag;
    const maxIdx = shotsRef.current.length - 1;
    const absV = Math.abs(velocity);
    let targetIdx = startIndex;

    // Velocity-first flick detection (WhatsApp-style): quick flick switches page even on short drag
    if (velocity < -0.28 || dx < -width * 0.24) {
      targetIdx = Math.min(maxIdx, startIndex + 1);
    } else if (velocity > 0.28 || dx > width * 0.24) {
      targetIdx = Math.max(0, startIndex - 1);
    }

    // Smooth velocity-responsive settle: never flash (<130ms), never sluggish (>260ms)
    const remainingPx = Math.abs(-targetIdx * width - (-startIndex * width + dx));
    const speedPxPerMs = Math.max(1.1, Math.min(2.6, absV * 0.95));
    const durationMs = Math.round(Math.max(130, Math.min(250, remainingPx / speedPxPerMs)));

    drag.horizontal = false;
    drag.dx = 0;
    goToIndex(targetIdx, durationMs);
  };

  // Smooth horizontal drag-and-drop filmstrip reordering (butter-smooth 1:1 clone)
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
        if (
          node.classList.contains("safe-cam-thumb-ghost") ||
          node.classList.contains("safe-cam-thumb-chosen")
        ) {
          node.style.transform = "";
          return;
        }
        const dist = Math.abs(idx - peakIdx);
        const scale = dist === 0 ? 1.06 : dist === 1 ? 1.03 : dist === 2 ? 0.99 : 0.96;
        const liftY = dist === 0 ? -3 : dist === 1 ? -1.5 : 0;
        node.style.transform = `translate3d(0, ${liftY}px, 0) scale(${scale})`;
        node.style.zIndex = String(Math.max(1, 10 - dist));
        const badge = node.querySelector<HTMLElement>(".safe-cam-thumb-num");
        if (badge) badge.textContent = String(idx + 1);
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

  if (!activeShot) return null;

  return (
    <div
      className="flex flex-col h-full w-full bg-surface text-ink select-none overscroll-contain"
      data-testid="safe-cam-review-view"
    >
      {/* Clean WhatsApp-style Top Bar */}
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

      {/* Velocity-following GPU translate3d carousel (zero scroll-snap lag, 1:1 finger tracking) */}
      <div
        ref={carouselRef}
        onPointerDown={handleCarouselPointerDown}
        onPointerMove={handleCarouselPointerMove}
        onPointerUp={handleCarouselPointerEnd}
        onPointerCancel={handleCarouselPointerEnd}
        style={{ touchAction: "pan-y" }}
        className="relative flex-1 min-h-0 bg-canvas-soft dark:bg-zinc-950 overflow-hidden select-none"
      >
        <div
          ref={trackRef}
          className="flex h-full w-full will-change-transform"
        >
          {shots.map((shot, idx) => {
            // Decode only 3-photo window (prev | active | next) to keep low-RAM Android safe;
            // stable cached URL prevents white flashes on swipe.
            const nearActive = Math.abs(idx - safeIndex) <= 1;
            const url = urlCacheRef.current.get(shot.id)?.url;
            return (
              <div
                key={shot.id}
                className="w-full h-full shrink-0 flex items-center justify-center p-3"
              >
                {nearActive && url ? (
                  <img
                    src={url}
                    alt={`Page ${idx + 1}`}
                    draggable={false}
                    decoding="async"
                    className="max-w-full max-h-full w-auto h-auto object-contain rounded-lg shadow-md pointer-events-none"
                  />
                ) : (
                  shot.thumbDataUrl && (
                    <img
                      src={shot.thumbDataUrl}
                      alt=""
                      draggable={false}
                      className="w-full h-full max-w-full max-h-full object-contain rounded-lg opacity-45 pointer-events-none"
                    />
                  )
                )}
              </div>
            );
          })}
        </div>

        {safeIndex > 0 && (
          <button
            type="button"
            onClick={() => scrollToIndex(safeIndex - 1, true)}
            aria-label="Previous photo"
            className="absolute left-2 top-1/2 -translate-y-1/2 h-9 w-9 rounded-full bg-surface/90 hover:bg-surface border border-hairline text-ink shadow-md flex items-center justify-center cursor-pointer z-10"
          >
            <ChevronLeft className="h-5 w-5" />
          </button>
        )}
        {safeIndex < shots.length - 1 && (
          <button
            type="button"
            onClick={() => scrollToIndex(safeIndex + 1, true)}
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
            style={{ touchAction: "pan-x" }}
            className="flex items-end gap-1.5 overflow-x-auto overflow-y-visible pt-2 pb-1 pr-6 scrollbar-none overscroll-x-contain"
          >
            {shots.map((s, idx) => {
              const active = idx === safeIndex;
              return (
                <button
                  key={s.id}
                  data-shot-id={s.id}
                  type="button"
                  onClick={() => scrollToIndex(idx)}
                  aria-label={`Select photo ${idx + 1}`}
                  aria-pressed={active}
                  className={`safe-cam-thumb-item relative shrink-0 h-12 w-10 rounded-md overflow-hidden border-2 cursor-grab active:cursor-grabbing select-none transition-transform duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] will-change-transform ${
                    active
                      ? "border-primary scale-105 shadow-sm"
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
          className="relative z-10 shrink-0 h-11 w-11 rounded-full bg-primary hover:bg-primary-hover text-white flex items-center justify-center shadow-lg active:scale-95 transition-transform cursor-pointer"
        >
          <Check className="h-5 w-5" strokeWidth={2.5} />
        </button>
      </div>
    </div>
  );
}
