"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  Building2,
  ChevronDown,
  ChevronRight,
  HardDrive,
  Mail,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { Skeleton } from "@/components/ui";

export interface BranchBatchRow {
  batch_id: string;
  batch_name: string;
  total_students: number;
  claimed_students: number;
  parents_active: number;
  drive_connected: number;
  push_devices: number;
  active_7d: number;
}

export interface BranchMatrixItem {
  institute_id: string;
  institute_name: string;
  branch_id: string;
  branch_name: string;
  total_students: number;
  claimed_students: number;
  parents_active: number;
  drive_connected: number;
  push_devices: number;
  active_7d: number;
  avg_score_pct: number | null;
  batches: BranchBatchRow[];
}

export interface MarkAiData {
  daily_series: Array<{ date: string; messages: number; unique_users: number }>;
  total_messages: number;
  unique_students: number;
  artifacts_count: number;
}

export interface InfraHealthData {
  r2_active_pdfs: number;
  r2_purged_pdfs: number;
  r2_total_bytes: number;
  next_purge_at: string | null;
  brevo_sent_today: number;
  brevo_quota_limit: number;
  brevo_failed_7d: number;
  brevo_sent_7d: number;
  sessions_healthy: number;
  sessions_expiring_48h: number;
}

interface AdminAdoptionAndInfraSectionProps {
  branches?: BranchMatrixItem[];
  markAi?: MarkAiData | null;
  infra?: InfraHealthData | null;
  days: number;
  isLoading: boolean;
  onOpenBranch: (branch: BranchMatrixItem) => void;
}

function pct(part: number, total: number): number {
  if (!total || total <= 0) return 0;
  return Math.round((part / total) * 100);
}

function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return "0 MB";
  const gb = bytes / (1024 * 1024 * 1024);
  if (gb >= 1) return `${gb.toFixed(2)} GB`;
  return `${(bytes / (1024 * 1024)).toFixed(0)} MB`;
}

function daysUntil(iso?: string | null): number | null {
  if (!iso) return null;
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return null;
  return Math.ceil((dt.getTime() - Date.now()) / (1000 * 60 * 60 * 24));
}

function shortDate(isoDate: string): string {
  const parts = isoDate.split("-");
  if (parts.length !== 3) return isoDate;
  const monthNames = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return `${Number(parts[2])} ${monthNames[Number(parts[1]) - 1] || ""}`;
}

export const AdminAdoptionAndInfraSection = React.memo(function AdminAdoptionAndInfraSection({
  branches = [],
  markAi,
  infra,
  days,
  isLoading,
  onOpenBranch,
}: AdminAdoptionAndInfraSectionProps) {
  const router = useRouter();
  const [expandedBranchId, setExpandedBranchId] = useState<string | null>(null);

  if (isLoading && branches.length === 0) {
    return (
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-7 notion-card p-5 space-y-3">
          <Skeleton className="h-5 w-52 rounded-xs" />
          {[1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-14 w-full rounded-md" />
          ))}
        </div>
        <div className="lg:col-span-5 space-y-4">
          <div className="notion-card p-5 space-y-3">
            <Skeleton className="h-5 w-40 rounded-xs" />
            <Skeleton className="h-[160px] w-full rounded-md" />
          </div>
          <Skeleton className="h-24 w-full rounded-lg" />
        </div>
      </div>
    );
  }

  const purgeDaysLeft = daysUntil(infra?.next_purge_at);
  const purgeWarning = purgeDaysLeft !== null && purgeDaysLeft < 30;
  const brevoPct = pct(infra?.brevo_sent_today ?? 0, infra?.brevo_quota_limit ?? 280);
  const totalSessions = (infra?.sessions_healthy ?? 0) + (infra?.sessions_expiring_48h ?? 0);
  const healthySessionPct = pct(infra?.sessions_healthy ?? 0, totalSessions);

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
      {/* Left 7 cols: Multi-Branch & Batch Adoption Matrix */}
      <div className="lg:col-span-7 notion-card p-4 sm:p-5 space-y-3.5 min-w-0">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div className="space-y-0.5 min-w-0">
            <h2 className="notion-section-title text-sm sm:text-base text-ink flex items-center gap-2">
              <Building2 className="h-4 w-4 text-primary shrink-0" />
              <span>Branch Adoption Matrix</span>
            </h2>
            <p className="text-xs text-ink-muted">
              PWA claims, parent linkage, Google Drive BYOS, and WebPush reach per branch
            </p>
          </div>
          <span className="text-[11px] text-ink-muted shrink-0 tabular-nums">
            {branches.length} branch{branches.length === 1 ? "" : "es"}
          </span>
        </div>

        {branches.length === 0 ? (
          <div className="py-8 text-center text-xs text-ink-muted">No active branches in this filter.</div>
        ) : (
          <div className="space-y-2.5">
            {branches.map((br) => {
              const isExpanded = expandedBranchId === br.branch_id;
              const claimPct = pct(br.claimed_students, br.total_students);
              const parentPct = pct(br.parents_active, br.total_students);
              const drivePct = pct(br.drive_connected, br.total_students);
              const pushPct = pct(br.push_devices, br.total_students);

              return (
                <div
                  key={br.branch_id}
                  className="rounded-lg border border-hairline bg-canvas-soft/40 overflow-hidden"
                >
                  <div className="p-3 sm:p-3.5 flex flex-col gap-3">
                    <div className="flex items-center justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => setExpandedBranchId((prev) => (prev === br.branch_id ? null : br.branch_id))}
                        className="flex items-center gap-2 min-w-0 text-left cursor-pointer"
                      >
                        {isExpanded ? (
                          <ChevronDown className="h-4 w-4 text-primary shrink-0" />
                        ) : (
                          <ChevronRight className="h-4 w-4 text-ink-muted shrink-0" />
                        )}
                        <div className="min-w-0">
                          <div className="text-xs sm:text-sm font-semibold text-ink truncate">
                            {br.branch_name}
                          </div>
                          <div className="text-[11px] text-ink-muted truncate">
                            {br.institute_name} · {br.total_students} students · {br.active_7d} active (7d)
                          </div>
                        </div>
                      </button>

                      <div className="flex items-center gap-2 shrink-0">
                        {br.avg_score_pct != null && (
                          <span className="hidden sm:inline-flex px-2 py-0.5 rounded-full bg-surface border border-hairline text-[11px] font-mono font-semibold text-ink tabular-nums">
                            {br.avg_score_pct}% avg
                          </span>
                        )}
                        <button
                          type="button"
                          onClick={() => onOpenBranch(br)}
                          className="notion-btn-utility min-h-0 h-7 px-2.5 text-[11px]"
                        >
                          Batches
                        </button>
                      </div>
                    </div>

                    {/* 4 inline adoption progress metrics */}
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-[11px]">
                      <div className="space-y-1">
                        <div className="flex justify-between text-ink-muted">
                          <span>Claimed</span>
                          <span className="font-mono font-semibold text-ink tabular-nums">{claimPct}%</span>
                        </div>
                        <div className="h-1.5 rounded-full bg-surface overflow-hidden">
                          <div className="h-full rounded-full bg-[#0075de]" style={{ width: `${claimPct}%` }} />
                        </div>
                      </div>
                      <div className="space-y-1">
                        <div className="flex justify-between text-ink-muted">
                          <span>Parents</span>
                          <span className="font-mono font-semibold text-ink tabular-nums">{parentPct}%</span>
                        </div>
                        <div className="h-1.5 rounded-full bg-surface overflow-hidden">
                          <div className="h-full rounded-full bg-[#1aae39]" style={{ width: `${parentPct}%` }} />
                        </div>
                      </div>
                      <div className="space-y-1">
                        <div className="flex justify-between text-ink-muted">
                          <span>Drive</span>
                          <span className="font-mono font-semibold text-ink tabular-nums">{drivePct}%</span>
                        </div>
                        <div className="h-1.5 rounded-full bg-surface overflow-hidden">
                          <div className="h-full rounded-full bg-[#2a9d99]" style={{ width: `${drivePct}%` }} />
                        </div>
                      </div>
                      <div className="space-y-1">
                        <div className="flex justify-between text-ink-muted">
                          <span>WebPush</span>
                          <span className="font-mono font-semibold text-ink tabular-nums">{pushPct}%</span>
                        </div>
                        <div className="h-1.5 rounded-full bg-surface overflow-hidden">
                          <div className="h-full rounded-full bg-[#dd5b00]" style={{ width: `${pushPct}%` }} />
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Expandable Batch Rows */}
                  {isExpanded && br.batches.length > 0 && (
                    <div className="border-t border-hairline bg-surface divide-y divide-hairline">
                      {br.batches.map((b) => (
                        <div
                          key={b.batch_id}
                          className="px-3.5 py-2 flex flex-wrap items-center justify-between gap-2 text-[11px]"
                        >
                          <span className="font-medium text-ink min-w-[110px] truncate">{b.batch_name}</span>
                          <div className="flex flex-wrap items-center gap-3 text-ink-muted font-mono tabular-nums">
                            <span>Claimed {b.claimed_students}/{b.total_students}</span>
                            <span>Parents {b.parents_active}</span>
                            <span>Drive {b.drive_connected}</span>
                            <span>Push {b.push_devices}</span>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Right 5 cols: Mark AI Engagement + Infra Guardrails */}
      <div className="lg:col-span-5 flex flex-col gap-4 min-w-0">
        {/* Mark AI Tutor Chart */}
        <div className="notion-card p-4 sm:p-5 space-y-3 min-w-0">
          <div className="flex items-start justify-between gap-2">
            <div className="space-y-0.5 min-w-0">
              <div className="flex items-center gap-2 text-xs font-semibold text-ink">
                <Sparkles className="h-4 w-4 text-primary shrink-0" />
                <span>Mark AI Tutor Usage ({days}D)</span>
              </div>
              <p className="text-[11px] text-ink-muted tabular-nums">
                {markAi?.total_messages ?? 0} questions · {markAi?.unique_students ?? 0} students · {markAi?.artifacts_count ?? 0} visual cards
              </p>
            </div>
          </div>

          <div className="w-full h-[155px] min-w-0">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={markAi?.daily_series || []} margin={{ top: 6, right: 4, left: -24, bottom: 0 }}>
                <defs>
                  <linearGradient id="markAiGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#0075de" stopOpacity={0.28} />
                    <stop offset="95%" stopColor="#0075de" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--color-hairline, #e6e6e6)" opacity={0.5} />
                <XAxis
                  dataKey="date"
                  tickFormatter={shortDate}
                  tick={{ fontSize: 10, fill: "#888" }}
                  axisLine={false}
                  tickLine={false}
                  minTickGap={26}
                />
                <YAxis allowDecimals={false} tick={{ fontSize: 10, fill: "#888" }} axisLine={false} tickLine={false} />
                <Tooltip
                  cursor={{ stroke: "#0075de", strokeOpacity: 0.35, strokeWidth: 1 }}
                  content={({ active, payload, label }) => {
                    if (!active || !payload || payload.length === 0) return null;
                    const value = payload[0]?.value ?? 0;
                    return (
                      <div className="rounded-lg border border-hairline bg-surface px-3 py-2 shadow-lg text-xs space-y-1">
                        <div className="font-semibold text-ink">
                          {shortDate(String(label || ""))}
                        </div>
                        <div className="flex items-center justify-between gap-4">
                          <span className="inline-flex items-center gap-1.5 text-ink-muted">
                            <span className="h-2 w-2 rounded-full bg-[#0075de]" /> Messages
                          </span>
                          <span className="font-mono font-semibold text-ink tabular-nums">
                            {value}
                          </span>
                        </div>
                      </div>
                    );
                  }}
                />
                <Area
                  type="monotone"
                  dataKey="messages"
                  stroke="#0075de"
                  strokeWidth={2}
                  fill="url(#markAiGrad)"
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* 3-Tile Infrastructure Guardrail Strip */}
        <div className="grid grid-cols-1 sm:grid-cols-3 lg:grid-cols-1 gap-2.5">
          {/* Storage & Retention */}
          <div
            className={`notion-card p-3.5 flex items-center justify-between gap-3 ${
              purgeWarning ? "border-amber-300/80 dark:border-amber-800/70" : ""
            }`}
          >
            <div className="flex items-center gap-2.5 min-w-0">
              <span
                className={`h-8 w-8 rounded-md border flex items-center justify-center shrink-0 ${
                  purgeWarning
                    ? "bg-amber-500/10 border-amber-500/20 text-amber-600"
                    : "bg-canvas-soft border-hairline text-ink-secondary"
                }`}
              >
                <HardDrive className="h-4 w-4" />
              </span>
              <div className="min-w-0">
                <div className="text-xs font-semibold text-ink truncate">
                  R2 Storage ({formatBytes(infra?.r2_total_bytes ?? 0)})
                </div>
                <div className="text-[11px] text-ink-muted truncate tabular-nums">
                  {infra?.r2_active_pdfs ?? 0} live · {infra?.r2_purged_pdfs ?? 0} purged
                </div>
              </div>
            </div>
            <div className="text-right shrink-0">
              <div className="text-[10px] text-ink-muted">Next Purge</div>
              <div
                className={`font-mono text-[11px] font-semibold tabular-nums ${
                  purgeWarning ? "text-amber-600" : "text-emerald-600 dark:text-emerald-400"
                }`}
              >
                {purgeDaysLeft !== null ? `${purgeDaysLeft}d` : "None"}
              </div>
            </div>
          </div>

          {/* Brevo Quota */}
          <button
            type="button"
            onClick={() => router.push("/admin/email-logs")}
            className="notion-card p-3.5 flex items-center justify-between gap-3 text-left hover:border-[#d0d0d0] dark:hover:border-[#444444] transition-colors cursor-pointer"
          >
            <div className="flex items-center gap-2.5 min-w-0 flex-1">
              <span className="h-8 w-8 rounded-md bg-canvas-soft border border-hairline text-ink-secondary flex items-center justify-center shrink-0">
                <Mail className="h-4 w-4" />
              </span>
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex items-center justify-between gap-2 text-xs">
                  <span className="font-semibold text-ink truncate">Brevo Daily Quota</span>
                  <span className="font-mono text-[11px] font-semibold text-ink tabular-nums shrink-0">
                    {infra?.brevo_sent_today ?? 0}/{infra?.brevo_quota_limit ?? 280}
                  </span>
                </div>
                <div className="h-1.5 w-full rounded-full bg-canvas-soft overflow-hidden">
                  <div
                    className={`h-full rounded-full ${brevoPct > 85 ? "bg-amber-500" : "bg-[#0075de]"}`}
                    style={{ width: `${Math.min(100, brevoPct)}%` }}
                  />
                </div>
              </div>
            </div>
          </button>

          {/* Rolling 14D Session Health */}
          <div className="notion-card p-3.5 flex items-center justify-between gap-3">
            <div className="flex items-center gap-2.5 min-w-0">
              <span className="h-8 w-8 rounded-md bg-canvas-soft border border-hairline text-ink-secondary flex items-center justify-center shrink-0">
                <ShieldCheck className="h-4 w-4" />
              </span>
              <div className="min-w-0">
                <div className="text-xs font-semibold text-ink truncate">14D Rolling Sessions</div>
                <div className="text-[11px] text-ink-muted truncate tabular-nums">
                  {infra?.sessions_healthy ?? 0} healthy · {infra?.sessions_expiring_48h ?? 0} expiring &lt;48h
                </div>
              </div>
            </div>
            <span className="font-mono text-[11px] font-semibold text-emerald-600 dark:text-emerald-400 tabular-nums shrink-0">
              {healthySessionPct}%
            </span>
          </div>
        </div>
      </div>
    </div>
  );
});
