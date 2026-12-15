"use client";

import React, { useEffect, useRef, useState, useCallback } from "react";
import { RotateCcw, RotateCw, Check, X, Maximize2 } from "lucide-react";
import { ModalCard } from "@/components/ui";

export interface CropRect {
  x: number; // 0..1
  y: number; // 0..1
  w: number; // 0..1
  h: number; // 0..1
}

export interface CropRotateState {
  rotation: number;
  crop: CropRect;
}

type DragMode = "move" | "nw" | "ne" | "sw" | "se" | null;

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
  const [imgEl, setImgEl] = useState<HTMLImageElement | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [rotation, setRotation] = useState<number>(0); // 0, 90, 180, 270
  const [spinOffset, setSpinOffset] = useState<number>(0);
  const [isAnimatingSpin, setIsAnimatingSpin] = useState(false);
  const [crop, setCrop] = useState<CropRect>({ x: 0, y: 0, w: 1, h: 1 });
  const [isSaving, setIsSaving] = useState(false);

  const previewCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const overlayRef = useRef<HTMLDivElement | null>(null);
  const dragRef = useRef<{
    mode: DragMode;
    startX: number;
    startY: number;
    startCrop: CropRect;
  } | null>(null);

  useEffect(() => {
    if (!isOpen || !file) {
      setImgEl(null);
      setLoadError(null);
      return;
    }
    setLoadError(null);
    setRotation(initialRotation || 0);
    setCrop(initialCrop ? { ...initialCrop } : { x: 0, y: 0, w: 1, h: 1 });

    let cancelled = false;
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      if (!cancelled) setImgEl(img);
    };
    img.onerror = () => {
      // Fallback to FileReader DataURL if Blob URL fails (e.g., after IndexedDB restore)
      const reader = new FileReader();
      reader.onload = () => {
        if (cancelled || typeof reader.result !== "string") return;
        const fallbackImg = new Image();
        fallbackImg.onload = () => {
          if (!cancelled) setImgEl(fallbackImg);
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
    img.src = url;
    return () => {
      cancelled = true;
      URL.revokeObjectURL(url);
    };
  }, [isOpen, file]);

  const drawPreview = useCallback(() => {
    const canvas = previewCanvasRef.current;
    if (!canvas || !imgEl) return;

    const naturalW = imgEl.naturalWidth || imgEl.width;
    const naturalH = imgEl.naturalHeight || imgEl.height;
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
      imgEl,
      (-naturalW * scale) / 2,
      (-naturalH * scale) / 2,
      naturalW * scale,
      naturalH * scale
    );
    ctx.restore();
  }, [imgEl, rotation]);

  useEffect(() => {
    if (isOpen && imgEl) {
      // Schedule after ModalCard mounts its canvas element
      const raf = requestAnimationFrame(() => drawPreview());
      return () => cancelAnimationFrame(raf);
    }
  }, [drawPreview, isOpen, imgEl]);

  const handleRotate = (delta: number) => {
    setIsAnimatingSpin(false);
    setSpinOffset(-delta);
    setRotation((prev) => (prev + delta + 360) % 360);
    setCrop({ x: 0, y: 0, w: 1, h: 1 });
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
    (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
    dragRef.current = {
      mode,
      startX: e.clientX,
      startY: e.clientY,
      startCrop: { ...crop },
    };
  };

  const handlePointerMove = (e: React.PointerEvent) => {
    const drag = dragRef.current;
    const box = overlayRef.current;
    if (!drag || !box) return;
    const rect = box.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;

    const dx = (e.clientX - drag.startX) / rect.width;
    const dy = (e.clientY - drag.startY) / rect.height;
    const s = drag.startCrop;

    if (drag.mode === "move") {
      const nx = Math.max(0, Math.min(1 - s.w, s.x + dx));
      const ny = Math.max(0, Math.min(1 - s.h, s.y + dy));
      setCrop({ x: nx, y: ny, w: s.w, h: s.h });
      return;
    }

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
    }

    setCrop({ x: x1, y: y1, w: x2 - x1, h: y2 - y1 });
  };

  const endDrag = () => {
    dragRef.current = null;
  };

  const handleApply = async () => {
    if (!imgEl || !file) return;
    setIsSaving(true);
    try {
      const naturalW = imgEl.naturalWidth || imgEl.width;
      const naturalH = imgEl.naturalHeight || imgEl.height;
      const swapped = rotation === 90 || rotation === 270;
      const rotW = swapped ? naturalH : naturalW;
      const rotH = swapped ? naturalW : naturalH;

      // Render full rotated image at bounded resolution (max 2200px) to keep iOS memory safe
      const maxOut = 2200;
      const scale = Math.min(1, maxOut / Math.max(rotW, rotH));
      const fullW = Math.max(1, Math.round(rotW * scale));
      const fullH = Math.max(1, Math.round(rotH * scale));

      const rotCanvas = document.createElement("canvas");
      rotCanvas.width = fullW;
      rotCanvas.height = fullH;
      const rctx = rotCanvas.getContext("2d");
      if (!rctx) throw new Error("Canvas context unavailable");

      rctx.fillStyle = "#ffffff";
      rctx.fillRect(0, 0, fullW, fullH);
      rctx.save();
      rctx.translate(fullW / 2, fullH / 2);
      rctx.rotate((rotation * Math.PI) / 180);
      rctx.drawImage(
        imgEl,
        (-naturalW * scale) / 2,
        (-naturalH * scale) / 2,
        naturalW * scale,
        naturalH * scale
      );
      rctx.restore();

      const sx = Math.max(0, Math.round(crop.x * fullW));
      const sy = Math.max(0, Math.round(crop.y * fullH));
      const sw = Math.max(1, Math.min(fullW - sx, Math.round(crop.w * fullW)));
      const sh = Math.max(1, Math.min(fullH - sy, Math.round(crop.h * fullH)));

      const outCanvas = document.createElement("canvas");
      outCanvas.width = sw;
      outCanvas.height = sh;
      const octx = outCanvas.getContext("2d");
      if (!octx) throw new Error("Output canvas context unavailable");
      octx.drawImage(rotCanvas, sx, sy, sw, sh, 0, 0, sw, sh);

      rotCanvas.width = 0;
      rotCanvas.height = 0;

      const blob = await new Promise<Blob>((resolve, reject) => {
        outCanvas.toBlob(
          (b) => (b ? resolve(b) : reject(new Error("Failed to encode cropped image"))),
          "image/jpeg",
          0.9
        );
      });
      outCanvas.width = 0;
      outCanvas.height = 0;

      const baseName = file.name.replace(/\.[^/.]+$/, "");
      const editedFile = new File([blob], `${baseName}.jpg`, { type: "image/jpeg" });
      onSave(editedFile, { rotation, crop });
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
              onClick={() => setCrop({ x: 0, y: 0, w: 1, h: 1 })}
              className="notion-btn-utility min-h-0 h-8 px-2.5 text-xs"
              title="Reset crop to full page"
            >
              <Maximize2 className="h-3.5 w-3.5" />
              <span>Full</span>
            </button>
          </div>
          <span className="text-[11px] text-ink-muted">Drag corners to crop</span>
        </div>

        <div
          onTouchStart={(e) => e.stopPropagation()}
          onTouchMove={(e) => e.stopPropagation()}
          onTouchEnd={(e) => e.stopPropagation()}
          className="relative w-full flex items-center justify-center bg-black/85 rounded-lg overflow-hidden p-2 min-h-[260px] max-h-[60vh] touch-none overscroll-none"
        >
          <div
            ref={overlayRef}
            onPointerMove={handlePointerMove}
            onPointerUp={endDrag}
            onPointerCancel={endDrag}
            onTouchStart={(e) => e.stopPropagation()}
            onTouchMove={(e) => e.stopPropagation()}
            onTouchEnd={(e) => e.stopPropagation()}
            className="relative inline-block max-w-full max-h-[56vh] touch-none select-none"
          >
            <canvas
              ref={previewCanvasRef}
              style={{ transform: `rotate(${spinOffset}deg)` }}
              className={`block max-w-full max-h-[56vh] w-auto h-auto rounded-xs ${
                isAnimatingSpin ? "transition-transform duration-200 ease-out" : ""
              }`}
            />
            {loadError && (
              <div className="absolute inset-0 flex items-center justify-center bg-black/80 text-xs text-rose-300 p-4 text-center">
                {loadError}
              </div>
            )}
            {/* Crop Selection Overlay */}
            <div
              onPointerDown={(e) => startDrag("move", e)}
              style={{
                left: `${crop.x * 100}%`,
                top: `${crop.y * 100}%`,
                width: `${crop.w * 100}%`,
                height: `${crop.h * 100}%`,
                boxShadow: "0 0 0 9999px rgba(0, 0, 0, 0.55)",
              }}
              className="absolute border-2 border-primary cursor-move touch-none"
            >
              {/* Corner handles */}
              {(["nw", "ne", "sw", "se"] as const).map((corner) => {
                const posClass =
                  corner === "nw"
                    ? "-top-2 -left-2 cursor-nwse-resize"
                    : corner === "ne"
                    ? "-top-2 -right-2 cursor-nesw-resize"
                    : corner === "sw"
                    ? "-bottom-2 -left-2 cursor-nesw-resize"
                    : "-bottom-2 -right-2 cursor-nwse-resize";
                return (
                  <div
                    key={corner}
                    onPointerDown={(e) => startDrag(corner, e)}
                    className={`absolute ${posClass} w-5 h-5 rounded-full bg-primary border-2 border-white shadow touch-none`}
                  />
                );
              })}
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
