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

    const calculateRemaining = () => {
      return Math.max(0, Math.floor((deadlineMs - (Date.now() + serverOffsetMs)) / 1000));
    };

    const initialRem = calculateRemaining();
    setRemainingSeconds(initialRem);

    if (initialRem <= 0) {
      if (expiredFiredForRef.current !== targetIso) {
        expiredFiredForRef.current = targetIso;
        onExpireRef.current?.();
      }
      return;
    }

    const timer = setInterval(() => {
      const rem = calculateRemaining();
      setRemainingSeconds(rem);
      if (rem <= 0) {
        clearInterval(timer);
        if (expiredFiredForRef.current !== targetIso) {
          expiredFiredForRef.current = targetIso;
          onExpireRef.current?.();
        }
      }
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
