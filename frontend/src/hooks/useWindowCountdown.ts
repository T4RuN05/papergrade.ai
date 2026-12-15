import { useState, useEffect, useMemo } from "react";
import type { WindowStatus } from "@/lib/api";

export interface WindowCountdownResult {
  remainingSeconds: number;
  formatted: string;
  isExpired: boolean;
  isInGrace: boolean;
}

/**
 * Zero-Drift Monotonic Window Countdown Hook (0 Network Overhead)
 * Derives fluid 1-second countdown ticking entirely from the authoritative server ISO timestamp.
 * Seamlessly handles transition into 2-minute grace period by targeting grace_deadline_at.
 * Isolates re-renders to the countdown display without churning React Query caches or triggering network requests.
 */
export function useWindowCountdown(windowStatus: WindowStatus | null | undefined): WindowCountdownResult {
  const targetIso = useMemo(() => {
    if (!windowStatus?.is_active) return null;
    return (windowStatus.is_in_grace && windowStatus.grace_deadline_at)
      ? windowStatus.grace_deadline_at
      : windowStatus.deadline_at;
  }, [windowStatus?.is_active, windowStatus?.is_in_grace, windowStatus?.deadline_at, windowStatus?.grace_deadline_at]);

  const serverSeconds = useMemo(() => {
    if (!windowStatus?.is_active) return 0;
    return windowStatus.is_in_grace
      ? windowStatus.grace_seconds_remaining ?? windowStatus.seconds_remaining ?? 0
      : windowStatus.seconds_remaining ?? 0;
  }, [
    windowStatus?.is_active,
    windowStatus?.is_in_grace,
    windowStatus?.seconds_remaining,
    windowStatus?.grace_seconds_remaining,
  ]);

  const [remainingSeconds, setRemainingSeconds] = useState<number>(() => {
    if (!targetIso) return 0;
    return Math.max(0, serverSeconds);
  });

  useEffect(() => {
    if (!targetIso) {
      setRemainingSeconds(0);
      return;
    }

    const deadlineMs = new Date(targetIso).getTime();
    // Compensate for client device clock skew using authoritative server seconds_remaining
    const expectedServerNowMs = deadlineMs - serverSeconds * 1000;
    const serverOffsetMs = expectedServerNowMs - Date.now();

    const calculateRemaining = () => {
      return Math.max(0, Math.floor((deadlineMs - (Date.now() + serverOffsetMs)) / 1000));
    };

    setRemainingSeconds(calculateRemaining());

    const timer = setInterval(() => {
      const rem = calculateRemaining();
      setRemainingSeconds(rem);
      if (rem <= 0) clearInterval(timer);
    }, 1000);

    return () => clearInterval(timer);
  }, [targetIso, serverSeconds]);

  const formatted = useMemo(() => {
    const m = Math.floor(remainingSeconds / 60);
    const s = remainingSeconds % 60;
    return `${m.toString().padStart(2, "0")}:${s.toString().padStart(2, "0")}`;
  }, [remainingSeconds]);

  return {
    remainingSeconds,
    formatted,
    isExpired: remainingSeconds === 0,
    isInGrace: Boolean(windowStatus?.is_in_grace),
  };
}
