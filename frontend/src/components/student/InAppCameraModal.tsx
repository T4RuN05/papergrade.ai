"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AlertCircle, Camera, Check, Loader2, X } from "lucide-react";

interface InAppCameraModalProps {
  isOpen: boolean;
  remainingSlots: number;
  onCapture: (file: File) => void;
  onDone: () => void;
  onClose: () => void;
}

/**
 * Gemini-style bottom drawer (75dvh) in-app camera for low-RAM Android devices
 * where launching the external Camera app via <input capture="environment">
 * triggers Android's Low Memory Killer and reloads the browser tab.
 *
 * - Uses object-contain + min zoom capability so the full focal length is shown.
 * - Stays open for rapid multi-page capture, pushing each shot to the background queue.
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
  const streamRef = useRef<MediaStream | null>(null);
  const captureSeqRef = useRef(0);
  const mountedRef = useRef(true);
  const awaitingPermissionRef = useRef(false);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  const [streamReady, setStreamReady] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [capturedCount, setCapturedCount] = useState(0);
  const [capturing, setCapturing] = useState(false);
  const [flash, setFlash] = useState(false);
  const [zoomLockedLabel, setZoomLockedLabel] = useState<string | null>(null);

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

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      stopStream();
    };
  }, [stopStream]);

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
              const targetZoom = caps.zoom.min <= 1 && (caps.zoom.max ?? 1) >= 1 ? 1 : caps.zoom.min;
              await videoTrack.applyConstraints({
                advanced: [{ zoom: targetZoom } as MediaTrackConstraintSet],
              });
              if (!cancelled) {
                setZoomLockedLabel("1× Full");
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
        onCloseRef.current();
      }
    };

    const handleKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        stopStream();
        onCloseRef.current();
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
  }, [isOpen, stopStream]);

  const slotsLeft = Math.max(0, remainingSlots - capturedCount);

  const handleShutter = async () => {
    if (!streamReady || capturing || slotsLeft <= 0) return;
    const video = videoRef.current;
    if (!video || !video.videoWidth || !video.videoHeight) return;

    setCapturing(true);
    setFlash(true);
    window.setTimeout(() => {
      if (mountedRef.current) setFlash(false);
    }, 120);

    try {
      navigator.vibrate?.(25);
    } catch {
      // Ignore vibration failures
    }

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
      const file = new File(
        [blob],
        `safe_scan_${Date.now()}_${captureSeqRef.current}.jpg`,
        { type: "image/jpeg" }
      );

      setCapturedCount((c) => c + 1);
      onCapture(file);
    } finally {
      // Release backing store immediately after snapshot
      canvas.width = 0;
      canvas.height = 0;
      if (mountedRef.current) {
        setCapturing(false);
      }
    }
  };

  const handleFinalize = () => {
    stopStream();
    onDone();
  };

  const handleDismiss = () => {
    stopStream();
    onClose();
  };

  if (!isOpen || typeof document === "undefined") return null;

  return createPortal(
    <div
      className="fixed inset-0 z-[9999] bg-black/75 flex items-end justify-center"
      role="dialog"
      aria-modal="true"
      aria-label="Safe Camera"
    >
      <div className="w-full max-w-lg h-[75dvh] max-h-[760px] rounded-t-2xl bg-zinc-950 text-white border-t border-white/10 shadow-2xl flex flex-col overflow-hidden">
        {/* Drawer Handle & Header */}
        <div className="shrink-0 px-4 pt-2 pb-2.5 border-b border-white/10 flex flex-col gap-1.5 bg-zinc-950">
          <div className="mx-auto h-1 w-10 rounded-full bg-white/25" aria-hidden="true" />
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <Camera className="h-4 w-4 text-emerald-400 shrink-0" />
              <span className="text-xs font-semibold tracking-tight truncate">
                Safe Camera
              </span>
              {zoomLockedLabel && (
                <span className="text-[10px] font-medium px-1.5 py-0.5 rounded bg-white/10 text-zinc-200 shrink-0">
                  {zoomLockedLabel}
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={handleDismiss}
              aria-label="Close Safe Camera"
              className="p-1.5 rounded-full text-zinc-300 hover:text-white hover:bg-white/10 transition-colors cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Full-FOV Viewfinder (object-contain avoids zoom/crop) */}
        <div className="relative flex-1 min-h-0 bg-black flex items-center justify-center overflow-hidden">
          {errorMsg ? (
            <div className="px-6 text-center space-y-2 max-w-xs">
              <AlertCircle className="h-7 w-7 text-amber-400 mx-auto" />
              <p className="text-xs text-zinc-200 leading-relaxed">{errorMsg}</p>
            </div>
          ) : (
            <>
              <video
                ref={videoRef}
                autoPlay
                playsInline
                muted
                className="w-full h-full object-contain bg-black"
              />
              {!streamReady && (
                <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-black/80">
                  <Loader2 className="h-6 w-6 animate-spin text-white/80" />
                  <span className="text-xs text-zinc-300">Starting camera...</span>
                </div>
              )}
              {flash && (
                <div
                  className="absolute inset-0 bg-white/75 pointer-events-none"
                  aria-hidden="true"
                />
              )}
            </>
          )}
        </div>

        {/* Bottom Controls: Count (Left) · Shutter (Center) · Tick (Right) */}
        <div className="shrink-0 px-5 pt-3.5 pb-[max(1rem,env(safe-area-inset-bottom))] bg-zinc-950 border-t border-white/10 grid grid-cols-3 items-center gap-2">
          {/* Left: Live Captured Count */}
          <div className="flex items-center justify-start min-w-0">
            <span
              className={`inline-flex items-center gap-1.5 text-[11px] font-semibold px-2.5 py-1.5 rounded-full border truncate ${
                capturedCount > 0
                  ? "bg-emerald-500/15 border-emerald-400/35 text-emerald-300"
                  : "bg-white/5 border-white/10 text-zinc-300"
              }`}
            >
              {capturing && <Loader2 className="h-3 w-3 animate-spin shrink-0" />}
              <span className="truncate">
                {capturedCount === 0
                  ? `${slotsLeft} left`
                  : capturedCount === 1
                  ? "1 picture taken"
                  : `${capturedCount} pictures taken`}
              </span>
            </span>
          </div>

          {/* Center: Shutter Button */}
          <div className="flex items-center justify-center">
            <button
              type="button"
              disabled={!streamReady || capturing || slotsLeft <= 0 || Boolean(errorMsg)}
              onClick={handleShutter}
              aria-label="Capture page"
              className="h-16 w-16 rounded-full border-[3px] border-white flex items-center justify-center active:scale-95 transition-transform disabled:opacity-35 disabled:pointer-events-none cursor-pointer"
            >
              <span className="h-12 w-12 rounded-full bg-white block" />
            </button>
          </div>

          {/* Right: Tick / Finalize Button */}
          <div className="flex items-center justify-end">
            <button
              type="button"
              onClick={handleFinalize}
              disabled={capturedCount === 0 && !errorMsg}
              aria-label="Done capturing"
              className={`h-11 w-11 rounded-full flex items-center justify-center transition-all cursor-pointer ${
                capturedCount > 0
                  ? "bg-emerald-500 text-white hover:bg-emerald-400 shadow-lg active:scale-95"
                  : "bg-white/10 text-zinc-500 cursor-not-allowed pointer-events-none"
              }`}
            >
              <Check className="h-5 w-5" strokeWidth={2.5} />
            </button>
          </div>
        </div>
      </div>
    </div>,
    document.body
  );
}
