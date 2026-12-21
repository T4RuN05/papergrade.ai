import { useState, useEffect, useMemo, useRef } from "react";
import type { WindowStatus } from "@/lib/api";

export interface WindowCountdownResult {
  remainingSeconds: number;
  formatted: string;
  isExpired: boolean;
  isInGrace: boolean;
}

/**
 * Zero-Drift Monotonic Window Countdown Hook (0 Idle Network Overhead)
 * - Derives fluid 1-second ticking from the authoritative server ISO deadline.
 * - Pins server clock offset ONCE per distinct target deadline ISO so 304 cached
 *   responses carrying an older `seconds_remaining` never jump the timer backwards.
 * - Fires `onExpire` at most once per distinct deadline ISO when hitting 00:00 so
 *   the portal immediately refetches grace-period / close transitions.
 */
export function useWindowCountdown(
  windowStatus: WindowStatus | null | undefined,
  onExpire?: () => void,
  enabled = true
): WindowCountdownResult {
  const targetIso = useMemo(() => {
    if (!enabled || !windowStatus?.is_active) return null;
    return windowStatus.is_in_grace && windowStatus.grace_deadline_at
      ? windowStatus.grace_deadline_at
      : windowStatus.deadline_at;
  }, [
    enabled,
    windowStatus?.is_active,
    windowStatus?.is_in_grace,
    windowStatus?.deadline_at,
    windowStatus?.grace_deadline_at,
  ]);

  const serverSeconds = useMemo(() => {
    if (!enabled || !windowStatus?.is_active) return 0;
    return windowStatus.is_in_grace
      ? windowStatus.grace_seconds_remaining ?? windowStatus.seconds_remaining ?? 0
      : windowStatus.seconds_remaining ?? 0;
  }, [
    enabled,
    windowStatus?.is_active,
    windowStatus?.is_in_grace,
    windowStatus?.seconds_remaining,
    windowStatus?.grace_seconds_remaining,
  ]);

  const [remainingSeconds, setRemainingSeconds] = useState<number>(() => {
    if (!targetIso) return 0;
    return Math.max(0, serverSeconds);
  });

  const onExpireRef = useRef(onExpire);
  onExpireRef.current = onExpire;
  // Track clock offset ONCE per distinct targetIso so stale 304 snapshots never drift backwards
  const offsetCacheRef = useRef<{ iso: string; offsetMs: number } | null>(null);
  // Guarantee onExpire fires at most once per distinct targetIso
  const expiredFiredForRef = useRef<string | null>(null);

  useEffect(() => {
    if (!targetIso) {
      offsetCacheRef.current = null;
      expiredFiredForRef.current = null;
      setRemainingSeconds(0);
      return;
    }

    const deadlineMs = new Date(targetIso).getTime();
    if (!Number.isFinite(deadlineMs)) {
      setRemainingSeconds(0);
      return;
    }

    // Lock offset only when targetIso changes (open, reopen, extend, or grace transition)
    if (!offsetCacheRef.current || offsetCacheRef.current.iso !== targetIso) {
      const expectedServerNowMs = deadlineMs - serverSeconds * 1000;
      offsetCacheRef.current = {
        iso: targetIso,
        offsetMs: expectedServerNowMs - Date.now(),
      };
    }
    const serverOffsetMs = offsetCacheRef.current.offsetMs;

    const fireExpired = () => {
      if (expiredFiredForRef.current !== targetIso) {
        expiredFiredForRef.current = targetIso;
        onExpireRef.current?.();
      }
    };

    let timer: number | null = null;
    const clearTimer = () => {
      if (timer !== null) {
        window.clearTimeout(timer);
        timer = null;
      }
    };

    // Re-arm a single timeout for just after the next second boundary so ticks
    // stay phase-locked to the deadline instead of drifting like setInterval.
    const tick = () => {
      clearTimer();
      const remainingMs = deadlineMs - (Date.now() + serverOffsetMs);
      const rem = Math.max(0, Math.floor(remainingMs / 1000));
      setRemainingSeconds((prev) => (prev === rem ? prev : rem));

      if (remainingMs <= 0) {
        fireExpired();
        return;
      }

      const msToNextBoundary = remainingMs - Math.floor(remainingMs / 1000) * 1000;
      const delay = Math.max(40, msToNextBoundary + 12);
      timer = window.setTimeout(tick, delay);
    };

    // Recompute immediately when the app returns to the foreground so a
    // background-throttled timeout never leaves a stale reading or skips ahead.
    const resync = () => {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      tick();
    };

    tick();
    document.addEventListener("visibilitychange", resync);
    window.addEventListener("focus", resync);

    return () => {
      clearTimer();
      document.removeEventListener("visibilitychange", resync);
      window.removeEventListener("focus", resync);
    };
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
