"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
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
    if (!isRendered || typeof document === "undefined") return;
    const prevBodyOverflow = document.body.style.overflow;
    const prevDocOverflow = document.documentElement.style.overflow;
    const prevOverscroll = document.body.style.overscrollBehavior;
    document.body.style.overflow = "hidden";
    document.documentElement.style.overflow = "hidden";
    document.body.style.overscrollBehavior = "none";
    return () => {
      document.body.style.overflow = prevBodyOverflow;
      document.documentElement.style.overflow = prevDocOverflow;
      document.body.style.overscrollBehavior = prevOverscroll;
    };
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
      className="fixed inset-0 z-[9999] flex items-end justify-center"
      role="dialog"
      aria-modal="true"
      aria-label="Crop and rotate page"
    >
      <div
        onClick={beginClose}
        aria-hidden="true"
        className={`absolute inset-0 bg-black/70 transition-opacity duration-250 ease-out will-change-[opacity] ${
          isEntered ? "opacity-100" : "opacity-0"
        }`}
      />
      <div
        className={`relative w-full max-w-lg h-[75dvh] max-h-[760px] rounded-t-3xl bg-surface text-ink shadow-2xl overflow-hidden transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] will-change-transform ${
          isEntered ? "translate-y-0" : "translate-y-full"
        }`}
      >
        <SafeCameraCropView
          shot={shot}
          onSave={(id, f, t, c, r) => void handleSave(id, f, t, c, r)}
          onCancel={beginClose}
        />
      </div>
    </div>,
    document.body
  );
}
