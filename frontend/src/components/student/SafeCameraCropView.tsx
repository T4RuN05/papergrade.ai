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
  shots: SafeCameraShot[];
  initialIndex?: number;
  slotsLeft: number;
  onUpdateShot: (
    shotId: number,
    file: File,
    thumbDataUrl: string,
    cropRect: CropRect,
    cropRotation: number
  ) => void;
  onReorderShots: (orderedIds: number[]) => void;
  onDeleteShot: (shotId: number) => void;
  onBackToCamera: () => void;
  onDone: () => void;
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
 * Rotate a normalized [0..1] crop rect by +90° (CW) or -90° (CCW) so the crop
 * stays pinned to the exact same region of the handwritten page when rotating.
 */
function rotateCropRect(c: CropRect, delta: number): CropRect {
  const norm = ((delta % 360) + 360) % 360;
  if (norm === 90) {
    return { x: Math.max(0, 1 - (c.y + c.h)), y: c.x, w: c.h, h: c.w };
  }
  if (norm === 270) {
    return { x: c.y, y: Math.max(0, 1 - (c.x + c.w)), w: c.h, h: c.w };
  }
  if (norm === 180) {
    return {
      x: Math.max(0, 1 - (c.x + c.w)),
      y: Math.max(0, 1 - (c.y + c.h)),
      w: c.w,
      h: c.h,
    };
  }
  return { ...c };
}

/**
 * WhatsApp-style multi-photo non-destructive crop/rotate/reorder/delete editor
 * rendered directly inside the Safe Camera 75dvh drawer.
 *
 * - Always decodes `shot.originalFile` so crops/rotations stay 100% revertible.
 * - Matches app light & dark Notion theme tokens.
 * - Uses dynamic SortableJS for touch drag-and-drop filmstrip reordering.
 * - Right-edge gradient fade smoothly tucks overflowing thumbnails under the Done button.
 */
export function SafeCameraCropView({
  shots,
  initialIndex = 0,
  slotsLeft,
  onUpdateShot,
  onReorderShots,
  onDeleteShot,
  onBackToCamera,
  onDone,
}: SafeCameraCropViewProps) {
  const [activeShotId, setActiveShotId] = useState<number | null>(() => {
    const idx = Math.max(0, Math.min(shots.length - 1, initialIndex));
    return shots[idx]?.id ?? null;
  });
  const [imgEl, setImgEl] = useState<DecodedSource | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [rotation, setRotation] = useState(0);
  const [spinOffset, setSpinOffset] = useState(0);
  const [isAnimatingSpin, setIsAnimatingSpin] = useState(false);
  const [crop, setCrop] = useState<CropRect>(FULL_CROP);
  const [isDirty, setIsDirty] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [justSaved, setJustSaved] = useState(false);

  const previewCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const overlayRef = useRef<HTMLDivElement | null>(null);
  const cropBoxRef = useRef<HTMLDivElement | null>(null);
  const scrimTopRef = useRef<HTMLDivElement | null>(null);
  const scrimBottomRef = useRef<HTMLDivElement | null>(null);
  const scrimLeftRef = useRef<HTMLDivElement | null>(null);
  const scrimRightRef = useRef<HTMLDivElement | null>(null);
  const gridLinesRef = useRef<HTMLDivElement | null>(null);
  const filmstripRef = useRef<HTMLDivElement | null>(null);
  const sortableRef = useRef<any>(null);

  const cropRef = useRef<CropRect>(FULL_CROP);
  const rotationRef = useRef(0);
  rotationRef.current = rotation;
  const rafIdRef = useRef<number | null>(null);
  const savedBadgeTimerRef = useRef<number | null>(null);
  const mountedRef = useRef(true);
  const activeShotRef = useRef<SafeCameraShot | null>(null);
  const dragRef = useRef<{
    mode: DragMode;
    startX: number;
    startY: number;
    rectWidth: number;
    rectHeight: number;
    startCrop: CropRect;
  } | null>(null);
  const onReorderRef = useRef(onReorderShots);
  onReorderRef.current = onReorderShots;

  // Derive active index from stable shot ID so drag-reordering keeps the same photo selected
  const foundIndex = shots.findIndex((s) => s.id === activeShotId);
  const safeIndex = foundIndex >= 0 ? foundIndex : Math.max(0, Math.min(shots.length - 1, shots.length - 1));
  const activeShot = shots[safeIndex] ?? null;
  activeShotRef.current = activeShot;

  useEffect(() => {
    if (activeShot && activeShot.id !== activeShotId) {
      setActiveShotId(activeShot.id);
    }
  }, [activeShot, activeShotId]);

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

  // Decode ONLY the active shot's ORIGINAL uncropped file when switching IDs.
  // Initializes crop/rotation state from the shot's saved metadata so every edit is revertible.
  useEffect(() => {
    const shot = activeShotRef.current;
    if (!shot) {
      setImgEl(null);
      return;
    }

    const initRot = shot.cropRotation || 0;
    const initCrop = shot.cropRect ? { ...shot.cropRect } : { ...FULL_CROP };

    setLoadError(null);
    setRotation(initRot);
    rotationRef.current = initRot;
    setSpinOffset(0);
    setIsAnimatingSpin(false);
    setIsDirty(false);
    setJustSaved(false);
    cropRef.current = initCrop;
    setCrop(initCrop);
    requestAnimationFrame(() => applyCropToDom(initCrop));

    let cancelled = false;
    let activeDecoded: DecodedSource | null = null;
    let objectUrl: string | null = null;
    const sourceFile = shot.originalFile || shot.file;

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
  }, [activeShot?.id, applyCropToDom]);

  // Draw rotated preview to bounded canvas (from originalFile so re-crop always shows full image)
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

  // Touch drag-and-drop horizontal filmstrip reordering using dynamic SortableJS
  // with subtle dock-like curve magnification centered on the dragged slot (zero React re-renders).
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
        const badge = node.querySelector<HTMLElement>(".safe-cam-thumb-num");
        if (badge) badge.style.transform = "";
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
        // Very subtle horizontal arch: peak slightly taller & larger, tapering gently
        const scale = dist === 0 ? 1.12 : dist === 1 ? 1.07 : dist === 2 ? 0.99 : 0.93;
        const liftY = dist === 0 ? -7 : dist === 1 ? -4 : dist === 2 ? -1 : 0;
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
        animation: 200,
        easing: "cubic-bezier(0.2, 0, 0, 1)",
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
          if (typeof evt.oldIndex === "number") {
            applyDockCurve(evt.oldIndex);
          }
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

  // Bake crop/rotation NON-DESTRUCTIVELY from originalFile (preserves originalFile & metadata)
  const commitActiveEdits = useCallback(
    async (showSavedToast = false): Promise<boolean> => {
      const shot = activeShotRef.current;
      if (!shot || !imgEl) return true;
      const curCrop = cropRef.current;
      const curRot = rotationRef.current;
      const prevCrop = shot.cropRect || FULL_CROP;
      const prevRot = shot.cropRotation || 0;

      const changed = isDirty || curRot !== prevRot || !cropsEqual(curCrop, prevCrop);
      if (!changed) return true;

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

        // Tiny thumbnail data URL (~2–3 KB) reflects the cropped/rotated result in filmstrip
        const tScale = Math.min(1, THUMB_MAX_DIM / Math.max(sw, sh));
        thumbCanvas.width = Math.max(1, Math.round(sw * tScale));
        thumbCanvas.height = Math.max(1, Math.round(sh * tScale));
        let nextThumb = shot.thumbDataUrl;
        const tctx = thumbCanvas.getContext("2d");
        if (tctx) {
          tctx.drawImage(outCanvas, 0, 0, thumbCanvas.width, thumbCanvas.height);
          nextThumb = thumbCanvas.toDataURL("image/jpeg", THUMB_JPEG_QUALITY);
        }

        // If fully reset to uncropped & unrotated, hand back originalFile directly (zero quality loss!)
        let nextFile: File;
        if (curRot === 0 && isFullCrop(curCrop)) {
          nextFile = shot.originalFile || shot.file;
        } else {
          const blob = await new Promise<Blob | null>((resolve) =>
            outCanvas.toBlob((b) => resolve(b), "image/jpeg", 0.85)
          );
          if (!blob || blob.size === 0 || !mountedRef.current) return false;
          nextFile = new File([blob], shot.originalFile.name, {
            type: "image/jpeg",
          });
        }

        if (!mountedRef.current) return false;
        onUpdateShot(shot.id, nextFile, nextThumb, { ...curCrop }, curRot);
        setIsDirty(false);

        if (showSavedToast && mountedRef.current) {
          setJustSaved(true);
          if (savedBadgeTimerRef.current !== null) {
            window.clearTimeout(savedBadgeTimerRef.current);
          }
          savedBadgeTimerRef.current = window.setTimeout(() => {
            savedBadgeTimerRef.current = null;
            if (mountedRef.current) setJustSaved(false);
          }, 1200);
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
    [imgEl, isDirty, onUpdateShot]
  );

  const switchToIndex = useCallback(
    async (nextIdx: number) => {
      if (nextIdx === safeIndex || nextIdx < 0 || nextIdx >= shots.length || isSaving) {
        return;
      }
      await commitActiveEdits(false);
      const nextShot = shots[nextIdx];
      if (nextShot) setActiveShotId(nextShot.id);
    },
    [safeIndex, shots, isSaving, commitActiveEdits]
  );

  const handleBack = useCallback(async () => {
    if (isSaving) return;
    await commitActiveEdits(false);
    onBackToCamera();
  }, [isSaving, commitActiveEdits, onBackToCamera]);

  const handleDoneClick = useCallback(async () => {
    if (isSaving) return;
    await commitActiveEdits(false);
    onDone();
  }, [isSaving, commitActiveEdits, onDone]);

  const handleRotate = (delta: number) => {
    if (!imgEl || isSaving) return;
    // Transform the crop box WITH the rotation so cropped region persists accurately
    const rotatedCrop = rotateCropRect(cropRef.current, delta);
    setIsAnimatingSpin(false);
    setSpinOffset(-delta);
    setRotation((prev) => {
      const next = (prev + delta + 360) % 360;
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
    setIsDirty(true);
    setJustSaved(false);
  };

  const handleResetCrop = () => {
    cropRef.current = { ...FULL_CROP };
    setCrop({ ...FULL_CROP });
    setRotation(0);
    rotationRef.current = 0;
    applyCropToDom(FULL_CROP);
    const shot = activeShotRef.current;
    const hadSavedEdit =
      Boolean(shot && ((shot.cropRotation || 0) !== 0 || (shot.cropRect && !isFullCrop(shot.cropRect))));
    setIsDirty(hadSavedEdit);
    setJustSaved(false);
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
    setJustSaved(false);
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
    const shot = activeShotRef.current;
    const prevCrop = shot?.cropRect || FULL_CROP;
    const prevRot = shot?.cropRotation || 0;
    if (!cropsEqual(cropRef.current, prevCrop) || rotationRef.current !== prevRot) {
      setIsDirty(true);
    }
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

  if (!activeShot) return null;

  const hasSavedOrCurrentEdit = rotation !== 0 || !isFullCrop(crop);

  return (
    <div
      className="flex flex-col h-full w-full bg-surface text-ink select-none"
      data-testid="safe-cam-crop-view"
    >
      {/* Top Toolbar (Light & Dark Notion theme) */}
      <div className="shrink-0 px-3 pt-2.5 pb-2 flex items-center justify-between gap-2 border-b border-hairline bg-surface">
        <button
          type="button"
          onClick={handleBack}
          disabled={isSaving}
          aria-label="Back to camera"
          className="inline-flex items-center gap-1.5 h-8 px-2.5 rounded-full bg-canvas-soft hover:bg-canvas-hover border border-hairline text-xs font-medium text-ink cursor-pointer transition-colors disabled:opacity-40"
        >
          <Camera className="h-3.5 w-3.5" />
          <span>Camera</span>
        </button>

        <span
          className="text-xs font-semibold text-ink tabular-nums"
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
            className="h-8 w-8 rounded-full bg-canvas-soft hover:bg-canvas-hover border border-hairline text-ink flex items-center justify-center cursor-pointer disabled:opacity-40"
          >
            <RotateCcw className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => handleRotate(90)}
            disabled={!imgEl || isSaving}
            aria-label="Rotate right"
            className="h-8 w-8 rounded-full bg-canvas-soft hover:bg-canvas-hover border border-hairline text-ink flex items-center justify-center cursor-pointer disabled:opacity-40"
          >
            <RotateCw className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => onDeleteShot(activeShot.id)}
            disabled={isSaving}
            aria-label="Delete photo"
            className="h-8 w-8 rounded-full bg-red-500/10 hover:bg-red-500/20 border border-red-500/25 text-red-600 dark:text-red-400 flex items-center justify-center cursor-pointer disabled:opacity-40"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Main Crop Canvas Area */}
      <div className="relative flex-1 min-h-0 flex items-center justify-center bg-canvas-soft dark:bg-zinc-950 p-4 overflow-hidden">
        {loadError ? (
          <p className="text-xs text-amber-600 dark:text-amber-300 text-center px-4">{loadError}</p>
        ) : !imgEl ? (
          <Loader2 className="h-6 w-6 animate-spin text-ink-muted" />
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
              className="block max-w-full max-h-[calc(75dvh-160px)] w-auto h-auto rounded-sm shadow-md"
            />

            {/* Interactive 8-handle Crop Overlay (isolated containment to eliminate mobile layout lag) */}
            <div
              ref={overlayRef}
              onPointerMove={handlePointerMove}
              onPointerUp={endDrag}
              onPointerCancel={endDrag}
              style={{ touchAction: "none", contain: "layout style" }}
              className="absolute inset-0"
            >
              {/* Dim scrims */}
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

              {/* Crop Box */}
              <div
                ref={cropBoxRef}
                onPointerDown={(e) => startDrag("move", e)}
                className="absolute border-2 border-white shadow-[0_0_0_1px_rgba(0,0,0,0.45)] cursor-move"
              >
                {/* Rule-of-thirds grid */}
                <div
                  ref={gridLinesRef}
                  className="absolute inset-0 pointer-events-none opacity-50"
                >
                  <div className="absolute inset-y-0 left-1/3 w-px bg-white/70" />
                  <div className="absolute inset-y-0 left-2/3 w-px bg-white/70" />
                  <div className="absolute inset-x-0 top-1/3 h-px bg-white/70" />
                  <div className="absolute inset-x-0 top-2/3 h-px bg-white/70" />
                </div>

                {/* Corner Handles (no CSS drop-shadow filter for silky budget-Android GPU perf) */}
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

        {/* Quick Prev / Next chevrons */}
        {shots.length > 1 && safeIndex > 0 && (
          <button
            type="button"
            onClick={() => void switchToIndex(safeIndex - 1)}
            aria-label="Previous photo"
            className="absolute left-2 top-1/2 -translate-y-1/2 h-9 w-9 rounded-full bg-surface/90 hover:bg-surface border border-hairline text-ink shadow-md flex items-center justify-center cursor-pointer z-10"
          >
            <ChevronLeft className="h-5 w-5" />
          </button>
        )}
        {shots.length > 1 && safeIndex < shots.length - 1 && (
          <button
            type="button"
            onClick={() => void switchToIndex(safeIndex + 1)}
            aria-label="Next photo"
            className="absolute right-2 top-1/2 -translate-y-1/2 h-9 w-9 rounded-full bg-surface/90 hover:bg-surface border border-hairline text-ink shadow-md flex items-center justify-center cursor-pointer z-10"
          >
            <ChevronRight className="h-5 w-5" />
          </button>
        )}

        {/* Floating Reset + Save Crop / Saved pills */}
        {(isDirty || hasSavedOrCurrentEdit || justSaved) && (
          <div className="absolute bottom-2.5 left-1/2 -translate-x-1/2 flex items-center gap-2 z-10">
            {hasSavedOrCurrentEdit && (
              <button
                type="button"
                onClick={handleResetCrop}
                disabled={isSaving}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-surface/95 hover:bg-surface border border-hairline text-[11px] font-medium text-ink shadow-md cursor-pointer disabled:opacity-40"
              >
                <Maximize2 className="h-3 w-3" />
                <span>Reset</span>
              </button>
            )}
            {isDirty && (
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
            {justSaved && !isDirty && (
              <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-emerald-600/95 text-[11px] font-semibold text-white shadow-md">
                <Check className="h-3 w-3" strokeWidth={2.5} />
                <span>Saved</span>
              </span>
            )}
          </div>
        )}
      </div>

      {/* WhatsApp-style Drag-Reorderable Filmstrip + Right Fade + Done (✓) */}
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
                  onClick={() => void switchToIndex(idx)}
                  aria-label={`Select photo ${idx + 1}`}
                  aria-pressed={active}
                  className={`safe-cam-thumb-item relative shrink-0 h-12 w-10 rounded-md overflow-hidden border-2 cursor-grab active:cursor-grabbing select-none transition-transform duration-150 ease-out will-change-transform ${
                    active
                      ? "border-emerald-500 scale-105 shadow-sm"
                      : "border-hairline opacity-80 hover:opacity-100"
                  }`}
                >
                  <img
                    src={s.thumbDataUrl}
                    alt=""
                    draggable={false}
                    className="h-full w-full object-cover pointer-events-none"
                  />
                  <span className="safe-cam-thumb-num absolute bottom-0 right-0 px-1 text-[9px] font-bold bg-black/70 text-white leading-tight rounded-tl pointer-events-none tabular-nums">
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
                className="shrink-0 h-12 w-10 rounded-md border border-dashed border-hairline bg-canvas-soft hover:bg-canvas-hover flex items-center justify-center text-ink-muted cursor-pointer disabled:opacity-40"
              >
                <Plus className="h-4 w-4" />
              </button>
            )}
          </div>

          {/* Soft right-edge fade shadow so thumbnails tuck smoothly under the Tick button */}
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-y-0 right-0 w-8 bg-gradient-to-l from-surface via-surface/85 to-transparent"
          />
        </div>

        <button
          type="button"
          onClick={handleDoneClick}
          disabled={isSaving}
          aria-label="Done capturing"
          className="relative z-10 shrink-0 h-11 w-11 rounded-full bg-emerald-500 hover:bg-emerald-400 text-white flex items-center justify-center shadow-lg active:scale-95 transition-transform cursor-pointer disabled:opacity-60"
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
