"use client";

import React, {
  createContext,
  useContext,
  useState,
  useEffect,
  useCallback,
  useMemo,
  useRef,
} from "react";
import { createPortal } from "react-dom";
import { usePathname } from "next/navigation";
import {
  CheckCircle2,
  AlertCircle,
  AlertTriangle,
  Info,
  Loader2,
  X,
} from "lucide-react";

export type ToastType = "success" | "error" | "warning" | "info" | "loading";

export interface ToastAction {
  label: string;
  onClick: () => void;
}

export interface ToastOptions {
  title?: string;
  duration?: number; // in milliseconds; 0 or Infinity for persistent
  action?: ToastAction;
  reverse?: boolean; // reverse loading countdown (100% -> 0%, defaults to true)
  origin?: "left" | "right"; // origin anchor for progress animation (defaults to 'left')
}

export interface ToastItem extends ToastOptions {
  id: string;
  type: ToastType;
  message: string;
  createdAt: number;
}

interface ToastContextType {
  toasts: ToastItem[];
  showToast: (type: ToastType, message: string, options?: ToastOptions) => string;
  dismissToast: (id: string) => void;
  dismissAll: () => void;
  toast: {
    success: (message: string, options?: ToastOptions) => string;
    error: (message: string, options?: ToastOptions) => string;
    warning: (message: string, options?: ToastOptions) => string;
    info: (message: string, options?: ToastOptions) => string;
    loading: (message: string, options?: ToastOptions) => string;
    dismiss: (id: string) => void;
    dismissAll: () => void;
    promise: <T>(
      promise: Promise<T>,
      messages: {
        loading: string;
        success: string | ((data: T) => string);
        error: string | ((err: any) => string);
      },
      options?: ToastOptions
    ) => Promise<T>;
  };
}

const ToastContext = createContext<ToastContextType | undefined>(undefined);

const QUEUED_TOAST_KEY = "pg_queued_toast";

/**
 * Queue a toast to be displayed immediately after a full page redirect or reload
 * (e.g. after login / logout when using window.location.href)
 */
export function queueToast(toastData: {
  type: ToastType;
  message: string;
  title?: string;
  duration?: number;
  reverse?: boolean;
  origin?: "left" | "right";
}) {
  if (typeof window !== "undefined") {
    try {
      sessionStorage.setItem(QUEUED_TOAST_KEY, JSON.stringify(toastData));
      localStorage.setItem(QUEUED_TOAST_KEY, JSON.stringify(toastData));
    } catch {
      // Storage unavailable or disabled
    }
  }
}

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const dismissAll = useCallback(() => {
    setToasts([]);
  }, []);

  const showToast = useCallback(
    (type: ToastType, message: string, options?: ToastOptions): string => {
      const id = "toast_" + Math.random().toString(36).substring(2, 9);
      const newToast: ToastItem = {
        id,
        type,
        message,
        title: options?.title,
        duration: options?.duration !== undefined ? options.duration : type === "loading" ? 0 : 4000,
        action: options?.action,
        reverse: options?.reverse !== undefined ? options.reverse : true,
        origin: options?.origin || "left",
        createdAt: Date.now(),
      };

      setToasts((prev) => {
        // Keep up to 5 concurrent toasts to prevent clutter
        const filtered = prev.slice(-4);
        return [...filtered, newToast];
      });

      return id;
    },
    []
  );

  const pathname = usePathname();
  const queuedToastTimerRef = useRef<NodeJS.Timeout | null>(null);

  const processQueuedToast = useCallback(() => {
    if (typeof window === "undefined") return;
    try {
      const queued =
        sessionStorage.getItem(QUEUED_TOAST_KEY) ||
        localStorage.getItem(QUEUED_TOAST_KEY);
      if (queued) {
        sessionStorage.removeItem(QUEUED_TOAST_KEY);
        localStorage.removeItem(QUEUED_TOAST_KEY);
        const parsed = JSON.parse(queued);
        if (parsed && parsed.message) {
          if (queuedToastTimerRef.current) clearTimeout(queuedToastTimerRef.current);
          queuedToastTimerRef.current = setTimeout(() => {
            showToast(parsed.type || "info", parsed.message, {
              title: parsed.title,
              duration: parsed.duration || 4500,
              reverse: parsed.reverse,
              origin: parsed.origin,
            });
            queuedToastTimerRef.current = null;
          }, 80);
        }
      }
    } catch {
      // Ignore parse error
    }
  }, [showToast]);

  // Cleanup queued toast timer on unmount
  useEffect(() => {
    return () => {
      if (queuedToastTimerRef.current) {
        clearTimeout(queuedToastTimerRef.current);
      }
    };
  }, []);

  // Check for queued toast on initial mount, route change, and storage events
  useEffect(() => {
    processQueuedToast();
  }, [pathname, processQueuedToast]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const handleStorage = (e: StorageEvent) => {
      if (e.key === QUEUED_TOAST_KEY && e.newValue) {
        processQueuedToast();
      }
    };
    window.addEventListener("storage", handleStorage);
    return () => window.removeEventListener("storage", handleStorage);
  }, [processQueuedToast]);

  const toast = useMemo(
    () => ({
      success: (message: string, options?: ToastOptions) =>
        showToast("success", message, options),
      error: (message: string, options?: ToastOptions) =>
        showToast("error", message, options),
      warning: (message: string, options?: ToastOptions) =>
        showToast("warning", message, options),
      info: (message: string, options?: ToastOptions) =>
        showToast("info", message, options),
      loading: (message: string, options?: ToastOptions) =>
        showToast("loading", message, options),
      dismiss: dismissToast,
      dismissAll,
      promise: async <T,>(
        promise: Promise<T>,
        messages: {
          loading: string;
          success: string | ((data: T) => string);
          error: string | ((err: any) => string);
        },
        options?: ToastOptions
      ): Promise<T> => {
        const toastId = showToast("loading", messages.loading, {
          ...options,
          duration: 0,
        });

        try {
          const result = await promise;
          dismissToast(toastId);
          const successMsg =
            typeof messages.success === "function"
              ? messages.success(result)
              : messages.success;
          showToast("success", successMsg, options);
          return result;
        } catch (err: any) {
          dismissToast(toastId);
          const errorMsg =
            typeof messages.error === "function"
              ? messages.error(err)
              : messages.error || err?.message || "Operation failed";
          showToast("error", errorMsg, options);
          throw err;
        }
      },
    }),
    [showToast, dismissToast, dismissAll]
  );

  const [isClientMounted, setIsClientMounted] = useState(false);
  useEffect(() => {
    setIsClientMounted(true);
  }, []);

  const contextValue = useMemo(
    () => ({
      toasts,
      showToast,
      dismissToast,
      dismissAll,
      toast,
    }),
    [toasts, showToast, dismissToast, dismissAll, toast]
  );

  return (
    <ToastContext.Provider value={contextValue}>
      {children}
      {isClientMounted && typeof document !== "undefined"
        ? createPortal(
            <ToastContainer toasts={toasts} onDismiss={dismissToast} />,
            document.body
          )
        : null}
    </ToastContext.Provider>
  );
}

export function useToast() {
  const context = useContext(ToastContext);
  if (!context) {
    throw new Error("useToast must be used within a ToastProvider");
  }
  return context;
}

const SWIPE_DISMISS_PX = 72;
const SWIPE_VELOCITY_THRESHOLD = 0.45; // px/ms

/**
 * Toast item component designed according to Notion Design System:
 * - Surface #ffffff with hairline border #e6e6e6
 * - Level-1 / Level-2 layered micro-shadow
 * - NotionInter typography and Sticker palette accents
 * - Stacked deck: only the front toast (depth === 0) runs its timer and accepts swipe
 * - Bidirectional horizontal swipe-to-dismiss on mobile/PWA
 */
function ToastCard({
  toast,
  depth,
  totalCount,
  frontHeight,
  isDesktop,
  onFrontResize,
  onDismiss,
}: {
  toast: ToastItem;
  depth: number;
  totalCount: number;
  frontHeight: number;
  isDesktop: boolean;
  onFrontResize: (height: number) => void;
  onDismiss: (id: string) => void;
}) {
  const isFront = depth === 0;
  const isLocked =
    toast.type === "loading" || toast.duration === 0 || toast.duration === Infinity;
  const cardRef = useRef<HTMLDivElement | null>(null);
  const [isHovered, setIsHovered] = useState(false);
  const [isExiting, setIsExiting] = useState(false);
  const [exitDir, setExitDir] = useState<-1 | 0 | 1>(0);
  const [isDragging, setIsDragging] = useState(false);
  const [dragX, setDragX] = useState(0);
  const [hasEntered, setHasEntered] = useState(false);

  const remainingTimeRef = useRef<number>(toast.duration || 4000);
  const startTimeRef = useRef<number>(Date.now());
  const timerRef = useRef<NodeJS.Timeout | null>(null);
  const dismissFiredRef = useRef(false);
  const dragRef = useRef({
    active: false,
    horizontal: false,
    startX: 0,
    startY: 0,
    startTime: 0,
    dx: 0,
  });

  useEffect(() => {
    const raf = requestAnimationFrame(() => setHasEntered(true));
    return () => cancelAnimationFrame(raf);
  }, []);

  // Measure the front toast height on mobile so behind cards always match its silhouette
  // and can never hide completely behind a taller front toast.
  useEffect(() => {
    if (isDesktop || !isFront) return;
    const el = cardRef.current;
    if (!el) return;
    const measure = () => onFrontResize(Math.ceil(el.getBoundingClientRect().height));
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [isDesktop, isFront, onFrontResize, toast.message, toast.title]);

  const isActive = isDesktop || isFront;
  const isPaused = !isActive || isHovered || isDragging;

  const triggerDismiss = useCallback(
    (dir: -1 | 0 | 1 = 0) => {
      if (dismissFiredRef.current) return;
      dismissFiredRef.current = true;
      setExitDir(dir);
      setIsExiting(true);
      if (timerRef.current) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
      setTimeout(() => {
        onDismiss(toast.id);
      }, 200);
    },
    [onDismiss, toast.id]
  );

  // Timer runs ONLY while this toast is at the front of the stack and not hovered/dragged
  useEffect(() => {
    if (!toast.duration || toast.duration <= 0) return;
    if (dismissFiredRef.current) return;

    if (!isPaused) {
      startTimeRef.current = Date.now();
      timerRef.current = setTimeout(() => {
        triggerDismiss(0);
      }, remainingTimeRef.current + 40);
    } else if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
      const elapsed = Date.now() - startTimeRef.current;
      remainingTimeRef.current = Math.max(0, remainingTimeRef.current - elapsed);
    }

    return () => {
      if (timerRef.current) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };
  }, [isPaused, toast.duration, toast.id, triggerDismiss]);

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (isDesktop || isLocked || !isFront || isExiting) return;
    if (e.pointerType === "mouse") return;
    const target = e.target as HTMLElement | null;
    if (target?.closest("button, a, input, select, textarea")) return;
    dragRef.current = {
      active: true,
      horizontal: false,
      startX: e.clientX,
      startY: e.clientY,
      startTime: Date.now(),
      dx: 0,
    };
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag.active) return;
    const dx = e.clientX - drag.startX;
    const dy = e.clientY - drag.startY;
    if (!drag.horizontal) {
      if (Math.abs(dy) > Math.abs(dx) && Math.abs(dy) > 8) {
        drag.active = false;
        return;
      }
      if (Math.abs(dx) < 6) return;
      drag.horizontal = true;
      setIsDragging(true);
      try {
        e.currentTarget.setPointerCapture(e.pointerId);
      } catch {
        /* capture is best-effort */
      }
    }
    drag.dx = dx;
    setDragX(dx);
  };

  const handlePointerEnd = () => {
    const drag = dragRef.current;
    if (!drag.active) return;
    drag.active = false;
    const dx = drag.dx;
    const elapsed = Math.max(1, Date.now() - drag.startTime);
    const velocity = dx / elapsed;
    const shouldDismiss =
      drag.horizontal &&
      (Math.abs(dx) >= SWIPE_DISMISS_PX ||
        (Math.abs(velocity) >= SWIPE_VELOCITY_THRESHOLD && Math.abs(dx) > 28));

    setIsDragging(false);
    if (shouldDismiss) {
      triggerDismiss(dx > 0 ? 1 : -1);
    } else {
      setDragX(0);
    }
    drag.horizontal = false;
    drag.dx = 0;
  };

  const getIconAndColors = () => {
    switch (toast.type) {
      case "success":
        return {
          icon: <CheckCircle2 className="h-4 w-4 text-[#1aae39]" />,
          badgeBg: "bg-emerald-50 border border-emerald-200/70",
          barColor: "bg-[#1aae39]",
          barGradient: "from-emerald-500 via-emerald-400 to-teal-400",
          defaultTitle: "Success",
        };
      case "error":
        return {
          icon: <AlertCircle className="h-4 w-4 text-red-600" />,
          badgeBg: "bg-red-50 border border-red-200/70",
          barColor: "bg-red-500",
          barGradient: "from-red-600 via-rose-500 to-orange-400",
          defaultTitle: "Error",
        };
      case "warning":
        return {
          icon: <AlertTriangle className="h-4 w-4 text-[#dd5b00]" />,
          badgeBg: "bg-amber-50 border border-amber-200/70",
          barColor: "bg-[#dd5b00]",
          barGradient: "from-amber-500 via-amber-400 to-yellow-400",
          defaultTitle: "Notice",
        };
      case "loading":
        return {
          icon: <Loader2 className="h-4 w-4 text-primary animate-spin" />,
          badgeBg: "bg-blue-50 border border-primary/20",
          barColor: "bg-primary",
          barGradient: "from-primary via-blue-500 to-indigo-400",
          defaultTitle: "Processing",
        };
      case "info":
      default:
        return {
          icon: <Info className="h-4 w-4 text-primary" />,
          badgeBg: "bg-sky-50 border border-sky-200/70",
          barColor: "bg-primary",
          barGradient: "from-primary via-sky-400 to-cyan-400",
          defaultTitle: "Information",
        };
    }
  };

  const style = getIconAndColors();
  const displayTitle = toast.title || (toast.type === "info" ? undefined : style.defaultTitle);
  const isReverse = toast.reverse !== false;
  const originClass = toast.origin === "right" ? "origin-right" : "origin-left";

  // Visual stacking metrics (depth 0 = front, depth 1/2 fan cleanly downward below it,
  // matching UpdateBannerHost's card-deck direction and iOS/Sonner stacks).
  // Keep opacity at 1 on visible cards so they never bleed through; darken via a lightweight
  // black scrim overlay instead of CSS filter (stays fast on low-end Android).
  const clampedDepth = Math.min(depth, 3);
  const stackOffsetY = clampedDepth === 0 ? 0 : clampedDepth === 1 ? 10 : clampedDepth === 2 ? 20 : 28;
  const stackScale = clampedDepth === 0 ? 1 : clampedDepth === 1 ? 0.95 : clampedDepth === 2 ? 0.9 : 0.86;
  const stackOpacity = clampedDepth >= 3 ? 0 : 1;

  let transform: string;
  let opacity: number;

  if (isDesktop) {
    if (isExiting) {
      transform = "translate3d(0px, 8px, 0) scale(0.98)";
      opacity = 0;
    } else if (!hasEntered) {
      transform = "translate3d(0px, 12px, 0) scale(0.98)";
      opacity = 0;
    } else {
      transform = "translate3d(0px, 0px, 0) scale(1)";
      opacity = 1;
    }
  } else if (isExiting) {
    if (exitDir !== 0) {
      transform = `translate3d(${exitDir * 120}%, 0px, 0) rotate(${exitDir * 4}deg) scale(0.96)`;
    } else {
      transform = "translate3d(0px, 14px, 0) scale(0.95)";
    }
    opacity = 0;
  } else if (!hasEntered) {
    transform = `translate3d(0px, ${stackOffsetY + 18}px, 0) scale(${stackScale * 0.96})`;
    opacity = 0;
  } else if (isFront && dragX !== 0) {
    const rot = Math.max(-6, Math.min(6, dragX / 45));
    transform = `translate3d(${dragX}px, 0px, 0) rotate(${rot}deg) scale(1)`;
    opacity = Math.max(0.35, 1 - Math.abs(dragX) / 260);
  } else {
    transform = `translate3d(0px, ${stackOffsetY}px, 0) scale(${stackScale})`;
    opacity = stackOpacity;
  }

  return (
    <div
      ref={cardRef}
      onMouseEnter={() => isActive && setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerEnd}
      onPointerCancel={handlePointerEnd}
      role="alert"
      aria-hidden={isDesktop ? false : !isFront}
      data-toast-depth={depth}
      data-toast-id={toast.id}
      style={{
        ...(isDesktop
          ? {
              position: "relative" as const,
            }
          : {
              position: "absolute" as const,
              bottom: 0,
              left: 0,
              right: 0,
              height: !isFront && frontHeight > 0 ? `${frontHeight}px` : undefined,
              zIndex: Math.max(0, 30 - depth * 10),
              transformOrigin: "center bottom",
            }),
        transform,
        opacity,
        transition: isDragging
          ? "none"
          : isExiting
          ? "transform 200ms cubic-bezier(0.4, 0, 1, 1), opacity 180ms ease"
          : "transform 280ms cubic-bezier(0.22, 1, 0.36, 1), opacity 240ms ease",
        touchAction: !isDesktop && isFront && !isLocked ? "pan-y" : "auto",
        pointerEvents: (isDesktop || isFront) && !isExiting ? "auto" : "none",
      }}
      className="relative w-full overflow-hidden rounded-xl border border-hairline bg-surface p-3.5 shadow-[0_8px_24px_rgba(0,0,0,0.08),0_2px_6px_rgba(0,0,0,0.03)] select-none will-change-transform"
    >
      <div className="flex items-start gap-3">
        {/* Notion sticker icon pill */}
        <div
          className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full shadow-2xs ${style.badgeBg}`}
        >
          {style.icon}
        </div>

        {/* Content */}
        <div className="flex-1 min-w-0 pt-0.5">
          {displayTitle && (
            <h4 className="text-xs font-semibold text-ink tracking-tight mb-0.5 truncate">
              {displayTitle}
            </h4>
          )}
          <p className="text-xs text-ink-secondary leading-relaxed break-words">
            {toast.message}
          </p>

          {toast.action && (
            <div className="mt-2">
              <button
                type="button"
                tabIndex={isActive ? 0 : -1}
                onClick={() => {
                  toast.action?.onClick();
                  triggerDismiss(0);
                }}
                className="text-xs font-semibold text-primary hover:text-primary-active hover:underline transition-colors"
              >
                {toast.action.label}
              </button>
            </div>
          )}
        </div>

        {/* Right slot: queued count pill (mobile deck only) + dismiss button */}
        <div className="flex items-center gap-1 shrink-0">
          {!isDesktop && isFront && totalCount > 1 && (
            <span
              className="rounded-full border border-hairline bg-canvas-soft px-1.5 py-0.5 text-[10px] font-medium tabular-nums text-ink-muted"
              aria-label={`${totalCount - 1} more queued`}
            >
              +{totalCount - 1}
            </span>
          )}
          {toast.type !== "loading" && (
            <button
              type="button"
              tabIndex={isActive ? 0 : -1}
              onClick={() => triggerDismiss(0)}
              className="shrink-0 p-1 rounded-md text-ink-faint hover:text-ink hover:bg-canvas-soft transition-colors"
              aria-label="Dismiss toast"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Auto-dismiss progress track — animates while active (all toasts on desktop, front on mobile) */}
      {toast.duration && toast.duration > 0 ? (
        <div className="absolute bottom-0 left-0 right-0 h-[3px] bg-black/[0.05] overflow-hidden rounded-b-xl">
          {isActive ? (
            <div
              key={`progress-${toast.id}`}
              className={`h-full w-full bg-gradient-to-r ${style.barGradient} ${originClass}`}
              style={{
                animationName: isReverse ? "toastReverseProgress" : "toastForwardProgress",
                animationDuration: `${toast.duration}ms`,
                animationTimingFunction: "linear",
                animationFillMode: "forwards",
                animationPlayState: isPaused ? "paused" : "running",
              }}
              onAnimationEnd={() => triggerDismiss(0)}
            />
          ) : (
            <div
              className={`h-full w-full bg-gradient-to-r ${style.barGradient} ${originClass}`}
              style={{ transform: isReverse ? "scaleX(1)" : "scaleX(0)" }}
            />
          )}
        </div>
      ) : toast.type === "loading" ? (
        /* Indeterminate loading bar for active processing toasts (Continuous Dual-Pulse Loop) */
        <div className="absolute bottom-0 left-0 right-0 h-[3px] bg-black/[0.06] dark:bg-white/[0.08] overflow-hidden rounded-b-xl">
          <div
            className={`absolute top-0 bottom-0 rounded-full bg-gradient-to-r ${style.barGradient} toast-bar-primary`}
          />
          <div
            className={`absolute top-0 bottom-0 rounded-full bg-gradient-to-r ${style.barGradient} toast-bar-secondary`}
          />
        </div>
      ) : null}

      {/* Depth-shading overlay (mobile deck only): darkens cards further back while keeping them 100% opaque.
          Stronger in dark mode so #202020 surfaces remain unmistakably separated. */}
      {!isDesktop && (
        <div
          aria-hidden="true"
          className={`pointer-events-none absolute inset-0 z-10 rounded-xl bg-black transition-opacity duration-200 ease-out ${
            clampedDepth === 0
              ? "opacity-0"
              : clampedDepth === 1
              ? "opacity-[0.12] dark:opacity-[0.35]"
              : "opacity-[0.22] dark:opacity-[0.55]"
          }`}
        />
      )}
    </div>
  );
}

/**
 * Toast viewport container:
 * - Desktop (>= 640px): vertical bottom-right stack, no swipe-to-dismiss, dismiss via close button.
 * - Mobile/PWA (< 640px): centered bottom stacked-under card deck with swipe-to-dismiss on non-locked toasts.
 */
function ToastContainer({
  toasts,
  onDismiss,
}: {
  toasts: ToastItem[];
  onDismiss: (id: string) => void;
}) {
  const [frontHeight, setFrontHeight] = useState(0);
  const [isDesktop, setIsDesktop] = useState<boolean>(() =>
    typeof window !== "undefined" ? window.matchMedia("(min-width: 640px)").matches : false
  );

  useEffect(() => {
    if (typeof window === "undefined") return;
    const mq = window.matchMedia("(min-width: 640px)");
    const update = () => setIsDesktop(mq.matches);
    update();
    mq.addEventListener("change", update);
    return () => mq.removeEventListener("change", update);
  }, []);

  const handleFrontResize = useCallback((h: number) => {
    setFrontHeight((prev) => (prev === h ? prev : h));
  }, []);

  if (toasts.length === 0) return null;

  if (isDesktop) {
    return (
      <div
        aria-live="polite"
        aria-atomic="false"
        className="fixed z-[99999] pointer-events-none right-4 bottom-4 w-full max-w-md flex flex-col gap-2.5"
        style={{ zIndex: 99999 }}
      >
        {toasts.map((t, index) => (
          <ToastCard
            key={t.id}
            toast={t}
            depth={index}
            totalCount={toasts.length}
            frontHeight={frontHeight}
            isDesktop={true}
            onFrontResize={handleFrontResize}
            onDismiss={onDismiss}
          />
        ))}
      </div>
    );
  }

  // Lift container bottom slightly when cards peek downward so they stay above safe-area
  const peekPx = Math.min(2, toasts.length - 1) * 10;

  return (
    <div
      aria-live="polite"
      aria-atomic="false"
      className="fixed z-[99999] pointer-events-none left-0 right-0 mx-auto px-4 w-full max-w-md transition-transform duration-200 ease-[cubic-bezier(0.22,1,0.36,1)]"
      style={{
        zIndex: 99999,
        bottom: "max(1rem, calc(0.75rem + env(safe-area-inset-bottom, 0px)))",
        transform: peekPx > 0 ? `translate3d(0, -${peekPx}px, 0)` : undefined,
      }}
    >
      <div className="relative w-full h-0 overflow-visible">
        {toasts.slice(0, 4).map((t, index) => (
          <ToastCard
            key={t.id}
            toast={t}
            depth={index}
            totalCount={toasts.length}
            frontHeight={frontHeight}
            isDesktop={false}
            onFrontResize={handleFrontResize}
            onDismiss={onDismiss}
          />
        ))}
      </div>
    </div>
  );
}
