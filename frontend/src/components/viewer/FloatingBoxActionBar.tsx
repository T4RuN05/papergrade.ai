"use client";

import React, { useLayoutEffect, useRef, useState } from "react";
import { Check, RotateCcw, Trash2, X, Loader2 } from "lucide-react";

interface FloatingBoxActionBarProps {
  coords: { x: number; y: number; width: number; height: number };
  isModified: boolean;
  isNearBottom: boolean;
  invScale: number;
  saving: boolean;
  deleting?: boolean;
  canDelete: boolean;
  onSave: () => void;
  onRevert: () => void;
  onDelete?: () => void;
  onExit: (e: React.MouseEvent) => void;
}

export function FloatingBoxActionBar({
  coords,
  isModified,
  isNearBottom,
  invScale,
  saving,
  deleting = false,
  canDelete,
  onSave,
  onRevert,
  onDelete,
  onExit,
}: FloatingBoxActionBarProps) {
  const barRef = useRef<HTMLDivElement>(null);
  const [nudge, setNudge] = useState<{ x: number; y: number }>({ x: 0, y: 0 });

  const hasSpaceBelow = coords.y + coords.height <= 0.86;
  const hasSpaceAbove = coords.y >= 0.14;
  const verticalMode: "below" | "above" | "inside-bottom" =
    !isNearBottom && hasSpaceBelow
      ? "below"
      : hasSpaceAbove
      ? "above"
      : "inside-bottom";

  const centerX = coords.x + coords.width / 2;
  const horizontalAlign: "left" | "right" | "center" =
    centerX < 0.34 ? "left" : centerX > 0.66 ? "right" : "center";

  const offsetY =
    verticalMode === "below"
      ? `${8 * invScale}px`
      : verticalMode === "above"
      ? `-${8 * invScale}px`
      : "0px";

  const positionStyle: React.CSSProperties = {
    ...(verticalMode === "below"
      ? { top: "100%" }
      : verticalMode === "above"
      ? { bottom: "100%" }
      : { bottom: "8px" }),
    ...(horizontalAlign === "left"
      ? { left: 0 }
      : horizontalAlign === "right"
      ? { right: 0 }
      : { left: "50%" }),
    transformOrigin: `${verticalMode === "below" ? "top" : "bottom"} ${horizontalAlign}`,
    transform: `translate(${nudge.x}px, ${nudge.y}px) ${
      horizontalAlign === "center" ? "translateX(-50%) " : ""
    }translateY(${offsetY}) scale(${invScale})`,
  };

  useLayoutEffect(() => {
    const bar = barRef.current;
    if (!bar) return;
    const sheet = bar.closest("[data-sheet-frame]");
    if (!sheet) {
      if (nudge.x !== 0 || nudge.y !== 0) {
        setNudge({ x: 0, y: 0 });
      }
      return;
    }

    const pad = 6;
    const barRect = bar.getBoundingClientRect();
    const sheetRect = sheet.getBoundingClientRect();

    // Un-nudge current rect to calculate exact correction from natural anchor
    const naturalLeft = barRect.left - nudge.x;
    const naturalRight = barRect.right - nudge.x;
    const naturalTop = barRect.top - nudge.y;
    const naturalBottom = barRect.bottom - nudge.y;

    let nx = 0;
    if (naturalLeft < sheetRect.left + pad) {
      nx = sheetRect.left + pad - naturalLeft;
    } else if (naturalRight > sheetRect.right - pad) {
      nx = sheetRect.right - pad - naturalRight;
    }

    let ny = 0;
    if (naturalTop < sheetRect.top + pad) {
      ny = sheetRect.top + pad - naturalTop;
    } else if (naturalBottom > sheetRect.bottom - pad) {
      ny = sheetRect.bottom - pad - naturalBottom;
    }

    const roundedX = Math.round(nx);
    const roundedY = Math.round(ny);
    if (roundedX !== nudge.x || roundedY !== nudge.y) {
      setNudge({ x: roundedX, y: roundedY });
    }
  }, [coords.x, coords.y, coords.width, coords.height, invScale, isModified, canDelete, nudge.x, nudge.y]);

  return (
    <div
      ref={barRef}
      className="absolute flex items-center gap-1.5 bg-surface border border-hairline shadow-notion-modal px-2.5 py-1.5 rounded-lg text-xs z-50 pointer-events-auto select-none whitespace-nowrap"
      style={positionStyle}
      onClick={(e) => e.stopPropagation()}
      onMouseDown={(e) => e.stopPropagation()}
    >
      {isModified ? (
        <>
          <span className="text-[11px] text-ink-muted font-medium">Box adjusted</span>
          <button
            type="button"
            onClick={onSave}
            disabled={saving}
            className="notion-btn-primary min-h-0 h-6 px-2.5 text-[11px] disabled:opacity-50"
          >
            {saving ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <Check className="h-3 w-3" />
            )}
            <span>Save Box</span>
          </button>
          <button
            type="button"
            onClick={onRevert}
            className="notion-btn-utility min-h-0 h-6 px-2 text-[11px] text-ink-secondary"
            title="Revert to original AI position"
          >
            <RotateCcw className="h-3 w-3" />
            <span>Revert</span>
          </button>
        </>
      ) : (
        <span className="text-[11px] text-ink-muted font-medium">
          Drag handles to resize or body to move
        </span>
      )}

      {canDelete && onDelete && (
        <button
          type="button"
          onClick={onDelete}
          disabled={deleting}
          className="notion-btn-danger min-h-0 h-6 px-2 text-[11px] ml-0.5 disabled:opacity-50 disabled:cursor-not-allowed"
          title="Delete this bounding box region"
          aria-busy={deleting}
        >
          {deleting ? (
            <Loader2 className="h-3 w-3 animate-spin" />
          ) : (
            <Trash2 className="h-3 w-3" />
          )}
          <span>{deleting ? "Deleting..." : "Delete"}</span>
        </button>
      )}

      <button
        type="button"
        onClick={onExit}
        className="notion-btn-utility min-h-0 h-6 px-2 text-[11px] text-ink-muted ml-0.5"
        title="Exit edit mode"
      >
        <X className="h-3 w-3" />
        <span>Exit</span>
      </button>
    </div>
  );
}
