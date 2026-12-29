"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { Check, Loader2, Maximize2, RotateCw, X } from "lucide-react";

export interface CropRect {
  x: number; // 0..1
  y: number; // 0..1
  w: number; // 0..1
  h: number; // 0..1
}

export interface CropRotateState {
  rotation: number;
  crop: CropRect;
  dhash?: string;
  /** Small list thumbnail rendered from the cropped/rotated output. */
  thumbnailBlob?: Blob;
}

export interface SafeCameraShot {
  id: number;
  /** Original uncropped camera capture (preserved for non-destructive re-crop/reset). */
  originalFile: File;
  /** Current baked output file (equals originalFile when uncropped & unrotated). */
  file: File;
  /** Lightweight ~112px JPEG data URL for filmstrip & camera stack. */
  thumbDataUrl: string;
  cropRect?: CropRect;
  cropRotation?: number;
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
  shot: SafeCameraShot;
  title?: string;
  onSave: (
    shotId: number,
    file: File,
    thumbDataUrl: string,
    cropRect: CropRect,
    cropRotation: number
  ) => void;
  onCancel: () => void;
}

function isFullCrop(c: CropRect): boolean {
  return c.x <= 0.005 && c.y <= 0.005 && c.w >= 0.99 && c.h >= 0.99;
}

function cropsEqual(a: CropRect, b: CropRect): boolean {
  return (
    Math.abs(a.x - b.x) < 0.002 &&
    Math.abs(a.y - b.y) < 0.002 &&
    Math.abs(a.w - b.w) < 0.002 &&
    Math.abs(a.h - b.h) < 0.002
  );
}

/**
 * Rotate a normalized [0..1] crop rect by +90° CW so the crop stays pinned
 * to the exact same region of the handwritten page when rotating.
 */
function rotateCropRectCW(c: CropRect): CropRect {
  return { x: Math.max(0, 1 - (c.y + c.h)), y: c.x, w: c.h, h: c.w };
}

/**
 * Focused single-image non-destructive Crop & Rotate view (no bottom filmstrip tray).
 * Shared by both Safe Camera Stage 3 (cropping a single photo from Review) and
 * SafeCropDrawerModal (cropping any existing page from Scanned Pages / Exam uploaders).
 */
export function SafeCameraCropView({
  shot,
  title,
  onSave,
  onCancel,
}: SafeCameraCropViewProps) {
  const [imgEl, setImgEl] = useState<DecodedSource | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [rotation, setRotation] = useState<number>(shot.cropRotation || 0);
  const [spinOffset, setSpinOffset] = useState(0);
  const [isAnimatingSpin, setIsAnimatingSpin] = useState(false);
  const [crop, setCrop] = useState<CropRect>(() =>
    shot.cropRect ? { ...shot.cropRect } : { ...FULL_CROP }
  );
  const [isSaving, setIsSaving] = useState(false);
  const [fittedSize, setFittedSize] = useState<{ width: number; height: number } | null>(null);

  const stageRef = useRef<HTMLDivElement | null>(null);
  const previewCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const overlayRef = useRef<HTMLDivElement | null>(null);
  const cropBoxRef = useRef<HTMLDivElement | null>(null);
  const scrimTopRef = useRef<HTMLDivElement | null>(null);
  const scrimBottomRef = useRef<HTMLDivElement | null>(null);
  const scrimLeftRef = useRef<HTMLDivElement | null>(null);
  const scrimRightRef = useRef<HTMLDivElement | null>(null);
  const gridLinesRef = useRef<HTMLDivElement | null>(null);

  const cropRef = useRef<CropRect>(shot.cropRect ? { ...shot.cropRect } : { ...FULL_CROP });
  const rotationRef = useRef(shot.cropRotation || 0);
  rotationRef.current = rotation;
  const rafIdRef = useRef<number | null>(null);
  const mountedRef = useRef(true);
  const shotRef = useRef(shot);
  shotRef.current = shot;

  const dragRef = useRef<{
    mode: DragMode;
    startX: number;
    startY: number;
    rectWidth: number;
    rectHeight: number;
    startCrop: CropRect;
  } | null>(null);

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

  // Decode ONLY this shot's original uncropped file (bounded to MAX_OUTPUT_DIMENSION)
  useEffect(() => {
    const current = shotRef.current;
    const initRot = current.cropRotation || 0;
    const initCrop = current.cropRect ? { ...current.cropRect } : { ...FULL_CROP };

    setLoadError(null);
    setRotation(initRot);
    rotationRef.current = initRot;
    setSpinOffset(0);
    setIsAnimatingSpin(false);
    cropRef.current = initCrop;
    setCrop(initCrop);
    requestAnimationFrame(() => applyCropToDom(initCrop));

    let cancelled = false;
    let activeDecoded: DecodedSource | null = null;
    let objectUrl: string | null = null;
    const sourceFile = current.originalFile || current.file;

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
      objectUrl = URL.createObjectURL(sourceFile);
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
      createImageBitmap(sourceFile, { imageOrientation: "from-image" })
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
  }, [shot.id, shot.originalFile, applyCropToDom]);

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

  // Compute exact pixel-fitted box for the rotated image inside the stage so overlayRef
  // hugs the rendered canvas with 0px gap on every aspect ratio & mobile viewport.
  useEffect(() => {
    const stage = stageRef.current;
    if (!stage || !imgEl) {
      setFittedSize(null);
      return;
    }
    const recompute = () => {
      const style = window.getComputedStyle(stage);
      const padX = (parseFloat(style.paddingLeft) || 0) + (parseFloat(style.paddingRight) || 0);
      const padY = (parseFloat(style.paddingTop) || 0) + (parseFloat(style.paddingBottom) || 0);
      const availW = Math.max(1, stage.clientWidth - padX);
      const availH = Math.max(1, stage.clientHeight - padY);
      const swapped = rotation === 90 || rotation === 270;
      const rotW = swapped ? imgEl.height : imgEl.width;
      const rotH = swapped ? imgEl.width : imgEl.height;
      if (rotW <= 0 || rotH <= 0) return;
      const scale = Math.min(availW / rotW, availH / rotH);
      setFittedSize({
        width: Math.max(1, Math.floor(rotW * scale)),
        height: Math.max(1, Math.floor(rotH * scale)),
      });
    };
    recompute();
    if (typeof ResizeObserver === "undefined") {
      window.addEventListener("resize", recompute);
      return () => window.removeEventListener("resize", recompute);
    }
    const ro = new ResizeObserver(recompute);
    ro.observe(stage);
    return () => ro.disconnect();
  }, [imgEl, rotation]);

  useEffect(() => {
    mountedRef.current = true;
    const canvas = previewCanvasRef.current;
    return () => {
      mountedRef.current = false;
      if (rafIdRef.current !== null) cancelAnimationFrame(rafIdRef.current);
      if (canvas) {
        canvas.width = 0;
        canvas.height = 0;
      }
    };
  }, []);

  const handleRotateCW = () => {
    if (!imgEl || isSaving) return;
    const rotatedCrop = rotateCropRectCW(cropRef.current);
    setIsAnimatingSpin(false);
    setSpinOffset(-90);
    setRotation((prev) => {
      const next = (prev + 90) % 360;
      rotationRef.current = next;
      return next;
    });
    cropRef.current = rotatedCrop;
    setCrop(rotatedCrop);
    requestAnimationFrame(() => {
      applyCropToDom(rotatedCrop);
      requestAnimationFrame(() => {
        setIsAnimatingSpin(true);
        setSpinOffset(0);
      });
    });
  };

  const handleReset = () => {
    cropRef.current = { ...FULL_CROP };
    setCrop({ ...FULL_CROP });
    setRotation(0);
    rotationRef.current = 0;
    applyCropToDom(FULL_CROP);
  };

  const handleApply = async () => {
    const current = shotRef.current;
    if (!imgEl || isSaving) return;

    const curCrop = cropRef.current;
    const curRot = rotationRef.current;
    const prevCrop = current.cropRect || FULL_CROP;
    const prevRot = current.cropRotation || 0;

    // Nothing changed — return straight back without re-encoding
    if (curRot === prevRot && cropsEqual(curCrop, prevCrop)) {
      onCancel();
      return;
    }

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
      if (!octx) return;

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

      // Lightweight thumbnail reflecting crop/rotation
      const tScale = Math.min(1, THUMB_MAX_DIM / Math.max(sw, sh));
      thumbCanvas.width = Math.max(1, Math.round(sw * tScale));
      thumbCanvas.height = Math.max(1, Math.round(sh * tScale));
      let nextThumb = current.thumbDataUrl;
      const tctx = thumbCanvas.getContext("2d");
      if (tctx) {
        tctx.drawImage(outCanvas, 0, 0, thumbCanvas.width, thumbCanvas.height);
        nextThumb = thumbCanvas.toDataURL("image/jpeg", THUMB_JPEG_QUALITY);
      }

      let nextFile: File;
      if (curRot === 0 && isFullCrop(curCrop)) {
        nextFile = current.originalFile || current.file;
      } else {
        const blob = await new Promise<Blob | null>((resolve) =>
          outCanvas.toBlob((b) => resolve(b), "image/jpeg", 0.85)
        );
        if (!blob || blob.size === 0 || !mountedRef.current) return;
        nextFile = new File([blob], current.originalFile.name, {
          type: "image/jpeg",
        });
      }

      if (!mountedRef.current) return;
      onSave(current.id, nextFile, nextThumb, { ...curCrop }, curRot);
    } finally {
      outCanvas.width = 0;
      outCanvas.height = 0;
      thumbCanvas.width = 0;
      thumbCanvas.height = 0;
      if (mountedRef.current) setIsSaving(false);
    }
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
  }, [applyCropToDom]);

  useEffect(() => {
    const handleGlobalUp = () => endDrag();
    window.addEventListener("pointerup", handleGlobalUp);
    window.addEventListener("pointercancel", handleGlobalUp);
    return () => {
      window.removeEventListener("pointerup", handleGlobalUp);
      window.removeEventListener("pointercancel", handleGlobalUp);
    };
  }, [endDrag]);

  const hasEdit = rotation !== 0 || !isFullCrop(crop);

  useEffect(() => {
    if (!imgEl || isSaving) return;
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
      const target = ev.target as HTMLElement | null;
      const tag = target?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (ev.key === "r" || ev.key === "R") {
        ev.preventDefault();
        handleRotateCW();
      } else if (ev.key === "Enter" && tag !== "BUTTON" && tag !== "A") {
        ev.preventDefault();
        void handleApply();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  });

  return (
    <div
      className="flex flex-col h-full w-full bg-surface text-ink select-none"
      data-testid="safe-cam-crop-view"
    >
      {/* Clean Single-Image Top Toolbar: Cancel · Title · Single Clockwise Rotate */}
      <div className="shrink-0 px-3 pt-2.5 pb-2 sm:px-5 sm:py-3 flex items-center justify-between gap-2 border-b border-hairline bg-surface">
        <button
          type="button"
          onClick={onCancel}
          disabled={isSaving}
          aria-label="Cancel crop"
          className="h-8 w-8 rounded-full sm:rounded-lg bg-canvas-soft hover:bg-canvas-hover border border-hairline text-ink flex items-center justify-center cursor-pointer disabled:opacity-40"
        >
          <X className="h-4 w-4" />
        </button>

        <span className="text-xs sm:text-sm font-semibold text-ink">
          {title || "Crop & Rotate"}
        </span>

        <button
          type="button"
          onClick={handleRotateCW}
          disabled={!imgEl || isSaving}
          aria-label="Rotate clockwise"
          title="Rotate 90° clockwise (R)"
          className="inline-flex items-center gap-1.5 h-8 px-2.5 sm:px-3 rounded-full sm:rounded-lg bg-canvas-soft hover:bg-canvas-hover border border-hairline text-xs font-medium text-ink cursor-pointer disabled:opacity-40"
        >
          <RotateCw className="h-3.5 w-3.5" />
          <span>Rotate</span>
        </button>
      </div>

      {/* Main Crop Stage (generous space, zero bottom thumbnail tray) */}
      <div
        ref={stageRef}
        className="relative flex-1 min-h-0 flex items-center justify-center bg-canvas-soft dark:bg-zinc-950 p-4 sm:p-6 overflow-hidden"
      >
        {loadError ? (
          <p className="text-xs text-amber-600 dark:text-amber-300 text-center px-4">
            {loadError}
          </p>
        ) : !imgEl ? (
          <Loader2 className="h-6 w-6 animate-spin text-ink-muted" />
        ) : (
          <div
            className="relative shrink-0 will-change-transform"
            style={{
              width: fittedSize ? `${fittedSize.width}px` : undefined,
              height: fittedSize ? `${fittedSize.height}px` : undefined,
              transform: `rotate(${spinOffset}deg)`,
              transition: isAnimatingSpin
                ? "transform 220ms cubic-bezier(0.22, 1, 0.36, 1)"
                : "none",
            }}
          >
            <canvas
              ref={previewCanvasRef}
              className="block w-full h-full rounded-sm shadow-md"
            />

            <div
              ref={overlayRef}
              onPointerMove={handlePointerMove}
              onPointerUp={endDrag}
              onPointerCancel={endDrag}
              style={{ touchAction: "none", contain: "layout style" }}
              className="absolute inset-0"
            >
              <div
                ref={scrimTopRef}
                className="absolute inset-x-0 top-0 bg-black/50 pointer-events-none"
              />
              <div
                ref={scrimBottomRef}
                className="absolute inset-x-0 bottom-0 bg-black/50 pointer-events-none"
              />
              <div
                ref={scrimLeftRef}
                className="absolute left-0 bg-black/50 pointer-events-none"
              />
              <div
                ref={scrimRightRef}
                className="absolute right-0 bg-black/50 pointer-events-none"
              />

              <div
                ref={cropBoxRef}
                onPointerDown={(e) => startDrag("move", e)}
                className="absolute border-2 border-white shadow-[0_0_0_1px_rgba(0,0,0,0.45)] cursor-move"
              >
                <div
                  ref={gridLinesRef}
                  className="absolute inset-0 pointer-events-none opacity-50"
                >
                  <div className="absolute inset-y-0 left-1/3 w-px bg-white/70" />
                  <div className="absolute inset-y-0 left-2/3 w-px bg-white/70" />
                  <div className="absolute inset-x-0 top-1/3 h-px bg-white/70" />
                  <div className="absolute inset-x-0 top-2/3 h-px bg-white/70" />
                </div>

                {/* Corner Handles (flush with crop frame edge) */}
                <button
                  type="button"
                  aria-label="Crop top left"
                  onPointerDown={(e) => startDrag("nw", e)}
                  className="absolute -top-1 -left-1 h-7 w-7 flex items-start justify-start cursor-nwse-resize"
                >
                  <span className="h-3.5 w-3.5 border-t-[3px] border-l-[3px] border-white rounded-tl-sm" />
                </button>
                <button
                  type="button"
                  aria-label="Crop top right"
                  onPointerDown={(e) => startDrag("ne", e)}
                  className="absolute -top-1 -right-1 h-7 w-7 flex items-start justify-end cursor-nesw-resize"
                >
                  <span className="h-3.5 w-3.5 border-t-[3px] border-r-[3px] border-white rounded-tr-sm" />
                </button>
                <button
                  type="button"
                  aria-label="Crop bottom left"
                  onPointerDown={(e) => startDrag("sw", e)}
                  className="absolute -bottom-1 -left-1 h-7 w-7 flex items-end justify-start cursor-nesw-resize"
                >
                  <span className="h-3.5 w-3.5 border-b-[3px] border-l-[3px] border-white rounded-bl-sm" />
                </button>
                <button
                  type="button"
                  aria-label="Crop bottom right"
                  onPointerDown={(e) => startDrag("se", e)}
                  className="absolute -bottom-1 -right-1 h-7 w-7 flex items-end justify-end cursor-nwse-resize"
                >
                  <span className="h-3.5 w-3.5 border-b-[3px] border-r-[3px] border-white rounded-br-sm" />
                </button>

                {/* Edge Handles */}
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
      </div>

      {/* Minimal Bottom Action Bar: Reset (left) · Keyboard hint (desktop) · Done (right) */}
      <div className="shrink-0 px-4 pt-2.5 pb-[max(0.95rem,env(safe-area-inset-bottom))] sm:px-5 sm:py-3.5 bg-surface border-t border-hairline flex items-center justify-between gap-3">
        <button
          type="button"
          onClick={handleReset}
          disabled={!hasEdit || isSaving}
          className="inline-flex items-center gap-1.5 h-9 px-3 rounded-full sm:rounded-lg bg-canvas-soft hover:bg-canvas-hover border border-hairline text-xs font-medium text-ink cursor-pointer disabled:opacity-35 disabled:cursor-not-allowed"
        >
          <Maximize2 className="h-3.5 w-3.5" />
          <span>Reset</span>
        </button>

        <span className="hidden sm:inline text-[11px] text-ink-muted">
          R to rotate · Enter to apply · Esc to cancel
        </span>

        <button
          type="button"
          onClick={() => void handleApply()}
          disabled={isSaving || !imgEl}
          data-testid="safe-cam-crop-save"
          className="inline-flex items-center gap-1.5 h-10 sm:h-9 px-5 sm:px-4 rounded-full sm:rounded-lg bg-primary hover:bg-primary-hover text-xs font-semibold text-white shadow-lg sm:shadow-sm active:scale-95 transition-transform cursor-pointer disabled:opacity-60"
        >
          {isSaving ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Check className="h-4 w-4" strokeWidth={2.5} />
          )}
          <span>Done</span>
        </button>
      </div>
    </div>
  );
}
