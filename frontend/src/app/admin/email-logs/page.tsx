"use client";

import React, { useState, useEffect, useMemo } from "react";
import {
  Mail,
  Send,
  Inbox,
  AlertTriangle,
  CheckCircle2,
  RefreshCw,
  Search,
  ChevronLeft,
  ChevronRight,
  X,
} from "lucide-react";
import { useBreadcrumbs } from "@/lib/BreadcrumbContext";
import { useToast } from "@/lib/ToastContext";
import { useEmailLogs } from "@/lib/queries";
import { getAuthToken, getStoredUser } from "@/lib/api";
import { Skeleton, AppleSelect, MetricValue, RefetchProgressLine } from "@/components/ui";
import type { EmailLogEntry, EmailType, EmailStatus } from "@/lib/types";

const EMAIL_TYPE_LABELS: Record<string, string> = {
  OTP: "OTP Verification",
  ADMIN_ISSUE_ALERT: "Issue Alert",
  ISSUE_RESOLVED: "Issue Resolved",
  SECURITY_LINK: "Security Link",
  PILOT_INQUIRY: "Pilot Inquiry",
  PILOT_ACK: "Pilot Ack",
  CONTACT_ADMIN: "Contact Form",
  CONTACT_ACK: "Contact Ack",
  OTHER: "Other",
};

const TYPE_BADGE: Record<string, string> = {
  OTP: "bg-blue-50 dark:bg-blue-950/40 text-blue-700 dark:text-blue-300 border-blue-200 dark:border-blue-800",
  ADMIN_ISSUE_ALERT: "bg-red-50 dark:bg-red-950/40 text-red-700 dark:text-red-300 border-red-200 dark:border-red-800",
  ISSUE_RESOLVED: "bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800",
  SECURITY_LINK: "bg-purple-50 dark:bg-purple-950/40 text-purple-700 dark:text-purple-300 border-purple-200 dark:border-purple-800",
  PILOT_INQUIRY: "bg-amber-50 dark:bg-amber-950/40 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-800",
  PILOT_ACK: "bg-amber-50 dark:bg-amber-950/40 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-800",
  CONTACT_ADMIN: "bg-sky-50 dark:bg-sky-950/40 text-sky-700 dark:text-sky-300 border-sky-200 dark:border-sky-800",
  CONTACT_ACK: "bg-sky-50 dark:bg-sky-950/40 text-sky-700 dark:text-sky-300 border-sky-200 dark:border-sky-800",
  OTHER: "bg-canvas-soft text-ink-muted border-hairline",
};

const STATUS_BADGE: Record<string, string> = {
  SENT: "bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800",
  FAILED: "bg-red-50 dark:bg-red-950/40 text-red-700 dark:text-red-300 border-red-200 dark:border-red-800",
  SKIPPED: "bg-canvas-soft text-ink-muted border-hairline",
  MOCK: "bg-canvas-soft text-ink-faint border-hairline",
};

const STATUS_DOT: Record<string, string> = {
  SENT: "bg-emerald-500",
  FAILED: "bg-red-500",
  SKIPPED: "bg-ink-faint",
  MOCK: "bg-ink-faint",
};

const PAGE_SIZE = 50;

export default function AdminEmailLogsPage() {
  const { setTrail } = useBreadcrumbs();
  const { toast } = useToast();

  const [dirFilter, setDirFilter] = useState("ALL");
  const [typeFilter, setTypeFilter] = useState("ALL");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [page, setPage] = useState(1);
  const [detailEntry, setDetailEntry] = useState<EmailLogEntry | null>(null);

  // Debounce search
  useEffect(() => {
    const t = setTimeout(() => {
      setDebouncedSearch(search);
      setPage(1);
    }, 300);
    return () => clearTimeout(t);
  }, [search]);

  // Reset page on filter change
  useEffect(() => { setPage(1); }, [dirFilter, typeFilter, statusFilter]);

  const { data, isLoading, isFetching, refetch } = useEmailLogs({
    direction: dirFilter !== "ALL" ? dirFilter : undefined,
    email_type: typeFilter !== "ALL" ? typeFilter : undefined,
    status: statusFilter !== "ALL" ? statusFilter : undefined,
    search: debouncedSearch || undefined,
    page,
    page_size: PAGE_SIZE,
  });

  const logs = data?.logs ?? [];
  const summary = data?.summary;
  const pagination = data?.pagination;

  useEffect(() => {
    setTrail({ group: "Workspace", segments: [{ label: "Email Audit Log" }] });
  }, [setTrail]);

  // Auth guard
  useEffect(() => {
    const token = getAuthToken();
    const stored = getStoredUser();
    if (!token || (stored && stored.role !== "ROOT_ADMIN")) {
      window.location.replace(stored?.role === "BRANCH_MANAGER" ? "/branch/batches" : "/auth/login?role=staff");
    }
  }, []);

  const brevoQuotaUsedToday = (summary?.today_sent ?? 0) + (summary?.today_failed ?? 0);

  return (
    <div className="space-y-8 max-w-6xl mx-auto pb-12 cascade-group">
      {/* Page Header */}
      <header className="pb-4 border-b border-hairline flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div className="space-y-1.5 min-w-0">
          <p className="notion-eyebrow text-ink-muted">Root Admin · Communication</p>
          <h1 className="notion-heading-2 text-2xl sm:text-[26px] text-ink">Email Audit Log</h1>
          <p className="text-xs sm:text-sm text-ink-muted leading-relaxed max-w-2xl">
            Full outgoing email history dispatched through Brevo. Track OTPs, issue alerts, resolution notifications, security confirmations, and contact form submissions.
          </p>
        </div>
        <button
          type="button"
          onClick={() => refetch()}
          disabled={isFetching}
          className="notion-btn-utility justify-center w-full sm:w-auto shrink-0 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 shrink-0 ${isFetching ? "animate-spin" : ""}`} />
          <span>Refresh</span>
        </button>
      </header>

      {/* Summary Cards */}
      <section className="grid grid-cols-2 lg:grid-cols-4 gap-3 cascade-fast">
        <div className="notion-card p-3.5 sm:p-4 flex flex-col justify-between min-h-[104px]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-ink-muted truncate">Total Logged</span>
            <span className="h-6 w-6 rounded-md bg-canvas-soft border border-hairline flex items-center justify-center shrink-0">
              <Mail className="h-3.5 w-3.5 text-ink-secondary" />
            </span>
          </div>
          <div className="mt-2">
            <MetricValue isLoading={isLoading} value={summary?.total ?? 0} className="notion-heading-3 text-[22px] text-ink tabular-nums" width="w-12" />
          </div>
          <div className="text-xs text-ink-muted mt-1">All time records</div>
        </div>

        <div className="notion-card p-3.5 sm:p-4 flex flex-col justify-between min-h-[104px]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-ink-muted truncate">Sent Today</span>
            <span className="h-6 w-6 rounded-md bg-canvas-soft border border-hairline flex items-center justify-center shrink-0">
              <Send className="h-3.5 w-3.5 text-ink-secondary" />
            </span>
          </div>
          <div className="mt-2">
            <MetricValue isLoading={isLoading} value={summary?.today_sent ?? 0} className="notion-heading-3 text-[22px] text-ink tabular-nums" width="w-10" />
          </div>
          <div className="text-xs text-ink-muted mt-1 flex items-center gap-1.5">
            <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 shrink-0" />
            <span>Delivered via Brevo</span>
          </div>
        </div>

        <div className="notion-card p-3.5 sm:p-4 flex flex-col justify-between min-h-[104px]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-ink-muted truncate">Failed Today</span>
            <span className="h-6 w-6 rounded-md bg-canvas-soft border border-hairline flex items-center justify-center shrink-0">
              <AlertTriangle className="h-3.5 w-3.5 text-ink-secondary" />
            </span>
          </div>
          <div className="mt-2">
            <MetricValue isLoading={isLoading} value={summary?.today_failed ?? 0} className="notion-heading-3 text-[22px] text-ink tabular-nums" width="w-10" />
          </div>
          <div className="text-xs text-ink-muted mt-1 flex items-center gap-1.5">
            <span className="w-1.5 h-1.5 rounded-full bg-red-500 shrink-0" />
            <span>Delivery failures</span>
          </div>
        </div>

        <div className="notion-card p-3.5 sm:p-4 flex flex-col justify-between min-h-[104px]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-ink-muted truncate">Brevo Quota</span>
            <span className="h-6 w-6 rounded-md bg-canvas-soft border border-hairline flex items-center justify-center shrink-0">
              <CheckCircle2 className="h-3.5 w-3.5 text-ink-secondary" />
            </span>
          </div>
          <div className="mt-2">
            {isLoading ? (
              <Skeleton className="h-6 w-20 rounded-md" />
            ) : (
              <span className="text-[22px] font-bold text-ink tabular-nums">{brevoQuotaUsedToday}<span className="text-sm font-medium text-ink-muted"> / 280</span></span>
            )}
          </div>
          <div className="text-xs text-ink-muted mt-1">
            <div className="w-full bg-canvas-soft rounded-full h-1.5 mt-1 overflow-hidden">
              <div
                className={`h-1.5 rounded-full transition-all ${brevoQuotaUsedToday > 240 ? "bg-red-500" : brevoQuotaUsedToday > 180 ? "bg-amber-500" : "bg-emerald-500"}`}
                style={{ width: `${Math.min(100, (brevoQuotaUsedToday / 280) * 100)}%` }}
              />
            </div>
          </div>
        </div>
      </section>

      {/* Filters + Table */}
      <section className="space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-2 pb-1">
          <div className="min-w-0 space-y-0.5">
            <div className="flex items-center gap-2 flex-wrap">
              <h2 className="notion-section-title text-base sm:text-[18px] text-ink">Email Records</h2>
              <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium bg-surface border border-hairline text-ink-muted tabular-nums">
                {pagination?.total ?? 0} total
              </span>
            </div>
          </div>
        </div>

        {/* Filter Bar */}
        <div className="notion-card p-3 sm:p-3.5 flex flex-col lg:flex-row lg:items-center justify-between gap-3">
          <div className="flex flex-col sm:flex-row sm:items-center gap-2.5 min-w-0 flex-wrap">
            {/* Direction pills */}
            <div className="inline-flex items-center gap-1 p-1 rounded-md bg-canvas-soft border border-hairline">
              {["ALL", "OUTGOING", "INCOMING"].map((d) => (
                <button key={d} type="button" onClick={() => setDirFilter(d)}
                  className={`px-2.5 py-1 rounded-sm text-xs font-medium transition-colors cursor-pointer whitespace-nowrap ${dirFilter === d ? "bg-surface text-ink border border-hairline shadow-2xs" : "text-ink-muted hover:text-ink"}`}>
                  {d === "ALL" ? "All" : d === "OUTGOING" ? "Outgoing" : "Incoming"}
                </button>
              ))}
            </div>

            {/* Status pills */}
            <div className="inline-flex items-center gap-1 p-1 rounded-md bg-canvas-soft border border-hairline">
              {["ALL", "SENT", "FAILED", "MOCK"].map((s) => (
                <button key={s} type="button" onClick={() => setStatusFilter(s)}
                  className={`px-2.5 py-1 rounded-sm text-xs font-medium transition-colors cursor-pointer whitespace-nowrap ${statusFilter === s ? "bg-surface text-ink border border-hairline shadow-2xs" : "text-ink-muted hover:text-ink"}`}>
                  {s === "ALL" ? "All Status" : s}
                </button>
              ))}
            </div>

            <AppleSelect
              size="sm"
              value={typeFilter}
              onChange={(val) => setTypeFilter(val)}
              options={[
                { value: "ALL", label: "All Types" },
                ...Object.entries(EMAIL_TYPE_LABELS).map(([k, v]) => ({ value: k, label: v })),
              ]}
              className="sm:max-w-[180px]"
            />
          </div>

          {/* Search */}
          <div className="relative w-full lg:w-64 shrink-0">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-ink-muted pointer-events-none" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search email, subject..."
              className="w-full pl-8 pr-3 py-1.5 rounded-xs border border-[#dddddd] dark:border-[#333333] bg-surface text-xs text-ink placeholder:text-ink-faint focus:outline-none focus:border-primary"
            />
          </div>
        </div>

        {/* Table */}
        <div className="relative">
          <RefetchProgressLine isFetching={isFetching} />
          <div className={`notion-card overflow-hidden ${isFetching ? "opacity-75 transition-opacity" : ""}`}>
            {/* Table Header */}
            <div className="hidden sm:grid grid-cols-[140px_1fr_120px_90px_80px] gap-3 px-4 py-2.5 border-b border-hairline bg-canvas-soft text-[11px] font-semibold text-ink-muted uppercase tracking-wide">
              <span>Timestamp</span>
              <span>To · Subject</span>
              <span>Type</span>
              <span>Status</span>
              <span>HTTP</span>
            </div>

            {isLoading && logs.length === 0 ? (
              <div className="divide-y divide-hairline">
                {[1,2,3,4,5].map(i => (
                  <div key={i} className="px-4 py-3 flex flex-col sm:grid sm:grid-cols-[140px_1fr_120px_90px_80px] gap-3 items-start sm:items-center">
                    <Skeleton className="h-3 w-24 rounded-xs" />
                    <div className="space-y-1.5 w-full">
                      <Skeleton className="h-3 w-32 rounded-xs" />
                      <Skeleton className="h-3 w-48 rounded-xs" />
                    </div>
                    <Skeleton className="h-5 w-20 rounded-xs" />
                    <Skeleton className="h-5 w-14 rounded-xs" />
                    <Skeleton className="h-3 w-8 rounded-xs" />
                  </div>
                ))}
              </div>
            ) : logs.length === 0 ? (
              <div className="py-14 text-center space-y-2">
                <div className="mx-auto h-10 w-10 rounded-lg bg-canvas-soft border border-hairline flex items-center justify-center text-ink-secondary">
                  <Inbox className="h-5 w-5" />
                </div>
                <p className="text-sm font-semibold text-ink">No email records yet</p>
                <p className="text-xs text-ink-muted max-w-sm mx-auto">Email logs will appear here as your system sends transactional emails through Brevo.</p>
              </div>
            ) : (
              <div className="divide-y divide-hairline">
                {logs.map((entry) => {
                  const dateStr = new Date(entry.created_at).toLocaleString(undefined, {
                    month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
                  });
                  const typeBadge = TYPE_BADGE[entry.email_type] ?? TYPE_BADGE.OTHER;
                  const statusBadge = STATUS_BADGE[entry.status] ?? STATUS_BADGE.MOCK;
                  const statusDot = STATUS_DOT[entry.status] ?? "bg-ink-faint";
                  return (
                    <button
                      key={entry.id}
                      type="button"
                      onClick={() => setDetailEntry(entry)}
                      className="w-full text-left px-4 py-3 flex flex-col sm:grid sm:grid-cols-[140px_1fr_120px_90px_80px] gap-3 items-start sm:items-center hover:bg-canvas-soft/60 transition-colors group cursor-pointer"
                    >
                      <span className="text-[11px] text-ink-muted tabular-nums whitespace-nowrap">{dateStr}</span>

                      <div className="min-w-0 w-full">
                        <div className="text-xs font-medium text-ink truncate">{entry.to_email}</div>
                        <div className="text-[11px] text-ink-muted truncate">{entry.subject}</div>
                      </div>

                      <span className={`inline-flex items-center px-2 py-0.5 rounded-xs border text-[10px] font-semibold uppercase tracking-wide ${typeBadge}`}>
                        {EMAIL_TYPE_LABELS[entry.email_type] ?? entry.email_type}
                      </span>

                      <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-xs border text-[10px] font-semibold ${statusBadge}`}>
                        <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${statusDot}`} />
                        {entry.status}
                      </span>

                      <span className="text-xs tabular-nums text-ink-muted">
                        {entry.brevo_status_code ?? "—"}
                      </span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          {/* Pagination */}
          {pagination && pagination.total_pages > 1 && (
            <div className="flex items-center justify-between mt-4 px-1 text-xs text-ink-muted">
              <span>Page {pagination.page} of {pagination.total_pages} · {pagination.total} records</span>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setPage(p => Math.max(1, p - 1))}
                  disabled={page <= 1}
                  className="p-1.5 rounded-md border border-hairline bg-surface hover:bg-canvas-soft disabled:opacity-40 disabled:cursor-not-allowed transition-colors cursor-pointer"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => setPage(p => Math.min(pagination.total_pages, p + 1))}
                  disabled={page >= pagination.total_pages}
                  className="p-1.5 rounded-md border border-hairline bg-surface hover:bg-canvas-soft disabled:opacity-40 disabled:cursor-not-allowed transition-colors cursor-pointer"
                >
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}
        </div>
      </section>

      {/* Detail Drawer */}
      {detailEntry && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center p-4 bg-black/40" onClick={() => setDetailEntry(null)}>
          <div
            className="w-full max-w-lg bg-surface rounded-xl border border-hairline shadow-notion-modal overflow-hidden"
            onClick={e => e.stopPropagation()}
          >
            <div className="flex items-center justify-between px-5 py-3.5 border-b border-hairline">
              <div className="flex items-center gap-2">
                <Mail className="h-4 w-4 text-primary shrink-0" />
                <span className="font-semibold text-sm text-ink">Email Detail</span>
              </div>
              <button type="button" onClick={() => setDetailEntry(null)} className="p-1 rounded-md text-ink-muted hover:text-ink hover:bg-canvas-soft transition-colors cursor-pointer">
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="p-5 space-y-3 overflow-y-auto max-h-[70vh]">
              {[
                ["ID", detailEntry.id],
                ["Direction", detailEntry.direction],
                ["Type", EMAIL_TYPE_LABELS[detailEntry.email_type] ?? detailEntry.email_type],
                ["To", detailEntry.to_email + (detailEntry.to_name ? ` (${detailEntry.to_name})` : "")],
                ["From", detailEntry.from_email ?? "—"],
                ["Subject", detailEntry.subject],
                ["Status", detailEntry.status],
                ["HTTP Code", String(detailEntry.brevo_status_code ?? "—")],
                ["Timestamp", new Date(detailEntry.created_at).toLocaleString()],
                ["Resource", detailEntry.related_resource_type ? `${detailEntry.related_resource_type} · ${detailEntry.related_resource_id ?? "—"}` : "—"],
                ["Error", detailEntry.error_detail ?? "—"],
              ].map(([label, value]) => (
                <div key={label} className="flex gap-3 text-xs">
                  <span className="w-24 shrink-0 text-ink-muted font-medium">{label}</span>
                  <span className="text-ink break-all">{value}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
