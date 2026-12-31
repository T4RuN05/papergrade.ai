"use client";

import React, { useState, useMemo, useEffect, useRef, useCallback } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import {
  Layers,
  Trophy,
  Search,
  X,
  FileSpreadsheet,
  Image as ImageIcon,
  RefreshCw,
  CheckCircle2,
  ArrowRight,
  AlertTriangle,
  RotateCcw,
  CheckSquare,
} from "lucide-react";
import { AppleSelect, TableSkeletonRows, RefetchProgressLine, Skeleton } from "@/components/ui";

const ExamRankedTable = dynamic(
  () => import("@/components/ExamRankedTable").then((m) => m.ExamRankedTable),
  { ssr: false }
);

type SubmissionViewMode = "roster" | "ranked";

// The exam page unmounts when a candidate sheet is inspected, so the selected
// ledger tab lives in sessionStorage (per exam, per tab) and is restored on return.
const VIEW_MODE_STORAGE_KEY = "papergrade:exam-submissions-view";
const SCROLL_POS_STORAGE_KEY = "papergrade:exam-submissions-scroll";

function formatIntegrityFlag(f: IntegrityFlag): string {
  const kind = f.code || f.type;
  const who =
    f.matched_student_name && f.matched_roll
      ? `${f.matched_student_name} (${f.matched_roll})`
      : f.matched_student_name || f.matched_roll || "another student";
  if (kind === "DUPLICATE_PDF_MATCH") {
    return `Same answer sheet as ${who}`;
  }
  if (kind === "SHARED_PAGE_MATCH") {
    const pgCount = Array.isArray(f.matched_pages) ? f.matched_pages.length : 0;
    if (pgCount > 0) {
      return `${pgCount} ${pgCount === 1 ? "page matches" : "pages match"} ${who}`;
    }
    return `Matches a page from ${who}`;
  }
  return `Matches submission from ${who}`;
}

function isSubmissionViewMode(value: string | null): value is SubmissionViewMode {
  return value === "roster" || value === "ranked";
}

interface IntegrityFlag {
  code?: string;
  type?: string;
  detail?: string;
  matched_roll?: string;
  matched_student_name?: string;
  matched_pages?: number[][];
}

interface SubmissionRow {
  id: string;
  exam_id: string;
  batch_id?: string;
  student_name: string;
  roll_number: string;
  total_awarded_marks: number;
  max_marks: number;
  percentage: number;
  status: string;
  publication_status: string;
  page_count: number;
  submitted_at?: string;
  error_details?: string;
  capture_source?: string;
  graded_rubric_version_id?: string | null;
  graded_rubric_version_num?: number | null;
  integrity_flags?: IntegrityFlag[];
}

interface ExamSubmissionsGridProps {
  examId: string;
  examTitle: string;
  maxMarks: number;
  submissions: SubmissionRow[];
  isRefreshing?: boolean;
  isLoading?: boolean;
  isRootAdmin?: boolean;
  currentRubricVersionNum?: number;
  passPercentage?: number;
  distinctionPercentage?: number;
  onRefresh: () => void;
  onExportRosterCsv: () => void;
  onExportRankedCsv: () => void;
  onExportRankedJpeg?: () => void;
  needsReviewCount: number;
  onClearAllReviews?: () => void;
  isBulkClearing?: boolean;
  onReevaluateSelected?: (submissionIds: string[]) => void;
  onReevaluateSingle?: (submission: SubmissionRow) => void;
}

export function ExamSubmissionsGrid({
  examId,
  examTitle,
  maxMarks,
  submissions,
  isRefreshing = false,
  isLoading = false,
  isRootAdmin = false,
  currentRubricVersionNum,
  passPercentage = 40,
  distinctionPercentage = 75,
  onRefresh,
  onExportRosterCsv,
  onExportRankedCsv,
  onExportRankedJpeg,
  needsReviewCount,
  onClearAllReviews,
  isBulkClearing = false,
  onReevaluateSelected,
  onReevaluateSingle,
}: ExamSubmissionsGridProps) {
  const [submissionViewMode, setSubmissionViewMode] = useState<SubmissionViewMode>("roster");
  const [selectionMode, setSelectionMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const viewModeStorageKey = `${VIEW_MODE_STORAGE_KEY}:${examId}`;
  const scrollPosStorageKey = `${SCROLL_POS_STORAGE_KEY}:${examId}`;
  const restoredScrollRef = useRef(false);

  // Hydrate persisted tab mode strictly on read (never write inside mount effect under StrictMode)
  useEffect(() => {
    restoredScrollRef.current = false;
    try {
      const stored = window.sessionStorage.getItem(viewModeStorageKey);
      if (isSubmissionViewMode(stored)) {
        setSubmissionViewMode(stored);
      }
    } catch {
      /* storage unavailable: keep default tab */
    }
  }, [viewModeStorageKey]);

  const handleViewModeChange = useCallback(
    (mode: SubmissionViewMode) => {
      setSubmissionViewMode(mode);
      try {
        window.sessionStorage.setItem(viewModeStorageKey, mode);
      } catch {
        /* private mode / quota: tab still works in-memory */
      }
    },
    [viewModeStorageKey]
  );

  const saveScrollPosition = useCallback(() => {
    try {
      window.sessionStorage.setItem(scrollPosStorageKey, String(Math.round(window.scrollY)));
    } catch {
      /* ignore storage failure */
    }
  }, [scrollPosStorageKey]);

  // Restore scroll position when returning from Inspect Sheet (/grading/[id])
  useEffect(() => {
    if (restoredScrollRef.current || isLoading || submissions.length === 0) return;
    let savedTop: number | null = null;
    try {
      const raw = window.sessionStorage.getItem(scrollPosStorageKey);
      if (raw !== null) {
        const parsed = Number(raw);
        if (Number.isFinite(parsed) && parsed > 0) {
          savedTop = parsed;
        }
        window.sessionStorage.removeItem(scrollPosStorageKey);
      }
    } catch {
      /* ignore */
    }
    restoredScrollRef.current = true;
    if (savedTop === null) return;

    const targetTop = savedTop;
    const raf = window.requestAnimationFrame(() => {
      window.scrollTo({ top: targetTop, behavior: "auto" });
    });
    // Fallback after dynamic ExamRankedTable chunk settles if in ranked tab
    const timer = window.setTimeout(() => {
      if (Math.abs(window.scrollY - targetTop) > 40) {
        window.scrollTo({ top: targetTop, behavior: "auto" });
      }
    }, 180);
    return () => {
      window.cancelAnimationFrame(raf);
      window.clearTimeout(timer);
    };
  }, [scrollPosStorageKey, isLoading, submissions.length]);
  const [searchTerm, setSearchTerm] = useState("");
  const [scoreFilter, setScoreFilter] = useState<"ALL" | "TOP" | "MID" | "LOW">("ALL");
  const [rankedBracket, setRankedBracket] = useState<"ALL" | "TOP10" | "DISTINCTION" | "PASS">("ALL");
  const [sortBy, setSortBy] = useState<"roll" | "marks_desc" | "marks_asc" | "name">("roll");

  // Roster Filter & Sort
  const filteredSubmissions = useMemo(() => {
    let list = [...submissions];

    if (searchTerm.trim()) {
      const q = searchTerm.toLowerCase();
      list = list.filter(
        (s) =>
          s.student_name?.toLowerCase().includes(q) ||
          s.roll_number?.toLowerCase().includes(q)
      );
    }

    if (scoreFilter === "TOP") {
      list = list.filter((s) => (s.percentage || 0) >= distinctionPercentage);
    } else if (scoreFilter === "MID") {
      list = list.filter((s) => (s.percentage || 0) >= passPercentage && (s.percentage || 0) < distinctionPercentage);
    } else if (scoreFilter === "LOW") {
      list = list.filter((s) => (s.percentage || 0) < passPercentage);
    }

    if (sortBy === "roll") {
      list.sort((a, b) => (a.roll_number || "").localeCompare(b.roll_number || ""));
    } else if (sortBy === "marks_desc") {
      list.sort((a, b) => (b.total_awarded_marks || 0) - (a.total_awarded_marks || 0));
    } else if (sortBy === "marks_asc") {
      list.sort((a, b) => (a.total_awarded_marks || 0) - (b.total_awarded_marks || 0));
    } else if (sortBy === "name") {
      list.sort((a, b) => (a.student_name || "").localeCompare(b.student_name || ""));
    }

    return list;
  }, [submissions, searchTerm, scoreFilter, sortBy, passPercentage, distinctionPercentage]);

  const renderStatusBadge = (status: string, errorDetails?: string) => {
    const s = (status || "UPLOADED").toUpperCase();
    const dotColor =
      s === "COMPLETED" || s === "GRADED"
        ? "bg-emerald-500"
        : s === "PROCESSING"
        ? "bg-primary"
        : s === "QUEUED"
        ? "bg-amber-500"
        : s === "FAILED"
        ? "bg-rose-500"
        : s === "NEEDS_REVIEW"
        ? "bg-amber-500"
        : "bg-ink-faint";

    const label =
      s === "COMPLETED" || s === "GRADED"
        ? "Completed"
        : s === "PROCESSING"
        ? "Processing"
        : s === "QUEUED"
        ? "Queued"
        : s === "FAILED"
        ? "Failed"
        : s === "NEEDS_REVIEW"
        ? "Needs Review"
        : s.charAt(0) + s.slice(1).toLowerCase();

    return (
      <span
        className="inline-flex items-center gap-1.5 text-[11px] font-medium text-ink-secondary bg-canvas-soft px-2.5 py-0.5 rounded-full border border-hairline whitespace-nowrap"
        title={s === "FAILED" ? errorDetails || "Evaluation failed." : undefined}
      >
        {s === "PROCESSING" ? (
          <RefreshCw className="h-3 w-3 animate-spin text-primary shrink-0" />
        ) : (
          <span className={`w-1.5 h-1.5 rounded-full ${dotColor} shrink-0`} />
        )}
        {label}
      </span>
    );
  };

  const renderIntegrityBadge = (flags?: IntegrityFlag[]) => {
    if (!flags || flags.length === 0) return null;
    const hasDuplicate = flags.some((f) => (f.code || f.type) === "DUPLICATE_PDF_MATCH");
    const descriptions = flags.map(formatIntegrityFlag);
    const tooltip = descriptions.join(" | ");
    const primaryDetail = descriptions[0] || "";
    return (
      <div className="flex flex-wrap items-center gap-1.5">
        <span
          title={tooltip}
          className={`inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded-full border whitespace-nowrap ${
            hasDuplicate
              ? "bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-800/60"
              : "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800/60"
          }`}
        >
          <AlertTriangle className="h-3 w-3 shrink-0" />
          {hasDuplicate ? "Duplicate Paper" : "Shared Page"}
        </span>
        {primaryDetail && (
          <span
            className={`text-[10px] leading-snug ${
              hasDuplicate
                ? "text-rose-600/90 dark:text-rose-300/80"
                : "text-amber-700/90 dark:text-amber-300/80"
            }`}
          >
            {primaryDetail}
          </span>
        )}
      </div>
    );
  };

  return (
    <div className="notion-card relative rounded-lg overflow-x-clip">
      {/* Background Refetch Progress Line */}
      <RefetchProgressLine isFetching={isRefreshing} />

      {/* Top Header Toolbar (sticky below AdminHeader h-14 on mobile & desktop) */}
      <div className="sticky top-14 z-20 p-3 sm:p-4 flex flex-col lg:flex-row lg:items-center justify-between gap-2 sm:gap-3 border-b border-hairline bg-surface/95 backdrop-blur-md rounded-t-lg shadow-2xs">
        {/* Left: View Switcher */}
        <div className="flex items-center w-full lg:w-auto">
          <div className="grid grid-cols-2 sm:inline-flex items-center p-0.5 rounded-md bg-canvas-soft border border-hairline w-full sm:w-auto">
            <button
              type="button"
              onClick={() => handleViewModeChange("roster")}
              className={`inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-sm text-xs font-medium transition-colors cursor-pointer ${
                submissionViewMode === "roster"
                  ? "bg-surface text-ink border border-hairline shadow-2xs"
                  : "text-ink-muted hover:text-ink border border-transparent"
              }`}
            >
              <Layers className="h-3.5 w-3.5 shrink-0" />
              <span className="truncate">Roster ({submissions.length})</span>
            </button>
            <button
              type="button"
              onClick={() => handleViewModeChange("ranked")}
              className={`inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-sm text-xs font-medium transition-colors cursor-pointer ${
                submissionViewMode === "ranked"
                  ? "bg-surface text-ink border border-hairline shadow-2xs"
                  : "text-ink-muted hover:text-ink border border-transparent"
              }`}
            >
              <Trophy className="h-3.5 w-3.5 text-primary shrink-0" />
              <span className="truncate">Ranked Standings</span>
            </button>
          </div>
        </div>

        {/* Right: Controls */}
        <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2 w-full lg:w-auto">
          <div className="relative w-full sm:w-48 md:w-52">
            <Search className="h-3.5 w-3.5 text-ink-muted absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              placeholder="Search student or roll #..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="pl-8 pr-7 h-9 text-xs rounded-xs border border-[#dddddd] dark:border-[#333333] bg-surface focus:outline-none focus:border-primary text-ink placeholder:text-ink-faint w-full transition-colors"
            />
            {searchTerm && (
              <button
                type="button"
                onClick={() => setSearchTerm("")}
                className="absolute right-2 top-1/2 -translate-y-1/2 p-0.5 text-ink-muted hover:text-ink rounded-xs cursor-pointer"
                title="Clear search"
              >
                <X className="h-3 w-3" />
              </button>
            )}
          </div>

          <div className="grid grid-cols-2 [&>*:last-child:nth-child(odd)]:col-span-2 sm:flex sm:items-center gap-2 w-full sm:w-auto">
            {submissionViewMode === "roster" ? (
              <AppleSelect
                value={scoreFilter}
                onChange={(val: any) => setScoreFilter(val)}
                className="w-full sm:w-auto"
                options={[
                  { value: "ALL", label: "All Scores" },
                  { value: "TOP", label: `Distinction (≥${distinctionPercentage}%)` },
                  { value: "MID", label: `Passing (${passPercentage}% - ${distinctionPercentage - 1}%)` },
                  { value: "LOW", label: `Needs Attention (<${passPercentage}%)` },
                ]}
              />
            ) : (
              <AppleSelect
                value={rankedBracket}
                onChange={(val: any) => setRankedBracket(val)}
                className="w-full sm:w-auto"
                options={[
                  { value: "ALL", label: `All Ranked (${submissions.filter((s) => ["COMPLETED", "GRADED", "REVIEWED", "NEEDS_REVIEW"].includes((s.status || "").toUpperCase())).length})` },
                  { value: "TOP10", label: "Top 10" },
                  { value: "DISTINCTION", label: `Distinction (≥${distinctionPercentage}%)` },
                  { value: "PASS", label: `Passing (${passPercentage}% - ${distinctionPercentage - 1}%)` },
                ]}
              />
            )}

            {submissionViewMode === "roster" && (
              <AppleSelect
                value={sortBy}
                onChange={(val: any) => setSortBy(val)}
                className="w-full sm:w-auto"
                options={[
                  { value: "roll", label: "Sort: Roll Number" },
                  { value: "marks_desc", label: "Sort: Highest Marks" },
                  { value: "marks_asc", label: "Sort: Lowest Marks" },
                  { value: "name", label: "Sort: Student Name" },
                ]}
              />
            )}

            <button
              type="button"
              onClick={submissionViewMode === "roster" ? onExportRosterCsv : onExportRankedCsv}
              className="notion-btn-utility justify-center text-xs shrink-0"
              title="Export CSV"
            >
              <FileSpreadsheet className="h-3.5 w-3.5 text-ink-secondary shrink-0" />
              <span>Export CSV</span>
            </button>

            {submissionViewMode === "ranked" && onExportRankedJpeg && (
              <button
                type="button"
                onClick={onExportRankedJpeg}
                className="notion-btn-utility justify-center text-xs shrink-0"
                title="Export ranked standings as a shareable JPEG image"
              >
                <ImageIcon className="h-3.5 w-3.5 text-[#c2410c] shrink-0" />
                <span>Export JPEG</span>
              </button>
            )}

            <button
              type="button"
              onClick={onRefresh}
              disabled={isRefreshing}
              className="notion-btn-utility justify-center text-xs shrink-0 disabled:opacity-50"
              title="Refresh ledger"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isRefreshing ? "animate-spin text-primary" : "text-ink-muted"} shrink-0`} />
              <span>{isRefreshing ? "Updating..." : "Refresh"}</span>
            </button>

            {isRootAdmin && submissionViewMode === "roster" && onReevaluateSelected && (
              <button
                type="button"
                onClick={() => {
                  if (selectionMode) {
                    setSelectionMode(false);
                    setSelectedIds(new Set());
                  } else {
                    setSelectionMode(true);
                  }
                }}
                className={`notion-btn-utility justify-center text-xs shrink-0 ${
                  selectionMode ? "border-primary text-primary bg-primary/5" : ""
                }`}
                title="Select papers to re-evaluate"
              >
                <CheckSquare className="h-3.5 w-3.5 shrink-0" />
                <span>{selectionMode ? "Done" : "Select"}</span>
              </button>
            )}

            {needsReviewCount > 0 && onClearAllReviews && (
              <button
                type="button"
                onClick={onClearAllReviews}
                disabled={isBulkClearing}
                className="notion-btn-utility justify-center text-xs shrink-0 disabled:opacity-50"
                title="Unflag all flagged papers in this exam"
              >
                {isBulkClearing ? (
                  <RefreshCw className="h-3.5 w-3.5 animate-spin text-primary shrink-0" />
                ) : (
                  <CheckCircle2 className="h-3.5 w-3.5 text-primary shrink-0" />
                )}
                <span>Unflag ({needsReviewCount})</span>
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Content */}
      {isRootAdmin && submissionViewMode === "roster" && selectionMode && onReevaluateSelected && (
        <div className="px-4 py-2.5 bg-primary/5 border-b border-hairline flex flex-wrap items-center justify-between gap-2">
          <div className="text-xs font-medium text-ink">
            <span className="font-mono font-semibold">{selectedIds.size}</span>{" "}
            {selectedIds.size === 1 ? "paper" : "papers"} selected
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                setSelectedIds(new Set());
                setSelectionMode(false);
              }}
              className="notion-btn-utility min-h-0 h-7 px-2.5 text-xs"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={selectedIds.size === 0}
              onClick={() => {
                onReevaluateSelected(Array.from(selectedIds));
                setSelectedIds(new Set());
                setSelectionMode(false);
              }}
              className="notion-btn-primary min-h-0 h-7 px-3 text-xs disabled:opacity-50"
            >
              <RotateCcw className="h-3 w-3 shrink-0" />
              <span>Re-evaluate Selected</span>
            </button>
          </div>
        </div>
      )}
      {submissionViewMode === "ranked" ? (
        <ExamRankedTable
          examId={examId}
          examTitle={examTitle}
          maxMarks={maxMarks || 25}
          submissions={submissions}
          onInspectSheet={saveScrollPosition}
          hideSummaryCards={true}
          hideToolbar={true}
          searchTerm={searchTerm}
          bracketFilter={rankedBracket}
          passPercentage={passPercentage}
          distinctionPercentage={distinctionPercentage}
        />
      ) : (
        <>
          {/* Mobile Card List (< sm) */}
          <div className="sm:hidden divide-y divide-hairline bg-surface">
            {isLoading && submissions.length === 0 ? (
              [1, 2, 3, 4].map((i) => (
                <div key={i} className="p-3.5 space-y-2.5">
                  <div className="flex items-center justify-between">
                    <Skeleton className="h-4 w-24" />
                    <Skeleton className="h-5 w-20 rounded-full" />
                  </div>
                  <Skeleton className="h-4 w-44" />
                </div>
              ))
            ) : filteredSubmissions.length === 0 ? (
              <div className="py-10 px-4 text-center space-y-2">
                <p className="text-xs font-semibold text-ink">No submissions match the search criteria.</p>
                <p className="text-xs text-ink-muted">Clear filters or try another student name or roll number.</p>
                <div className="pt-2">
                  <button
                    type="button"
                    onClick={() => {
                      setSearchTerm("");
                      setScoreFilter("ALL");
                    }}
                    className="notion-btn-utility text-xs"
                  >
                    Reset Filters
                  </button>
                </div>
              </div>
            ) : (
              filteredSubmissions.map((sub) => {
                const isGraded = sub.status === "COMPLETED" || sub.status === "GRADED" || sub.status === "NEEDS_REVIEW";
                const canReeval = isRootAdmin && sub.status !== "QUEUED" && sub.status !== "PROCESSING";
                const isSelected = selectedIds.has(sub.id);
                const isStaleRubric =
                  Boolean(currentRubricVersionNum) &&
                  Boolean(sub.graded_rubric_version_num) &&
                  isGraded &&
                  sub.graded_rubric_version_num !== currentRubricVersionNum;
                const pct = sub.percentage || 0;
                return (
                  <div
                    key={sub.id}
                    className={`p-3.5 space-y-2.5 ${isRefreshing ? "opacity-60" : ""} ${
                      isSelected ? "bg-primary/5" : ""
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-start gap-2.5 min-w-0">
                        {isRootAdmin && selectionMode && (
                          <input
                            type="checkbox"
                            disabled={!canReeval}
                            checked={isSelected}
                            onChange={(e) => {
                              setSelectedIds((prev) => {
                                const next = new Set(prev);
                                if (e.target.checked) next.add(sub.id);
                                else next.delete(sub.id);
                                return next;
                              });
                            }}
                            aria-label={`Select ${sub.student_name}`}
                            className="mt-0.5 h-3.5 w-3.5 rounded border-hairline accent-primary shrink-0 disabled:opacity-40"
                          />
                        )}
                        <div className="min-w-0">
                          <div className="text-xs font-semibold text-ink truncate">
                            {sub.student_name}
                          </div>
                          <div className="text-[11px] font-mono text-ink-muted mt-0.5">
                            {sub.roll_number} • {sub.page_count || 1} {sub.page_count === 1 ? "pg" : "pgs"}
                            {isStaleRubric && (
                              <span className="ml-1.5 px-1.5 py-0.5 rounded bg-amber-50 dark:bg-amber-950/40 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800/60 text-[10px]">
                                {sub.graded_rubric_version_num ? `v${sub.graded_rubric_version_num} stale` : "Stale rubric"}
                              </span>
                            )}
                          </div>
                          {sub.integrity_flags && sub.integrity_flags.length > 0 && (
                            <div className="mt-1">{renderIntegrityBadge(sub.integrity_flags)}</div>
                          )}
                        </div>
                      </div>
                      {renderStatusBadge(sub.status, sub.error_details)}
                    </div>

                    <div className="flex items-center justify-between gap-2 pt-1">
                      <div className="text-xs font-mono tabular-nums text-ink">
                        {isGraded ? (
                          <>
                            <span className="font-semibold">{sub.total_awarded_marks} / {sub.max_marks}</span>
                            <span className="text-ink-muted ml-1.5">({pct}%)</span>
                          </>
                        ) : (
                          <span className="text-ink-muted">—</span>
                        )}
                      </div>

                      <div className="flex items-center gap-1.5">
                        {canReeval && onReevaluateSingle && (
                          <button
                            type="button"
                            onClick={() => onReevaluateSingle(sub)}
                            className="notion-btn-utility min-h-0 h-7 px-2 text-ink-secondary"
                            title="Re-evaluate this paper"
                          >
                            <RotateCcw className="h-3 w-3 shrink-0" />
                          </button>
                        )}
                        <Link
                          href={`/grading/${sub.id}`}
                          onClick={saveScrollPosition}
                          className="notion-btn-utility min-h-0 h-7 px-2.5 text-primary"
                        >
                          <span>Inspect Sheet</span>
                          <ArrowRight className="h-3 w-3 shrink-0" />
                        </Link>
                      </div>
                    </div>
                  </div>
                );
              })
            )}
          </div>

          {/* Desktop Table (sm+) */}
          <div className="hidden sm:block overflow-x-auto">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="bg-canvas-soft border-b border-hairline text-ink-muted font-medium text-xs">
                  {isRootAdmin && selectionMode && (
                    <th className="py-3 pl-4 pr-2 w-8">
                      <input
                        type="checkbox"
                        aria-label="Select all submissions"
                        checked={
                          filteredSubmissions.filter((s) => s.status !== "QUEUED" && s.status !== "PROCESSING").length > 0 &&
                          filteredSubmissions
                            .filter((s) => s.status !== "QUEUED" && s.status !== "PROCESSING")
                            .every((s) => selectedIds.has(s.id))
                        }
                        onChange={(e) => {
                          const selectable = filteredSubmissions
                            .filter((s) => s.status !== "QUEUED" && s.status !== "PROCESSING")
                            .map((s) => s.id);
                          setSelectedIds((prev) => {
                            const next = new Set(prev);
                            if (e.target.checked) selectable.forEach((id) => next.add(id));
                            else selectable.forEach((id) => next.delete(id));
                            return next;
                          });
                        }}
                        className="h-3.5 w-3.5 rounded border-hairline accent-primary"
                      />
                    </th>
                  )}
                  <th className="py-3 px-4">Roll Number</th>
                  <th className="py-3 px-4">Student Name</th>
                  <th className="py-3 px-4 text-center">Pages</th>
                  <th className="py-3 px-4 text-right">Marks Awarded</th>
                  <th className="py-3 px-4 text-center">Score %</th>
                  <th className="py-3 px-4 text-center">Status</th>
                  <th className="py-3 px-4 text-right">Audit &amp; Review</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-hairline bg-surface">
                {isLoading && submissions.length === 0 ? (
                  <TableSkeletonRows
                    rowCount={6}
                    columns={[
                      { width: "w-24" },
                      { width: "w-36" },
                      { width: "w-10", align: "center" },
                      { width: "w-20", align: "right" },
                      { width: "w-14", align: "center" },
                      { width: "w-16", align: "center" },
                      { width: "w-16", align: "right" },
                    ]}
                  />
                ) : filteredSubmissions.length === 0 ? (
                  <tr>
                    <td colSpan={isRootAdmin && selectionMode ? 8 : 7} className="py-12 text-center space-y-2">
                      <p className="text-xs font-semibold text-ink">No submissions match the search criteria.</p>
                      <p className="text-xs text-ink-muted">Clear filters or try searching for another student name or roll number.</p>
                      <div className="pt-2">
                        <button
                          type="button"
                          onClick={() => {
                            setSearchTerm("");
                            setScoreFilter("ALL");
                          }}
                          className="notion-btn-utility"
                        >
                          Reset Filters
                        </button>
                      </div>
                    </td>
                  </tr>
                ) : (
                  filteredSubmissions.map((sub) => {
                    const pct = sub.percentage || 0;
                    const isGraded = sub.status === "COMPLETED" || sub.status === "GRADED" || sub.status === "NEEDS_REVIEW";
                    const canReeval = isRootAdmin && sub.status !== "QUEUED" && sub.status !== "PROCESSING";
                    const isSelected = selectedIds.has(sub.id);
                    const isStaleRubric =
                      Boolean(currentRubricVersionNum) &&
                      Boolean(sub.graded_rubric_version_num) &&
                      isGraded &&
                      sub.graded_rubric_version_num !== currentRubricVersionNum;

                    return (
                      <tr
                        key={sub.id}
                        className={`hover:bg-canvas-soft/60 transition-colors group ${
                          isRefreshing ? "opacity-60" : ""
                        } ${isSelected ? "bg-primary/5" : ""}`}
                      >
                        {isRootAdmin && selectionMode && (
                          <td className="py-3 pl-4 pr-2 w-8">
                            <input
                              type="checkbox"
                              disabled={!canReeval}
                              checked={isSelected}
                              onChange={(e) => {
                                setSelectedIds((prev) => {
                                  const next = new Set(prev);
                                  if (e.target.checked) next.add(sub.id);
                                  else next.delete(sub.id);
                                  return next;
                                });
                              }}
                              aria-label={`Select ${sub.student_name}`}
                              className="h-3.5 w-3.5 rounded border-hairline accent-primary disabled:opacity-40"
                            />
                          </td>
                        )}
                        <td className="py-3 px-4 font-mono font-semibold text-ink">
                          {sub.roll_number}
                        </td>
                        <td className="py-3 px-4">
                          <span className="font-medium text-ink block">{sub.student_name}</span>
                          <div className="flex items-center gap-1.5 flex-wrap mt-0.5">
                            <span className="text-[10px] text-ink-faint font-mono">{sub.id.slice(0, 8)}...</span>
                            {isStaleRubric && (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-50 dark:bg-amber-950/40 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800/60 font-mono">
                                {sub.graded_rubric_version_num ? `v${sub.graded_rubric_version_num} stale` : "Stale rubric"}
                              </span>
                            )}
                            {renderIntegrityBadge(sub.integrity_flags)}
                          </div>
                        </td>
                        <td className="py-3 px-4 text-center font-mono tabular-nums text-ink-secondary">
                          {sub.page_count || 1}
                        </td>
                        <td className="py-3 px-4 text-right font-mono tabular-nums font-semibold text-ink">
                          {isGraded ? `${sub.total_awarded_marks} / ${sub.max_marks}` : "—"}
                        </td>
                        <td className="py-3 px-4 text-center font-mono tabular-nums">
                          {isGraded ? (
                            <span className="inline-flex items-center px-2 py-0.5 rounded-xs bg-canvas-soft border border-hairline text-xs font-medium text-ink">
                              {pct}%
                            </span>
                          ) : (
                            <span className="text-ink-muted">—</span>
                          )}
                        </td>
                        <td className="py-3 px-4 text-center">
                          {renderStatusBadge(sub.status, sub.error_details)}
                        </td>
                        <td className="py-3 px-4 text-right">
                          <div className="inline-flex items-center justify-end gap-1.5">
                            {canReeval && onReevaluateSingle && (
                              <button
                                type="button"
                                onClick={() => onReevaluateSingle(sub)}
                                className="notion-btn-utility min-h-0 h-7 px-2 text-ink-secondary"
                                title="Re-evaluate this paper"
                              >
                                <RotateCcw className="h-3 w-3 shrink-0" />
                              </button>
                            )}
                            <Link
                              href={`/grading/${sub.id}`}
                              onClick={saveScrollPosition}
                              className="notion-btn-utility min-h-0 h-7 px-2.5 text-primary"
                            >
                              <span>Inspect Sheet</span>
                              <ArrowRight className="h-3 w-3 shrink-0" />
                            </Link>
                          </div>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
