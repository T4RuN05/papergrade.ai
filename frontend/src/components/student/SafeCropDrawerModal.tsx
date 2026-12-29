"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { lockPageScroll } from "@/lib/scrollLock";
import {
  SafeCameraCropView,
  type CropRect,
  type CropRotateState,
  type SafeCameraShot,
} from "./SafeCameraCropView";
import { computeDHashFromSource } from "@/lib/pdfAssembler";

export type { CropRect, CropRotateState };

const FULL_CROP: CropRect = { x: 0, y: 0, w: 1, h: 1 };
const THUMB_MAX_W = 144;
const THUMB_MAX_H = 192;
const DRAWER_ANIM_MS = 260;

interface SafeCropDrawerModalProps {
  isOpen: boolean;
  file: File | null;
  initialRotation?: number;
  initialCrop?: CropRect;
  title?: string;
  onClose: () => void;
  onSave: (editedFile: File, state: CropRotateState) => void;
}

/**
 * Unified drop-in crop & rotate drawer powered by SafeCameraCropView
 * shared across student, exam, and admin uploaders.
 */
export function SafeCropDrawerModal({
  isOpen,
  file,
  initialRotation = 0,
  initialCrop,
  title,
  onClose,
  onSave,
}: SafeCropDrawerModalProps) {
  const [isRendered, setIsRendered] = useState(false);
  const [isEntered, setIsEntered] = useState(false);
  const [shot, setShot] = useState<SafeCameraShot | null>(null);
  const shotRef = useRef<SafeCameraShot | null>(null);
  const mountedRef = useRef(true);
  const closingRef = useRef(false);
  const closeTimerRef = useRef<number | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const onSaveRef = useRef(onSave);
  onSaveRef.current = onSave;

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
      }
    };
  }, []);

  // Lock background dashboard scrolling while the crop drawer is open
  useEffect(() => {
    if (!isRendered) return;
    return lockPageScroll();
  }, [isRendered]);

  useEffect(() => {
    if (isOpen && file) {
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
        closeTimerRef.current = null;
      }
      closingRef.current = false;
      if (!shotRef.current || shotRef.current.originalFile !== file) {
        const nextShot: SafeCameraShot = {
          id: 1,
          originalFile: file,
          file,
          thumbDataUrl: "",
          cropRect: initialCrop ? { ...initialCrop } : { ...FULL_CROP },
          cropRotation: initialRotation || 0,
        };
        shotRef.current = nextShot;
        setShot(nextShot);
      }
      setIsRendered(true);

      let raf2 = 0;
      const raf1 = window.requestAnimationFrame(() => {
        raf2 = window.requestAnimationFrame(() => {
          if (mountedRef.current && !closingRef.current) {
            setIsEntered(true);
          }
        });
      });
      return () => {
        window.cancelAnimationFrame(raf1);
        window.cancelAnimationFrame(raf2);
      };
    }

    if (isRendered && !closingRef.current) {
      setIsEntered(false);
      closeTimerRef.current = window.setTimeout(() => {
        closeTimerRef.current = null;
        if (mountedRef.current) {
          setIsRendered(false);
          setShot(null);
          shotRef.current = null;
        }
      }, DRAWER_ANIM_MS);
    }
  }, [isOpen, file, initialCrop, initialRotation, isRendered]);

  const beginClose = useCallback(() => {
    if (closingRef.current) return;
    closingRef.current = true;
    setIsEntered(false);
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
    }
    closeTimerRef.current = window.setTimeout(() => {
      closeTimerRef.current = null;
      closingRef.current = false;
      if (mountedRef.current) {
        setIsRendered(false);
        setShot(null);
        shotRef.current = null;
      }
      onCloseRef.current();
    }, DRAWER_ANIM_MS);
  }, []);

  useEffect(() => {
    if (!isOpen) return;
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") beginClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [isOpen, beginClose]);

  const handleSave = useCallback(
    async (
      _shotId: number,
      updatedFile: File,
      _thumbDataUrl: string,
      cropRect: CropRect,
      cropRotation: number
    ) => {
      // Build tiny 144x192 thumbnailBlob + dHash from the final output for list preview/dedup
      let thumbnailBlob: Blob | undefined;
      let dhash: string | undefined;
      const thumbCanvas = document.createElement("canvas");
      try {
        if (typeof createImageBitmap === "function") {
          const bmp = await createImageBitmap(updatedFile, { imageOrientation: "from-image" });
          try {
            const scale = Math.min(1, THUMB_MAX_W / bmp.width, THUMB_MAX_H / bmp.height);
            const tw = Math.max(1, Math.round(bmp.width * scale));
            const th = Math.max(1, Math.round(bmp.height * scale));
            thumbCanvas.width = tw;
            thumbCanvas.height = th;
            const ctx = thumbCanvas.getContext("2d");
            if (ctx) {
              ctx.fillStyle = "#ffffff";
              ctx.fillRect(0, 0, tw, th);
              ctx.imageSmoothingEnabled = true;
              ctx.imageSmoothingQuality = "medium";
              ctx.drawImage(bmp, 0, 0, tw, th);
              dhash = computeDHashFromSource(thumbCanvas, tw, th);
              thumbnailBlob =
                (await new Promise<Blob | null>((resolve) =>
                  thumbCanvas.toBlob((b) => resolve(b), "image/jpeg", 0.7)
                )) || undefined;
            }
          } finally {
            bmp.close();
          }
        }
      } catch {
        // Non-fatal: caller handles missing thumbnail/dhash gracefully
      } finally {
        thumbCanvas.width = 0;
        thumbCanvas.height = 0;
      }

      const resultState: CropRotateState = {
        rotation: cropRotation || 0,
        crop: { ...cropRect },
        dhash,
        thumbnailBlob,
      };

      if (closingRef.current) return;
      closingRef.current = true;
      setIsEntered(false);
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
      }
      closeTimerRef.current = window.setTimeout(() => {
        closeTimerRef.current = null;
        closingRef.current = false;
        if (mountedRef.current) {
          setIsRendered(false);
          setShot(null);
          shotRef.current = null;
        }
        onSaveRef.current(updatedFile, resultState);
      }, DRAWER_ANIM_MS);
    },
    []
  );

  if (!isRendered || !shot || typeof document === "undefined") return null;

  return createPortal(
    <div
      className="fixed inset-0 z-[9999] flex items-end sm:items-center justify-center sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-label={title || "Crop and rotate page"}
    >
      <div
        onClick={beginClose}
        aria-hidden="true"
        className={`absolute inset-0 bg-black/70 sm:bg-black/60 sm:backdrop-blur-[2px] transition-opacity duration-250 ease-out will-change-[opacity] ${
          isEntered ? "opacity-100" : "opacity-0"
        }`}
      />
      <div
        className={`relative w-full max-w-lg sm:max-w-3xl lg:max-w-4xl h-[75dvh] sm:h-[82dvh] max-h-[760px] sm:max-h-[840px] rounded-t-3xl sm:rounded-2xl sm:border sm:border-hairline bg-surface text-ink shadow-2xl overflow-hidden transition-[transform,opacity] duration-250 ease-[cubic-bezier(0.22,1,0.36,1)] will-change-transform ${
          isEntered
            ? "translate-y-0 sm:scale-100 sm:opacity-100"
            : "translate-y-full sm:translate-y-0 sm:scale-95 sm:opacity-0"
        }`}
      >
        <SafeCameraCropView
          shot={shot}
          title={title}
          onSave={(id, f, t, c, r) => void handleSave(id, f, t, c, r)}
          onCancel={beginClose}
        />
      </div>
    </div>,
    document.body
  );
}
