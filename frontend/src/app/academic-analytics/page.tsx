"use client";

import React, { useEffect, useState } from "react";
import { AlertTriangle, Building2, Users } from "lucide-react";
import { api } from "@/lib/api";
import { useTenant } from "@/lib/TenantContext";
import { AnimatedNumber, FeatureCard, NumberFlowGroup, Skeleton } from "@/components/ui";
import { ScoreBandsBarChart } from "@/components/analytics/RechartsAnalytics";
import { AiBriefingCard } from "@/components/analytics/AiBriefingCard";

export default function StaffAnalyticsPage() {
  const { selectedBranch, isInstituteDirector, isRootAdmin } = useTenant();
  const canViewExecutive = isInstituteDirector || isRootAdmin;

  const [tab, setTab] = useState<"branch" | "executive">(() => {
    if (typeof window !== "undefined") {
      const q = new URLSearchParams(window.location.search).get("tab");
      if (q === "branch" || q === "executive") return q;
      const saved = sessionStorage.getItem("academic_analytics_tab");
      if (saved === "branch" || saved === "executive") return saved;
    }
    return "branch";
  });
  const selectTab = (next: "branch" | "executive") => {
    setTab(next);
    if (typeof window !== "undefined") {
      sessionStorage.setItem("academic_analytics_tab", next);
      const url = new URL(window.location.href);
      url.searchParams.set("tab", next);
      window.history.replaceState({}, "", url.toString());
    }
  };
  const [branchData, setBranchData] = useState<any>(null);
  const [itemAnalysis, setItemAnalysis] = useState<any>(null);
  const [execData, setExecData] = useState<any>(null);
  const [overview, setOverview] = useState<any>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true);
      try {
        if (tab === "branch") {
          const res = await api.getBranchAnalytics(selectedBranch?.id);
          if (!active) return;
          setBranchData(res);
          if (res?.latest_exam?.exam_id) {
            api.getExamItemAnalysis(res.latest_exam.exam_id).then((ia) => {
              if (active) setItemAnalysis(ia);
            }).catch(() => null);
          } else {
            setItemAnalysis(null);
          }
          if (res?.branch_id) {
            const ai = await api
              .getAiOverview({
                scope_type: "BRANCH_WEEKLY",
                scope_id: res.branch_id,
              })
              .catch(() => null);
            if (active) setOverview(ai);
          }
        } else if (canViewExecutive) {
          const res = await api.getExecutiveAnalytics();
          if (!active) return;
          setExecData(res);
          const ai = await api
            .getAiOverview({
              scope_type: "INSTITUTE_WEEKLY",
              scope_id: res?.institute_id || selectedBranch?.institute_id || "all",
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
  }, [tab, selectedBranch?.id, canViewExecutive]);

  return (
    <div className="max-w-6xl mx-auto space-y-6 pb-16">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 className="notion-heading-2 text-xl sm:text-2xl text-ink">
            Academic Analytics
          </h1>
          <p className="text-xs text-ink-muted mt-1">
            Deterministic cohort performance, at-risk student radar, and branch rollups.
          </p>
        </div>

        {canViewExecutive && (
          <div className="grid grid-cols-2 sm:inline-flex w-full sm:w-auto rounded-lg border border-hairline bg-surface p-1 gap-1">
            <button
              type="button"
              onClick={() => selectTab("branch")}
              className={`px-3 py-1.5 rounded-md text-xs font-medium text-center transition-colors ${
                tab === "branch" ? "bg-ink text-surface" : "text-ink-muted hover:text-ink"
              }`}
            >
              Branch View
            </button>
            <button
              type="button"
              onClick={() => selectTab("executive")}
              className={`px-3 py-1.5 rounded-md text-xs font-medium text-center transition-colors ${
                tab === "executive" ? "bg-ink text-surface" : "text-ink-muted hover:text-ink"
              }`}
            >
              All Branches
            </button>
          </div>
        )}
      </div>

      {loading ? (
        <div className="space-y-4">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            {[1, 2, 3, 4].map((i) => (
              <Skeleton key={i} className="h-20 rounded-lg" />
            ))}
          </div>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Skeleton className="h-72 rounded-lg" />
            <Skeleton className="h-72 rounded-lg" />
          </div>
        </div>
      ) : tab === "branch" ? (
        <div className="cascade-group space-y-6">
          <AiBriefingCard title="Branch Briefing" overview={overview} />

          <NumberFlowGroup>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <FeatureCard className="p-3.5">
                <div className="text-[11px] text-ink-muted">Published Exams</div>
                <div className="text-lg font-bold text-ink mt-1 font-mono tabular-nums">
                  <AnimatedNumber value={Number(branchData?.published_exams_count ?? 0)} />
                </div>
              </FeatureCard>
              <FeatureCard className="p-3.5">
                <div className="text-[11px] text-ink-muted">Latest Mean %</div>
                <div className="text-lg font-bold text-ink mt-1 font-mono tabular-nums">
                  <AnimatedNumber value={Number(branchData?.latest_exam?.mean_pct ?? 0)} format={{ maximumFractionDigits: 1 }} suffix="%" />
                </div>
              </FeatureCard>
              <FeatureCard className="p-3.5">
                <div className="text-[11px] text-ink-muted">Latest Pass %</div>
                <div className="text-lg font-bold text-ink mt-1 font-mono tabular-nums">
                  <AnimatedNumber value={Number(branchData?.latest_exam?.pass_pct ?? 0)} format={{ maximumFractionDigits: 1 }} suffix="%" />
                </div>
              </FeatureCard>
              <FeatureCard className="p-3.5">
                <div className="text-[11px] text-ink-muted">Parent Adoption</div>
                <div className="text-lg font-bold text-ink mt-1 font-mono tabular-nums">
                  <AnimatedNumber value={Number(branchData?.parent_adoption_pct ?? 0)} format={{ maximumFractionDigits: 1 }} suffix="%" />
                </div>
              </FeatureCard>
            </div>
          </NumberFlowGroup>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <FeatureCard className="p-4 space-y-3">
              <div className="flex items-center gap-2 text-xs font-semibold text-ink">
                <Users className="h-4 w-4 text-primary" />
                <span>Score-Band Distribution</span>
              </div>
              <ScoreBandsBarChart data={branchData?.score_bands || []} />
            </FeatureCard>

            <FeatureCard className="p-4 space-y-3">
              <div className="flex items-center gap-2 text-xs font-semibold text-ink">
                <AlertTriangle className="h-4 w-4 text-amber-600" />
                <span>At-Risk Student Radar</span>
              </div>
              {(branchData?.at_risk_students || []).length === 0 ? (
                <p className="text-xs text-ink-muted py-6 text-center">
                  No students flagged as at-risk.
                </p>
              ) : (
                <div className="space-y-1.5 max-h-56 overflow-y-auto">
                  {branchData.at_risk_students.map((st: any) => (
                    <div
                      key={st.student_id}
                      className="flex items-center justify-between gap-2 text-xs border-t border-hairline pt-1.5"
                    >
                      <span className="text-ink font-medium truncate">
                        {st.full_name} ({st.roll_number})
                      </span>
                      <span className="font-mono tabular-nums text-amber-600 shrink-0">
                        {st.average_pct}%
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </FeatureCard>
          </div>

          {itemAnalysis && (itemAnalysis.question_stats || []).length > 0 && (
            <FeatureCard className="p-4 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-xs font-semibold text-ink">
                  Exam Item Analysis — {branchData?.latest_exam?.title}
                </h2>
                <span className="text-[11px] text-ink-muted font-mono tabular-nums">
                  n = {itemAnalysis.submitted_count}
                </span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="text-left text-ink-muted border-b border-hairline">
                      <th className="py-2 pr-3">Question</th>
                      <th className="py-2 pr-3">Difficulty (p)</th>
                      <th className="py-2 pr-3">Discrimination (D)</th>
                      <th className="py-2">Skip Rate</th>
                    </tr>
                  </thead>
                  <tbody>
                    {itemAnalysis.question_stats.map((q: any) => (
                      <tr key={q.question_id} className="border-b border-hairline last:border-0">
                        <td className="py-2 pr-3 font-medium text-ink">
                          {q.question_id}
                          {q.ambiguous_flag && (
                            <span className="ml-2 px-1.5 py-0.5 rounded text-[10px] font-semibold bg-amber-500/10 text-amber-600">
                              Ambiguous
                            </span>
                          )}
                        </td>
                        <td className="py-2 pr-3 font-mono tabular-nums">{q.difficulty_p}</td>
                        <td className="py-2 pr-3 font-mono tabular-nums">
                          {q.discrimination_d != null ? q.discrimination_d : "— (n<10)"}
                        </td>
                        <td className="py-2 font-mono tabular-nums">{q.skip_rate_pct}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </FeatureCard>
          )}
        </div>
      ) : (
        <div className="cascade-group space-y-4">
          <AiBriefingCard title="Executive Briefing" overview={overview} />
          <FeatureCard className="p-4 space-y-3">
          <div className="flex items-center gap-2 text-xs font-semibold text-ink">
            <Building2 className="h-4 w-4 text-primary" />
            <span>Cross-Branch Performance Matrix</span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-ink-muted border-b border-hairline">
                  <th className="py-2 pr-3">Branch</th>
                  <th className="py-2 pr-3">Exams</th>
                  <th className="py-2 pr-3">Mean %</th>
                  <th className="py-2 pr-3">Pass %</th>
                  <th className="py-2">Value-Add</th>
                </tr>
              </thead>
              <tbody>
                {(execData?.branches || []).map((b: any) => (
                  <tr key={b.branch_id} className="border-b border-hairline last:border-0">
                    <td className="py-2 pr-3 font-medium text-ink">{b.branch_name}</td>
                    <td className="py-2 pr-3 font-mono tabular-nums">{b.exams_count}</td>
                    <td className="py-2 pr-3 font-mono tabular-nums">{b.mean_pct}%</td>
                    <td className="py-2 pr-3 font-mono tabular-nums">{b.pass_pct}%</td>
                    <td className="py-2 font-mono tabular-nums">
                      {b.value_add_pct >= 0 ? `+${b.value_add_pct}%` : `${b.value_add_pct}%`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          </FeatureCard>
        </div>
      )}
    </div>
  );
}
