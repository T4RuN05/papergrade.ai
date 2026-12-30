"use client";

import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Users } from "lucide-react";

interface ScopedBatchItem {
  id: string;
  name: string;
  academic_year?: string | null;
}

interface ScopedBatchesBadgeProps {
  batchScope?: string | null;
  scopedBatches?: ScopedBatchItem[] | null;
}

const VIEWPORT_PAD = 12;
const GAP = 6;

export function ScopedBatchesBadge({
  batchScope,
  scopedBatches,
}: ScopedBatchesBadgeProps) {
  const [hovered, setHovered] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);

  const triggerRef = useRef<HTMLButtonElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);
  const closeTimerRef = useRef<number | null>(null);

  const isMultiBatch =
    batchScope === "SPECIFIC" &&
    Array.isArray(scopedBatches) &&
    scopedBatches.length > 1;
  const batches = isMultiBatch ? scopedBatches! : [];
  const isOpen = hovered || pinned;

  const clearCloseTimer = useCallback(() => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }, []);

  const scheduleHoverClose = useCallback(() => {
    clearCloseTimer();
    closeTimerRef.current = window.setTimeout(() => {
      closeTimerRef.current = null;
      setHovered(false);
    }, 120);
  }, [clearCloseTimer]);

  useEffect(() => {
    return () => clearCloseTimer();
  }, [clearCloseTimer]);

  const updatePosition = useCallback(() => {
    const trigger = triggerRef.current;
    const pop = popoverRef.current;
    if (!trigger || !pop || typeof window === "undefined") return;

    const tRect = trigger.getBoundingClientRect();
    const pRect = pop.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;

    if (tRect.bottom < 0 || tRect.top > vh) {
      setPinned(false);
      setHovered(false);
      return;
    }

    const maxLeft = Math.max(VIEWPORT_PAD, vw - pRect.width - VIEWPORT_PAD);
    const left = Math.max(VIEWPORT_PAD, Math.min(maxLeft, tRect.left));

    const spaceBelow = vh - tRect.bottom - VIEWPORT_PAD;
    const top =
      spaceBelow >= pRect.height + GAP || tRect.top < pRect.height + GAP + VIEWPORT_PAD
        ? Math.min(vh - pRect.height - VIEWPORT_PAD, tRect.bottom + GAP)
        : Math.max(VIEWPORT_PAD, tRect.top - pRect.height - GAP);

    setPos((prev) =>
      prev && Math.abs(prev.top - top) < 0.5 && Math.abs(prev.left - left) < 0.5
        ? prev
        : { top: Math.round(top), left: Math.round(left) }
    );
  }, []);

  useLayoutEffect(() => {
    if (!isOpen) {
      setPos(null);
      return;
    }
    updatePosition();
    window.addEventListener("resize", updatePosition);
    window.addEventListener("scroll", updatePosition, true);
    return () => {
      window.removeEventListener("resize", updatePosition);
      window.removeEventListener("scroll", updatePosition, true);
    };
  }, [isOpen, updatePosition]);

  useEffect(() => {
    if (!pinned && !hovered) return;

    const handlePointerDown = (e: PointerEvent) => {
      const target = e.target as Node;
      if (
        !triggerRef.current?.contains(target) &&
        !popoverRef.current?.contains(target)
      ) {
        setPinned(false);
        setHovered(false);
      }
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setPinned(false);
        setHovered(false);
      }
    };

    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [pinned, hovered]);

  if (!isMultiBatch) {
    const label =
      batchScope === "SPECIFIC" && scopedBatches && scopedBatches.length === 1
        ? scopedBatches[0].name
        : "Whole Branch";
    return (
      <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-xs bg-canvas-soft border border-hairline text-ink-muted max-w-full">
        <Users className="h-3 w-3 text-ink-secondary shrink-0" />
        <span className="truncate max-w-[200px] sm:max-w-none">{label}</span>
      </span>
    );
  }

  return (
    <div className="inline-flex max-w-full">
      <button
        ref={triggerRef}
        type="button"
        aria-expanded={isOpen}
        aria-haspopup="true"
        onPointerEnter={(e) => {
          if (e.pointerType === "mouse") {
            clearCloseTimer();
            setHovered(true);
          }
        }}
        onPointerLeave={(e) => {
          if (e.pointerType === "mouse") {
            scheduleHoverClose();
          }
        }}
        onClick={(e) => {
          e.stopPropagation();
          setPinned((prev) => !prev);
        }}
        className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-xs bg-canvas-soft border border-hairline text-ink-muted hover:text-ink hover:border-ink-faint transition-colors cursor-pointer max-w-full"
      >
        <Users className="h-3 w-3 text-ink-secondary shrink-0" />
        <span className="truncate max-w-[200px] sm:max-w-none">
          {batches.length} Batches
        </span>
      </button>

      {isOpen &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            ref={popoverRef}
            role="dialog"
            aria-label="Scoped batches"
            onPointerEnter={(e) => {
              if (e.pointerType === "mouse") {
                clearCloseTimer();
                setHovered(true);
              }
            }}
            onPointerLeave={(e) => {
              if (e.pointerType === "mouse") {
                scheduleHoverClose();
              }
            }}
            onClick={(e) => e.stopPropagation()}
            style={{
              top: pos ? `${pos.top}px` : "-9999px",
              left: pos ? `${pos.left}px` : "-9999px",
              visibility: pos ? "visible" : "hidden",
            }}
            className="fixed z-[60] w-max max-w-[min(280px,calc(100vw-1.5rem))] rounded-lg bg-surface border border-hairline shadow-lg p-2.5"
          >
            <div className="text-[10px] font-semibold uppercase tracking-wider text-ink-muted mb-1.5 flex items-center justify-between gap-3">
              <span>Scoped Batches</span>
              <span className="tabular-nums">{batches.length}</span>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {batches.map((batch) => (
                <span
                  key={batch.id}
                  className="inline-flex items-center px-2 py-0.5 rounded-md bg-canvas-soft border border-hairline text-xs font-medium text-ink whitespace-nowrap"
                >
                  {batch.name}
                </span>
              ))}
            </div>
          </div>,
          document.body
        )}
    </div>
  );
}
