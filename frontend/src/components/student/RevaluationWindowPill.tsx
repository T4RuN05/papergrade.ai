"use client";

import React, { useEffect, useState } from "react";
import { Clock, Lock } from "lucide-react";

interface RevaluationWindowPillProps {
  closesAt?: string | null;
  secondsRemaining?: number | null;
  isOpen?: boolean | null;
  variant?: "pill" | "button";
  className?: string;
}

function secondsLeft(closesAt?: string | null, secondsRemaining?: number | null): number | null {
  if (closesAt) {
    const parsed = Date.parse(closesAt);
    if (!Number.isNaN(parsed)) return Math.max(0, Math.floor((parsed - Date.now()) / 1000));
  }
  if (typeof secondsRemaining === "number" && Number.isFinite(secondsRemaining)) {
    return Math.max(0, Math.floor(secondsRemaining));
  }
  return null;
}

export function formatRevaluationRemaining(seconds: number): string {
  if (seconds <= 0) return "0m";
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (days >= 1) return `${days}d ${hours}h`;
  if (hours >= 1) return `${hours}h ${minutes}m`;
  return `${minutes}m`;
}

/**
 * Tells the student up front how long the revaluation window has left, and says
 * plainly that it is closed once the deadline passes — instead of letting them
 * write an appeal and only discover the window is shut when the API rejects it.
 */
export function RevaluationWindowPill({
  closesAt,
  secondsRemaining,
  isOpen,
  variant = "pill",
  className = "",
}: RevaluationWindowPillProps) {
  const [left, setLeft] = useState<number | null>(() => secondsLeft(closesAt, secondsRemaining));

  useEffect(() => {
    setLeft(secondsLeft(closesAt, secondsRemaining));
    const id = window.setInterval(() => setLeft(secondsLeft(closesAt, secondsRemaining)), 30000);
    return () => window.clearInterval(id);
  }, [closesAt, secondsRemaining]);

  // Nothing trustworthy to show (e.g. an unpublished paper with no window data).
  if (left === null && isOpen !== false) return null;

  const closed = isOpen === false || (left !== null && left <= 0);

  if (closed) {
    if (variant === "button") {
      return (
        <span
          className={`notion-btn-utility pointer-events-none select-none text-ink-muted whitespace-nowrap ${className}`}
          title="The revaluation window for this exam has closed."
        >
          <Lock className="h-3.5 w-3.5 shrink-0" />
          <span>Revaluation closed</span>
        </span>
      );
    }
    return (
      <span
        className={`inline-flex items-center gap-1.5 rounded-full border border-hairline bg-canvas-soft px-3 py-1 text-[11.5px] font-medium text-ink-muted whitespace-nowrap ${className}`}
        title="The revaluation window for this exam has closed."
      >
        <Lock className="h-3 w-3 shrink-0" />
        <span>Revaluation closed</span>
      </span>
    );
  }

  const urgent = left !== null && left <= 86400;

  if (variant === "button") {
    return (
      <span
        className={`notion-btn-utility pointer-events-none select-none whitespace-nowrap ${
          urgent
            ? "!border-amber-300/70 !bg-amber-50 !text-amber-800 dark:!border-amber-900/50 dark:!bg-amber-950/40 dark:!text-amber-200"
            : "text-ink-secondary"
        } ${className}`}
        title={
          closesAt && !Number.isNaN(Date.parse(closesAt))
            ? `Revaluation window closes ${new Date(closesAt).toLocaleString()}`
            : "Revaluation window is open"
        }
      >
        <Clock className="h-3.5 w-3.5 shrink-0" />
        <span>{left !== null ? `Revaluation closes in ${formatRevaluationRemaining(left)}` : "Revaluation window open"}</span>
      </span>
    );
  }

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium whitespace-nowrap ${
        urgent
          ? "border-amber-300/70 bg-amber-50 text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/40 dark:text-amber-200"
          : "border-hairline bg-canvas-soft text-ink-secondary"
      } ${className}`}
      title={
        closesAt && !Number.isNaN(Date.parse(closesAt))
          ? `Revaluation window closes ${new Date(closesAt).toLocaleString()}`
          : "Revaluation window is open"
      }
    >
      <Clock className="h-3 w-3 shrink-0" />
      <span>{left !== null ? `Revaluation closes in ${formatRevaluationRemaining(left)}` : "Revaluation window open"}</span>
    </span>
  );
}
