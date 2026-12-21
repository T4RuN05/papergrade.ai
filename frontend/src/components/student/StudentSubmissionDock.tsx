"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowDown, Clock } from "lucide-react";
import { useStudentPortalState } from "@/lib/queries";
import { useWindowCountdown } from "@/hooks/useWindowCountdown";
import { useToast } from "@/lib/ToastContext";
import { queryKeys } from "@/lib/queryKeys";
import {
  requestSubmissionWindowFocus,
  SUBMISSION_WINDOW_VISIBILITY_EVENT,
} from "@/lib/submissionWindowFocus";

export function StudentSubmissionDock() {
  const pathname = usePathname();
  const router = useRouter();
  const queryClient = useQueryClient();
  const { toasts } = useToast();

  // Read-only observer: shares the portal-state cache without scheduling extra polling.
  const { data: portalState } = useStudentPortalState({ poll: false });

  const activeWindow = useMemo(() => {
    const windows: Array<{ exam?: any; window_status?: any }> =
      portalState?.active_windows && portalState.active_windows.length > 0
        ? portalState.active_windows
        : portalState?.active_exam && portalState?.window_status
        ? [{ exam: portalState.active_exam, window_status: portalState.window_status }]
        : [];
    return windows.find((item) => Boolean(item?.window_status?.is_active)) || null;
  }, [portalState]);

  const windowStatus = activeWindow?.window_status || null;

  const handleWindowExpire = useCallback(() => {
    queryClient.invalidateQueries({ queryKey: queryKeys.submissions.studentPortalState() });
  }, [queryClient]);

  const [sectionVisible, setSectionVisible] = useState(false);
  useEffect(() => {
    const handleVisibility = (event: Event) => {
      setSectionVisible(Boolean((event as CustomEvent<boolean>).detail));
    };
    window.addEventListener(SUBMISSION_WINDOW_VISIBILITY_EVENT, handleVisibility);
    return () => window.removeEventListener(SUBMISSION_WINDOW_VISIBILITY_EVENT, handleVisibility);
  }, []);

  // Leaving the portal resets visibility until the new page reports its own section state.
  useEffect(() => {
    setSectionVisible(false);
  }, [pathname]);

  const [dockActive, setDockActive] = useState(false);

  // Only run the local ticker while the dock is actually eligible or visible.
  // Once active, a toast does not stop the ticker because the dock stays mounted underneath it.
  const shouldTick = Boolean(
    windowStatus?.is_active && (dockActive || (!sectionVisible && toasts.length === 0))
  );

  const countdown = useWindowCountdown(windowStatus, handleWindowExpire, shouldTick);
  const hasOpenWindow = Boolean(windowStatus?.is_active && shouldTick && !countdown.isExpired);

  useEffect(() => {
    if (!hasOpenWindow || sectionVisible) {
      setDockActive(false);
      return;
    }
    // Only show when the toast deck is empty. If a toast arrives after the dock is
    // already visible, keep it mounted so the toast simply overlays on top of it.
    if (toasts.length === 0) {
      setDockActive(true);
    }
  }, [hasOpenWindow, sectionVisible, toasts.length]);

  const [rendered, setRendered] = useState(false);
  const [phase, setPhase] = useState<"in" | "out">("in");

  useEffect(() => {
    if (dockActive) {
      setRendered(true);
      setPhase("in");
    } else if (rendered) {
      setPhase("out");
    }
  }, [dockActive, rendered]);

  // Safety net in case the exit animation is interrupted or animations are disabled.
  useEffect(() => {
    if (!rendered || phase !== "out") return;
    const timer = window.setTimeout(() => setRendered(false), 500);
    return () => window.clearTimeout(timer);
  }, [rendered, phase]);

  const handleClick = useCallback(() => {
    requestSubmissionWindowFocus();
    if (pathname !== "/student/portal") {
      router.push("/student/portal");
    }
  }, [pathname, router]);

  if (!rendered) return null;

  const examTitle =
    typeof activeWindow?.exam?.title === "string" ? activeWindow.exam.title.trim() : "";

  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-0 z-[45] flex justify-center px-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
      <button
        type="button"
        onClick={handleClick}
        onAnimationEnd={() => {
          if (phase === "out") setRendered(false);
        }}
        data-phase={phase}
        aria-label={`Submission window is open${
          examTitle ? ` for ${examTitle}` : ""
        }. ${countdown.formatted} remaining. Jump to submission window.`}
        className="submission-dock-dock group pointer-events-auto inline-flex max-w-[calc(100vw-2rem)] items-center gap-3 rounded-2xl border border-hairline bg-surface/95 px-3.5 py-2.5 text-left shadow-notion-card backdrop-blur-md transition-colors hover:bg-canvas-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 sm:gap-4 sm:px-4"
      >
        <span className="relative flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
          <Clock className="h-4 w-4" strokeWidth={2.2} />
          <span className="absolute -right-0.5 -top-0.5 h-2 w-2 rounded-full bg-emerald-500 ring-2 ring-surface" />
        </span>

        <span className="flex min-w-0 flex-col">
          <span className="text-[11px] font-semibold leading-tight text-ink">
            Submission window is open
          </span>
          <span className="truncate text-[10.5px] font-medium leading-tight text-ink-muted">
            {examTitle ? `${examTitle} · Tap to jump to upload` : "Tap to jump to upload"}
          </span>
        </span>

        <span className="flex shrink-0 items-center gap-1.5 rounded-lg border border-hairline bg-canvas-soft px-2.5 py-1.5">
          <span className="font-mono text-xs font-semibold tabular-nums tracking-tight text-ink">
            {countdown.formatted}
          </span>
          <ArrowDown className="h-3.5 w-3.5 text-ink-muted transition-transform group-hover:translate-y-0.5" />
        </span>
      </button>
    </div>
  );
}
