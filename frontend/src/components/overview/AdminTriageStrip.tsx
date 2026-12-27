"use client";

import React from "react";
import Link from "next/link";
import {
  Activity,
  CheckCircle2,
  Clock,
  Inbox,
  Radio,
  RotateCcw,
} from "lucide-react";
import { AnimatedNumber, NumberFlowGroup, Skeleton } from "@/components/ui";

export interface LiveWindowItem {
  window_id: string;
  exam_id: string;
  exam_title: string;
  branch_name: string;
  deadline_at: string;
}

export interface AdminTriageData {
  queued_count: number;
  processing_count: number;
  paused_quota_count: number;
  failed_count: number;
  needs_review_count: number;
  open_revals_count: number;
  oldest_reval_at: string | null;
  resolved_revals_30d: number;
  ready_to_publish_exams: number;
  unpublished_graded_subs: number;
  live_windows: LiveWindowItem[];
  open_tech_reports: number;
  pending_password_resets: number;
}

interface AdminTriageStripProps {
  triage?: AdminTriageData | null;
  isLoading: boolean;
  onFilterReadyToPublish: () => void;
}

function formatRelativeAge(iso?: string | null): string | null {
  if (!iso) return null;
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return null;
  const diffMs = Math.max(0, Date.now() - dt.getTime());
  const mins = Math.floor(diffMs / 60000);
  if (mins < 60) return `${Math.max(1, mins)}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 48) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  return `${days}d ago`;
}

export const AdminTriageStrip = React.memo(function AdminTriageStrip({
  triage,
  isLoading,
  onFilterReadyToPublish,
}: AdminTriageStripProps) {
  if (isLoading && !triage) {
    return (
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        {[1, 2, 3, 4].map((i) => (
          <div key={i} className="notion-card p-4 space-y-2.5 min-h-[120px]">
            <Skeleton className="h-3.5 w-28 rounded-xs" />
            <Skeleton className="h-7 w-14 rounded-md" />
            <Skeleton className="h-3 w-36 rounded-xs" />
          </div>
        ))}
      </div>
    );
  }

  const t = triage || {
    queued_count: 0,
    processing_count: 0,
    paused_quota_count: 0,
    failed_count: 0,
    needs_review_count: 0,
    open_revals_count: 0,
    oldest_reval_at: null,
    resolved_revals_30d: 0,
    ready_to_publish_exams: 0,
    unpublished_graded_subs: 0,
    live_windows: [],
    open_tech_reports: 0,
    pending_password_resets: 0,
  };

  const activeQueue = t.queued_count + t.processing_count + t.paused_quota_count + t.failed_count;
  const queueHealthy = activeQueue === 0 && t.needs_review_count === 0;
  const oldestRevalAge = formatRelativeAge(t.oldest_reval_at);
  const liveCount = t.live_windows.length;
  const opsInboxCount = t.open_tech_reports + t.pending_password_resets;

  return (
    <NumberFlowGroup>
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        {/* Card 1: Grading Queue & Review */}
        <Link
          href="/exams"
          className={`notion-card p-3.5 sm:p-4 flex flex-col justify-between min-h-[120px] transition-colors hover:border-[#d0d0d0] dark:hover:border-[#444444] ${
            t.failed_count > 0
              ? "border-rose-300/70 dark:border-rose-900/60"
              : t.paused_quota_count > 0
                ? "border-amber-300/70 dark:border-amber-900/60"
                : ""
          }`}
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-ink-muted truncate">Grading Queue</span>
            <span
              className={`h-6 w-6 rounded-md border flex items-center justify-center shrink-0 ${
                queueHealthy
                  ? "bg-emerald-500/10 border-emerald-500/20 text-emerald-600 dark:text-emerald-400"
                  : t.failed_count > 0
                    ? "bg-rose-500/10 border-rose-500/20 text-rose-600 dark:text-rose-400"
                    : "bg-primary/10 border-primary/20 text-primary"
              }`}
            >
              <Activity className="h-3.5 w-3.5" />
            </span>
          </div>

          <div className="mt-2 flex items-baseline gap-2">
            <span className="notion-heading-3 text-[24px] text-ink tabular-nums leading-none">
              <AnimatedNumber value={activeQueue} />
            </span>
            {queueHealthy && (
              <span className="text-[11px] font-medium text-emerald-600 dark:text-emerald-400">
                Dormant
              </span>
            )}
          </div>

          <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px] text-ink-muted">
            {t.needs_review_count > 0 ? (
              <span className="px-1.5 py-0.5 rounded bg-amber-500/10 text-amber-700 dark:text-amber-300 font-medium tabular-nums">
                {t.needs_review_count} Review
              </span>
            ) : null}
            {t.failed_count > 0 ? (
              <span className="px-1.5 py-0.5 rounded bg-rose-500/10 text-rose-600 dark:text-rose-300 font-medium tabular-nums">
                {t.failed_count} Failed
              </span>
            ) : null}
            {t.paused_quota_count > 0 ? (
              <span className="px-1.5 py-0.5 rounded bg-amber-500/10 text-amber-700 dark:text-amber-300 font-medium tabular-nums">
                {t.paused_quota_count} Paused
              </span>
            ) : null}
            {t.needs_review_count === 0 && t.failed_count === 0 && t.paused_quota_count === 0 && (
              <span className="truncate">Zero stalled or failed scripts</span>
            )}
          </div>
        </Link>

        {/* Card 2: Revaluation SLA Desk */}
        <Link
          href="/revaluation"
          className={`notion-card p-3.5 sm:p-4 flex flex-col justify-between min-h-[120px] transition-colors hover:border-[#d0d0d0] dark:hover:border-[#444444] ${
            t.open_revals_count > 0 ? "border-amber-300/70 dark:border-amber-900/60" : ""
          }`}
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-ink-muted truncate">Revaluation SLA</span>
            <span
              className={`h-6 w-6 rounded-md border flex items-center justify-center shrink-0 ${
                t.open_revals_count > 0
                  ? "bg-amber-500/10 border-amber-500/20 text-amber-600 dark:text-amber-400"
                  : "bg-canvas-soft border-hairline text-ink-secondary"
              }`}
            >
              <RotateCcw className="h-3.5 w-3.5" />
            </span>
          </div>

          <div className="mt-2 flex items-baseline gap-2">
            <span className="notion-heading-3 text-[24px] text-ink tabular-nums leading-none">
              <AnimatedNumber value={t.open_revals_count} />
            </span>
            <span className="text-[11px] text-ink-muted">open</span>
          </div>

          <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-ink-muted">
            {oldestRevalAge ? (
              <span className="inline-flex items-center gap-1 text-amber-700 dark:text-amber-300 font-medium">
                <Clock className="h-3 w-3 shrink-0" />
                Oldest {oldestRevalAge}
              </span>
            ) : (
              <span className="text-emerald-600 dark:text-emerald-400 font-medium">All clear</span>
            )}
            <span className="text-ink-faint">•</span>
            <span className="tabular-nums">{t.resolved_revals_30d} resolved (30d)</span>
          </div>
        </Link>

        {/* Card 3: Ready to Publish */}
        <button
          type="button"
          onClick={onFilterReadyToPublish}
          className={`notion-card p-3.5 sm:p-4 text-left flex flex-col justify-between min-h-[120px] transition-colors cursor-pointer hover:border-[#d0d0d0] dark:hover:border-[#444444] ${
            t.ready_to_publish_exams > 0 ? "border-primary/40" : ""
          }`}
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-ink-muted truncate">Ready to Publish</span>
            <span
              className={`h-6 w-6 rounded-md border flex items-center justify-center shrink-0 ${
                t.ready_to_publish_exams > 0
                  ? "bg-primary/10 border-primary/20 text-primary"
                  : "bg-canvas-soft border-hairline text-ink-secondary"
              }`}
            >
              <CheckCircle2 className="h-3.5 w-3.5" />
            </span>
          </div>

          <div className="mt-2 flex items-baseline gap-2">
            <span className="notion-heading-3 text-[24px] text-ink tabular-nums leading-none">
              <AnimatedNumber value={t.ready_to_publish_exams} />
            </span>
            <span className="text-[11px] text-ink-muted">
              exam{t.ready_to_publish_exams === 1 ? "" : "s"}
            </span>
          </div>

          <div className="mt-2 text-[11px] text-ink-muted truncate tabular-nums">
            {t.unpublished_graded_subs > 0
              ? `${t.unpublished_graded_subs} graded script${t.unpublished_graded_subs === 1 ? "" : "s"} waiting`
              : "All graded exams published"}
          </div>
        </button>

        {/* Card 4: Live Windows & Ops Inbox */}
        <Link
          href={liveCount > 0 ? `/exams/${t.live_windows[0].exam_id}` : t.open_tech_reports > 0 ? "/admin/reports" : "/branch/batches"}
          className={`notion-card p-3.5 sm:p-4 flex flex-col justify-between min-h-[120px] transition-colors hover:border-[#d0d0d0] dark:hover:border-[#444444] ${
            liveCount > 0 ? "border-emerald-400/70 dark:border-emerald-800/70" : ""
          }`}
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-ink-muted truncate">
              {liveCount > 0 ? "Live Exam Window" : "Ops Inbox"}
            </span>
            <span
              className={`h-6 w-6 rounded-md border flex items-center justify-center shrink-0 ${
                liveCount > 0
                  ? "bg-emerald-500/10 border-emerald-500/20 text-emerald-600 dark:text-emerald-400"
                  : "bg-canvas-soft border-hairline text-ink-secondary"
              }`}
            >
              {liveCount > 0 ? <Radio className="h-3.5 w-3.5" /> : <Inbox className="h-3.5 w-3.5" />}
            </span>
          </div>

          <div className="mt-2 flex items-baseline gap-2">
            {liveCount > 0 ? (
              <>
                <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-emerald-600 dark:text-emerald-400">
                  <span className="h-2 w-2 rounded-full bg-emerald-500 animate-pulse shrink-0" />
                  {liveCount} Live Now
                </span>
              </>
            ) : (
              <>
                <span className="notion-heading-3 text-[24px] text-ink tabular-nums leading-none">
                  <AnimatedNumber value={opsInboxCount} />
                </span>
                <span className="text-[11px] text-ink-muted">pending</span>
              </>
            )}
          </div>

          <div className="mt-2 text-[11px] text-ink-muted truncate">
            {liveCount > 0
              ? `${t.live_windows[0].exam_title}${t.live_windows[0].branch_name ? ` · ${t.live_windows[0].branch_name}` : ""}`
              : `${t.open_tech_reports} report${t.open_tech_reports === 1 ? "" : "s"} · ${t.pending_password_resets} reset${t.pending_password_resets === 1 ? "" : "s"}`}
          </div>
        </Link>
      </div>
    </NumberFlowGroup>
  );
});
