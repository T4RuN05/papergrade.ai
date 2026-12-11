"use client";

import React, { useEffect, useState } from "react";
import { CohortTopicRadarCard } from "@/components/analytics/CohortTopicRadarCard";
import { ExecutiveTopicMatrixCard } from "@/components/analytics/ExecutiveTopicMatrixCard";
import { PageBackBar } from "@/components/ui";
import { useBranchAnalytics, useExecutiveAnalytics } from "@/lib/queries";
import { useTenant } from "@/lib/TenantContext";

export default function StaffTopicsPage() {
  const { selectedBranch, isInstituteDirector, isRootAdmin } = useTenant();
  const canViewExecutive = isInstituteDirector || isRootAdmin;

  const [urlState, setUrlState] = useState<{
    tab: "branch" | "executive";
    view: "attention" | "mastered";
    branchId?: string;
  }>(() => {
    if (typeof window === "undefined") {
      return { tab: "branch", view: "attention" };
    }
    const sp = new URLSearchParams(window.location.search);
    const t = sp.get("tab") === "executive" ? "executive" : "branch";
    const v = sp.get("view") === "mastered" ? "mastered" : "attention";
    const b = sp.get("branch_id") || undefined;
    return { tab: t, view: v, branchId: b };
  });

  useEffect(() => {
    const sp = new URLSearchParams(window.location.search);
    setUrlState({
      tab: sp.get("tab") === "executive" && canViewExecutive ? "executive" : "branch",
      view: sp.get("view") === "mastered" ? "mastered" : "attention",
      branchId: sp.get("branch_id") || undefined,
    });
  }, [canViewExecutive]);

  const activeTab = urlState.tab === "executive" && canViewExecutive ? "executive" : "branch";
  const effectiveBranchId = urlState.branchId || selectedBranch?.id;
  const branchQuery = useBranchAnalytics(effectiveBranchId, undefined, activeTab === "branch");
  const execQuery = useExecutiveAnalytics(activeTab === "executive" && canViewExecutive);

  const branchScopeId = (branchQuery.data?.branch_id || effectiveBranchId) as string | undefined;
  const instituteId = (execQuery.data?.institute_id || selectedBranch?.institute_id) as
    | string
    | undefined;

  const selectTab = (next: "branch" | "executive") => {
    setUrlState((prev) => ({ ...prev, tab: next }));
    if (typeof window !== "undefined") {
      sessionStorage.setItem("academic_analytics_tab", next);
      const url = new URL(window.location.href);
      url.searchParams.set("tab", next);
      window.history.replaceState({}, "", url.toString());
    }
  };

  return (
    <div className="max-w-6xl mx-auto space-y-5 pb-16">
      <PageBackBar
        backHref={`/academic-analytics?tab=${activeTab}`}
        backLabel="Back to Academic Analytics"
      />

      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <p className="notion-eyebrow">Topic Intelligence</p>
          <h1 className="notion-heading-2 text-xl sm:text-2xl text-ink">
            {activeTab === "executive"
              ? "Cross-Branch Topic Intelligence"
              : "Cohort Topic Intelligence"}
          </h1>
          <p className="text-xs text-ink-muted mt-1">
            Chapters needing re-teaching versus mastered concepts across published exams.
          </p>
        </div>

        {canViewExecutive && (
          <div className="grid grid-cols-2 sm:inline-flex w-full sm:w-auto rounded-lg border border-hairline bg-canvas-soft p-1 gap-1">
            <button
              type="button"
              onClick={() => selectTab("branch")}
              className={`px-3 py-1.5 rounded-md text-xs font-medium text-center border transition-colors cursor-pointer ${
                activeTab === "branch"
                  ? "bg-surface text-ink border-hairline shadow-2xs"
                  : "text-ink-muted hover:text-ink border-transparent"
              }`}
            >
              Branch View
            </button>
            <button
              type="button"
              onClick={() => selectTab("executive")}
              className={`px-3 py-1.5 rounded-md text-xs font-medium text-center border transition-colors cursor-pointer ${
                activeTab === "executive"
                  ? "bg-surface text-ink border-hairline shadow-2xs"
                  : "text-ink-muted hover:text-ink border-transparent"
              }`}
            >
              All Branches
            </button>
          </div>
        )}
      </div>

      {activeTab === "branch" ? (
        <CohortTopicRadarCard
          key={`branch-${urlState.view}-${branchScopeId || "none"}`}
          branchId={branchScopeId}
          initialView={urlState.view}
        />
      ) : (
        <ExecutiveTopicMatrixCard
          key={`exec-${urlState.view}-${instituteId || "all"}`}
          instituteId={instituteId}
          initialView={urlState.view}
        />
      )}
    </div>
  );
}
