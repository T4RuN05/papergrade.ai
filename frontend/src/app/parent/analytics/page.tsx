"use client";

import React, { useEffect, useMemo, useState } from "react";
import { Target } from "lucide-react";
import { api, getAuthToken } from "@/lib/api";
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

export default function ParentAnalyticsPage() {
  const [data, setData] = useState<any>(null);
  const [submissions, setSubmissions] = useState<any[]>([]);
  const [overview, setOverview] = useState<any>(null);
  const [studentName, setStudentName] = useState<string>("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!getAuthToken()) {
      window.location.replace("/parent/login");
      return;
    }

    let active = true;
    async function load() {
      try {
        const requestedSid =
          typeof window !== "undefined"
            ? new URLSearchParams(window.location.search).get("student_id") || undefined
            : undefined;
        const [portalRes, pastRes] = await Promise.all([
          api.getParentPortalState(requestedSid),
          api.getParentPastSubmissions({ studentId: requestedSid, page: 1, limit: 50 }).catch(() => null),
        ]);
        if (!active) return;

        const activeStudent = portalRes?.active_student;
        const activeId = activeStudent?.id || requestedSid;
        setStudentName(activeStudent?.full_name || "");

        if (pastRes && Array.isArray(pastRes.items)) {
          setSubmissions(pastRes.items);
        }

        if (activeId) {
          const [analyticsRes, aiRes] = await Promise.all([
            api.getParentAnalytics(activeId).catch(() => null),
            api.getAiOverview({ scope_type: "PARENT_EXAM", scope_id: activeId }).catch(() => null),
          ]);
          if (active) {
            setData(analyticsRes);
            setOverview(aiRes);
          }
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    load();
    return () => {
      active = false;
    };
  }, []);

  const autopsyRows = useMemo(() => {
    const rows: Array<{ bucket: string; lost_marks: number }> = data?.lost_marks_autopsy || [];
    const maxLost = Math.max(1, ...rows.map((r) => Number(r.lost_marks) || 0));
    return rows.map((r) => ({
      ...r,
      lost_marks: Number(r.lost_marks) || 0,
      pct: Math.round(((Number(r.lost_marks) || 0) / maxLost) * 100),
    }));
  }, [data]);

  return (
    <div className="min-h-screen bg-canvas-soft text-ink pb-20 relative">
      <div className="max-w-5xl mx-auto px-4 sm:px-6 pt-5 sm:pt-8 space-y-6">
        <PageBackBar backHref="/parent/portal" backLabel="Back to Parent Portal" />

        <header className="space-y-1.5">
          <p className="notion-eyebrow">Performance Intelligence</p>
          <h1 className="notion-heading-2 text-ink">
            {studentName ? `${studentName}'s Academic Analytics` : "Academic Analytics"}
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
                    {autopsyRows.map((row) => (
                      <div key={row.bucket} className="space-y-1.5">
                        <div className="flex items-center justify-between gap-2 text-xs">
                          <span className="font-medium text-ink truncate">{row.bucket}</span>
                          <span className="font-mono tabular-nums text-amber-600 shrink-0">
                            −{row.lost_marks} marks
                          </span>
                        </div>
                        <div className="h-2 w-full rounded-full bg-canvas-soft overflow-hidden">
                          <div
                            className="h-full rounded-full bg-amber-500 transition-all duration-500"
                            style={{ width: `${row.pct}%` }}
                          />
                        </div>
                      </div>
                    ))}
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
                        <div className="text-ink-secondary min-w-0 flex-1 break-words leading-relaxed">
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
