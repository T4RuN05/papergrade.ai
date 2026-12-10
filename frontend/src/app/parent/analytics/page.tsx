"use client";

import React, { useMemo } from "react";
import dynamic from "next/dynamic";
import {
  useAiOverview,
  useParentAnalytics,
  useParentPastSubmissions,
  useParentPortalState,
} from "@/lib/queries";
import {
  AnimatedNumber,
  FeatureCard,
  NumberFlowGroup,
  PageBackBar,
  Skeleton,
} from "@/components/ui";
import { StudentMarksTrajectory } from "@/components/student/StudentMarksTrajectory";
import { AiBriefingCard } from "@/components/analytics/AiBriefingCard";
import {
  LostMarksAutopsyCard,
  TopRecoveryOpportunitiesCard,
} from "@/components/analytics/LostMarksAutopsyCard";

const TopicRevisionCard = dynamic(
  () => import("@/components/analytics/TopicRevisionCard").then((m) => m.TopicRevisionCard),
  { ssr: false, loading: () => <Skeleton className="h-44 w-full rounded-lg" /> }
);

export default function ParentAnalyticsPage() {
  const requestedSid = useMemo(() => {
    if (typeof window === "undefined") return undefined;
    return new URLSearchParams(window.location.search).get("student_id") || undefined;
  }, []);

  const portalQuery = useParentPortalState(requestedSid);
  const pastQuery = useParentPastSubmissions({ studentId: requestedSid, page: 1, limit: 50 });

  const activeId = portalQuery.data?.active_student?.id || requestedSid;
  const studentName = portalQuery.data?.active_student?.full_name || "";
  const analyticsQuery = useParentAnalytics(activeId);
  const data = analyticsQuery.data ?? null;
  const submissions = Array.isArray(pastQuery.data?.items) ? pastQuery.data.items : [];

  const overviewQuery = useAiOverview({
    scope_type: "PARENT_EXAM",
    scope_id: activeId,
    enabled: Boolean(activeId),
  });
  const overview = overviewQuery.data ?? null;

  const loading =
    portalQuery.isPending ||
    pastQuery.isPending ||
    (Boolean(activeId) && analyticsQuery.isPending);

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
            <AiBriefingCard title="AI Action Plan" overview={overview} loading={overviewQuery.isPending} />

            <NumberFlowGroup>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <FeatureCard className="p-3.5">
                  <div className="text-[11px] text-ink-muted">Average Score</div>
                  <div className="text-lg font-bold text-ink mt-1 font-mono tabular-nums">
                    <AnimatedNumber
                      value={Number(data?.average_pct ?? 0)}
                      format={{ maximumFractionDigits: 1 }}
                      suffix="%"
                    />
                  </div>
                </FeatureCard>
                <FeatureCard className="p-3.5">
                  <div className="text-[11px] text-ink-muted">Consistency</div>
                  <div className="text-lg font-bold text-ink mt-1 font-mono tabular-nums">
                    <AnimatedNumber
                      value={Number(data?.consistency_score ?? 0)}
                      format={{ maximumFractionDigits: 1 }}
                      suffix="%"
                    />
                  </div>
                </FeatureCard>
                <FeatureCard className="p-3.5">
                  <div className="text-[11px] text-ink-muted">Attempt Rate</div>
                  <div className="text-lg font-bold text-ink mt-1 font-mono tabular-nums">
                    <AnimatedNumber
                      value={Number(data?.attempt_rate_pct ?? 0)}
                      format={{ maximumFractionDigits: 1 }}
                      suffix="%"
                    />
                  </div>
                </FeatureCard>
                <FeatureCard className="p-3.5">
                  <div className="text-[11px] text-ink-muted">Accuracy</div>
                  <div className="text-lg font-bold text-ink mt-1 font-mono tabular-nums">
                    <AnimatedNumber
                      value={Number(data?.accuracy_pct ?? 0)}
                      format={{ maximumFractionDigits: 1 }}
                      suffix="%"
                    />
                  </div>
                </FeatureCard>
              </div>
            </NumberFlowGroup>

            <StudentMarksTrajectory submissions={submissions} />

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <LostMarksAutopsyCard
                rows={data?.lost_marks_autopsy || data?.root_cause_bars || []}
                mode="parent"
                studentId={activeId}
              />
              <TopRecoveryOpportunitiesCard
                items={data?.top_recovery_opportunities || []}
              />
            </div>

            <TopicRevisionCard mode="parent" studentId={activeId} />
          </div>
        )}
      </div>
    </div>
  );
}
