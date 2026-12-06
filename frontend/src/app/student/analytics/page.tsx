"use client";

import React, { useEffect, useState } from "react";
import { Sparkles, Target, TrendingUp } from "lucide-react";
import { api } from "@/lib/api";
import { FeatureCard, PageBackBar, Skeleton } from "@/components/ui";
import {
  LostMarksBarChart,
  TrajectoryLineChart,
} from "@/components/analytics/RechartsAnalytics";

export default function StudentAnalyticsPage() {
  const [data, setData] = useState<any>(null);
  const [overview, setOverview] = useState<any>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const res = await api.getStudentAnalytics();
        if (!active) return;
        setData(res);
        if (res?.student_id) {
          const ai = await api
            .getAiOverview({
              scope_type: "STUDENT_EXAM",
              scope_id: res.student_id,
            })
            .catch(() => null);
          if (active) setOverview(ai);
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

  return (
    <div className="max-w-5xl mx-auto space-y-6 pb-16">
      <PageBackBar backHref="/student/portal" backLabel="Back to Student Portal" />

      <div>
        <h1 className="notion-heading-2 text-xl sm:text-2xl text-ink">
          My Academic Analytics
        </h1>
        <p className="text-xs text-ink-muted mt-1">
          Personal score trajectory, lost-marks autopsy, and marks recovery opportunities.
        </p>
      </div>

      {loading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <Skeleton className="h-44 rounded-lg" />
          <Skeleton className="h-44 rounded-lg" />
        </div>
      ) : (
        <>
          {overview && (
            <FeatureCard className="p-4 sm:p-5 space-y-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-primary">
                <Sparkles className="h-4 w-4" />
                <span>AI Action Plan</span>
              </div>
              <p className="text-sm font-semibold text-ink">{overview.headline}</p>
              <ul className="text-xs text-ink-secondary space-y-1 list-disc pl-4">
                {(overview.bullets || []).map((b: string, i: number) => (
                  <li key={i}>{b}</li>
                ))}
              </ul>
            </FeatureCard>
          )}

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <FeatureCard className="p-3.5">
              <div className="text-[11px] text-ink-muted">Average Score</div>
              <div className="text-lg font-bold text-ink mt-1 font-mono tabular-nums">
                {data?.average_pct ?? 0}%
              </div>
            </FeatureCard>
            <FeatureCard className="p-3.5">
              <div className="text-[11px] text-ink-muted">Consistency</div>
              <div className="text-lg font-bold text-ink mt-1 font-mono tabular-nums">
                {data?.consistency_score ?? 0}%
              </div>
            </FeatureCard>
            <FeatureCard className="p-3.5">
              <div className="text-[11px] text-ink-muted">Attempt Rate</div>
              <div className="text-lg font-bold text-ink mt-1 font-mono tabular-nums">
                {data?.attempt_rate_pct ?? 0}%
              </div>
            </FeatureCard>
            <FeatureCard className="p-3.5">
              <div className="text-[11px] text-ink-muted">Accuracy</div>
              <div className="text-lg font-bold text-ink mt-1 font-mono tabular-nums">
                {data?.accuracy_pct ?? 0}%
              </div>
            </FeatureCard>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <FeatureCard className="p-4 space-y-3">
              <div className="flex items-center gap-2 text-xs font-semibold text-ink">
                <TrendingUp className="h-4 w-4 text-primary" />
                <span>Score Trajectory</span>
              </div>
              <TrajectoryLineChart data={data?.trajectory || []} />
            </FeatureCard>

            <FeatureCard className="p-4 space-y-3">
              <div className="flex items-center gap-2 text-xs font-semibold text-ink">
                <Target className="h-4 w-4 text-amber-600" />
                <span>Lost-Marks Autopsy</span>
              </div>
              <LostMarksBarChart data={data?.lost_marks_autopsy || []} />
            </FeatureCard>
          </div>

          {(data?.top_recovery_opportunities || []).length > 0 && (
            <FeatureCard className="p-4 space-y-2.5">
              <h2 className="text-xs font-semibold text-ink uppercase tracking-wide">
                Top Marks Recovery Opportunities
              </h2>
              <div className="space-y-1.5">
                {data.top_recovery_opportunities.map((item: any, idx: number) => (
                  <div
                    key={idx}
                    className="flex items-center justify-between gap-2 text-xs border-t border-hairline pt-2"
                  >
                    <span className="text-ink-secondary">{item.criterion}</span>
                    <span className="font-mono tabular-nums font-semibold text-amber-600">
                      −{item.lost_marks} marks
                    </span>
                  </div>
                ))}
              </div>
            </FeatureCard>
          )}
        </>
      )}
    </div>
  );
}
