"use client";

import React, { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, ChevronRight, Target, X } from "lucide-react";
import { api } from "@/lib/api";
import { FeatureCard, MathText, Skeleton } from "@/components/ui";
import { useSlideDrawer } from "@/hooks/useSlideDrawer";
import { useDrawerDrag } from "@/hooks/useDrawerDrag";

export interface AutopsyBucketRow {
  bucket: string;
  marks?: number;
  lost_marks?: number;
  count?: number;
}

interface AutopsyDetailItem {
  submission_id?: string | null;
  answer_id?: string | null;
  page_number?: number | null;
  exam_title: string;
  subject?: string;
  question_number?: string;
  awarded_marks: number;
  max_marks: number;
  lost_marks: number;
  reason: string;
}

interface LostMarksAutopsyCardProps {
  rows: AutopsyBucketRow[];
  mode: "student" | "parent" | "staff";
  studentId?: string;
  returnTo?: string;
  onSelectBucket?: (bucket: string) => void;
}

export const LostMarksAutopsyCard = React.memo(function LostMarksAutopsyCard({
  rows,
  mode,
  studentId,
  returnTo,
  onSelectBucket,
}: LostMarksAutopsyCardProps) {
  const [barReady, setBarReady] = useState(false);
  const [activeBucket, setActiveBucket] = useState<string | null>(null);

  useEffect(() => {
    const raf = requestAnimationFrame(() => setBarReady(true));
    return () => cancelAnimationFrame(raf);
  }, []);

  const normalized = useMemo(() => {
    const list = Array.isArray(rows) ? rows : [];
    const maxLost = Math.max(1, ...list.map((r) => Number(r.lost_marks ?? r.marks) || 0));
    return list.map((r) => {
      const lost = Number(r.lost_marks ?? r.marks) || 0;
      return {
        bucket: r.bucket,
        lost_marks: lost,
        count: Number(r.count ?? 0),
        pct: Math.round((lost / maxLost) * 100),
      };
    });
  }, [rows]);

  const drawerOpen = Boolean(activeBucket) && !onSelectBucket;
  const { isRendered, isVisible } = useSlideDrawer(drawerOpen, 280);
  const { sheetRef, backdropRef, handleProps } = useDrawerDrag({
    onClose: () => setActiveBucket(null),
  });

  const detailQuery = useQuery({
    queryKey: ["analytics", "autopsy", mode, studentId || "self", activeBucket],
    queryFn: () =>
      mode === "staff" && studentId
        ? api.getStaffStudentAutopsy(studentId, activeBucket!)
        : mode === "parent" && studentId
          ? api.getParentAutopsy(studentId, activeBucket!)
          : api.getStudentAutopsy(activeBucket!),
    enabled: !onSelectBucket && Boolean(activeBucket) && (mode === "student" || Boolean(studentId)),
    staleTime: 60_000,
  });

  const detailItems: AutopsyDetailItem[] = Array.isArray(detailQuery.data?.items)
    ? detailQuery.data.items
    : [];
  const submissionPrefix =
    mode === "staff"
      ? "/grading"
      : mode === "parent"
        ? "/parent/submissions"
        : "/student/submissions";

  return (
    <>
      <FeatureCard className="p-4 space-y-3 overflow-hidden">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs font-semibold text-ink">
            <Target className="h-4 w-4 text-amber-600 shrink-0" />
            <span>Lost-Marks Autopsy</span>
          </div>
          <span className="text-[10px] text-ink-faint">Tap a category to inspect</span>
        </div>

        {normalized.length === 0 ? (
          <p className="text-xs text-ink-muted py-6 text-center">No lost-marks breakdown yet.</p>
        ) : (
          <div className="space-y-3 pt-1">
            {normalized.map((row, idx) => {
              const clickable = row.lost_marks > 0 || row.count > 0;
              return (
                <button
                  key={row.bucket}
                  type="button"
                  disabled={!clickable}
                  onClick={() => {
                    if (!clickable) return;
                    if (onSelectBucket) onSelectBucket(row.bucket);
                    else setActiveBucket(row.bucket);
                  }}
                  className={`w-full text-left space-y-1.5 rounded-md transition-opacity ${
                    clickable ? "cursor-pointer hover:opacity-90 active:scale-[0.995]" : "cursor-default opacity-70"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 text-xs">
                    <span className="font-medium text-ink truncate flex items-center gap-1.5">
                      <span>{row.bucket}</span>
                      {row.count > 0 && (
                        <span className="text-[10px] font-mono px-1.5 py-0.5 rounded-full bg-canvas-soft border border-hairline text-ink-muted">
                          {row.count}
                        </span>
                      )}
                    </span>
                    <span className="flex items-center gap-1 font-mono tabular-nums text-amber-600 shrink-0">
                      <span>−{row.lost_marks} marks</span>
                      {clickable && <ChevronRight className="h-3.5 w-3.5 text-ink-muted" />}
                    </span>
                  </div>
                  <div className="h-2 w-full rounded-full bg-canvas-soft overflow-hidden">
                    <div
                      className="h-full rounded-full bg-amber-500 transition-[width] duration-700 ease-out"
                      style={{
                        width: barReady ? `${row.pct}%` : "0%",
                        transitionDelay: `${idx * 75}ms`,
                      }}
                    />
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </FeatureCard>

      {isRendered &&
        typeof document !== "undefined" &&
        createPortal(
          <div className="fixed inset-0 z-[110] flex items-end sm:items-center sm:justify-center">
            <div
              ref={backdropRef}
              onClick={() => setActiveBucket(null)}
              className={`fixed inset-0 bg-black/45 backdrop-blur-[2px] transition-opacity duration-200 ${
                isVisible ? "opacity-100" : "opacity-0"
              }`}
            />
            <div
              ref={sheetRef}
              className={`relative z-10 w-full sm:max-w-lg max-h-[82dvh] flex flex-col rounded-t-2xl sm:rounded-xl bg-surface border border-hairline shadow-2xl overflow-hidden will-change-transform [contain:layout_style_paint] transition-[transform,opacity] duration-[280ms] ease-[cubic-bezier(0.22,1,0.36,1)] ${
                isVisible ? "translate-y-0 opacity-100" : "translate-y-full sm:translate-y-6 opacity-0"
              }`}
            >
              {/* Drag handle (mobile) */}
              <div
                {...handleProps}
                className="flex items-center justify-center pt-2.5 pb-1 sm:hidden touch-none cursor-grab"
              >
                <div className="h-1 w-10 rounded-full bg-hairline" />
              </div>

              {/* Drawer Header */}
              <div className="flex items-center justify-between gap-3 px-4 py-3 border-b border-hairline">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <Target className="h-4 w-4 text-amber-600 shrink-0" />
                    <h3 className="text-sm font-semibold text-ink truncate">{activeBucket}</h3>
                  </div>
                  <p className="text-[11px] text-ink-muted mt-0.5">
                    {detailQuery.isPending
                      ? "Loading breakdown..."
                      : `${detailItems.length} item${detailItems.length === 1 ? "" : "s"} · −${detailQuery.data?.total_lost_marks ?? 0} marks`}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setActiveBucket(null)}
                  className="h-8 w-8 rounded-md flex items-center justify-center text-ink-muted hover:text-ink hover:bg-canvas-soft transition-colors"
                  aria-label="Close breakdown"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              {/* Drawer Content */}
              <div className="flex-1 overflow-y-auto overscroll-contain p-4 space-y-2.5">
                {detailQuery.isPending ? (
                  <div className="space-y-2.5">
                    {[1, 2, 3, 4].map((i) => (
                      <div key={i} className="rounded-lg border border-hairline p-3 space-y-2">
                        <div className="flex items-center justify-between gap-2">
                          <Skeleton className="h-4 w-40 rounded" />
                          <Skeleton className="h-4 w-12 rounded" />
                        </div>
                        <Skeleton className="h-3 w-24 rounded" />
                        <Skeleton className="h-3 w-full rounded" />
                      </div>
                    ))}
                  </div>
                ) : detailQuery.isError ? (
                  <p className="text-xs text-rose-600 text-center py-8">
                    Could not load lost-marks details. Please try again.
                  </p>
                ) : detailItems.length === 0 ? (
                  <p className="text-xs text-ink-muted text-center py-8">
                    No deductions found in this category.
                  </p>
                ) : (
                  detailItems.map((item, idx) => (
                    <div
                      key={`${item.submission_id || "sub"}-${idx}`}
                      className="rounded-lg border border-hairline bg-canvas-soft/60 p-3 space-y-1.5 text-xs"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            {item.question_number && (
                              <span className="font-mono text-[10px] font-semibold px-1.5 py-0.5 rounded bg-surface border border-hairline text-ink">
                                {item.question_number}
                              </span>
                            )}
                            <span className="font-medium text-ink truncate">{item.exam_title}</span>
                          </div>
                          {item.subject && (
                            <div className="text-[10px] text-ink-muted mt-0.5">{item.subject}</div>
                          )}
                        </div>
                        <span className="font-mono tabular-nums text-[11px] font-semibold text-amber-600 shrink-0 whitespace-nowrap">
                          −{item.lost_marks}m
                        </span>
                      </div>
                      <div className="text-[11px] text-ink-secondary leading-relaxed break-words">
                        <MathText text={String(item.reason || "")} />
                      </div>
                      {item.submission_id && (() => {
                        const qp = new URLSearchParams();
                        if (mode === "staff" && returnTo) qp.set("returnTo", returnTo);
                        if (item.answer_id) qp.set("answer", item.answer_id);
                        if (item.question_number) qp.set("q", item.question_number);
                        if (item.page_number && item.page_number >= 1) qp.set("page", String(item.page_number));
                        const qs = qp.toString();
                        return (
                          <div className="pt-0.5 flex justify-end">
                            <Link
                              href={`${submissionPrefix}/${item.submission_id}${qs ? `?${qs}` : ""}`}
                              onClick={() => setActiveBucket(null)}
                              className="inline-flex items-center gap-1 text-[11px] font-medium text-primary hover:underline"
                            >
                              <span>View Paper</span>
                              <ArrowUpRight className="h-3 w-3" />
                            </Link>
                          </div>
                        );
                      })()}
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>,
          document.body
        )}
    </>
  );
});

export const TopRecoveryOpportunitiesCard = React.memo(function TopRecoveryOpportunitiesCard({
  items,
}: {
  items: Array<{
    subject?: string;
    topic?: string;
    criterion?: string;
    lost_marks: number;
    question_count?: number;
    exam_count?: number;
  }>;
}) {
  if (!Array.isArray(items) || items.length === 0) return null;

  return (
    <FeatureCard className="p-4 space-y-2.5 overflow-hidden">
      <h2 className="text-xs font-semibold text-ink uppercase tracking-wide">
        Top Marks Recovery Opportunities
      </h2>
      <div className="space-y-2">
        {items.map((item, idx) => (
          <div
            key={idx}
            className="flex items-start justify-between gap-3 text-xs border-t border-hairline pt-2.5"
          >
            <div className="text-ink-secondary min-w-0 flex-1 break-words leading-relaxed space-y-1">
              {item.subject && (
                <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-ink-muted">
                  <span className="px-1.5 py-0.5 rounded bg-canvas-soft border border-hairline font-medium text-ink">
                    {item.subject}
                  </span>
                  {item.question_count && item.exam_count ? (
                    <span>
                      {item.question_count} question{item.question_count === 1 ? "" : "s"} across{" "}
                      {item.exam_count} exam{item.exam_count === 1 ? "" : "s"}
                    </span>
                  ) : null}
                </div>
              )}
              <div className="font-medium text-ink">
                <MathText text={String(item.topic || item.criterion || "")} />
              </div>
            </div>
            <span className="font-mono tabular-nums font-semibold text-amber-600 shrink-0 whitespace-nowrap pt-0.5">
              −{item.lost_marks} marks
            </span>
          </div>
        ))}
      </div>
    </FeatureCard>
  );
});
