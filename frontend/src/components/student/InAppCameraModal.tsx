"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { lockPageScroll } from "@/lib/scrollLock";
import { AlertCircle, Check, Loader2, X, Zap, ZapOff } from "lucide-react";
import { SafeCameraCropView, type CropRect, type SafeCameraShot } from "./SafeCameraCropView";
import { SafeCameraReviewView } from "./SafeCameraReviewView";

export interface SafeCameraCaptureMeta {
  originalFile: File;
  cropRect?: CropRect;
  cropRotation?: number;
}

interface InAppCameraModalProps {
  isOpen: boolean;
  remainingSlots: number;
  onCapture: (file: File, meta?: SafeCameraCaptureMeta) => void;
  onDone: () => void;
  onClose: () => void;
}

interface ThumbItem {
  id: number;
  url: string;
}

const MAX_STACK_THUMBS = 3;
const DRAWER_ANIM_MS = 280;
const DISMISS_DRAG_PX = 110;
const THUMB_MAX_DIM = 112;
const THUMB_JPEG_QUALITY = 0.55;

const STACK_TRANSFORMS = [
  "rotate(0deg) translate3d(0px, 0px, 0)",
  "rotate(7deg) translate3d(6px, -2px, 0)",
  "rotate(-6deg) translate3d(11px, -5px, 0)",
];

const FLY_DURATION_MS = 390;

/**
 * Gemini-style full-bleed bottom drawer (75dvh) in-app camera for low-RAM Android
 * devices where launching the external Camera app triggers Android's Low Memory Killer.
 *
 * Performance invariants:
 * - GPU-composited transform & opacity transitions only (zero backdrop-blur / layout thrash).
 * - Pointer drag-down mutates drawer DOM style directly (zero React re-renders per pixel).
 * - Keeps at most 3 tiny ~112px JPEG thumbnail blobs (~2–4 KB each) in memory; revokes all URLs.
 * - Releases all MediaStream tracks immediately on close/done/unmount/tab-hide.
 */
export function InAppCameraModal({
  isOpen,
  remainingSlots,
  onCapture,
  onDone,
  onClose,
}: InAppCameraModalProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const drawerRef = useRef<HTMLDivElement | null>(null);
  const backdropRef = useRef<HTMLDivElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const captureSeqRef = useRef(0);
  const mountedRef = useRef(true);
  const awaitingPermissionRef = useRef(false);
  const closingRef = useRef(false);
  const closeTimerRef = useRef<number | null>(null);
  const flashTimerRef = useRef<number | null>(null);
  const flyTimerRef = useRef<number | null>(null);
  const flyingImgRef = useRef<HTMLImageElement | null>(null);
  const thumbTargetRef = useRef<HTMLDivElement | null>(null);
  const thumbUrlsRef = useRef<ThumbItem[]>([]);

  // Drag gesture state stored strictly in refs (zero re-renders while dragging)
  const dragStateRef = useRef<{
    active: boolean;
    pointerId: number;
    startY: number;
    lastY: number;
    lastTs: number;
    velocity: number;
  }>({
    active: false,
    pointerId: -1,
    startY: 0,
    lastY: 0,
    lastTs: 0,
    velocity: 0,
  });

  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const onDoneRef = useRef(onDone);
  onDoneRef.current = onDone;
  const onCaptureRef = useRef(onCapture);
  onCaptureRef.current = onCapture;
  const shotsRef = useRef<SafeCameraShot[]>([]);
  const historyGuardPushedRef = useRef(false);
  const closingFromPopstateRef = useRef(false);
  const modeRef = useRef<"camera" | "review" | "crop">("camera");

  const [isRendered, setIsRendered] = useState(false);
  const [isEntered, setIsEntered] = useState(false);
  const [mode, setMode] = useState<"camera" | "review" | "crop">("camera");
  const prevModeRef = useRef<"camera" | "review" | "crop">("camera");
  const modeAnimClassRef = useRef<string>("");
  if (prevModeRef.current !== mode) {
    const rank = { camera: 0, review: 1, crop: 2 };
    modeAnimClassRef.current =
      rank[mode] > rank[prevModeRef.current]
        ? "safe-cam-slide-in-right"
        : "safe-cam-slide-in-left";
    prevModeRef.current = mode;
  }
  modeRef.current = mode;
  const [activeShotId, setActiveShotId] = useState<number | null>(null);
  const [shots, setShots] = useState<SafeCameraShot[]>([]);
  const [streamReady, setStreamReady] = useState(false);
  const [cameraAspectRatio, setCameraAspectRatio] = useState<string | null>(null);
  const [torchSupported, setTorchSupported] = useState(false);
  const [torchOn, setTorchOn] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [capturedCount, setCapturedCount] = useState(0);
  const [capturing, setCapturing] = useState(false);
  const [flash, setFlash] = useState(false);
  const [zoomLevel, setZoomLevel] = useState(1);
  const [zoomCaps, setZoomCaps] = useState<{ min: number; max: number; hardware: boolean }>({
    min: 1,
    max: 3,
    hardware: false,
  });
  const zoomLevelRef = useRef(1);
  const zoomCapsRef = useRef<{ min: number; max: number; hardware: boolean }>({
    min: 1,
    max: 3,
    hardware: false,
  });
  const lastZoomApplyTsRef = useRef(0);
  const pinchPointersRef = useRef<Map<number, { x: number; y: number }>>(new Map());
  const pinchStartRef = useRef<{ dist: number; zoom: number } | null>(null);
  const [showDiscardConfirm, setShowDiscardConfirm] = useState(false);
  const [thumbs, setThumbs] = useState<ThumbItem[]>([]);
  const [flyingThumb, setFlyingThumb] = useState<{
    id: number;
    url: string;
  } | null>(null);

  const revokeAllThumbs = useCallback(() => {
    thumbUrlsRef.current = [];
    shotsRef.current = [];
    if (mountedRef.current) {
      setThumbs([]);
      setShots([]);
      setFlyingThumb(null);
    }
  }, []);

  const clearTimers = useCallback(() => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
    if (flashTimerRef.current !== null) {
      window.clearTimeout(flashTimerRef.current);
      flashTimerRef.current = null;
    }
    if (flyTimerRef.current !== null) {
      window.clearTimeout(flyTimerRef.current);
      flyTimerRef.current = null;
    }
  }, []);

  const stopStream = useCallback(() => {
    const stream = streamRef.current;
    if (stream) {
      stream.getTracks().forEach((track) => {
        // Explicitly turn off torch before stopping so phone flashlight never stays stuck on
        try {
          if (track.kind === "video") {
            void track.applyConstraints({
              advanced: [{ torch: false } as MediaTrackConstraintSet],
            }).catch(() => {});
          }
        } catch {}
        try {
          track.stop();
        } catch {
          // Ignore track stop errors on teardown
        }
      });
      streamRef.current = null;
    }
    const video = videoRef.current;
    if (video) {
      try {
        video.srcObject = null;
      } catch {
        // Ignore video cleanup errors
      }
    }
    if (mountedRef.current) {
      setStreamReady(false);
      setTorchOn(false);
    }
  }, []);

  const toggleTorch = useCallback(() => {
    const track = streamRef.current?.getVideoTracks()[0];
    if (!track || !torchSupported) return;
    const next = !torchOn;
    void track
      .applyConstraints({
        advanced: [{ torch: next } as MediaTrackConstraintSet],
      })
      .then(() => {
        if (mountedRef.current) setTorchOn(next);
      })
      .catch(() => {
        // Driver rejected torch constraint
      });
  }, [torchOn, torchSupported]);

  const beginAnimatedClose = useCallback(
    (kind: "close" | "done") => {
      if (closingRef.current) return;
      closingRef.current = true;

      // Immediately release hardware camera track so indicator turns off right away
      stopStream();

      // Clear any inline drag transform so the CSS close transition takes over cleanly
      if (drawerRef.current) {
        drawerRef.current.style.transition = "";
        drawerRef.current.style.transform = "";
      }
      if (backdropRef.current) {
        backdropRef.current.style.transition = "";
        backdropRef.current.style.opacity = "";
      }

      if (mountedRef.current) {
        setIsEntered(false);
        setShowDiscardConfirm(false);
      }

      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
      }
      closeTimerRef.current = window.setTimeout(() => {
        closeTimerRef.current = null;
        const finalShots = kind === "done" ? [...shotsRef.current] : [];
        revokeAllThumbs();
        if (mountedRef.current) {
          setIsRendered(false);
          setMode("camera");
        }
        closingRef.current = false;
        if (kind === "done") {
          for (const shot of finalShots) {
            onCaptureRef.current(shot.file, {
              originalFile: shot.originalFile,
              cropRect: shot.cropRect,
              cropRotation: shot.cropRotation,
            });
          }
          onDoneRef.current();
        } else {
          onCloseRef.current();
        }
      }, DRAWER_ANIM_MS);
    },
    [revokeAllThumbs, stopStream]
  );

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      clearTimers();
      stopStream();
      revokeAllThumbs();
    };
  }, [clearTimers, revokeAllThumbs, stopStream]);

  // Lock background dashboard scrolling while the drawer is open
  useEffect(() => {
    if (!isRendered) return;
    return lockPageScroll();
  }, [isRendered]);

  // Coordinate smooth mount/enter and exit animation with `isOpen`
  useEffect(() => {
    if (isOpen) {
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
        closeTimerRef.current = null;
      }
      closingRef.current = false;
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
      stopStream();
      setIsEntered(false);
      closeTimerRef.current = window.setTimeout(() => {
        closeTimerRef.current = null;
        revokeAllThumbs();
        if (mountedRef.current) {
          setIsRendered(false);
        }
      }, DRAWER_ANIM_MS);
    }
  }, [isOpen, isRendered, revokeAllThumbs, stopStream]);

  const requestDismiss = useCallback(() => {
    if (closingRef.current) return;
    if (drawerRef.current) {
      drawerRef.current.style.transition = "";
      drawerRef.current.style.transform = "";
    }
    if (backdropRef.current) {
      backdropRef.current.style.transition = "";
      backdropRef.current.style.opacity = "";
    }
    if (shotsRef.current.length > 0) {
      setShowDiscardConfirm(true);
    } else {
      beginAnimatedClose("close");
    }
  }, [beginAnimatedClose]);

  // Intercept Android OS back gesture / navigation bar while Safe Camera is open
  // so students don't accidentally flush captured pages.
  useEffect(() => {
    if (!isOpen || typeof window === "undefined") return;

    if (!historyGuardPushedRef.current) {
      window.history.pushState({ __pgSafeCam: true }, "");
      historyGuardPushedRef.current = true;
    }

    const handlePopState = () => {
      if (closingRef.current) return;
      if (modeRef.current === "crop") {
        window.history.pushState({ __pgSafeCam: true }, "");
        setMode("review");
      } else if (modeRef.current === "review") {
        window.history.pushState({ __pgSafeCam: true }, "");
        setMode("camera");
      } else if (shotsRef.current.length > 0) {
        window.history.pushState({ __pgSafeCam: true }, "");
        setShowDiscardConfirm(true);
      } else {
        historyGuardPushedRef.current = false;
        closingFromPopstateRef.current = true;
        beginAnimatedClose("close");
      }
    };

    window.addEventListener("popstate", handlePopState);
    return () => {
      window.removeEventListener("popstate", handlePopState);
      if (
        historyGuardPushedRef.current &&
        !closingFromPopstateRef.current &&
        window.history.state?.__pgSafeCam
      ) {
        historyGuardPushedRef.current = false;
        window.history.back();
      } else {
        historyGuardPushedRef.current = false;
      }
      closingFromPopstateRef.current = false;
    };
  }, [isOpen, beginAnimatedClose]);

  const applyCameraZoom = useCallback((nextRaw: number) => {
    const caps = zoomCapsRef.current;
    const clamped = Math.max(caps.min, Math.min(caps.max, Math.round(nextRaw * 20) / 20));
    zoomLevelRef.current = clamped;
    setZoomLevel(clamped);

    if (caps.hardware) {
      const now = performance.now();
      if (now - lastZoomApplyTsRef.current < 35) return;
      lastZoomApplyTsRef.current = now;
      const track = streamRef.current?.getVideoTracks()[0];
      if (track) {
        void track
          .applyConstraints({
            advanced: [{ zoom: clamped } as MediaTrackConstraintSet],
          })
          .catch(() => {});
      }
    }
  }, []);

  const cycleZoomPreset = useCallback(() => {
    const caps = zoomCapsRef.current;
    const presets = [1, 1.5, 2].filter((z) => z >= caps.min && z <= caps.max);
    if (presets.length === 0) {
      presets.push(caps.min, Math.min(caps.max, Math.max(caps.min + 0.5, 2)));
    }
    const curr = zoomLevelRef.current;
    const next = presets.find((p) => p > curr + 0.08) ?? presets[0];
    lastZoomApplyTsRef.current = 0; // force immediate hardware apply on tap
    applyCameraZoom(next);
  }, [applyCameraZoom]);

  const handleViewfinderPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    pinchPointersRef.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pinchPointersRef.current.size === 2) {
      const pts = Array.from(pinchPointersRef.current.values());
      const dist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y);
      pinchStartRef.current = { dist: Math.max(10, dist), zoom: zoomLevelRef.current };
    }
  };

  const handleViewfinderPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!pinchPointersRef.current.has(e.pointerId)) return;
    pinchPointersRef.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pinchPointersRef.current.size === 2 && pinchStartRef.current) {
      const pts = Array.from(pinchPointersRef.current.values());
      const dist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y);
      const scale = dist / pinchStartRef.current.dist;
      applyCameraZoom(pinchStartRef.current.zoom * scale);
    }
  };

  const handleViewfinderPointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    pinchPointersRef.current.delete(e.pointerId);
    if (pinchPointersRef.current.size < 2) {
      pinchStartRef.current = null;
    }
  };

  // Reset session state cleanly when drawer opens/closes
  useEffect(() => {
    const resetZoom = () => {
      const defaultCaps = { min: 1, max: 3, hardware: false };
      zoomCapsRef.current = defaultCaps;
      setZoomCaps(defaultCaps);
      zoomLevelRef.current = 1;
      setZoomLevel(1);
      pinchPointersRef.current.clear();
      pinchStartRef.current = null;
    };
    if (!isOpen) {
      stopStream();
      prevModeRef.current = "camera";
      modeAnimClassRef.current = "";
      setMode("camera");
      setActiveShotId(null);
      setCapturedCount(0);
      setErrorMsg(null);
      setCapturing(false);
      setFlash(false);
      setTorchSupported(false);
      setTorchOn(false);
      resetZoom();
      setShowDiscardConfirm(false);
      revokeAllThumbs();
    } else {
      setMode("camera");
      setActiveShotId(null);
      setCapturedCount(0);
      setErrorMsg(null);
      setTorchSupported(false);
      setTorchOn(false);
      resetZoom();
      setShowDiscardConfirm(false);
      revokeAllThumbs();
    }
  }, [isOpen, revokeAllThumbs, stopStream]);

  // Start camera stream only while open AND in "camera" mode (stops during "review" to free RAM)
  useEffect(() => {
    if (!isOpen || mode !== "camera") {
      stopStream();
      return;
    }

    let cancelled = false;
    setErrorMsg(null);
    setStreamReady(false);
    setCameraAspectRatio(null);
    pinchPointersRef.current.clear();
    pinchStartRef.current = null;

    const startCamera = async () => {
      if (
        typeof navigator === "undefined" ||
        !navigator.mediaDevices ||
        typeof navigator.mediaDevices.getUserMedia !== "function"
      ) {
        setErrorMsg(
          "Your browser does not support Safe Camera. Please try Chrome or Firefox."
        );
        return;
      }

      try {
        awaitingPermissionRef.current = true;
        const stream = await navigator.mediaDevices.getUserMedia({
          video: {
            facingMode: { ideal: "environment" },
            // Request 4:3 (native phone camera sensor ratio) instead of 16:9 (1920x1080),
            // which silently crops ~25% of the FOV on Android and forces a taller drawer.
            width: { ideal: 1600 },
            height: { ideal: 1200 },
            aspectRatio: { ideal: 4 / 3 },
            resizeMode: { ideal: "none" },
          } as MediaTrackConstraints,
          audio: false,
        });
        awaitingPermissionRef.current = false;

        if (cancelled) {
          stream.getTracks().forEach((t) => t.stop());
          return;
        }

        streamRef.current = stream;

        // Lock to full/widest focal length (no digital zoom crop) when supported.
        const videoTrack = stream.getVideoTracks()[0];
        if (videoTrack && typeof videoTrack.getCapabilities === "function") {
          try {
            const caps = videoTrack.getCapabilities() as MediaTrackCapabilities & {
              zoom?: { min?: number; max?: number };
              torch?: boolean;
            };
            if (caps.torch === true && !cancelled) {
              setTorchSupported(true);
            }
            if (caps.zoom && typeof caps.zoom.min === "number") {
              const minZ = caps.zoom.min;
              const maxZ = Math.min(caps.zoom.max ?? 4, 4);
              const targetZoom = minZ <= 1 && maxZ >= 1 ? 1 : minZ;
              await videoTrack.applyConstraints({
                advanced: [{ zoom: targetZoom } as MediaTrackConstraintSet],
              });
              if (!cancelled) {
                const hwCaps = { min: minZ, max: Math.max(minZ, maxZ), hardware: true };
                zoomCapsRef.current = hwCaps;
                setZoomCaps(hwCaps);
                zoomLevelRef.current = targetZoom;
                setZoomLevel(targetZoom);
              }
            }
          } catch {
            // Best-effort only; some drivers reject zoom constraints.
          }
        }

        const video = videoRef.current;
        if (video) {
          video.srcObject = stream;
          await video.play().catch(() => {});
          if (video.videoWidth > 0 && video.videoHeight > 0 && !cancelled) {
            setCameraAspectRatio(`${video.videoWidth} / ${video.videoHeight}`);
          }
        }
        if (!cancelled) {
          setStreamReady(true);
        }
      } catch (err: any) {
        awaitingPermissionRef.current = false;
        if (cancelled) return;
        const name = err?.name || "";
        if (name === "NotAllowedError" || name === "PermissionDeniedError") {
          setErrorMsg(
            "Camera permission denied. Allow camera access in browser site settings and retry."
          );
        } else if (name === "NotFoundError" || name === "DevicesNotFoundError") {
          setErrorMsg("No rear camera was found on this device.");
        } else {
          setErrorMsg(
            "Could not start Safe Camera. Close other camera apps and try again."
          );
        }
      }
    };

    void startCamera();

    const handleVisibility = () => {
      // Android Chrome briefly marks the page hidden during the OS camera permission prompt;
      // do NOT tear down the modal while waiting for the user to tap Allow/Deny.
      if (awaitingPermissionRef.current) return;
      if (document.visibilityState === "hidden") {
        // Always release the live camera stream immediately to free video buffer RAM.
        stopStream();
        if (shotsRef.current.length > 0) {
          // Preserve captured shots in-memory with zero canvas burst while backgrounded.
          setMode("review");
        } else {
          revokeAllThumbs();
          onCloseRef.current();
        }
      }
    };

    const handleKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        requestDismiss();
      }
    };

    document.addEventListener("visibilitychange", handleVisibility);
    document.addEventListener("keydown", handleKeyDown);

    return () => {
      cancelled = true;
      document.removeEventListener("visibilitychange", handleVisibility);
      document.removeEventListener("keydown", handleKeyDown);
      stopStream();
    };
  }, [isOpen, mode, requestDismiss, revokeAllThumbs, stopStream]);

  // Lightweight pointer drag-down-to-dismiss handlers (direct DOM transform, 0 re-renders)
  const handleDragPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (closingRef.current) return;
    if (e.button !== 0 && e.pointerType === "mouse") return;
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // Ignore pointer capture errors
    }
    dragStateRef.current = {
      active: true,
      pointerId: e.pointerId,
      startY: e.clientY,
      lastY: e.clientY,
      lastTs: performance.now(),
      velocity: 0,
    };
    if (drawerRef.current) {
      drawerRef.current.style.transition = "none";
    }
    if (backdropRef.current) {
      backdropRef.current.style.transition = "none";
    }
  };

  const handleDragPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const state = dragStateRef.current;
    if (!state.active || state.pointerId !== e.pointerId) return;
    const dy = Math.max(0, e.clientY - state.startY);
    const now = performance.now();
    const dt = Math.max(1, now - state.lastTs);
    state.velocity = (e.clientY - state.lastY) / dt;
    state.lastY = e.clientY;
    state.lastTs = now;

    if (drawerRef.current) {
      drawerRef.current.style.transform = `translate3d(0, ${dy}px, 0)`;
    }
    if (backdropRef.current) {
      const progress = Math.min(1, dy / 360);
      backdropRef.current.style.opacity = String(Math.max(0.15, 1 - progress * 0.85));
    }
  };

  const handleDragPointerEnd = (e: React.PointerEvent<HTMLDivElement>) => {
    const state = dragStateRef.current;
    if (!state.active || state.pointerId !== e.pointerId) return;
    state.active = false;
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch {
      // Ignore release errors
    }

    const dy = Math.max(0, e.clientY - state.startY);
    const shouldDismiss = dy > DISMISS_DRAG_PX || (state.velocity > 0.65 && dy > 45);

    if (shouldDismiss) {
      requestDismiss();
    } else {
      if (drawerRef.current) {
        drawerRef.current.style.transition = "";
        drawerRef.current.style.transform = "translate3d(0, 0, 0)";
      }
      if (backdropRef.current) {
        backdropRef.current.style.transition = "";
        backdropRef.current.style.opacity = "1";
      }
    }
  };

  const slotsLeft = Math.max(0, remainingSlots - capturedCount);

  const pushThumbnailAndAnimate = useCallback((thumbDataUrl: string | null, seqId: number) => {
    if (!thumbDataUrl || !mountedRef.current) return;

    // Immediately mount flying <img> and start GPU-composited Web Animation
    // on the next frame (never blocked by 1080p encode).
    if (flyTimerRef.current !== null) {
      window.clearTimeout(flyTimerRef.current);
    }

    // Compute exact pixel delta once per shutter tap so the thumbnail lands
    // dead-center on the bottom-left stack at every viewport width & safe-area inset.
    let endDx = -134;
    let endDy = 240;
    const drawerEl = drawerRef.current;
    const targetEl = thumbTargetRef.current;
    if (drawerEl && targetEl) {
      const dRect = drawerEl.getBoundingClientRect();
      const tRect = targetEl.getBoundingClientRect();
      // Top card in the stack is w-11 (44px) x h-14 (56px) anchored at left edge of slot
      const targetCenterX = tRect.left - dRect.left + 22;
      const targetCenterY = tRect.top - dRect.top + tRect.height / 2;
      endDx = targetCenterX - dRect.width / 2;
      endDy = targetCenterY - dRect.height / 2;
    }

    setFlyingThumb({ id: seqId, url: thumbDataUrl });

    window.requestAnimationFrame(() => {
      const el = flyingImgRef.current;
      if (el && typeof el.animate === "function") {
        // Flying img is h-32 (128px) x w-24 (96px), anchored dead-center via -ml-12 -mt-16;
        // scale 44/96 ≈ 0.458 matches the landed w-11 (44px) x h-14 (56px) card size exactly.
        el.animate(
          [
            {
              transform: "translate3d(0px, 0px, 0) scale(1) rotate(0deg)",
              opacity: 0.96,
            },
            {
              transform: `translate3d(${endDx}px, ${endDy}px, 0) scale(0.458) rotate(0deg)`,
              opacity: 1,
            },
          ],
          {
            duration: FLY_DURATION_MS,
            easing: "cubic-bezier(0.22, 1, 0.36, 1)",
            fill: "forwards",
          }
        );
      }
    });

    flyTimerRef.current = window.setTimeout(() => {
      flyTimerRef.current = null;
      if (!mountedRef.current) return;
      setFlyingThumb((curr) => (curr && curr.id === seqId ? null : curr));

      // Keep at most MAX_STACK_THUMBS tiny data URLs (~2–3 KB each, <10 KB total)
      const kept = [{ id: seqId, url: thumbDataUrl }, ...thumbUrlsRef.current].slice(
        0,
        MAX_STACK_THUMBS
      );
      thumbUrlsRef.current = kept;
      setThumbs(kept);
    }, FLY_DURATION_MS + 10);
  }, []);

  const handleShutter = async () => {
    if (!streamReady || capturing || slotsLeft <= 0 || closingRef.current) return;
    const video = videoRef.current;
    if (!video || !video.videoWidth || !video.videoHeight) return;

    captureSeqRef.current += 1;
    const seqId = captureSeqRef.current;

    setCapturing(true);
    setFlash(true);
    if (flashTimerRef.current !== null) {
      window.clearTimeout(flashTimerRef.current);
    }
    flashTimerRef.current = window.setTimeout(() => {
      flashTimerRef.current = null;
      if (mountedRef.current) setFlash(false);
    }, 100);

    try {
      navigator.vibrate?.(20);
    } catch {
      // Ignore vibration failures
    }

    // 1. Grab tiny ~112px data URL synchronously (~1–2ms, ~2–3 KB) so the flying
    // thumbnail animation launches IMMEDIATELY with the flash instead of waiting
    // 150–400ms for the full-resolution JPEG encoder.
    let thumbDataUrl: string | null = null;
    const thumbCanvas = document.createElement("canvas");
    try {
      const vw = video.videoWidth;
      const vh = video.videoHeight;
      const scale = Math.min(1, THUMB_MAX_DIM / Math.max(vw, vh));
      thumbCanvas.width = Math.max(1, Math.round(vw * scale));
      thumbCanvas.height = Math.max(1, Math.round(vh * scale));
      const tCtx = thumbCanvas.getContext("2d");
      if (tCtx) {
        if (!zoomCapsRef.current.hardware && zoomLevelRef.current > 1.01) {
          const z = zoomLevelRef.current;
          const sw = vw / z;
          const sh = vh / z;
          tCtx.drawImage(video, (vw - sw) / 2, (vh - sh) / 2, sw, sh, 0, 0, thumbCanvas.width, thumbCanvas.height);
        } else {
          tCtx.drawImage(video, 0, 0, thumbCanvas.width, thumbCanvas.height);
        }
        thumbDataUrl = thumbCanvas.toDataURL("image/jpeg", THUMB_JPEG_QUALITY);
      }
    } finally {
      thumbCanvas.width = 0;
      thumbCanvas.height = 0;
    }

    setCapturedCount((c) => c + 1);
    pushThumbnailAndAnimate(thumbDataUrl, seqId);

    // Yield one frame so the flash + GPU flying animation begin smoothly before
    // full-resolution JPEG encoding touches the main thread.
    await new Promise<void>((resolve) => window.requestAnimationFrame(() => resolve()));

    // 2. Capture full-resolution JPEG for upload pipeline and release canvas immediately
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;

    try {
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      if (!zoomCapsRef.current.hardware && zoomLevelRef.current > 1.01) {
        const z = zoomLevelRef.current;
        const sw = video.videoWidth / z;
        const sh = video.videoHeight / z;
        ctx.drawImage(
          video,
          (video.videoWidth - sw) / 2,
          (video.videoHeight - sh) / 2,
          sw,
          sh,
          0,
          0,
          canvas.width,
          canvas.height
        );
      } else {
        ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      }

      const blob = await new Promise<Blob | null>((resolve) =>
        canvas.toBlob((b) => resolve(b), "image/jpeg", 0.85)
      );
      if (!blob || blob.size === 0) return;

      const file = new File([blob], `safe_scan_${Date.now()}_${seqId}.jpg`, {
        type: "image/jpeg",
      });

      const nextShot: SafeCameraShot = {
        id: seqId,
        originalFile: file,
        file,
        thumbDataUrl: thumbDataUrl || "",
        cropRect: { x: 0, y: 0, w: 1, h: 1 },
        cropRotation: 0,
      };
      const updatedShots = [...shotsRef.current, nextShot];
      shotsRef.current = updatedShots;
      if (mountedRef.current) {
        setShots(updatedShots);
      }
    } finally {
      canvas.width = 0;
      canvas.height = 0;
      if (mountedRef.current) {
        setCapturing(false);
      }
    }
  };

  const handleOpenReview = () => {
    if (shotsRef.current.length === 0 || capturing || closingRef.current) return;
    stopStream();
    const last = shotsRef.current[shotsRef.current.length - 1];
    if (last) setActiveShotId(last.id);
    setMode("review");
  };

  const handleOpenCrop = useCallback((shotId: number) => {
    setActiveShotId(shotId);
    setMode("crop");
  }, []);

  const handleSaveCrop = useCallback(
    (
      shotId: number,
      file: File,
      thumbDataUrl: string,
      cropRect: CropRect,
      cropRotation: number
    ) => {
      const updatedShots = shotsRef.current.map((s) =>
        s.id === shotId ? { ...s, file, thumbDataUrl, cropRect, cropRotation } : s
      );
      shotsRef.current = updatedShots;
      setShots(updatedShots);
      const nextThumbs = updatedShots
        .slice()
        .reverse()
        .slice(0, MAX_STACK_THUMBS)
        .map((s) => ({ id: s.id, url: s.thumbDataUrl }));
      thumbUrlsRef.current = nextThumbs;
      setThumbs(nextThumbs);
      setActiveShotId(shotId);
      setMode("review");
    },
    []
  );

  const handleReorderShots = useCallback((orderedIds: number[]) => {
    const byId = new Map(shotsRef.current.map((s) => [s.id, s]));
    const reordered: SafeCameraShot[] = [];
    for (const id of orderedIds) {
      const item = byId.get(id);
      if (item) {
        reordered.push(item);
        byId.delete(id);
      }
    }
    byId.forEach((item) => reordered.push(item));
    shotsRef.current = reordered;
    setShots(reordered);
    const nextThumbs = reordered
      .slice()
      .reverse()
      .slice(0, MAX_STACK_THUMBS)
      .map((s) => ({ id: s.id, url: s.thumbDataUrl }));
    thumbUrlsRef.current = nextThumbs;
    setThumbs(nextThumbs);
  }, []);

  const handleDeleteShot = useCallback((shotId: number) => {
    const updatedShots = shotsRef.current.filter((s) => s.id !== shotId);
    shotsRef.current = updatedShots;
    setShots(updatedShots);
    setCapturedCount(updatedShots.length);
    const nextThumbs = updatedShots
      .slice()
      .reverse()
      .slice(0, MAX_STACK_THUMBS)
      .map((s) => ({ id: s.id, url: s.thumbDataUrl }));
    thumbUrlsRef.current = nextThumbs;
    setThumbs(nextThumbs);
    if (updatedShots.length === 0) {
      setMode("camera");
    }
  }, []);

  if (!isRendered || typeof document === "undefined") return null;

  return createPortal(
    <div
      className="fixed inset-0 z-[9999] flex items-end justify-center"
      role="dialog"
      aria-modal="true"
      aria-label="Safe Camera"
    >
      {/* Lightweight backdrop fade (no backdrop-blur for low-RAM Android perf) */}
      <div
        ref={backdropRef}
        onClick={requestDismiss}
        aria-hidden="true"
        className={`absolute inset-0 bg-black/75 transition-opacity duration-250 ease-out will-change-[opacity] ${
          isEntered ? "opacity-100" : "opacity-0"
        }`}
      />

      {/* Gemini-style Rounded-Top Drawer: dynamically sized to the camera's natural aspect ratio in camera mode */}
      <div
        ref={drawerRef}
        style={
          mode === "camera" && cameraAspectRatio
            ? { aspectRatio: cameraAspectRatio }
            : undefined
        }
        className={`relative w-full max-w-lg rounded-t-3xl shadow-2xl overflow-hidden transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] will-change-transform ${
          mode !== "camera"
            ? "h-[75dvh] max-h-[760px] bg-surface text-ink"
            : cameraAspectRatio
            ? "min-h-[48dvh] max-h-[88dvh] bg-black text-white"
            : "h-[62dvh] max-h-[760px] bg-black text-white"
        } ${isEntered ? "translate-y-0" : "translate-y-full"}`}
      >
      {/* Reset slide animation class whenever drawer closes */}
      {mode === "crop" ? (
          (() => {
            const cropShot =
              shots.find((s) => s.id === activeShotId) ?? shots[shots.length - 1] ?? null;
            if (!cropShot) return null;
            return (
              <div key="stage-crop" className={`w-full h-full ${modeAnimClassRef.current}`}>
                <SafeCameraCropView
                  shot={cropShot}
                  onSave={handleSaveCrop}
                  onCancel={() => setMode("review")}
                />
              </div>
            );
          })()
        ) : mode === "review" ? (
          <div key="stage-review" className={`w-full h-full ${modeAnimClassRef.current}`}>
            <SafeCameraReviewView
              shots={shots}
              activeShotId={activeShotId}
              onSelectShot={setActiveShotId}
              slotsLeft={slotsLeft}
              onOpenCrop={handleOpenCrop}
              onReorderShots={handleReorderShots}
              onDeleteShot={handleDeleteShot}
              onBackToCamera={() => setMode("camera")}
              onDone={() => beginAnimatedClose("done")}
            />
          </div>
        ) : (
          <div key="stage-camera" className={`relative w-full h-full ${isEntered ? modeAnimClassRef.current : ""}`}>
        {/* Edge-to-edge live camera feed with isolated pinch-to-zoom (blocks PWA viewport zoom) */}
        {errorMsg ? (
          <div className="absolute inset-0 flex flex-col items-center justify-center px-6 text-center gap-2 bg-zinc-950">
            <AlertCircle className="h-7 w-7 text-amber-400" />
            <p className="text-xs text-zinc-200 leading-relaxed max-w-xs">{errorMsg}</p>
          </div>
        ) : (
          <div
            onPointerDown={handleViewfinderPointerDown}
            onPointerMove={handleViewfinderPointerMove}
            onPointerUp={handleViewfinderPointerUp}
            onPointerCancel={handleViewfinderPointerUp}
            style={{ touchAction: "none" }}
            className="absolute inset-0 overflow-hidden"
          >
            <video
              ref={videoRef}
              autoPlay
              playsInline
              muted
              onLoadedMetadata={(e) => {
                const v = e.currentTarget;
                if (v.videoWidth > 0 && v.videoHeight > 0) {
                  setCameraAspectRatio(`${v.videoWidth} / ${v.videoHeight}`);
                }
              }}
              style={
                !zoomCaps.hardware && zoomLevel > 1.01
                  ? { transform: `scale(${zoomLevel})` }
                  : undefined
              }
              className="absolute inset-0 w-full h-full object-cover bg-black transition-transform duration-75 ease-out"
            />
            {!streamReady && (
              <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-zinc-950/90">
                <Loader2 className="h-6 w-6 animate-spin text-white/80" />
                <span className="text-xs text-zinc-300">Starting camera...</span>
              </div>
            )}
            {flash && (
              <div
                className="absolute inset-0 bg-white/75 pointer-events-none transition-opacity duration-100"
                aria-hidden="true"
              />
            )}
          </div>
        )}

        {/* Subtle top gradient scrim for floating handle & buttons */}
        <div
          className="absolute inset-x-0 top-0 h-20 bg-gradient-to-b from-black/45 via-black/15 to-transparent pointer-events-none"
          aria-hidden="true"
        />

        {/* Drag-down gesture zone + floating pill handle */}
        <div
          onPointerDown={handleDragPointerDown}
          onPointerMove={handleDragPointerMove}
          onPointerUp={handleDragPointerEnd}
          onPointerCancel={handleDragPointerEnd}
          style={{ touchAction: "none" }}
          className="absolute inset-x-0 top-0 h-11 z-20 flex items-start justify-center pt-2.5 cursor-grab active:cursor-grabbing"
          aria-label="Drag down to close Safe Camera"
        >
          <div className="h-1 w-10 rounded-full bg-white/65 shadow-sm" aria-hidden="true" />
        </div>

        {/* Working floating top-left zoom toggle button (cycles 1× → 1.5× → 2×) */}
        {streamReady && !errorMsg && (
          <button
            type="button"
            onClick={cycleZoomPreset}
            aria-label={`Zoom ${zoomLevel.toFixed(1)}x. Tap to cycle zoom`}
            data-testid="safe-cam-zoom-btn"
            className="absolute top-3.5 left-4 z-30 h-9 min-w-[44px] px-2.5 rounded-full bg-black/45 hover:bg-black/65 active:scale-95 text-[11px] font-semibold text-white/95 border border-white/20 flex items-center justify-center transition-transform cursor-pointer tabular-nums"
          >
            {Number.isInteger(zoomLevel) ? `${zoomLevel}×` : `${zoomLevel.toFixed(1)}×`}
          </button>
        )}

        {/* Top-right controls: feature-detected Torch toggle + Close button */}
        <div className="absolute top-3.5 right-4 z-30 flex items-center gap-2">
          {torchSupported && streamReady && !errorMsg && (
            <button
              type="button"
              onClick={toggleTorch}
              aria-label={torchOn ? "Turn off flashlight" : "Turn on flashlight"}
              aria-pressed={torchOn}
              data-testid="safe-cam-torch-btn"
              className={`h-9 w-9 rounded-full active:scale-95 flex items-center justify-center transition-colors cursor-pointer border ${
                torchOn
                  ? "bg-amber-400 text-zinc-950 border-amber-200 shadow-lg"
                  : "bg-black/45 text-white/95 hover:bg-black/65 border-white/20"
              }`}
            >
              {torchOn ? <Zap className="h-4 w-4 fill-current" /> : <ZapOff className="h-4 w-4" />}
            </button>
          )}
          <button
            type="button"
            onClick={requestDismiss}
            aria-label="Close Safe Camera"
            className="h-9 w-9 rounded-full bg-black/40 text-white/95 hover:bg-black/60 active:scale-95 flex items-center justify-center transition-transform cursor-pointer border border-white/15"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Flying lightweight thumbnail (center -> bottom-left stack, GPU-only WAAPI) */}
        {flyingThumb && (
          <img
            ref={flyingImgRef}
            key={flyingThumb.id}
            src={flyingThumb.url}
            alt=""
            aria-hidden="true"
            className="absolute top-1/2 left-1/2 -ml-12 -mt-16 z-20 h-32 w-24 object-cover rounded-xl border-2 border-white shadow-xl pointer-events-none will-change-transform"
          />
        )}

        {/* Subtle bottom gradient scrim for floating controls */}
        <div
          className="absolute inset-x-0 bottom-0 h-32 bg-gradient-to-t from-black/60 via-black/20 to-transparent pointer-events-none"
          aria-hidden="true"
        />

        {/* Floating Bottom Controls: Stacked Thumbnail (Left) · Shutter (Center) · Tick (Right) */}
        <div className="absolute inset-x-0 bottom-0 z-30 px-6 pb-[max(1.25rem,env(safe-area-inset-bottom))] pt-4 grid grid-cols-3 items-center">
          {/* Left: Stacked Lightweight Thumbnail + Numeric Count Badge */}
          <div ref={thumbTargetRef} className="flex items-center justify-start">
            {capturedCount > 0 && (
              <button
                type="button"
                onClick={handleOpenReview}
                disabled={shots.length === 0 || capturing}
                aria-label={
                  capturedCount === 1
                    ? "Review and crop 1 picture"
                    : `Review and crop ${capturedCount} pictures`
                }
                data-testid="safe-cam-thumb-stack"
                className="relative h-14 w-12 cursor-pointer active:scale-95 transition-transform focus:outline-none disabled:cursor-default"
              >
                {thumbs
                  .slice()
                  .reverse()
                  .map((item, revIdx, arr) => {
                    const depthFromTop = arr.length - 1 - revIdx;
                    const t = STACK_TRANSFORMS[Math.min(depthFromTop, STACK_TRANSFORMS.length - 1)];
                    return (
                      <img
                        key={item.id}
                        src={item.url}
                        alt=""
                        className="absolute inset-0 h-14 w-11 object-cover rounded-lg border-2 border-white/90 shadow-md bg-zinc-900 will-change-transform pointer-events-none"
                        style={{
                          transform: t,
                          zIndex: revIdx + 1,
                        }}
                      />
                    );
                  })}
                {/* Numeric count badge pill */}
                <span
                  data-testid="safe-cam-thumb-count"
                  className="absolute -top-2 -right-1 z-20 min-w-[22px] h-[22px] px-1.5 rounded-full bg-primary text-white text-[11px] font-bold flex items-center justify-center shadow-md border border-white/80"
                >
                  {capturedCount}
                </span>
              </button>
            )}
          </div>

          {/* Center: Shutter Button */}
          <div className="flex items-center justify-center">
            <button
              type="button"
              disabled={!streamReady || capturing || slotsLeft <= 0 || Boolean(errorMsg)}
              onClick={handleShutter}
              aria-label="Capture page"
              className="h-[72px] w-[72px] rounded-full border-[3px] border-white flex items-center justify-center active:scale-95 transition-transform disabled:opacity-35 disabled:pointer-events-none cursor-pointer shadow-lg bg-black/15"
            >
              <span className="h-14 w-14 rounded-full bg-white block" />
            </button>
          </div>

          {/* Right: Green Tick opens Crop/Review drawer BEFORE attaching to submission */}
          <div className="flex items-center justify-end">
            <button
              type="button"
              onClick={handleOpenReview}
              disabled={capturedCount === 0 && !errorMsg}
              aria-label="Review and crop captured pages"
              className={`h-12 w-12 rounded-full flex items-center justify-center transition-transform active:scale-95 cursor-pointer border ${
                capturedCount > 0
                  ? "bg-primary border-primary/80 text-white shadow-lg"
                  : "bg-black/35 border-white/20 text-white/45 cursor-not-allowed pointer-events-none"
              }`}
            >
              <Check className="h-5 w-5" strokeWidth={2.5} />
            </button>
          </div>
        </div>
        {showDiscardConfirm && (
          <div className="absolute inset-x-4 bottom-24 z-50 rounded-2xl bg-zinc-900/95 border border-white/15 shadow-2xl px-4 py-3 flex items-center justify-between gap-3">
            <span className="text-xs font-medium text-white">
              Discard {shots.length} photo{shots.length === 1 ? "" : "s"}?
            </span>
            <div className="flex items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={() => setShowDiscardConfirm(false)}
                className="px-3 py-1.5 rounded-full bg-white/10 hover:bg-white/20 text-xs font-semibold text-white cursor-pointer"
              >
                Keep
              </button>
              <button
                type="button"
                onClick={() => beginAnimatedClose("close")}
                className="px-3 py-1.5 rounded-full bg-red-500 hover:bg-red-400 text-xs font-semibold text-white cursor-pointer"
              >
                Discard
              </button>
            </div>
          </div>
        )}
          </div>
        )}
      </div>
    </div>,
    document.body
  );
}
