"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Camera,
  Check,
  ChevronLeft,
  ChevronRight,
  Loader2,
  Maximize2,
  Plus,
  RotateCcw,
  RotateCw,
  Trash2,
} from "lucide-react";
import type { CropRect } from "@/components/ui/ImageCropRotateModal";

export interface SafeCameraShot {
  id: number;
  file: File;
  thumbDataUrl: string;
}

interface DecodedSource {
  source: CanvasImageSource;
  width: number;
  height: number;
  close?: () => void;
}

type DragMode = "move" | "nw" | "ne" | "sw" | "se" | "n" | "s" | "w" | "e" | null;

const MAX_OUTPUT_DIMENSION = 1800;
const PREVIEW_MAX_DIM = 900;
const THUMB_MAX_DIM = 112;
const THUMB_JPEG_QUALITY = 0.55;
const MIN_CROP = 0.08;
const FULL_CROP: CropRect = { x: 0, y: 0, w: 1, h: 1 };

interface SafeCameraCropViewProps {
  shots: SafeCameraShot[];
  initialIndex?: number;
  slotsLeft: number;
  onUpdateShot: (shotId: number, file: File, thumbDataUrl: string) => void;
  onDeleteShot: (shotId: number) => void;
  onBackToCamera: () => void;
  onDone: () => void;
}

function isFullCrop(c: CropRect): boolean {
  return c.x <= 0.005 && c.y <= 0.005 && c.w >= 0.99 && c.h >= 0.99;
}

/**
 * WhatsApp-style multi-photo crop/rotate/delete editor rendered directly inside
 * the Safe Camera 75dvh bottom drawer (zero nested modal, zero live camera overlap).
 *
 * Performance & low-RAM invariants:
 * - Decodes ONLY the active shot, bounded immediately to 1800px (raw bitmap closed).
 * - Crop dragging mutates DOM refs directly inside rAF (0 React re-renders per pixel).
 * - Commits crop/rotate onto a single canvas only when switching photos or tapping Done.
 */
export function SafeCameraCropView({
  shots,
  initialIndex = 0,
  slotsLeft,
  onUpdateShot,
  onDeleteShot,
  onBackToCamera,
  onDone,
}: SafeCameraCropViewProps) {
  const [activeIndex, setActiveIndex] = useState(() =>
    Math.max(0, Math.min(shots.length - 1, initialIndex))
  );
  const [imgEl, setImgEl] = useState<DecodedSource | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [rotation, setRotation] = useState(0);
  const [spinOffset, setSpinOffset] = useState(0);
  const [isAnimatingSpin, setIsAnimatingSpin] = useState(false);
  const [crop, setCrop] = useState<CropRect>(FULL_CROP);
  const [isDirty, setIsDirty] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [justSaved, setJustSaved] = useState(false);
  const savedBadgeTimerRef = useRef<number | null>(null);
  const mountedRef = useRef(true);
  const rotationRef = useRef(0);
  rotationRef.current = rotation;
  const activeShotRef = useRef<SafeCameraShot | null>(null);

  const previewCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const overlayRef = useRef<HTMLDivElement | null>(null);
  const cropBoxRef = useRef<HTMLDivElement | null>(null);
  const scrimTopRef = useRef<HTMLDivElement | null>(null);
  const scrimBottomRef = useRef<HTMLDivElement | null>(null);
  const scrimLeftRef = useRef<HTMLDivElement | null>(null);
  const scrimRightRef = useRef<HTMLDivElement | null>(null);
  const gridLinesRef = useRef<HTMLDivElement | null>(null);
  const cropRef = useRef<CropRect>(FULL_CROP);
  const rafIdRef = useRef<number | null>(null);
  const dragRef = useRef<{
    mode: DragMode;
    startX: number;
    startY: number;
    rectWidth: number;
    rectHeight: number;
    startCrop: CropRect;
  } | null>(null);

  // Keep activeIndex in bounds when shots are deleted
  const safeIndex = Math.max(0, Math.min(shots.length - 1, activeIndex));
  const activeShot = shots[safeIndex] ?? null;
  activeShotRef.current = activeShot;

  useEffect(() => {
    if (safeIndex !== activeIndex) {
      setActiveIndex(safeIndex);
    }
  }, [activeIndex, safeIndex]);

  const applyCropToDom = useCallback((c: CropRect) => {
    const leftPct = `${c.x * 100}%`;
    const topPct = `${c.y * 100}%`;
    const widthPct = `${c.w * 100}%`;
    const heightPct = `${c.h * 100}%`;
    const bottomPct = `${(c.y + c.h) * 100}%`;
    const rightPct = `${(c.x + c.w) * 100}%`;

    if (cropBoxRef.current) {
      const s = cropBoxRef.current.style;
      s.left = leftPct;
      s.top = topPct;
      s.width = widthPct;
      s.height = heightPct;
    }
    if (scrimTopRef.current) scrimTopRef.current.style.height = topPct;
    if (scrimBottomRef.current) scrimBottomRef.current.style.top = bottomPct;
    if (scrimLeftRef.current) {
      const s = scrimLeftRef.current.style;
      s.top = topPct;
      s.height = heightPct;
      s.width = leftPct;
    }
    if (scrimRightRef.current) {
      const s = scrimRightRef.current.style;
      s.top = topPct;
      s.height = heightPct;
      s.left = rightPct;
    }
  }, []);

  // Decode ONLY the active shot when switching IDs (never re-decode/reset on in-place save),
  // bounded immediately to MAX_OUTPUT_DIMENSION.
  useEffect(() => {
    const shot = activeShotRef.current;
    if (!shot) {
      setImgEl(null);
      return;
    }

    setLoadError(null);
    setRotation(0);
    rotationRef.current = 0;
    setSpinOffset(0);
    setIsAnimatingSpin(false);
    setIsDirty(false);
    setJustSaved(false);
    cropRef.current = { ...FULL_CROP };
    setCrop({ ...FULL_CROP });
    requestAnimationFrame(() => applyCropToDom(FULL_CROP));

    let cancelled = false;
    let activeDecoded: DecodedSource | null = null;
    let objectUrl: string | null = null;

    const boundBitmap = (raw: ImageBitmap): DecodedSource => {
      const rw = raw.width;
      const rh = raw.height;
      const maxDim = Math.max(rw, rh);
      if (maxDim <= MAX_OUTPUT_DIMENSION) {
        return { source: raw, width: rw, height: rh, close: () => raw.close() };
      }
      const scale = MAX_OUTPUT_DIMENSION / maxDim;
      const bw = Math.max(1, Math.round(rw * scale));
      const bh = Math.max(1, Math.round(rh * scale));
      const c = document.createElement("canvas");
      c.width = bw;
      c.height = bh;
      const ctx = c.getContext("2d");
      if (!ctx) {
        return { source: raw, width: rw, height: rh, close: () => raw.close() };
      }
      ctx.imageSmoothingEnabled = true;
      ctx.imageSmoothingQuality = "medium";
      ctx.drawImage(raw, 0, 0, bw, bh);
      raw.close();
      return {
        source: c,
        width: bw,
        height: bh,
        close: () => {
          c.width = 0;
          c.height = 0;
        },
      };
    };

    const loadViaImgTag = () => {
      objectUrl = URL.createObjectURL(shot.file);
      const img = new Image();
      img.onload = () => {
        if (cancelled) return;
        const decoded: DecodedSource = {
          source: img,
          width: img.naturalWidth || img.width,
          height: img.naturalHeight || img.height,
        };
        activeDecoded = decoded;
        setImgEl(decoded);
      };
      img.onerror = () => {
        if (!cancelled) setLoadError("Could not load photo for cropping.");
      };
      img.src = objectUrl;
    };

    if (typeof createImageBitmap === "function") {
      createImageBitmap(shot.file, { imageOrientation: "from-image" })
        .then((bmp) => {
          if (cancelled) {
            bmp.close();
            return;
          }
          const decoded = boundBitmap(bmp);
          activeDecoded = decoded;
          setImgEl(decoded);
        })
        .catch(() => {
          if (!cancelled) loadViaImgTag();
        });
    } else {
      loadViaImgTag();
    }

    return () => {
      cancelled = true;
      if (activeDecoded?.close) {
        try {
          activeDecoded.close();
        } catch {}
      }
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl);
      }
    };
  }, [activeShot?.id, applyCropToDom]);

  // Draw rotated preview to bounded canvas
  const drawPreview = useCallback(() => {
    const canvas = previewCanvasRef.current;
    if (!canvas || !imgEl) return;

    const naturalW = imgEl.width;
    const naturalH = imgEl.height;
    const swapped = rotation === 90 || rotation === 270;
    const rotW = swapped ? naturalH : naturalW;
    const rotH = swapped ? naturalW : naturalH;

    const scale = Math.min(1, PREVIEW_MAX_DIM / Math.max(rotW, rotH));
    canvas.width = Math.max(1, Math.round(rotW * scale));
    canvas.height = Math.max(1, Math.round(rotH * scale));

    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.save();
    ctx.translate(canvas.width / 2, canvas.height / 2);
    ctx.rotate((rotation * Math.PI) / 180);
    ctx.drawImage(
      imgEl.source,
      (-naturalW * scale) / 2,
      (-naturalH * scale) / 2,
      naturalW * scale,
      naturalH * scale
    );
    ctx.restore();
  }, [imgEl, rotation]);

  useEffect(() => {
    if (imgEl) {
      requestAnimationFrame(() => {
        drawPreview();
        applyCropToDom(cropRef.current);
      });
    }
  }, [imgEl, rotation, drawPreview, applyCropToDom]);

  useEffect(() => {
    mountedRef.current = true;
    const canvas = previewCanvasRef.current;
    return () => {
      mountedRef.current = false;
      if (rafIdRef.current !== null) cancelAnimationFrame(rafIdRef.current);
      if (savedBadgeTimerRef.current !== null) {
        window.clearTimeout(savedBadgeTimerRef.current);
      }
      if (canvas) {
        canvas.width = 0;
        canvas.height = 0;
      }
    };
  }, []);

  // Commit pending crop/rotation edits onto the active shot using a single bounded canvas.
  // When `refreshPreview` is true (explicit Save tap), also replaces `imgEl` with the baked
  // image and resets the crop box to full so the user sees the cropped photo immediately.
  const commitActiveEdits = useCallback(
    async (refreshPreview = false): Promise<boolean> => {
      const shot = activeShotRef.current;
      if (!shot || !imgEl) return true;
      const curCrop = cropRef.current;
      const curRot = rotationRef.current;
      const hasEdits = isDirty || curRot !== 0 || !isFullCrop(curCrop);
      if (!hasEdits) return true;

      setIsSaving(true);
      const outCanvas = document.createElement("canvas");
      const thumbCanvas = document.createElement("canvas");
      try {
        const naturalW = imgEl.width;
        const naturalH = imgEl.height;
        const swapped = curRot === 90 || curRot === 270;
        const rotW = swapped ? naturalH : naturalW;
        const rotH = swapped ? naturalW : naturalH;

        const scale = Math.min(1, MAX_OUTPUT_DIMENSION / Math.max(rotW, rotH));
        const fullW = Math.max(1, Math.round(rotW * scale));
        const fullH = Math.max(1, Math.round(rotH * scale));

        const sx = Math.max(0, Math.round(curCrop.x * fullW));
        const sy = Math.max(0, Math.round(curCrop.y * fullH));
        const sw = Math.max(1, Math.min(fullW - sx, Math.round(curCrop.w * fullW)));
        const sh = Math.max(1, Math.min(fullH - sy, Math.round(curCrop.h * fullH)));

        outCanvas.width = sw;
        outCanvas.height = sh;
        const octx = outCanvas.getContext("2d");
        if (!octx) return false;

        octx.fillStyle = "#ffffff";
        octx.fillRect(0, 0, sw, sh);
        octx.save();
        octx.translate(fullW / 2 - sx, fullH / 2 - sy);
        octx.rotate((curRot * Math.PI) / 180);
        octx.drawImage(
          imgEl.source,
          (-naturalW * scale) / 2,
          (-naturalH * scale) / 2,
          naturalW * scale,
          naturalH * scale
        );
        octx.restore();

        // Tiny thumbnail data URL (~2–3 KB) for filmstrip & camera stack
        const tScale = Math.min(1, THUMB_MAX_DIM / Math.max(sw, sh));
        thumbCanvas.width = Math.max(1, Math.round(sw * tScale));
        thumbCanvas.height = Math.max(1, Math.round(sh * tScale));
        let nextThumb = shot.thumbDataUrl;
        const tctx = thumbCanvas.getContext("2d");
        if (tctx) {
          tctx.drawImage(outCanvas, 0, 0, thumbCanvas.width, thumbCanvas.height);
          nextThumb = thumbCanvas.toDataURL("image/jpeg", THUMB_JPEG_QUALITY);
        }

        const blob = await new Promise<Blob | null>((resolve) =>
          outCanvas.toBlob((b) => resolve(b), "image/jpeg", 0.85)
        );
        if (!blob || blob.size === 0 || !mountedRef.current) return false;

        const nextFile = new File([blob], shot.file.name, {
          type: "image/jpeg",
        });
        onUpdateShot(shot.id, nextFile, nextThumb);
        setIsDirty(false);

        if (refreshPreview && typeof createImageBitmap === "function") {
          try {
            const newBmp = await createImageBitmap(blob);
            if (!mountedRef.current) {
              newBmp.close();
              return true;
            }
            if (imgEl.close) {
              try {
                imgEl.close();
              } catch {}
            }
            setRotation(0);
            rotationRef.current = 0;
            cropRef.current = { ...FULL_CROP };
            setCrop({ ...FULL_CROP });
            setImgEl({
              source: newBmp,
              width: newBmp.width,
              height: newBmp.height,
              close: () => newBmp.close(),
            });
            requestAnimationFrame(() => applyCropToDom(FULL_CROP));
          } catch {
            // Fallback: edit is still safely persisted in shots[]
          }
          if (mountedRef.current) {
            setJustSaved(true);
            if (savedBadgeTimerRef.current !== null) {
              window.clearTimeout(savedBadgeTimerRef.current);
            }
            savedBadgeTimerRef.current = window.setTimeout(() => {
              savedBadgeTimerRef.current = null;
              if (mountedRef.current) setJustSaved(false);
            }, 1200);
          }
        }

        return true;
      } finally {
        outCanvas.width = 0;
        outCanvas.height = 0;
        thumbCanvas.width = 0;
        thumbCanvas.height = 0;
        if (mountedRef.current) {
          setIsSaving(false);
        }
      }
    },
    [imgEl, isDirty, onUpdateShot, applyCropToDom]
  );

  const switchToIndex = useCallback(
    async (nextIdx: number) => {
      if (nextIdx === safeIndex || nextIdx < 0 || nextIdx >= shots.length || isSaving) {
        return;
      }
      await commitActiveEdits();
      setActiveIndex(nextIdx);
    },
    [safeIndex, shots.length, isSaving, commitActiveEdits]
  );

  const handleBack = useCallback(async () => {
    if (isSaving) return;
    await commitActiveEdits();
    onBackToCamera();
  }, [isSaving, commitActiveEdits, onBackToCamera]);

  const handleDoneClick = useCallback(async () => {
    if (isSaving) return;
    await commitActiveEdits();
    onDone();
  }, [isSaving, commitActiveEdits, onDone]);

  const handleRotate = (delta: number) => {
    if (!imgEl || isSaving) return;
    // Lightweight GPU-composited spin animation matching ImageCropRotateModal
    setIsAnimatingSpin(false);
    setSpinOffset(-delta);
    setRotation((prev) => {
      const next = (prev + delta + 360) % 360;
      rotationRef.current = next;
      return next;
    });
    cropRef.current = { ...FULL_CROP };
    setCrop({ ...FULL_CROP });
    requestAnimationFrame(() => {
      applyCropToDom(FULL_CROP);
      requestAnimationFrame(() => {
        setIsAnimatingSpin(true);
        setSpinOffset(0);
      });
    });
    setIsDirty(true);
    setJustSaved(false);
  };

  const handleResetCrop = () => {
    cropRef.current = { ...FULL_CROP };
    setCrop({ ...FULL_CROP });
    applyCropToDom(FULL_CROP);
    if (rotation === 0) setIsDirty(false);
  };

  const startDrag = (mode: DragMode, e: React.PointerEvent) => {
    e.preventDefault();
    e.stopPropagation();
    const box = overlayRef.current;
    if (!box) return;
    const rect = box.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;

    (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
    if (gridLinesRef.current) gridLinesRef.current.style.opacity = "1";
    dragRef.current = {
      mode,
      startX: e.clientX,
      startY: e.clientY,
      rectWidth: rect.width,
      rectHeight: rect.height,
      startCrop: { ...cropRef.current },
    };
  };

  const handlePointerMove = (e: React.PointerEvent) => {
    const drag = dragRef.current;
    if (!drag) return;
    const dx = (e.clientX - drag.startX) / drag.rectWidth;
    const dy = (e.clientY - drag.startY) / drag.rectHeight;
    const s = drag.startCrop;
    let next: CropRect;

    if (drag.mode === "move") {
      next = {
        x: Math.max(0, Math.min(1 - s.w, s.x + dx)),
        y: Math.max(0, Math.min(1 - s.h, s.y + dy)),
        w: s.w,
        h: s.h,
      };
    } else {
      let x1 = s.x;
      let y1 = s.y;
      let x2 = s.x + s.w;
      let y2 = s.y + s.h;

      if (drag.mode === "nw") {
        x1 = Math.max(0, Math.min(x2 - MIN_CROP, s.x + dx));
        y1 = Math.max(0, Math.min(y2 - MIN_CROP, s.y + dy));
      } else if (drag.mode === "ne") {
        x2 = Math.min(1, Math.max(x1 + MIN_CROP, s.x + s.w + dx));
        y1 = Math.max(0, Math.min(y2 - MIN_CROP, s.y + dy));
      } else if (drag.mode === "sw") {
        x1 = Math.max(0, Math.min(x2 - MIN_CROP, s.x + dx));
        y2 = Math.min(1, Math.max(y1 + MIN_CROP, s.y + s.h + dy));
      } else if (drag.mode === "se") {
        x2 = Math.min(1, Math.max(x1 + MIN_CROP, s.x + s.w + dx));
        y2 = Math.min(1, Math.max(y1 + MIN_CROP, s.y + s.h + dy));
      } else if (drag.mode === "n") {
        y1 = Math.max(0, Math.min(y2 - MIN_CROP, s.y + dy));
      } else if (drag.mode === "s") {
        y2 = Math.min(1, Math.max(y1 + MIN_CROP, s.y + s.h + dy));
      } else if (drag.mode === "w") {
        x1 = Math.max(0, Math.min(x2 - MIN_CROP, s.x + dx));
      } else if (drag.mode === "e") {
        x2 = Math.min(1, Math.max(x1 + MIN_CROP, s.x + s.w + dx));
      }
      next = { x: x1, y: y1, w: x2 - x1, h: y2 - y1 };
    }

    cropRef.current = next;
    if (rafIdRef.current === null) {
      rafIdRef.current = requestAnimationFrame(() => {
        rafIdRef.current = null;
        applyCropToDom(cropRef.current);
      });
    }
  };

  const endDrag = useCallback(() => {
    if (!dragRef.current) return;
    dragRef.current = null;
    if (rafIdRef.current !== null) {
      cancelAnimationFrame(rafIdRef.current);
      rafIdRef.current = null;
    }
    applyCropToDom(cropRef.current);
    if (gridLinesRef.current) gridLinesRef.current.style.opacity = "0.5";
    setCrop({ ...cropRef.current });
    if (!isFullCrop(cropRef.current) || rotationRef.current !== 0) {
      setIsDirty(true);
    }
  }, [applyCropToDom]);

  // Safety net: always release crop drag even if mobile browser drops pointer capture
  useEffect(() => {
    const handleGlobalUp = () => endDrag();
    window.addEventListener("pointerup", handleGlobalUp);
    window.addEventListener("pointercancel", handleGlobalUp);
    return () => {
      window.removeEventListener("pointerup", handleGlobalUp);
      window.removeEventListener("pointercancel", handleGlobalUp);
    };
  }, [endDrag]);

  if (!activeShot) return null;

  return (
    <div
      className="flex flex-col h-full w-full bg-zinc-950 text-white select-none"
      data-testid="safe-cam-crop-view"
    >
      {/* Top Toolbar */}
      <div className="shrink-0 px-3 pt-2.5 pb-2 flex items-center justify-between gap-2 border-b border-white/10 bg-zinc-950">
        <button
          type="button"
          onClick={handleBack}
          disabled={isSaving}
          aria-label="Back to camera"
          className="inline-flex items-center gap-1.5 h-8 px-2.5 rounded-full bg-white/10 hover:bg-white/20 text-xs font-medium text-white cursor-pointer transition-colors disabled:opacity-40"
        >
          <Camera className="h-3.5 w-3.5" />
          <span>Camera</span>
        </button>

        <span
          className="text-xs font-semibold text-zinc-200 tabular-nums"
          data-testid="safe-cam-crop-counter"
        >
          {safeIndex + 1} / {shots.length}
        </span>

        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => handleRotate(-90)}
            disabled={!imgEl || isSaving}
            aria-label="Rotate left"
            className="h-8 w-8 rounded-full bg-white/10 hover:bg-white/20 flex items-center justify-center cursor-pointer disabled:opacity-40"
          >
            <RotateCcw className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => handleRotate(90)}
            disabled={!imgEl || isSaving}
            aria-label="Rotate right"
            className="h-8 w-8 rounded-full bg-white/10 hover:bg-white/20 flex items-center justify-center cursor-pointer disabled:opacity-40"
          >
            <RotateCw className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => onDeleteShot(activeShot.id)}
            disabled={isSaving}
            aria-label="Delete photo"
            className="h-8 w-8 rounded-full bg-red-500/15 hover:bg-red-500/30 text-red-300 flex items-center justify-center cursor-pointer disabled:opacity-40"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Main Crop Canvas Area */}
      <div className="relative flex-1 min-h-0 flex items-center justify-center bg-black p-4 overflow-hidden">
        {loadError ? (
          <p className="text-xs text-amber-300 text-center px-4">{loadError}</p>
        ) : !imgEl ? (
          <Loader2 className="h-6 w-6 animate-spin text-white/75" />
        ) : (
          <div
            className="relative inline-flex items-center justify-center max-w-full max-h-full will-change-transform"
            style={{
              transform: `rotate(${spinOffset}deg)`,
              transition: isAnimatingSpin
                ? "transform 220ms cubic-bezier(0.22, 1, 0.36, 1)"
                : "none",
            }}
          >
            <canvas
              ref={previewCanvasRef}
              className="block max-w-full max-h-[calc(75dvh-160px)] w-auto h-auto rounded-sm"
            />

            {/* Interactive 8-handle Crop Overlay */}
            <div
              ref={overlayRef}
              onPointerMove={handlePointerMove}
              onPointerUp={endDrag}
              onPointerCancel={endDrag}
              style={{ touchAction: "none" }}
              className="absolute inset-0"
            >
              {/* Dim scrims */}
              <div
                ref={scrimTopRef}
                className="absolute inset-x-0 top-0 bg-black/55 pointer-events-none"
              />
              <div
                ref={scrimBottomRef}
                className="absolute inset-x-0 bottom-0 bg-black/55 pointer-events-none"
              />
              <div
                ref={scrimLeftRef}
                className="absolute left-0 bg-black/55 pointer-events-none"
              />
              <div
                ref={scrimRightRef}
                className="absolute right-0 bg-black/55 pointer-events-none"
              />

              {/* Crop Box */}
              <div
                ref={cropBoxRef}
                onPointerDown={(e) => startDrag("move", e)}
                className="absolute border-2 border-white shadow-[0_0_0_1px_rgba(0,0,0,0.4)] cursor-move"
              >
                {/* Rule-of-thirds grid */}
                <div
                  ref={gridLinesRef}
                  className="absolute inset-0 pointer-events-none opacity-50 transition-opacity"
                >
                  <div className="absolute inset-y-0 left-1/3 w-px bg-white/60" />
                  <div className="absolute inset-y-0 left-2/3 w-px bg-white/60" />
                  <div className="absolute inset-x-0 top-1/3 h-px bg-white/60" />
                  <div className="absolute inset-x-0 top-2/3 h-px bg-white/60" />
                </div>

                {/* Corner Handles */}
                <button
                  type="button"
                  aria-label="Crop top left"
                  onPointerDown={(e) => startDrag("nw", e)}
                  className="absolute -top-2.5 -left-2.5 h-6 w-6 flex items-start justify-start cursor-nwse-resize"
                >
                  <span className="h-3.5 w-3.5 border-t-[3px] border-l-[3px] border-white rounded-tl-sm" />
                </button>
                <button
                  type="button"
                  aria-label="Crop top right"
                  onPointerDown={(e) => startDrag("ne", e)}
                  className="absolute -top-2.5 -right-2.5 h-6 w-6 flex items-start justify-end cursor-nesw-resize"
                >
                  <span className="h-3.5 w-3.5 border-t-[3px] border-r-[3px] border-white rounded-tr-sm" />
                </button>
                <button
                  type="button"
                  aria-label="Crop bottom left"
                  onPointerDown={(e) => startDrag("sw", e)}
                  className="absolute -bottom-2.5 -left-2.5 h-6 w-6 flex items-end justify-start cursor-nesw-resize"
                >
                  <span className="h-3.5 w-3.5 border-b-[3px] border-l-[3px] border-white rounded-bl-sm" />
                </button>
                <button
                  type="button"
                  aria-label="Crop bottom right"
                  onPointerDown={(e) => startDrag("se", e)}
                  className="absolute -bottom-2.5 -right-2.5 h-6 w-6 flex items-end justify-end cursor-nwse-resize"
                >
                  <span className="h-3.5 w-3.5 border-b-[3px] border-r-[3px] border-white rounded-br-sm" />
                </button>

                {/* Edge Midpoint Handles */}
                <button
                  type="button"
                  aria-label="Crop top edge"
                  onPointerDown={(e) => startDrag("n", e)}
                  className="absolute -top-2 left-1/2 -translate-x-1/2 h-4 w-8 flex items-center justify-center cursor-ns-resize"
                >
                  <span className="h-1 w-5 rounded-full bg-white" />
                </button>
                <button
                  type="button"
                  aria-label="Crop bottom edge"
                  onPointerDown={(e) => startDrag("s", e)}
                  className="absolute -bottom-2 left-1/2 -translate-x-1/2 h-4 w-8 flex items-center justify-center cursor-ns-resize"
                >
                  <span className="h-1 w-5 rounded-full bg-white" />
                </button>
                <button
                  type="button"
                  aria-label="Crop left edge"
                  onPointerDown={(e) => startDrag("w", e)}
                  className="absolute top-1/2 -left-2 -translate-y-1/2 h-8 w-4 flex items-center justify-center cursor-ew-resize"
                >
                  <span className="w-1 h-5 rounded-full bg-white" />
                </button>
                <button
                  type="button"
                  aria-label="Crop right edge"
                  onPointerDown={(e) => startDrag("e", e)}
                  className="absolute top-1/2 -right-2 -translate-y-1/2 h-8 w-4 flex items-center justify-center cursor-ew-resize"
                >
                  <span className="w-1 h-5 rounded-full bg-white" />
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Quick Prev / Next chevrons (separate from crop handles so swipes never conflict) */}
        {shots.length > 1 && safeIndex > 0 && (
          <button
            type="button"
            onClick={() => void switchToIndex(safeIndex - 1)}
            aria-label="Previous photo"
            className="absolute left-2 top-1/2 -translate-y-1/2 h-9 w-9 rounded-full bg-black/55 hover:bg-black/75 border border-white/20 text-white flex items-center justify-center cursor-pointer z-10"
          >
            <ChevronLeft className="h-5 w-5" />
          </button>
        )}
        {shots.length > 1 && safeIndex < shots.length - 1 && (
          <button
            type="button"
            onClick={() => void switchToIndex(safeIndex + 1)}
            aria-label="Next photo"
            className="absolute right-2 top-1/2 -translate-y-1/2 h-9 w-9 rounded-full bg-black/55 hover:bg-black/75 border border-white/20 text-white flex items-center justify-center cursor-pointer z-10"
          >
            <ChevronRight className="h-5 w-5" />
          </button>
        )}

        {/* Floating Reset + Save Crop action pills */}
        {(isDirty || !isFullCrop(crop) || justSaved) && (
          <div className="absolute bottom-2.5 left-1/2 -translate-x-1/2 flex items-center gap-2 z-10">
            {!isFullCrop(crop) && (
              <button
                type="button"
                onClick={handleResetCrop}
                disabled={isSaving}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-black/75 border border-white/25 text-[11px] font-medium text-white cursor-pointer disabled:opacity-40"
              >
                <Maximize2 className="h-3 w-3" />
                <span>Reset</span>
              </button>
            )}
            {(isDirty || rotation !== 0 || !isFullCrop(crop)) && (
              <button
                type="button"
                onClick={() => void commitActiveEdits(true)}
                disabled={isSaving}
                data-testid="safe-cam-crop-save"
                className="inline-flex items-center gap-1 px-3 py-1 rounded-full bg-emerald-500 hover:bg-emerald-400 text-[11px] font-semibold text-white shadow-lg active:scale-95 transition-transform cursor-pointer disabled:opacity-60"
              >
                {isSaving ? (
                  <Loader2 className="h-3 w-3 animate-spin" />
                ) : (
                  <Check className="h-3 w-3" strokeWidth={2.5} />
                )}
                <span>Save Crop</span>
              </button>
            )}
            {justSaved && !isDirty && rotation === 0 && isFullCrop(crop) && (
              <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-emerald-600/90 text-[11px] font-semibold text-white shadow-md">
                <Check className="h-3 w-3" strokeWidth={2.5} />
                <span>Saved</span>
              </span>
            )}
          </div>
        )}
      </div>

      {/* WhatsApp-style Bottom Filmstrip + Done (✓) */}
      <div className="shrink-0 px-3 pt-2.5 pb-[max(0.85rem,env(safe-area-inset-bottom))] bg-zinc-950 border-t border-white/10 flex items-center gap-2.5">
        <div className="flex-1 min-w-0 flex items-center gap-1.5 overflow-x-auto py-0.5">
          {shots.map((s, idx) => {
            const active = idx === safeIndex;
            return (
              <button
                key={s.id}
                type="button"
                onClick={() => void switchToIndex(idx)}
                aria-label={`Select photo ${idx + 1}`}
                aria-pressed={active}
                className={`relative shrink-0 h-12 w-10 rounded-md overflow-hidden border-2 cursor-pointer transition-transform ${
                  active
                    ? "border-emerald-400 scale-105"
                    : "border-white/25 opacity-70 hover:opacity-100"
                }`}
              >
                <img
                  src={s.thumbDataUrl}
                  alt=""
                  className="h-full w-full object-cover"
                />
                <span className="absolute bottom-0 right-0 px-1 text-[9px] font-bold bg-black/65 text-white leading-tight rounded-tl">
                  {idx + 1}
                </span>
              </button>
            );
          })}

          {slotsLeft > 0 && (
            <button
              type="button"
              onClick={handleBack}
              disabled={isSaving}
              aria-label="Add more photos"
              className="shrink-0 h-12 w-10 rounded-md border border-dashed border-white/35 bg-white/5 hover:bg-white/15 flex items-center justify-center text-white/80 cursor-pointer disabled:opacity-40"
            >
              <Plus className="h-4 w-4" />
            </button>
          )}
        </div>

        <button
          type="button"
          onClick={handleDoneClick}
          disabled={isSaving}
          aria-label="Done capturing"
          className="shrink-0 h-11 w-11 rounded-full bg-emerald-500 hover:bg-emerald-400 text-white flex items-center justify-center shadow-lg active:scale-95 transition-transform cursor-pointer disabled:opacity-60"
        >
          {isSaving ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Check className="h-5 w-5" strokeWidth={2.5} />
          )}
        </button>
      </div>
    </div>
  );
}
