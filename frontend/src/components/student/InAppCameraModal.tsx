"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AlertCircle, Check, Loader2, X } from "lucide-react";

interface InAppCameraModalProps {
  isOpen: boolean;
  remainingSlots: number;
  onCapture: (file: File) => void;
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
  "rotate(-8deg) translate3d(-6px, -2px, 0)",
  "rotate(6deg) translate3d(-11px, -5px, 0)",
];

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

  const [isRendered, setIsRendered] = useState(false);
  const [isEntered, setIsEntered] = useState(false);
  const [streamReady, setStreamReady] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [capturedCount, setCapturedCount] = useState(0);
  const [capturing, setCapturing] = useState(false);
  const [flash, setFlash] = useState(false);
  const [zoomLockedLabel, setZoomLockedLabel] = useState<string | null>(null);
  const [thumbs, setThumbs] = useState<ThumbItem[]>([]);
  const [flyingThumb, setFlyingThumb] = useState<{
    id: number;
    url: string;
    active: boolean;
  } | null>(null);

  const revokeAllThumbs = useCallback(() => {
    const items = thumbUrlsRef.current;
    for (const item of items) {
      try {
        URL.revokeObjectURL(item.url);
      } catch {
        // Ignore revoke errors
      }
    }
    thumbUrlsRef.current = [];
    if (mountedRef.current) {
      setThumbs([]);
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
    }
  }, []);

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
      }

      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
      }
      closeTimerRef.current = window.setTimeout(() => {
        closeTimerRef.current = null;
        revokeAllThumbs();
        if (mountedRef.current) {
          setIsRendered(false);
        }
        closingRef.current = false;
        if (kind === "done") {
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

  // Start camera stream while modal is open
  useEffect(() => {
    if (!isOpen) {
      stopStream();
      setCapturedCount(0);
      setErrorMsg(null);
      setCapturing(false);
      setFlash(false);
      setZoomLockedLabel(null);
      return;
    }

    let cancelled = false;
    setErrorMsg(null);
    setStreamReady(false);
    setCapturedCount(0);
    setZoomLockedLabel(null);
    revokeAllThumbs();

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
            width: { ideal: 1920 },
            height: { ideal: 1080 },
          },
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
            };
            if (caps.zoom && typeof caps.zoom.min === "number") {
              const targetZoom =
                caps.zoom.min <= 1 && (caps.zoom.max ?? 1) >= 1 ? 1 : caps.zoom.min;
              await videoTrack.applyConstraints({
                advanced: [{ zoom: targetZoom } as MediaTrackConstraintSet],
              });
              if (!cancelled) {
                setZoomLockedLabel("1×");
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
      if (document.visibilityState === "hidden" && streamRef.current) {
        stopStream();
        revokeAllThumbs();
        onCloseRef.current();
      }
    };

    const handleKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        beginAnimatedClose("close");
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
  }, [isOpen, beginAnimatedClose, revokeAllThumbs, stopStream]);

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
      beginAnimatedClose("close");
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

  const pushThumbnailAndAnimate = useCallback((thumbBlob: Blob | null, seqId: number) => {
    if (!thumbBlob || thumbBlob.size === 0 || !mountedRef.current) return;
    const url = URL.createObjectURL(thumbBlob);

    // Trigger lightweight GPU flying thumbnail from center -> bottom-right stack
    if (flyTimerRef.current !== null) {
      window.clearTimeout(flyTimerRef.current);
    }
    setFlyingThumb({ id: seqId, url, active: false });
    window.requestAnimationFrame(() => {
      window.requestAnimationFrame(() => {
        if (mountedRef.current) {
          setFlyingThumb((curr) =>
            curr && curr.id === seqId ? { ...curr, active: true } : curr
          );
        }
      });
    });

    flyTimerRef.current = window.setTimeout(() => {
      flyTimerRef.current = null;
      if (!mountedRef.current) {
        URL.revokeObjectURL(url);
        return;
      }
      setFlyingThumb((curr) => (curr && curr.id === seqId ? null : curr));

      // Keep at most MAX_STACK_THUMBS tiny URLs alive; revoke evicted ones immediately
      const next = [{ id: seqId, url }, ...thumbUrlsRef.current];
      const kept = next.slice(0, MAX_STACK_THUMBS);
      const evicted = next.slice(MAX_STACK_THUMBS);
      for (const item of evicted) {
        try {
          URL.revokeObjectURL(item.url);
        } catch {
          // Ignore revoke errors
        }
      }
      thumbUrlsRef.current = kept;
      setThumbs(kept);
    }, 260);
  }, []);

  const handleShutter = async () => {
    if (!streamReady || capturing || slotsLeft <= 0 || closingRef.current) return;
    const video = videoRef.current;
    if (!video || !video.videoWidth || !video.videoHeight) return;

    setCapturing(true);
    setFlash(true);
    if (flashTimerRef.current !== null) {
      window.clearTimeout(flashTimerRef.current);
    }
    flashTimerRef.current = window.setTimeout(() => {
      flashTimerRef.current = null;
      if (mountedRef.current) setFlash(false);
    }, 110);

    try {
      navigator.vibrate?.(20);
    } catch {
      // Ignore vibration failures
    }

    // 1. Capture tiny lightweight thumbnail (~2–4 KB) for the flying stack animation
    let thumbBlob: Blob | null = null;
    const thumbCanvas = document.createElement("canvas");
    try {
      const vw = video.videoWidth;
      const vh = video.videoHeight;
      const scale = Math.min(1, THUMB_MAX_DIM / Math.max(vw, vh));
      thumbCanvas.width = Math.max(1, Math.round(vw * scale));
      thumbCanvas.height = Math.max(1, Math.round(vh * scale));
      const tCtx = thumbCanvas.getContext("2d");
      if (tCtx) {
        tCtx.drawImage(video, 0, 0, thumbCanvas.width, thumbCanvas.height);
        thumbBlob = await new Promise<Blob | null>((resolve) =>
          thumbCanvas.toBlob((b) => resolve(b), "image/jpeg", THUMB_JPEG_QUALITY)
        );
      }
    } finally {
      thumbCanvas.width = 0;
      thumbCanvas.height = 0;
    }

    // 2. Capture full-resolution JPEG for upload pipeline and release canvas immediately
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;

    try {
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

      const blob = await new Promise<Blob | null>((resolve) =>
        canvas.toBlob((b) => resolve(b), "image/jpeg", 0.85)
      );
      if (!blob || blob.size === 0) return;

      captureSeqRef.current += 1;
      const seqId = captureSeqRef.current;
      const file = new File([blob], `safe_scan_${Date.now()}_${seqId}.jpg`, {
        type: "image/jpeg",
      });

      setCapturedCount((c) => c + 1);
      pushThumbnailAndAnimate(thumbBlob, seqId);
      onCapture(file);
    } finally {
      canvas.width = 0;
      canvas.height = 0;
      if (mountedRef.current) {
        setCapturing(false);
      }
    }
  };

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
        onClick={() => beginAnimatedClose("close")}
        aria-hidden="true"
        className={`absolute inset-0 bg-black/75 transition-opacity duration-250 ease-out will-change-[opacity] ${
          isEntered ? "opacity-100" : "opacity-0"
        }`}
      />

      {/* Full-bleed Gemini-style Rounded-Top Drawer (75dvh) */}
      <div
        ref={drawerRef}
        className={`relative w-full max-w-lg h-[75dvh] max-h-[760px] rounded-t-3xl bg-black text-white shadow-2xl overflow-hidden transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] will-change-transform ${
          isEntered ? "translate-y-0" : "translate-y-full"
        }`}
      >
        {/* Edge-to-edge live camera feed */}
        {errorMsg ? (
          <div className="absolute inset-0 flex flex-col items-center justify-center px-6 text-center gap-2 bg-zinc-950">
            <AlertCircle className="h-7 w-7 text-amber-400" />
            <p className="text-xs text-zinc-200 leading-relaxed max-w-xs">{errorMsg}</p>
          </div>
        ) : (
          <>
            <video
              ref={videoRef}
              autoPlay
              playsInline
              muted
              className="absolute inset-0 w-full h-full object-cover bg-black"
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
          </>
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

        {/* Minimal floating top-left zoom pill (when supported) */}
        {zoomLockedLabel && !errorMsg && (
          <div className="absolute top-4 left-4 z-30 pointer-events-none">
            <span className="inline-flex items-center text-[11px] font-semibold px-2 py-0.5 rounded-full bg-black/40 text-white/95 border border-white/15">
              {zoomLockedLabel}
            </span>
          </div>
        )}

        {/* Minimal floating top-right Close button */}
        <button
          type="button"
          onClick={() => beginAnimatedClose("close")}
          aria-label="Close Safe Camera"
          className="absolute top-3.5 right-4 z-30 h-9 w-9 rounded-full bg-black/40 text-white/95 hover:bg-black/60 active:scale-95 flex items-center justify-center transition-transform cursor-pointer border border-white/15"
        >
          <X className="h-4 w-4" />
        </button>

        {/* Flying lightweight thumbnail (center -> bottom-right stack, GPU-only transform) */}
        {flyingThumb && (
          <div
            aria-hidden="true"
            className="absolute inset-0 z-20 flex items-center justify-center pointer-events-none"
          >
            <img
              src={flyingThumb.url}
              alt=""
              className="h-28 w-20 object-cover rounded-lg border-2 border-white shadow-xl will-change-transform"
              style={{
                transition: "transform 250ms cubic-bezier(0.22, 1, 0.36, 1), opacity 250ms ease-out",
                transform: flyingThumb.active
                  ? "translate3d(118px, 210px, 0) scale(0.36) rotate(4deg)"
                  : "translate3d(0px, -12px, 0) scale(1) rotate(0deg)",
                opacity: flyingThumb.active ? 0.85 : 1,
              }}
            />
          </div>
        )}

        {/* Subtle bottom gradient scrim for floating controls */}
        <div
          className="absolute inset-x-0 bottom-0 h-32 bg-gradient-to-t from-black/60 via-black/20 to-transparent pointer-events-none"
          aria-hidden="true"
        />

        {/* Floating Bottom Controls: Tick (Left) · Shutter (Center) · Stacked Thumbnail (Right) */}
        <div className="absolute inset-x-0 bottom-0 z-30 px-6 pb-[max(1.25rem,env(safe-area-inset-bottom))] pt-4 grid grid-cols-3 items-center">
          {/* Left: Tick / Finalize Button */}
          <div className="flex items-center justify-start">
            <button
              type="button"
              onClick={() => beginAnimatedClose("done")}
              disabled={capturedCount === 0 && !errorMsg}
              aria-label="Done capturing"
              className={`h-12 w-12 rounded-full flex items-center justify-center transition-transform active:scale-95 cursor-pointer border ${
                capturedCount > 0
                  ? "bg-emerald-500 border-emerald-300/60 text-white shadow-lg"
                  : "bg-black/35 border-white/20 text-white/45 cursor-not-allowed pointer-events-none"
              }`}
            >
              <Check className="h-5 w-5" strokeWidth={2.5} />
            </button>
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

          {/* Right: Stacked Lightweight Thumbnail + Numeric Count Badge */}
          <div className="flex items-center justify-end">
            {capturedCount === 0 ? (
              <div
                aria-label={`${slotsLeft} slots left`}
                className="h-12 px-3 rounded-full bg-black/35 border border-white/20 flex items-center justify-center text-[11px] font-medium text-white/85"
              >
                {slotsLeft} left
              </div>
            ) : (
              <div
                aria-label={
                  capturedCount === 1
                    ? "1 picture taken"
                    : `${capturedCount} pictures taken`
                }
                data-testid="safe-cam-thumb-stack"
                className="relative h-14 w-12"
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
                        className="absolute inset-0 h-14 w-11 object-cover rounded-lg border-2 border-white/90 shadow-md bg-zinc-900 will-change-transform"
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
                  className="absolute -top-2 -right-1 z-20 min-w-[22px] h-[22px] px-1.5 rounded-full bg-emerald-500 text-white text-[11px] font-bold flex items-center justify-center shadow-md border border-white/80"
                >
                  {capturedCount}
                </span>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>,
    document.body
  );
}
