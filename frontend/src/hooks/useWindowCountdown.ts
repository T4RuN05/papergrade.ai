import { useState, useEffect, useMemo, useRef } from "react";
import type { WindowStatus } from "@/lib/api";

export interface WindowCountdownResult {
  remainingSeconds: number;
  formatted: string;
  isExpired: boolean;
  isInGrace: boolean;
}

interface CountdownEntry {
  iso: string;
  deadlineMs: number;
  offsetMs: number;
  remainingSeconds: number;
  expiredFired: boolean;
  timer: ReturnType<typeof setTimeout> | null;
  listeners: Set<() => void>;
  expireListeners: Set<() => void>;
}

// One shared registry per deadline ISO. Every consumer (floating dock, live
// examination card, etc.) reads the exact same remaining-seconds value from a
// single deadline-aligned timer instead of running independent tickers/offsets.
const countdownEntries = new Map<string, CountdownEntry>();

function notify(entry: CountdownEntry) {
  for (const listener of Array.from(entry.listeners)) listener();
}

function scheduleEntry(entry: CountdownEntry) {
  if (entry.timer !== null) {
    clearTimeout(entry.timer);
    entry.timer = null;
  }
  if (entry.listeners.size === 0) return;

  const remainingMs = entry.deadlineMs - (Date.now() + entry.offsetMs);
  const rem = Math.max(0, Math.floor(remainingMs / 1000));
  if (rem !== entry.remainingSeconds) {
    entry.remainingSeconds = rem;
    notify(entry);
  }

  if (remainingMs <= 0) {
    if (!entry.expiredFired) {
      entry.expiredFired = true;
      for (const cb of Array.from(entry.expireListeners)) cb();
    }
    return;
  }

  // Re-arm just after the next second boundary so ticks stay phase-locked to
  // the server deadline instead of drifting like setInterval.
  const msToNextBoundary = remainingMs - Math.floor(remainingMs / 1000) * 1000;
  const delay = Math.max(40, msToNextBoundary + 12);
  entry.timer = setTimeout(() => scheduleEntry(entry), delay);
}

function getOrCreateEntry(iso: string, serverSeconds: number): CountdownEntry | null {
  const existing = countdownEntries.get(iso);
  if (existing) return existing;

  const deadlineMs = new Date(iso).getTime();
  if (!Number.isFinite(deadlineMs)) return null;

  // Lock the server clock offset ONCE per distinct deadline ISO so stale
  // refetches / re-mounts can never re-anchor the timer to older seconds.
  const offsetMs = deadlineMs - Math.max(0, serverSeconds) * 1000 - Date.now();
  const entry: CountdownEntry = {
    iso,
    deadlineMs,
    offsetMs,
    remainingSeconds: Math.max(0, serverSeconds),
    expiredFired: false,
    timer: null,
    listeners: new Set(),
    expireListeners: new Set(),
  };
  countdownEntries.set(iso, entry);

  // Keep the shared registry small over long sessions.
  if (countdownEntries.size > 24) {
    const now = Date.now();
    countdownEntries.forEach((value, key) => {
      if (
        value.deadlineMs - value.offsetMs < now - 10 * 60 * 1000 &&
        value.listeners.size === 0
      ) {
        countdownEntries.delete(key);
      }
    });
  }

  return entry;
}

/**
 * Zero-Drift Monotonic Window Countdown Hook (0 Idle Network Overhead)
 * - Derives fluid 1-second ticking from the authoritative server ISO deadline.
 * - Shares one timer, offset and remaining-seconds value across all mounted
 *   consumers for the same deadline so every timer on screen stays in lockstep.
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

  const serverSecondsRef = useRef(serverSeconds);
  serverSecondsRef.current = serverSeconds;
  const onExpireRef = useRef(onExpire);
  onExpireRef.current = onExpire;

  const [remainingSeconds, setRemainingSeconds] = useState<number>(() => {
    if (!enabled || !targetIso) return 0;
    const existing = countdownEntries.get(targetIso);
    if (existing) return existing.remainingSeconds;
    return Math.max(0, serverSeconds);
  });

  useEffect(() => {
    if (!targetIso) {
      setRemainingSeconds(0);
      return;
    }

    const entry = getOrCreateEntry(targetIso, serverSecondsRef.current);
    if (!entry) {
      setRemainingSeconds(0);
      return;
    }

    const listener = () => {
      setRemainingSeconds((prev) =>
        prev === entry.remainingSeconds ? prev : entry.remainingSeconds
      );
    };
    const expireListener = () => onExpireRef.current?.();

    entry.listeners.add(listener);
    entry.expireListeners.add(expireListener);

    // Recompute immediately and (re)arm the one shared timer.
    scheduleEntry(entry);

    // Re-sync when returning to foreground so a background-throttled timeout
    // never leaves a stale reading on screen.
    const resync = () => {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      scheduleEntry(entry);
    };
    document.addEventListener("visibilitychange", resync);
    window.addEventListener("focus", resync);

    return () => {
      entry.listeners.delete(listener);
      entry.expireListeners.delete(expireListener);
      document.removeEventListener("visibilitychange", resync);
      window.removeEventListener("focus", resync);
      if (entry.listeners.size === 0 && entry.timer !== null) {
        clearTimeout(entry.timer);
        entry.timer = null;
      }
    };
  }, [targetIso]);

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
