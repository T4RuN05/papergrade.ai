"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { ArrowRight, Building2, Calendar, Search } from "lucide-react";
import { Skeleton } from "@/components/ui";
import { formatExamDate, resolveExamDate } from "@/lib/dateFormat";

export type ExamBoardFilter =
  | "ALL"
  | "LIVE"
  | "NEEDS_GRADING"
  | "READY_TO_PUBLISH"
  | "PUBLISHED"
  | "DRAFT";

export interface ExamBoardRow {
  id: string;
  title: string;
  subject: string;
  institute_id: string;
  institute_name: string;
  branch_id: string;
  branch_name: string;
  created_at: string;
  lifecycle_status: string;
  is_published: boolean;
  total_marks: number;
  submitted_count: number;
  graded_count: number;
  needs_review_count: number;
  failed_count: number;
  avg_score_pct: number | null;
  has_open_window: boolean;
}

interface AdminExamsBoardProps {
  exams: ExamBoardRow[];
  filter: ExamBoardFilter;
  onFilterChange: (next: ExamBoardFilter) => void;
  isLoading: boolean;
  onInspectExam: (exam: ExamBoardRow) => void;
}

const FILTER_OPTIONS: Array<{ id: ExamBoardFilter; label: string }> = [
  { id: "ALL", label: "All" },
  { id: "LIVE", label: "Live Window" },
  { id: "NEEDS_GRADING", label: "Needs Grading" },
  { id: "READY_TO_PUBLISH", label: "Ready to Publish" },
  { id: "PUBLISHED", label: "Published" },
  { id: "DRAFT", label: "Draft" },
];

function formatLifecycleLabel(status: string, compact = false): string {
  const norm = (status || "DRAFT").trim().toUpperCase();
  const labels: Record<string, [string, string]> = {
    SUBMISSION_OPEN: ["Live Window", "Live"],
    SUBMISSION_CLOSED: ["Submission Closed", "Closed"],
    EVALUATION_READY: ["Ready to Grade", "Ready to Grade"],
    APPROVED: ["Rubric Approved", "Approved"],
    RUBRIC_APPROVED: ["Rubric Approved", "Approved"],
    EVALUATING: ["Evaluating", "Evaluating"],
    EVALUATED: ["Evaluated", "Evaluated"],
    PUBLISHED: ["Published", "Published"],
    ARCHIVED: ["Archived", "Archived"],
    DRAFT: ["Draft", "Draft"],
  };
  const pair = labels[norm];
  if (pair) return compact ? pair[1] : pair[0];
  return norm
    .toLowerCase()
    .split("_")
    .filter(Boolean)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ");
}

export const AdminExamsBoard = React.memo(function AdminExamsBoard({
  exams,
  filter,
  onFilterChange,
  isLoading,
  onInspectExam,
}: AdminExamsBoardProps) {
  const [search, setSearch] = useState("");

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return exams.filter((ex) => {
      if (filter === "LIVE" && !ex.has_open_window) return false;
      if (filter === "PUBLISHED" && !ex.is_published) return false;
      if (
        filter === "READY_TO_PUBLISH" &&
        !(
          !ex.is_published &&
          ex.submitted_count > 0 &&
          ex.graded_count === ex.submitted_count &&
          ex.failed_count === 0
        )
      ) {
        return false;
      }
      if (
        filter === "NEEDS_GRADING" &&
        !(ex.submitted_count > ex.graded_count || ex.failed_count > 0)
      ) {
        return false;
      }
      if (
        filter === "DRAFT" &&
        !(
          !ex.is_published &&
          ex.submitted_count === 0 &&
          !ex.has_open_window
        )
      ) {
        return false;
      }
      if (!q) return true;
      return (
        ex.title.toLowerCase().includes(q) ||
        (ex.subject || "").toLowerCase().includes(q) ||
        (ex.branch_name || "").toLowerCase().includes(q) ||
        (ex.institute_name || "").toLowerCase().includes(q)
      );
    });
  }, [exams, filter, search]);

  return (
    <section id="admin-exams-board" className="space-y-3 scroll-mt-20">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-2">
        <div className="space-y-0.5 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <h2 className="notion-section-title text-base sm:text-[18px] text-ink">
              Exam Operations Board
            </h2>
            <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium bg-surface border border-hairline text-ink-muted tabular-nums">
              {filtered.length}
            </span>
          </div>
          <p className="text-xs text-ink-muted">
            Live grading progress, review flags, and publication readiness across branches.
          </p>
        </div>
        <Link
          href="/exams"
          className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline shrink-0 self-start sm:self-end"
        >
          <span>Full Exams Console</span>
          <ArrowRight className="h-3.5 w-3.5" />
        </Link>
      </div>

      {/* Filter Pills & Search */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-2.5">
        <div className="flex items-center gap-1.5 overflow-x-auto pb-1 lg:pb-0">
          {FILTER_OPTIONS.map((opt) => {
            const active = filter === opt.id;
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => onFilterChange(opt.id)}
                className={`px-2.5 py-1 rounded-full text-xs font-medium border whitespace-nowrap transition-colors cursor-pointer ${
                  active
                    ? "bg-[#0075de] border-[#0075de] text-white"
                    : "bg-surface border-hairline text-ink-secondary hover:text-ink"
                }`}
              >
                {opt.label}
              </button>
            );
          })}
        </div>

        <div className="relative w-full lg:w-64 shrink-0">
          <Search className="h-3.5 w-3.5 text-ink-muted absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search exam, subject, branch..."
            className="w-full h-8 pl-8 pr-3 rounded-md border border-hairline bg-surface text-xs text-ink placeholder:text-ink-faint focus:outline-none focus:border-primary"
          />
        </div>
      </div>

      <div className="notion-card overflow-hidden">
        {isLoading && exams.length === 0 ? (
          <div className="p-4 space-y-3">
            {[1, 2, 3, 4].map((i) => (
              <Skeleton key={i} className="h-12 w-full rounded-md" />
            ))}
          </div>
        ) : filtered.length === 0 ? (
          <div className="py-10 px-4 text-center text-xs text-ink-muted">
            No examinations match the current filter.
          </div>
        ) : (
          <>
            {/* Desktop Table (lg+) */}
            <div className="hidden lg:block overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="border-b border-hairline bg-canvas-soft/60 text-[11px] font-semibold text-ink-muted">
                    <th className="py-2.5 px-4">Exam</th>
                    <th className="py-2.5 px-3">Branch</th>
                    <th className="py-2.5 px-3">Grading Progress</th>
                    <th className="py-2.5 px-3 text-right">Avg %</th>
                    <th className="py-2.5 px-3">Status</th>
                    <th className="py-2.5 px-4 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-hairline text-xs">
                  {filtered.slice(0, 20).map((ex) => {
                    const pctDone =
                      ex.submitted_count > 0
                        ? Math.round((ex.graded_count / ex.submitted_count) * 100)
                        : 0;
                    const ready =
                      !ex.is_published &&
                      ex.submitted_count > 0 &&
                      ex.graded_count === ex.submitted_count &&
                      ex.failed_count === 0;
                    const dateStr = formatExamDate(resolveExamDate(ex));
                    return (
                      <tr key={ex.id} className="hover:bg-canvas-soft/40 transition-colors">
                        <td className="py-3 px-4 min-w-[240px]">
                          <div className="font-semibold text-ink truncate max-w-[300px]">
                            {ex.title}
                          </div>
                          <div className="text-[11px] text-ink-muted flex items-center gap-1.5 mt-0.5">
                            <span>{ex.subject}</span>
                            {dateStr && (
                              <>
                                <span className="text-ink-faint">•</span>
                                <span className="tabular-nums">{dateStr}</span>
                              </>
                            )}
                          </div>
                        </td>
                        <td className="py-3 px-3 whitespace-nowrap">
                          <span className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded bg-canvas-soft border border-hairline text-ink-secondary">
                            <Building2 className="h-3 w-3 text-ink-muted shrink-0" />
                            <span>{ex.branch_name}</span>
                          </span>
                        </td>
                        <td className="py-3 px-3 min-w-[170px]">
                          <div className="flex items-center justify-between text-[11px] mb-1">
                            <span className="font-mono tabular-nums text-ink">
                              {ex.graded_count}/{ex.submitted_count}
                            </span>
                            <div className="flex items-center gap-1">
                              {ex.needs_review_count > 0 && (
                                <span className="px-1 rounded bg-amber-500/10 text-amber-700 dark:text-amber-300 text-[10px] font-medium tabular-nums">
                                  {ex.needs_review_count} rev
                                </span>
                              )}
                              {ex.failed_count > 0 && (
                                <span className="px-1 rounded bg-rose-500/10 text-rose-600 dark:text-rose-300 text-[10px] font-medium tabular-nums">
                                  {ex.failed_count} fail
                                </span>
                              )}
                            </div>
                          </div>
                          <div className="h-1.5 w-full rounded-full bg-canvas-soft overflow-hidden">
                            <div
                              className={`h-full rounded-full ${
                                ex.failed_count > 0
                                  ? "bg-rose-500"
                                  : pctDone === 100
                                    ? "bg-[#1aae39]"
                                    : "bg-[#0075de]"
                              }`}
                              style={{ width: `${pctDone}%` }}
                            />
                          </div>
                        </td>
                        <td className="py-3 px-3 text-right font-mono tabular-nums text-ink font-medium whitespace-nowrap">
                          {ex.avg_score_pct != null ? `${ex.avg_score_pct}%` : "—"}
                        </td>
                        <td className="py-3 px-3 whitespace-nowrap">
                          <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-canvas-soft border border-hairline text-[11px] font-medium text-ink-secondary">
                            <span
                              className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                                ex.has_open_window
                                  ? "bg-emerald-500 animate-pulse"
                                  : ex.is_published
                                    ? "bg-emerald-500"
                                    : ready
                                      ? "bg-[#0075de]"
                                      : "bg-ink-faint"
                              }`}
                            />
                            {ex.has_open_window
                              ? "Live Window"
                              : ex.is_published
                                ? "Published"
                                : ready
                                  ? "Ready to Publish"
                                  : formatLifecycleLabel(ex.lifecycle_status)}
                          </span>
                        </td>
                        <td className="py-3 px-4 text-right whitespace-nowrap">
                          <button
                            type="button"
                            onClick={() => onInspectExam(ex)}
                            className="notion-btn-utility min-h-0 h-7 px-2.5 text-[11px]"
                          >
                            Inspect
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {/* Mobile / Tablet Cards (< lg) */}
            <div className="lg:hidden divide-y divide-hairline">
              {filtered.slice(0, 20).map((ex) => {
                const pctDone =
                  ex.submitted_count > 0
                    ? Math.round((ex.graded_count / ex.submitted_count) * 100)
                    : 0;
                const ready =
                  !ex.is_published &&
                  ex.submitted_count > 0 &&
                  ex.graded_count === ex.submitted_count &&
                  ex.failed_count === 0;
                const dateStr = formatExamDate(resolveExamDate(ex));
                return (
                  <div key={ex.id} className="p-3.5 space-y-2.5">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="text-sm font-semibold text-ink truncate">{ex.title}</div>
                        <div className="text-[11px] text-ink-muted flex flex-wrap items-center gap-x-2 gap-y-0.5 mt-0.5">
                          <span>{ex.branch_name}</span>
                          <span className="text-ink-faint">•</span>
                          <span>{ex.subject}</span>
                          {dateStr && (
                            <>
                              <span className="text-ink-faint">•</span>
                              <span className="inline-flex items-center gap-1 tabular-nums">
                                <Calendar className="h-3 w-3 text-ink-faint" />
                                {dateStr}
                              </span>
                            </>
                          )}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => onInspectExam(ex)}
                        className="notion-btn-utility min-h-0 h-7 px-2.5 text-[11px] shrink-0"
                      >
                        Inspect
                      </button>
                    </div>
                    <div className="flex items-center justify-between gap-3 text-[11px]">
                      <div className="flex-1 space-y-1">
                        <div className="flex justify-between text-ink-muted">
                          <span className="font-mono tabular-nums text-ink">
                            Graded {ex.graded_count}/{ex.submitted_count}
                          </span>
                          <span className="font-mono tabular-nums">
                            {ex.avg_score_pct != null ? `${ex.avg_score_pct}% avg` : "—"}
                          </span>
                        </div>
                        <div className="h-1.5 rounded-full bg-canvas-soft overflow-hidden">
                          <div
                            className={`h-full rounded-full ${
                              ex.failed_count > 0
                                ? "bg-rose-500"
                                : pctDone === 100
                                  ? "bg-[#1aae39]"
                                  : "bg-[#0075de]"
                            }`}
                            style={{ width: `${pctDone}%` }}
                          />
                        </div>
                      </div>
                      <span className="px-2 py-0.5 rounded-full bg-canvas-soft border border-hairline text-[10px] font-medium text-ink-secondary whitespace-nowrap">
                        {ex.has_open_window
                          ? "Live"
                          : ex.is_published
                            ? "Published"
                            : ready
                              ? "Ready"
                              : formatLifecycleLabel(ex.lifecycle_status, true)}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          </>
        )}
      </div>
    </section>
  );
});
