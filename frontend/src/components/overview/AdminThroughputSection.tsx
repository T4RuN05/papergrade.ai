"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ArrowRight, Cpu, Layers } from "lucide-react";
import { Skeleton } from "@/components/ui";

export interface ThroughputPoint {
  date: string;
  endDate?: string;
  submitted: number;
  graded: number;
  published: number;
  pages: number;
  avg_score_pct: number | null;
}

export interface AdminThroughputData {
  daily_series: ThroughputPoint[];
  total_submitted: number;
  total_graded: number;
  total_pages: number;
  median_turnaround_min: number;
}

export interface AdminPipelineFunnel {
  uploaded: number;
  queued_or_processing: number;
  needs_review: number;
  graded_unpublished: number;
  published: number;
  failed_or_paused: number;
}

export interface AdminAiHealth {
  total_calls: number;
  success_rate_pct: number;
  p50_ms: number;
  p95_ms: number;
  total_tokens: number;
  estimated_cost_usd: number;
}

interface AdminThroughputSectionProps {
  throughput?: AdminThroughputData | null;
  funnel?: AdminPipelineFunnel | null;
  aiHealth?: AdminAiHealth | null;
  activeModel?: string;
  days: number;
  isLoading: boolean;
}

function shortDateLabel(isoDate: string): string {
  const parts = isoDate.split("-");
  if (parts.length !== 3) return isoDate;
  const monthNames = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const m = Number(parts[1]) - 1;
  const d = Number(parts[2]);
  return `${d} ${monthNames[m] || ""}`;
}

function formatTurnaround(mins: number): string {
  if (!mins || mins <= 0) return "—";
  if (mins < 60) return `${Math.round(mins)}m`;
  const hrs = mins / 60;
  if (hrs < 24) return `${hrs.toFixed(1)}h`;
  return `${(hrs / 24).toFixed(1)}d`;
}

function formatCompact(num: number): string {
  if (num >= 1_000_000) return `${(num / 1_000_000).toFixed(1)}M`;
  if (num >= 1_000) return `${(num / 1_000).toFixed(1)}k`;
  return String(num);
}

const ThroughputTooltip = ({ active, payload, label }: any) => {
  if (!active || !payload || payload.length === 0) return null;
  const row = payload[0]?.payload as ThroughputPoint;
  const title =
    row?.endDate && row.endDate !== row.date
      ? `${shortDateLabel(row.date)} – ${shortDateLabel(row.endDate)}`
      : shortDateLabel(String(label || ""));
  return (
    <div className="rounded-lg border border-hairline bg-surface px-3 py-2 shadow-lg text-xs space-y-1">
      <div className="font-semibold text-ink">{title}</div>
      <div className="flex items-center justify-between gap-4">
        <span className="inline-flex items-center gap-1.5 text-ink-muted">
          <span className="h-2 w-2 rounded-xs bg-[#0075de]" /> Submitted
        </span>
        <span className="font-mono font-semibold text-ink tabular-nums">{row?.submitted ?? 0}</span>
      </div>
      <div className="flex items-center justify-between gap-4">
        <span className="inline-flex items-center gap-1.5 text-ink-muted">
          <span className="h-2 w-2 rounded-xs bg-[#1aae39]" /> Graded
        </span>
        <span className="font-mono font-semibold text-ink tabular-nums">{row?.graded ?? 0}</span>
      </div>
      {row?.avg_score_pct != null && (
        <div className="flex items-center justify-between gap-4 pt-1 border-t border-hairline">
          <span className="inline-flex items-center gap-1.5 text-ink-muted">
            <span className="h-2 w-2 rounded-full bg-[#dd5b00]" /> Avg Score
          </span>
          <span className="font-mono font-semibold text-ink tabular-nums">{row.avg_score_pct}%</span>
        </div>
      )}
    </div>
  );
};

export const AdminThroughputSection = React.memo(function AdminThroughputSection({
  throughput,
  funnel,
  aiHealth,
  activeModel,
  days,
  isLoading,
}: AdminThroughputSectionProps) {
  const [isMobile, setIsMobile] = useState(false);

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia("(max-width: 639px)");
    const sync = () => setIsMobile(mq.matches);
    sync();
    mq.addEventListener("change", sync);
    return () => mq.removeEventListener("change", sync);
  }, []);

  const chartData = useMemo(() => {
    const raw = throughput?.daily_series || [];
    const bucketSize = isMobile
      ? days > 30
        ? 7
        : days > 14
          ? 3
          : 1
      : days > 30
        ? 3
        : 1;
    if (bucketSize <= 1) return raw;
    const buckets: ThroughputPoint[] = [];
    for (let i = 0; i < raw.length; i += bucketSize) {
      const slice = raw.slice(i, i + bucketSize);
      const scores = slice.map((x) => x.avg_score_pct).filter((v): v is number => v != null);
      buckets.push({
        date: slice[0].date,
        endDate: slice[slice.length - 1].date,
        submitted: slice.reduce((a, b) => a + b.submitted, 0),
        graded: slice.reduce((a, b) => a + b.graded, 0),
        published: slice.reduce((a, b) => a + b.published, 0),
        pages: slice.reduce((a, b) => a + b.pages, 0),
        avg_score_pct:
          scores.length > 0
            ? Math.round((scores.reduce((a, b) => a + b, 0) / scores.length) * 10) / 10
            : null,
      });
    }
    return buckets;
  }, [throughput?.daily_series, days, isMobile]);

  const funnelRows = useMemo(() => {
    const f = funnel || {
      uploaded: 0,
      queued_or_processing: 0,
      needs_review: 0,
      graded_unpublished: 0,
      published: 0,
      failed_or_paused: 0,
    };
    const total = Math.max(
      1,
      f.uploaded +
        f.queued_or_processing +
        f.needs_review +
        f.graded_unpublished +
        f.published +
        f.failed_or_paused
    );
    return [
      { label: "Published", value: f.published, color: "bg-[#1aae39]", pct: (f.published / total) * 100 },
      { label: "Graded (Unpub.)", value: f.graded_unpublished, color: "bg-[#0075de]", pct: (f.graded_unpublished / total) * 100 },
      { label: "Needs Review", value: f.needs_review, color: "bg-[#dd5b00]", pct: (f.needs_review / total) * 100 },
      { label: "Uploaded", value: f.uploaded, color: "bg-slate-400 dark:bg-slate-500", pct: (f.uploaded / total) * 100 },
      { label: "Queued / Grading", value: f.queued_or_processing, color: "bg-[#62aef0]", pct: (f.queued_or_processing / total) * 100 },
      { label: "Failed / Paused", value: f.failed_or_paused, color: "bg-rose-500", pct: (f.failed_or_paused / total) * 100 },
    ];
  }, [funnel]);

  if (isLoading && !throughput) {
    return (
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-8 notion-card p-5 space-y-4">
          <Skeleton className="h-5 w-48 rounded-xs" />
          <Skeleton className="h-[260px] w-full rounded-md" />
        </div>
        <div className="lg:col-span-4 space-y-4">
          <div className="notion-card p-5 space-y-3">
            <Skeleton className="h-5 w-36 rounded-xs" />
            {[1, 2, 3, 4].map((i) => (
              <Skeleton key={i} className="h-5 w-full rounded-xs" />
            ))}
          </div>
          <div className="notion-card p-5 space-y-3">
            <Skeleton className="h-5 w-32 rounded-xs" />
            <Skeleton className="h-12 w-full rounded-xs" />
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
      {/* Left 8 cols: Paper Throughput & Score Velocity */}
      <div className="lg:col-span-8 notion-card p-4 sm:p-5 flex flex-col gap-4 min-w-0">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="space-y-0.5 min-w-0">
            <h2 className="notion-section-title text-sm sm:text-base text-ink">
              Paper Throughput &amp; Score Velocity
            </h2>
            <p className="text-xs text-ink-muted">
              Submitted vs graded scripts with average published score overlay ({days}D)
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3 sm:gap-4 text-xs shrink-0">
            <div>
              <div className="text-[10px] text-ink-muted uppercase tracking-wide">Scripts</div>
              <div className="font-mono font-semibold text-ink tabular-nums">
                {throughput?.total_submitted ?? 0}
              </div>
            </div>
            <div>
              <div className="text-[10px] text-ink-muted uppercase tracking-wide">Pages</div>
              <div className="font-mono font-semibold text-ink tabular-nums">
                {formatCompact(throughput?.total_pages ?? 0)}
              </div>
            </div>
            <div>
              <div className="text-[10px] text-ink-muted uppercase tracking-wide">Med. TAT</div>
              <div className="font-mono font-semibold text-ink tabular-nums">
                {formatTurnaround(throughput?.median_turnaround_min ?? 0)}
              </div>
            </div>
          </div>
        </div>

        <div className="w-full h-[230px] sm:h-[260px] min-w-0">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart
              data={chartData}
              margin={{ top: 8, right: 4, left: -18, bottom: 0 }}
              barGap={2}
              barCategoryGap={isMobile ? "18%" : "22%"}
            >
              <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--color-hairline, #e6e6e6)" opacity={0.55} />
              <XAxis
                dataKey="date"
                tickFormatter={shortDateLabel}
                tick={{ fontSize: 10, fill: "#888" }}
                axisLine={false}
                tickLine={false}
                minTickGap={22}
              />
              <YAxis
                yAxisId="left"
                allowDecimals={false}
                tick={{ fontSize: 10, fill: "#888" }}
                axisLine={false}
                tickLine={false}
              />
              <YAxis
                yAxisId="right"
                orientation="right"
                domain={[0, 100]}
                tick={{ fontSize: 10, fill: "#888" }}
                tickFormatter={(v) => `${v}%`}
                axisLine={false}
                tickLine={false}
                width={38}
              />
              <Tooltip content={<ThroughputTooltip />} cursor={{ fill: "rgba(0, 117, 222, 0.06)" }} />
              <Bar yAxisId="left" dataKey="submitted" fill="#0075de" radius={[3, 3, 0, 0]} maxBarSize={isMobile ? 16 : 18} />
              <Bar yAxisId="left" dataKey="graded" fill="#1aae39" radius={[3, 3, 0, 0]} maxBarSize={isMobile ? 16 : 18} />
              <Line
                yAxisId="right"
                type="monotone"
                dataKey="avg_score_pct"
                stroke="#dd5b00"
                strokeWidth={2}
                dot={{ r: 2.5, fill: "#dd5b00" }}
                connectNulls
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>

        <div className="flex flex-wrap items-center gap-4 text-[11px] text-ink-muted pt-1 border-t border-hairline">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-xs bg-[#0075de]" /> Submitted
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-xs bg-[#1aae39]" /> Graded
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-0.5 w-3.5 bg-[#dd5b00] rounded-full" /> Avg Published Score %
          </span>
        </div>
      </div>

      {/* Right 4 cols: Pipeline Funnel + AI Engine Health */}
      <div className="lg:col-span-4 flex flex-col gap-4 min-w-0">
        {/* Pipeline Funnel */}
        <div className="notion-card p-4 sm:p-5 space-y-3.5 flex-1">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-ink">
              <Layers className="h-4 w-4 text-primary shrink-0" />
              <span>Grading Pipeline Funnel</span>
            </div>
            <span className="text-[10px] text-ink-muted">All-time active</span>
          </div>
          <div className="space-y-2.5">
            {funnelRows.map((row) => (
              <div key={row.label} className="space-y-1">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="text-ink-secondary">{row.label}</span>
                  <span className="font-mono font-semibold text-ink tabular-nums">{row.value}</span>
                </div>
                <div className="h-1.5 w-full rounded-full bg-canvas-soft overflow-hidden">
                  <div
                    className={`h-full rounded-full transition-[width] duration-500 ${row.color}`}
                    style={{ width: `${row.value > 0 ? Math.max(3, row.pct) : 0}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* AI Engine Health */}
        <div className="notion-card p-4 sm:p-5 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-ink min-w-0">
              <Cpu className="h-4 w-4 text-primary shrink-0" />
              <span className="truncate">AI Engine Health</span>
            </div>
            <Link
              href="/telemetry"
              className="inline-flex items-center gap-1 text-[11px] font-medium text-primary hover:underline shrink-0"
            >
              <span>Telemetry</span>
              <ArrowRight className="h-3 w-3" />
            </Link>
          </div>

          <div className="grid grid-cols-2 gap-2.5 text-xs">
            <div className="rounded-md bg-canvas-soft border border-hairline p-2.5">
              <div className="text-[10px] text-ink-muted">Success Rate ({days}D)</div>
              <div
                className={`font-mono text-sm font-semibold tabular-nums mt-0.5 ${
                  (aiHealth?.success_rate_pct ?? 100) >= 97
                    ? "text-emerald-600 dark:text-emerald-400"
                    : "text-amber-600 dark:text-amber-400"
                }`}
              >
                {(aiHealth?.success_rate_pct ?? 100).toFixed(1)}%
              </div>
            </div>
            <div className="rounded-md bg-canvas-soft border border-hairline p-2.5">
              <div className="text-[10px] text-ink-muted">P50 / P95 Latency</div>
              <div className="font-mono text-sm font-semibold text-ink tabular-nums mt-0.5">
                {((aiHealth?.p50_ms ?? 0) / 1000).toFixed(1)}s / {((aiHealth?.p95_ms ?? 0) / 1000).toFixed(1)}s
              </div>
            </div>
            <div className="rounded-md bg-canvas-soft border border-hairline p-2.5">
              <div className="text-[10px] text-ink-muted">Tokens ({aiHealth?.total_calls ?? 0} calls)</div>
              <div className="font-mono text-sm font-semibold text-ink tabular-nums mt-0.5">
                {formatCompact(aiHealth?.total_tokens ?? 0)}
              </div>
            </div>
            <div className="rounded-md bg-canvas-soft border border-hairline p-2.5">
              <div className="text-[10px] text-ink-muted">Est. Cost ({activeModel?.split("-")[1] || "AI"})</div>
              <div className="font-mono text-sm font-semibold text-ink tabular-nums mt-0.5">
                ${(aiHealth?.estimated_cost_usd ?? 0).toFixed(2)}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
});
