"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { ArrowUpRight, ChevronDown, Target } from "lucide-react";
import { useAiOverview, useStudentAnalytics, useStudentPortalState } from "@/lib/queries";
import {
  AnimatedNumber,
  FeatureCard,
  MathText,
  NumberFlowGroup,
  PageBackBar,
  Skeleton,
} from "@/components/ui";
import { StudentMarksTrajectory } from "@/components/student/StudentMarksTrajectory";
import { AiBriefingCard } from "@/components/analytics/AiBriefingCard";

export default function StudentAnalyticsPage() {
  const analyticsQuery = useStudentAnalytics();
  const portalQuery = useStudentPortalState({ poll: false });

  const data = analyticsQuery.data ?? null;
  const submissions = portalQuery.data?.submissions || [];

  // Dependent query: starts as soon as the analytics payload exposes the student id,
  // instead of blocking the whole page behind the AI call.
  const overviewQuery = useAiOverview({
    scope_type: "STUDENT_EXAM",
    scope_id: data?.student_id,
    enabled: Boolean(data?.student_id),
  });
  const overview = overviewQuery.data ?? null;

  const loading = analyticsQuery.isPending || portalQuery.isPending;

  const [expandedBucket, setExpandedBucket] = useState<string | null>(null);

  const autopsyRows = useMemo(() => {
    const rows: Array<{
      bucket: string;
      marks?: number;
      lost_marks?: number;
      items?: Array<{
        submission_id?: string | null;
        exam_title: string;
        subject?: string;
        question_number: string;
        awarded_marks: number;
        max_marks: number;
        lost_marks: number;
        reason: string;
      }>;
    }> = data?.lost_marks_autopsy || [];
    const maxLost = Math.max(1, ...rows.map((r) => Number(r.lost_marks ?? r.marks) || 0));
    return rows.map((r) => {
      const lost = Number(r.lost_marks ?? r.marks) || 0;
      return {
        ...r,
        lost_marks: lost,
        items: Array.isArray(r.items) ? r.items : [],
        pct: Math.round((lost / maxLost) * 100),
      };
    });
  }, [data]);

  return (
    <div className="min-h-screen bg-canvas-soft text-ink pb-20 relative">
      <div className="max-w-5xl mx-auto px-4 sm:px-6 pt-5 sm:pt-8 space-y-6">
        <PageBackBar backHref="/student/portal" backLabel="Back to Student Portal" />

        <header className="space-y-1.5">
          <p className="notion-eyebrow">Performance Intelligence</p>
          <h1 className="notion-heading-2 text-ink">
            My Academic Analytics
          </h1>
          <p className="text-xs sm:text-sm text-ink-muted max-w-2xl leading-relaxed">
            Personal score trajectory, lost-marks autopsy, and marks recovery opportunities.
          </p>
        </header>

      {loading ? (
        <div className="space-y-4">
          <Skeleton className="h-24 rounded-lg" />
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            {[1, 2, 3, 4].map((i) => (
              <Skeleton key={i} className="h-20 rounded-lg" />
            ))}
          </div>
          <Skeleton className="h-64 rounded-lg" />
        </div>
      ) : (
        <div className="cascade-group space-y-6">
          <AiBriefingCard title="AI Action Plan" overview={overview} />

          <NumberFlowGroup>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <FeatureCard className="p-3.5">
                <div className="text-[11px] text-ink-muted">Average Score</div>
                <div className="text-lg font-bold text-ink mt-1 font-mono tabular-nums">
                  <AnimatedNumber value={Number(data?.average_pct ?? 0)} format={{ maximumFractionDigits: 1 }} suffix="%" />
                </div>
              </FeatureCard>
              <FeatureCard className="p-3.5">
                <div className="text-[11px] text-ink-muted">Consistency</div>
                <div className="text-lg font-bold text-ink mt-1 font-mono tabular-nums">
                  <AnimatedNumber value={Number(data?.consistency_score ?? 0)} format={{ maximumFractionDigits: 1 }} suffix="%" />
                </div>
              </FeatureCard>
              <FeatureCard className="p-3.5">
                <div className="text-[11px] text-ink-muted">Attempt Rate</div>
                <div className="text-lg font-bold text-ink mt-1 font-mono tabular-nums">
                  <AnimatedNumber value={Number(data?.attempt_rate_pct ?? 0)} format={{ maximumFractionDigits: 1 }} suffix="%" />
                </div>
              </FeatureCard>
              <FeatureCard className="p-3.5">
                <div className="text-[11px] text-ink-muted">Accuracy</div>
                <div className="text-lg font-bold text-ink mt-1 font-mono tabular-nums">
                  <AnimatedNumber value={Number(data?.accuracy_pct ?? 0)} format={{ maximumFractionDigits: 1 }} suffix="%" />
                </div>
              </FeatureCard>
            </div>
          </NumberFlowGroup>

          <StudentMarksTrajectory submissions={submissions} />

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <FeatureCard className="p-4 space-y-3 overflow-hidden">
              <div className="flex items-center gap-2 text-xs font-semibold text-ink">
                <Target className="h-4 w-4 text-amber-600 shrink-0" />
                <span>Lost-Marks Autopsy</span>
              </div>
              {autopsyRows.length === 0 ? (
                <p className="text-xs text-ink-muted py-6 text-center">No lost-marks breakdown yet.</p>
              ) : (
                <div className="space-y-3 pt-1">
                  {autopsyRows.map((row) => {
                    const isOpen = expandedBucket === row.bucket;
                    const hasItems = row.items.length > 0;
                    return (
                      <div key={row.bucket} className="space-y-1.5">
                        <button
                          type="button"
                          onClick={() => hasItems && setExpandedBucket(isOpen ? null : row.bucket)}
                          disabled={!hasItems}
                          className={`w-full text-left space-y-1.5 rounded-md transition-colors ${
                            hasItems ? "cursor-pointer hover:opacity-90" : "cursor-default"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2 text-xs">
                            <span className="font-medium text-ink truncate flex items-center gap-1.5">
                              <span>{row.bucket}</span>
                              {hasItems && (
                                <span className="text-[10px] font-mono px-1.5 py-0.5 rounded-full bg-canvas-soft border border-hairline text-ink-muted">
                                  {row.items.length}
                                </span>
                              )}
                            </span>
                            <span className="flex items-center gap-1 font-mono tabular-nums text-amber-600 shrink-0">
                              <span>−{row.lost_marks} marks</span>
                              {hasItems && (
                                <ChevronDown
                                  className={`h-3.5 w-3.5 text-ink-muted transition-transform duration-200 ${
                                    isOpen ? "rotate-180" : ""
                                  }`}
                                />
                              )}
                            </span>
                          </div>
                          <div className="h-2 w-full rounded-full bg-canvas-soft overflow-hidden">
                            <div
                              className="h-full rounded-full bg-amber-500 transition-all duration-500"
                              style={{ width: `${row.pct}%` }}
                            />
                          </div>
                        </button>

                        {isOpen && hasItems && (
                          <div className="mt-2 space-y-2 pl-1 pt-1">
                            {row.items.map((item, idx) => (
                              <div
                                key={`${row.bucket}-${idx}`}
                                className="rounded-md border border-hairline bg-canvas-soft/70 p-2.5 space-y-1.5 text-xs"
                              >
                                <div className="flex items-start justify-between gap-2">
                                  <div className="min-w-0 flex-1">
                                    <div className="flex flex-wrap items-center gap-1.5">
                                      {item.question_number && (
                                        <span className="font-mono text-[10px] font-semibold px-1.5 py-0.5 rounded bg-surface border border-hairline text-ink">
                                          {item.question_number}
                                        </span>
                                      )}
                                      <span className="font-medium text-ink truncate">
                                        {item.exam_title}
                                      </span>
                                    </div>
                                    {item.subject && (
                                      <div className="text-[10px] text-ink-muted mt-0.5">
                                        {item.subject}
                                      </div>
                                    )}
                                  </div>
                                  <span className="font-mono tabular-nums text-[11px] font-semibold text-amber-600 shrink-0 whitespace-nowrap">
                                    −{item.lost_marks}m
                                  </span>
                                </div>
                                <div className="text-[11px] text-ink-secondary leading-relaxed break-words">
                                  <MathText text={String(item.reason || "")} />
                                </div>
                                {item.submission_id && (
                                  <div className="pt-0.5 flex justify-end">
                                    <Link
                                      href={`/student/submissions/${item.submission_id}`}
                                      className="inline-flex items-center gap-1 text-[11px] font-medium text-primary hover:underline"
                                    >
                                      <span>View Paper</span>
                                      <ArrowUpRight className="h-3 w-3" />
                                    </Link>
                                  </div>
                                )}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </FeatureCard>

            {(data?.top_recovery_opportunities || []).length > 0 && (
              <FeatureCard className="p-4 space-y-2.5 overflow-hidden">
                <h2 className="text-xs font-semibold text-ink uppercase tracking-wide">
                  Top Marks Recovery Opportunities
                </h2>
                <div className="space-y-2">
                  {data.top_recovery_opportunities.map((item: any, idx: number) => (
                    <div
                      key={idx}
                      className="flex items-start justify-between gap-3 text-xs border-t border-hairline pt-2.5"
                    >
                      <div className="text-ink-secondary min-w-0 flex-1 break-words leading-relaxed space-y-1">
                        {(item.subject || item.exam_title || item.question_number) && (
                          <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-ink-muted">
                            {item.subject && (
                              <span className="px-1.5 py-0.5 rounded bg-canvas-soft border border-hairline font-medium text-ink">
                                {item.subject}
                              </span>
                            )}
                            {item.exam_title && <span className="truncate">{item.exam_title}</span>}
                            {item.question_number && (
                              <span className="font-mono text-ink-faint">• {item.question_number}</span>
                            )}
                          </div>
                        )}
                        <MathText text={String(item.criterion || "")} />
                      </div>
                      <span className="font-mono tabular-nums font-semibold text-amber-600 shrink-0 whitespace-nowrap pt-0.5">
                        −{item.lost_marks} marks
                      </span>
                    </div>
                  ))}
                </div>
              </FeatureCard>
            )}
          </div>
        </div>
      )}
      </div>
    </div>
  );
}
