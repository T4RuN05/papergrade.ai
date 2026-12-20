"use client";

import React, { useEffect, useRef, useState, useCallback } from "react";
import { RotateCcw, RotateCw, Check, X, Maximize2 } from "lucide-react";
import { ModalCard } from "@/components/ui";
import { computeDHashFromSource } from "@/lib/pdfAssembler";

const MAX_OUTPUT_DIMENSION = 1800;
const THUMB_MAX_W = 144;
const THUMB_MAX_H = 192;

interface DecodedSource {
  source: CanvasImageSource;
  width: number;
  height: number;
  close?: () => void;
}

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
  /** Small list thumbnail rendered from the same crop/rotate output canvas. */
  thumbnailBlob?: Blob;
}

type DragMode = "move" | "nw" | "ne" | "sw" | "se" | "n" | "s" | "w" | "e" | null;

interface ImageCropRotateModalProps {
  isOpen: boolean;
  file: File | null;
  initialRotation?: number;
  initialCrop?: CropRect;
  title?: string;
  onClose: () => void;
  onSave: (editedFile: File, state: CropRotateState) => void;
}

const MIN_CROP = 0.08;

export function ImageCropRotateModal({
  isOpen,
  file,
  initialRotation = 0,
  initialCrop,
  title = "Crop & Rotate Page",
  onClose,
  onSave,
}: ImageCropRotateModalProps) {
  const [imgEl, setImgEl] = useState<DecodedSource | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [rotation, setRotation] = useState<number>(0); // 0, 90, 180, 270
  const [spinOffset, setSpinOffset] = useState<number>(0);
  const [isAnimatingSpin, setIsAnimatingSpin] = useState(false);
  const [crop, setCrop] = useState<CropRect>({ x: 0, y: 0, w: 1, h: 1 });
  const [isSaving, setIsSaving] = useState(false);

  const previewCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const overlayRef = useRef<HTMLDivElement | null>(null);
  const cropBoxRef = useRef<HTMLDivElement | null>(null);
  const scrimTopRef = useRef<HTMLDivElement | null>(null);
  const scrimBottomRef = useRef<HTMLDivElement | null>(null);
  const scrimLeftRef = useRef<HTMLDivElement | null>(null);
  const scrimRightRef = useRef<HTMLDivElement | null>(null);
  const gridLinesRef = useRef<HTMLDivElement | null>(null);
  const cropRef = useRef<CropRect>({ x: 0, y: 0, w: 1, h: 1 });
  const rafIdRef = useRef<number | null>(null);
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
    if (scrimTopRef.current) {
      scrimTopRef.current.style.height = topPct;
    }
    if (scrimBottomRef.current) {
      scrimBottomRef.current.style.top = bottomPct;
    }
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

  const commitCrop = useCallback(
    (next: CropRect) => {
      cropRef.current = next;
      setCrop(next);
      applyCropToDom(next);
    },
    [applyCropToDom]
  );

  useEffect(() => {
    return () => {
      if (rafIdRef.current !== null) {
        cancelAnimationFrame(rafIdRef.current);
      }
      if (previewCanvasRef.current) {
        previewCanvasRef.current.width = 0;
        previewCanvasRef.current.height = 0;
      }
    };
  }, []);

  useEffect(() => {
    if (!isOpen || !file) {
      setImgEl(null);
      setLoadError(null);
      if (previewCanvasRef.current) {
        previewCanvasRef.current.width = 0;
        previewCanvasRef.current.height = 0;
      }
      return;
    }
    setLoadError(null);
    setRotation(initialRotation || 0);
    const nextCrop = initialCrop ? { ...initialCrop } : { x: 0, y: 0, w: 1, h: 1 };
    cropRef.current = nextCrop;
    setCrop(nextCrop);
    requestAnimationFrame(() => applyCropToDom(cropRef.current));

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
      // Immediately release the giant raw 12–50 MP bitmap!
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
      objectUrl = URL.createObjectURL(file);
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
        const reader = new FileReader();
        reader.onload = () => {
          if (cancelled || typeof reader.result !== "string") return;
          const fallbackImg = new Image();
          fallbackImg.onload = () => {
            if (cancelled) return;
            const decoded: DecodedSource = {
              source: fallbackImg,
              width: fallbackImg.naturalWidth || fallbackImg.width,
              height: fallbackImg.naturalHeight || fallbackImg.height,
            };
            activeDecoded = decoded;
            setImgEl(decoded);
          };
          fallbackImg.onerror = () => {
            if (!cancelled) setLoadError("Could not decode image for cropping.");
          };
          fallbackImg.src = reader.result;
        };
        reader.onerror = () => {
          if (!cancelled) setLoadError("Could not read image file.");
        };
        reader.readAsDataURL(file);
      };
      img.src = objectUrl;
    };

    if (typeof createImageBitmap === "function") {
      createImageBitmap(file, { imageOrientation: "from-image" })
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
  }, [isOpen, file]);

  const drawPreview = useCallback(() => {
    const canvas = previewCanvasRef.current;
    if (!canvas || !imgEl) return;

    const naturalW = imgEl.width;
    const naturalH = imgEl.height;
    const swapped = rotation === 90 || rotation === 270;
    const rotW = swapped ? naturalH : naturalW;
    const rotH = swapped ? naturalW : naturalH;

    // Fit preview inside a reasonable bounded canvas for crisp mobile rendering
    const maxDim = 960;
    const scale = Math.min(1, maxDim / Math.max(rotW, rotH));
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
    if (isOpen && imgEl) {
      // Schedule after ModalCard mounts its canvas and overlay elements
      const raf = requestAnimationFrame(() => {
        drawPreview();
        applyCropToDom(cropRef.current);
      });
      return () => cancelAnimationFrame(raf);
    }
  }, [drawPreview, applyCropToDom, isOpen, imgEl]);

  const handleRotate = (delta: number) => {
    setIsAnimatingSpin(false);
    setSpinOffset(-delta);
    setRotation((prev) => (prev + delta + 360) % 360);
    commitCrop({ x: 0, y: 0, w: 1, h: 1 });
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        setIsAnimatingSpin(true);
        setSpinOffset(0);
      });
    });
  };

  const startDrag = (mode: DragMode, e: React.PointerEvent) => {
    e.preventDefault();
    e.stopPropagation();
    const box = overlayRef.current;
    if (!box) return;
    const rect = box.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;

    (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
    if (gridLinesRef.current) {
      gridLinesRef.current.style.opacity = "1";
    }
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
      const nx = Math.max(0, Math.min(1 - s.w, s.x + dx));
      const ny = Math.max(0, Math.min(1 - s.h, s.y + dy));
      next = { x: nx, y: ny, w: s.w, h: s.h };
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

  const endDrag = () => {
    if (!dragRef.current) return;
    dragRef.current = null;
    if (rafIdRef.current !== null) {
      cancelAnimationFrame(rafIdRef.current);
      rafIdRef.current = null;
    }
    applyCropToDom(cropRef.current);
    if (gridLinesRef.current) {
      gridLinesRef.current.style.opacity = "0.55";
    }
    setCrop({ ...cropRef.current });
  };

  const handleApply = async () => {
    if (!imgEl || !file) return;
    setIsSaving(true);
    try {
      const naturalW = imgEl.width;
      const naturalH = imgEl.height;
      const swapped = rotation === 90 || rotation === 270;
      const rotW = swapped ? naturalH : naturalW;
      const rotH = swapped ? naturalW : naturalH;

      // Render rotated + cropped image onto a single canvas at 1800px / q=0.80 so callers embed directly without re-encoding
      const maxOut = MAX_OUTPUT_DIMENSION;
      const scale = Math.min(1, maxOut / Math.max(rotW, rotH));
      const fullW = Math.max(1, Math.round(rotW * scale));
      const fullH = Math.max(1, Math.round(rotH * scale));

      const activeCrop = cropRef.current;
      const sx = Math.max(0, Math.round(activeCrop.x * fullW));
      const sy = Math.max(0, Math.round(activeCrop.y * fullH));
      const sw = Math.max(1, Math.min(fullW - sx, Math.round(activeCrop.w * fullW)));
      const sh = Math.max(1, Math.min(fullH - sy, Math.round(activeCrop.h * fullH)));

      const outCanvas = document.createElement("canvas");
      const thumbCanvas = document.createElement("canvas");
      let blob: Blob;
      let thumbnailBlob: Blob | null = null;
      let dhash = "";

      try {
        outCanvas.width = sw;
        outCanvas.height = sh;
        const octx = outCanvas.getContext("2d");
        if (!octx) throw new Error("Output canvas context unavailable");

        octx.fillStyle = "#ffffff";
        octx.fillRect(0, 0, sw, sh);
        octx.save();
        octx.translate(fullW / 2 - sx, fullH / 2 - sy);
        octx.rotate((rotation * Math.PI) / 180);
        octx.drawImage(
          imgEl.source,
          (-naturalW * scale) / 2,
          (-naturalH * scale) / 2,
          naturalW * scale,
          naturalH * scale
        );
        octx.restore();

        // 1. Copy once into tiny 144x192 thumbCanvas (medium smoothing) BEFORE encoding outCanvas.
        const tScale = Math.min(1, THUMB_MAX_W / sw, THUMB_MAX_H / sh);
        const tw = Math.max(1, Math.round(sw * tScale));
        const th = Math.max(1, Math.round(sh * tScale));
        thumbCanvas.width = tw;
        thumbCanvas.height = th;
        const tctx = thumbCanvas.getContext("2d");
        if (tctx) {
          tctx.fillStyle = "#ffffff";
          tctx.fillRect(0, 0, tw, th);
          tctx.imageSmoothingEnabled = true;
          tctx.imageSmoothingQuality = "medium";
          tctx.drawImage(outCanvas, 0, 0, tw, th);
          // 2. Compute dHash from the tiny thumbnail canvas (27 KB) instead of 1800px outCanvas (17 MB).
          dhash = computeDHashFromSource(thumbCanvas, tw, th);
        }

        // 3. Encode full cropped JPEG alone (zero GPU/CPU contention on outCanvas) and release immediately.
        blob = await new Promise<Blob>((resolve, reject) => {
          outCanvas.toBlob(
            (b) => (b ? resolve(b) : reject(new Error("Failed to encode cropped image"))),
            "image/jpeg",
            0.8
          );
        });
      } finally {
        outCanvas.width = 0;
        outCanvas.height = 0;
      }

      // 4. Encode thumbnail JPEG from the tiny canvas after outCanvas is already freed.
      try {
        if (thumbCanvas.width > 0 && thumbCanvas.height > 0) {
          thumbnailBlob = await new Promise<Blob | null>((resolve) =>
            thumbCanvas.toBlob(resolve, "image/jpeg", 0.72)
          );
        }
      } finally {
        thumbCanvas.width = 0;
        thumbCanvas.height = 0;
      }

      const baseName = file.name.replace(/\.[^/.]+$/, "");
      const editedFile = new File([blob], `${baseName}.jpg`, { type: "image/jpeg" });
      onSave(editedFile, {
        rotation,
        crop: activeCrop,
        dhash,
        thumbnailBlob: thumbnailBlob || undefined,
      });
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <ModalCard
      isOpen={isOpen}
      onClose={onClose}
      title={title}
      disableClose={isSaving}
      preventBackdropClose={isSaving}
      disableDrag={true}
      maxWidth="max-w-xl"
    >
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => handleRotate(-90)}
              className="notion-btn-utility min-h-0 h-8 px-2.5 text-xs"
              title="Rotate 90° left"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              <span>Rotate Left</span>
            </button>
            <button
              type="button"
              onClick={() => handleRotate(90)}
              className="notion-btn-utility min-h-0 h-8 px-2.5 text-xs"
              title="Rotate 90° right"
            >
              <RotateCw className="h-3.5 w-3.5" />
              <span>Rotate Right</span>
            </button>
            <button
              type="button"
              onClick={() => commitCrop({ x: 0, y: 0, w: 1, h: 1 })}
              className="notion-btn-utility min-h-0 h-8 px-2.5 text-xs"
              title="Reset crop to full page"
            >
              <Maximize2 className="h-3.5 w-3.5" />
              <span>Full</span>
            </button>
          </div>
          <span className="text-[11px] text-ink-muted">Drag corners or edges to crop</span>
        </div>

        <div
          onTouchStart={(e) => e.stopPropagation()}
          onTouchMove={(e) => e.stopPropagation()}
          onTouchEnd={(e) => e.stopPropagation()}
          className="relative w-full flex items-center justify-center bg-black/90 rounded-lg overflow-hidden p-4 min-h-[260px] max-h-[60vh] touch-none overscroll-none"
        >
          <div
            ref={overlayRef}
            onPointerMove={handlePointerMove}
            onPointerUp={endDrag}
            onPointerCancel={endDrag}
            onTouchStart={(e) => e.stopPropagation()}
            onTouchMove={(e) => e.stopPropagation()}
            onTouchEnd={(e) => e.stopPropagation()}
            className="relative inline-block max-w-full max-h-[54vh] touch-none select-none"
          >
            <canvas
              ref={previewCanvasRef}
              style={{ transform: `rotate(${spinOffset}deg)` }}
              className={`block max-w-full max-h-[54vh] w-auto h-auto rounded-xs ${
                isAnimatingSpin ? "transition-transform duration-200 ease-out" : ""
              }`}
            />
            {loadError && (
              <div className="absolute inset-0 flex items-center justify-center bg-black/80 text-xs text-rose-300 p-4 text-center">
                {loadError}
              </div>
            )}
            {/* Lightweight 4-panel dark scrim (replaces expensive 9999px box-shadow blur/repaints) */}
            <div className="absolute inset-0 overflow-hidden pointer-events-none">
              <div
                ref={scrimTopRef}
                style={{ height: `${crop.y * 100}%` }}
                className="absolute top-0 left-0 right-0 bg-black/60 will-change-[height]"
              />
              <div
                ref={scrimBottomRef}
                style={{ top: `${(crop.y + crop.h) * 100}%` }}
                className="absolute bottom-0 left-0 right-0 bg-black/60 will-change-[top]"
              />
              <div
                ref={scrimLeftRef}
                style={{
                  top: `${crop.y * 100}%`,
                  height: `${crop.h * 100}%`,
                  width: `${crop.x * 100}%`,
                }}
                className="absolute left-0 bg-black/60 will-change-[top,height,width]"
              />
              <div
                ref={scrimRightRef}
                style={{
                  top: `${crop.y * 100}%`,
                  height: `${crop.h * 100}%`,
                  left: `${(crop.x + crop.w) * 100}%`,
                }}
                className="absolute right-0 bg-black/60 will-change-[top,height,left]"
              />
            </div>

            {/* WhatsApp-style Crop Selection Overlay */}
            <div
              ref={cropBoxRef}
              onPointerDown={(e) => startDrag("move", e)}
              style={{
                left: `${crop.x * 100}%`,
                top: `${crop.y * 100}%`,
                width: `${crop.w * 100}%`,
                height: `${crop.h * 100}%`,
              }}
              className="absolute border-[1.5px] border-white/95 cursor-move touch-none will-change-[left,top,width,height]"
            >
              {/* 3x3 Rule-of-Thirds Grid */}
              <div
                ref={gridLinesRef}
                style={{ opacity: 0.55 }}
                className="absolute inset-0 pointer-events-none transition-opacity duration-150"
              >
                <div className="absolute top-0 bottom-0 left-1/3 w-px bg-white/60" />
                <div className="absolute top-0 bottom-0 left-2/3 w-px bg-white/60" />
                <div className="absolute left-0 right-0 top-1/3 h-px bg-white/60" />
                <div className="absolute left-0 right-0 top-2/3 h-px bg-white/60" />
              </div>

              {/* 4 Edge Midpoint Pill Handles */}
              <div
                onPointerDown={(e) => startDrag("n", e)}
                className="absolute -top-3.5 left-1/2 -translate-x-1/2 w-12 h-7 flex items-center justify-center cursor-ns-resize touch-none"
                aria-label="Resize top edge"
              >
                <span className="w-6 h-[3.5px] rounded-full bg-white shadow-[0_1px_2px_rgba(0,0,0,0.65)] pointer-events-none" />
              </div>
              <div
                onPointerDown={(e) => startDrag("s", e)}
                className="absolute -bottom-3.5 left-1/2 -translate-x-1/2 w-12 h-7 flex items-center justify-center cursor-ns-resize touch-none"
                aria-label="Resize bottom edge"
              >
                <span className="w-6 h-[3.5px] rounded-full bg-white shadow-[0_1px_2px_rgba(0,0,0,0.65)] pointer-events-none" />
              </div>
              <div
                onPointerDown={(e) => startDrag("w", e)}
                className="absolute top-1/2 -left-3.5 -translate-y-1/2 w-7 h-12 flex items-center justify-center cursor-ew-resize touch-none"
                aria-label="Resize left edge"
              >
                <span className="w-[3.5px] h-6 rounded-full bg-white shadow-[0_1px_2px_rgba(0,0,0,0.65)] pointer-events-none" />
              </div>
              <div
                onPointerDown={(e) => startDrag("e", e)}
                className="absolute top-1/2 -right-3.5 -translate-y-1/2 w-7 h-12 flex items-center justify-center cursor-ew-resize touch-none"
                aria-label="Resize right edge"
              >
                <span className="w-[3.5px] h-6 rounded-full bg-white shadow-[0_1px_2px_rgba(0,0,0,0.65)] pointer-events-none" />
              </div>

              {/* 4 L-Shaped Corner Bracket Handles */}
              <div
                onPointerDown={(e) => startDrag("nw", e)}
                className="absolute -top-4 -left-4 w-10 h-10 flex items-center justify-center cursor-nwse-resize touch-none"
                aria-label="Resize top-left corner"
              >
                <span className="w-5 h-5 translate-x-[5px] translate-y-[5px] border-t-[3.5px] border-l-[3.5px] border-white drop-shadow-[0_1px_2px_rgba(0,0,0,0.65)] pointer-events-none" />
              </div>
              <div
                onPointerDown={(e) => startDrag("ne", e)}
                className="absolute -top-4 -right-4 w-10 h-10 flex items-center justify-center cursor-nesw-resize touch-none"
                aria-label="Resize top-right corner"
              >
                <span className="w-5 h-5 -translate-x-[5px] translate-y-[5px] border-t-[3.5px] border-r-[3.5px] border-white drop-shadow-[0_1px_2px_rgba(0,0,0,0.65)] pointer-events-none" />
              </div>
              <div
                onPointerDown={(e) => startDrag("sw", e)}
                className="absolute -bottom-4 -left-4 w-10 h-10 flex items-center justify-center cursor-nesw-resize touch-none"
                aria-label="Resize bottom-left corner"
              >
                <span className="w-5 h-5 translate-x-[5px] -translate-y-[5px] border-b-[3.5px] border-l-[3.5px] border-white drop-shadow-[0_1px_2px_rgba(0,0,0,0.65)] pointer-events-none" />
              </div>
              <div
                onPointerDown={(e) => startDrag("se", e)}
                className="absolute -bottom-4 -right-4 w-10 h-10 flex items-center justify-center cursor-nwse-resize touch-none"
                aria-label="Resize bottom-right corner"
              >
                <span className="w-5 h-5 -translate-x-[5px] -translate-y-[5px] border-b-[3.5px] border-r-[3.5px] border-white drop-shadow-[0_1px_2px_rgba(0,0,0,0.65)] pointer-events-none" />
              </div>
            </div>
          </div>
        </div>

        <div className="flex items-center justify-end gap-2 pt-2 border-t border-hairline">
          <button
            type="button"
            onClick={onClose}
            disabled={isSaving}
            className="notion-btn-utility"
          >
            <X className="h-3.5 w-3.5" />
            <span>Cancel</span>
          </button>
          <button
            type="button"
            onClick={handleApply}
            disabled={isSaving || !imgEl}
            className="notion-btn-primary disabled:opacity-50"
          >
            <Check className="h-3.5 w-3.5" />
            <span>{isSaving ? "Applying..." : "Apply Changes"}</span>
          </button>
        </div>
      </div>
    </ModalCard>
  );
}
