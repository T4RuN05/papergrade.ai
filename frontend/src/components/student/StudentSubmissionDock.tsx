"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { Clock } from "lucide-react";
import { useStudentPortalState } from "@/lib/queries";
import { AnimatedCountdown } from "@/components/ui/AnimatedNumber";
import { LiquidGlass } from "@/components/ui/liquid-glass";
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
  const [rendered, setRendered] = useState(false);
  const [phase, setPhase] = useState<"in" | "out">("in");

  // Only run the local ticker while the dock is actually eligible or visible.
  // Once active (or still playing its exit animation), a toast/section change
  // does not stop the ticker because the dock stays mounted underneath it.
  const shouldTick = Boolean(
    windowStatus?.is_active &&
      (dockActive || rendered || (!sectionVisible && toasts.length === 0))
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
      <LiquidGlass
        onClick={handleClick}
        onAnimationEnd={() => {
          if (phase === "out") setRendered(false);
        }}
        data-phase={phase}
        ariaLabel={`Submission window is open${
          examTitle ? ` for ${examTitle}` : ""
        }. ${countdown.formatted} remaining. Jump to submission window.`}
        borderRadius="16px"
        bevel={0.17}
        refraction={0.25}
        frost={8}
        tint="var(--submission-dock-tint)"
        shadowIntensity="md"
        glowIntensity="sm"
        className="submission-dock-dock pointer-events-auto inline-flex max-w-[calc(100vw-2rem)] items-center gap-3 px-3.5 py-2.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 sm:gap-4 sm:px-4"
      >
        <span className="relative flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
          <Clock className="h-4 w-4" strokeWidth={2.2} />
          <span className="absolute -right-0.5 -top-0.5 h-2 w-2 rounded-full bg-emerald-500 ring-2 ring-surface" />
        </span>

        <span className="flex min-w-0 flex-col gap-0.5">
          <span className="break-words text-[11px] font-semibold leading-tight text-ink">
            {examTitle || "Submission window is open"}
          </span>
          <span className="text-[10.5px] font-medium leading-tight text-ink-muted">
            Tap to jump
          </span>
        </span>

        <span className="flex shrink-0 items-center rounded-lg border border-white/45 bg-white/40 px-2.5 py-1.5 dark:border-white/10 dark:bg-white/[0.06]">
          <AnimatedCountdown
            remainingSeconds={countdown.remainingSeconds}
            className="font-mono text-xs font-semibold tracking-tight text-ink"
          />
        </span>
      </LiquidGlass>
    </div>
  );
}
