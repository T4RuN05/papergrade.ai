"use client";

import React, { useCallback, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import {
  BarChart3,
  Building2,
  Clock,
  GraduationCap,
  Lock,
  LogIn,
  RefreshCw,
  ShieldCheck,
  Users,
} from "lucide-react";
import { api, getAuthToken } from "@/lib/api";
import { useToast } from "@/lib/ToastContext";
import { useTenant } from "@/lib/TenantContext";
import { useAdminCommandCenter } from "@/lib/queries";
import { queryKeys } from "@/lib/queryKeys";
import { Skeleton } from "@/components/ui";
import { AdminTriageStrip } from "@/components/overview/AdminTriageStrip";
import { AdminThroughputSection } from "@/components/overview/AdminThroughputSection";
import {
  AdminAdoptionAndInfraSection,
  type BranchMatrixItem,
} from "@/components/overview/AdminAdoptionAndInfraSection";
import {
  AdminExamsBoard,
  type ExamBoardFilter,
  type ExamBoardRow,
} from "@/components/overview/AdminExamsBoard";

const RANGE_OPTIONS = [7, 30, 90] as const;

function formatUpdatedTime(iso?: string): string {
  if (!iso) return "";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "";
  return dt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export default function RootAdminOverviewPage() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const {
    switchTenancy,
    currentUser,
    isMounted,
    loading: tenantLoading,
    isLoggingOut,
  } = useTenant();

  const [days, setDays] = useState<number>(30);
  const [excludeTest, setExcludeTest] = useState<boolean>(true);
  const [boardFilter, setBoardFilter] = useState<ExamBoardFilter>("ALL");
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false);

  const isRootAdmin = Boolean(
    isMounted && !tenantLoading && !isLoggingOut && currentUser?.role === "ROOT_ADMIN"
  );

  const { data, isLoading, isFetching, isError } = useAdminCommandCenter(
    days,
    excludeTest,
    isRootAdmin
  );

  const handleManualRefresh = useCallback(async () => {
    if (isRefreshing) return;
    setIsRefreshing(true);
    try {
      const fresh = await api.getAdminCommandCenter({
        days,
        excludeTest,
        force: true,
      });
      queryClient.setQueryData(queryKeys.analytics.adminCommandCenter(days, excludeTest), fresh);
    } catch (err: any) {
      toast.error(err?.message || "Failed to refresh dashboard.");
    } finally {
      setIsRefreshing(false);
    }
  }, [days, excludeTest, isRefreshing, queryClient, toast]);

  const handleFilterReadyToPublish = useCallback(() => {
    setBoardFilter("READY_TO_PUBLISH");
    const el = document.getElementById("admin-exams-board");
    if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
  }, []);

  const handleInspectExam = useCallback(
    (exam: ExamBoardRow) => {
      const res = switchTenancy(
        exam.institute_id,
        exam.branch_id,
        exam.institute_name || "Coaching Institute",
        exam.branch_name || "Branch"
      );
      if (res.switched) {
        toast.info(
          `Switching to ${res.instituteName || exam.institute_name} and ${res.branchName || exam.branch_name}`,
          { title: "Tenancy Switched", duration: 3500 }
        );
      }
      router.push(`/exams/${exam.id}`);
    },
    [router, switchTenancy, toast]
  );

  const handleOpenBranch = useCallback(
    (branch: BranchMatrixItem) => {
      const res = switchTenancy(
        branch.institute_id,
        branch.branch_id,
        branch.institute_name,
        branch.branch_name
      );
      if (res.switched) {
        toast.info(
          `Switched to ${branch.institute_name} / ${branch.branch_name}`,
          { title: "Tenancy Switched", duration: 3000 }
        );
      }
      router.push("/branch/batches");
    },
    [router, switchTenancy, toast]
  );

  // 1. Protective Auth Gate
  const hasToken = isMounted && Boolean(getAuthToken());
  if (!isMounted || tenantLoading || isLoggingOut || !hasToken) {
    return (
      <div className="max-w-7xl mx-auto py-6 space-y-6">
        <div className="space-y-2 pb-4 border-b border-hairline">
          <Skeleton className="h-3.5 w-32 rounded-xs" />
          <Skeleton className="h-7 w-72 rounded-md" />
        </div>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="notion-card p-4 space-y-3 min-h-[120px]">
              <Skeleton className="h-3.5 w-24 rounded-xs" />
              <Skeleton className="h-7 w-14 rounded-md" />
              <Skeleton className="h-3 w-32 rounded-xs" />
            </div>
          ))}
        </div>
        <Skeleton className="h-[300px] w-full rounded-lg" />
      </div>
    );
  }

  // 2. Unauthenticated Barrier
  if (!currentUser) {
    return (
      <div className="max-w-xl mx-auto py-12 px-4">
        <div className="notion-card p-6 sm:p-8 text-center space-y-5">
          <div className="mx-auto h-11 w-11 rounded-lg bg-canvas-soft border border-hairline flex items-center justify-center text-primary">
            <Lock className="h-5 w-5" />
          </div>
          <div className="space-y-1.5">
            <p className="notion-eyebrow text-ink-muted">Authentication Required</p>
            <h1 className="notion-heading-3 text-xl text-ink">Root Admin Console Restricted</h1>
            <p className="text-xs sm:text-sm text-ink-muted leading-relaxed">
              This overview dashboard contains multi-tenant system controls, live pipeline telemetry, and exam publication tools reserved exclusively for Root Administrators.
            </p>
          </div>
          <div className="pt-2 grid grid-cols-2 sm:flex sm:items-center sm:justify-center gap-2.5">
            <Link href="/auth/login?role=staff&redirect=/overview" className="notion-btn-primary justify-center">
              <LogIn className="h-3.5 w-3.5 shrink-0" />
              <span>Sign In as Admin</span>
            </Link>
            <Link href="/" className="notion-btn-utility justify-center">
              <span>Public Home</span>
            </Link>
          </div>
        </div>
      </div>
    );
  }

  // 3. Unauthorized Role Barrier
  if (currentUser.role !== "ROOT_ADMIN") {
    return (
      <div className="max-w-xl mx-auto py-12 px-4">
        <div className="notion-card p-6 sm:p-8 text-center space-y-5">
          <div className="mx-auto h-11 w-11 rounded-lg bg-canvas-soft border border-hairline flex items-center justify-center text-ink-secondary">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div className="space-y-1.5">
            <p className="notion-eyebrow text-ink-muted">Role: {currentUser.role}</p>
            <h1 className="notion-heading-3 text-xl text-ink">Elevated Access Required</h1>
            <p className="text-xs sm:text-sm text-ink-muted leading-relaxed">
              You are signed in as <span className="font-medium text-ink">{currentUser.full_name}</span>. The Root Admin Command Center is restricted to Root Administrators.
            </p>
          </div>
          <div className="pt-2 grid grid-cols-2 sm:flex sm:items-center sm:justify-center gap-2.5">
            {currentUser.role === "BRANCH_MANAGER" || currentUser.role === "INSTITUTE_DIRECTOR" ? (
              <Link href="/branch/batches" className="notion-btn-primary justify-center">
                <Users className="h-3.5 w-3.5 shrink-0" />
                <span>Academic Batches</span>
              </Link>
            ) : (
              <Link href="/student/portal" className="notion-btn-primary justify-center">
                <Clock className="h-3.5 w-3.5 shrink-0" />
                <span>Student Portal</span>
              </Link>
            )}
            <Link href="/" className="notion-btn-utility justify-center">
              <span>Public Home</span>
            </Link>
          </div>
        </div>
      </div>
    );
  }

  const workerState = data?.meta?.worker_state || "DORMANT";
  const activeJobs = data?.meta?.active_jobs_count || 0;
  const aiSuccess = data?.ai_health?.success_rate_pct ?? 100;
  const updatedStr = formatUpdatedTime(data?.meta?.generated_at);

  return (
    <div className="space-y-6 max-w-7xl mx-auto pb-12">
      {/* Tier 0: Command Header & Live System Pulse */}
      <header className="pb-4 border-b border-hairline flex flex-col gap-4">
        <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-4">
          <div className="space-y-2 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <p className="notion-eyebrow text-ink-muted">Root Admin Command Center</p>
              {/* Data-driven Worker State Pill */}
              <span
                className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full border text-[11px] font-medium ${
                  workerState === "ACTIVE"
                    ? "bg-primary/10 border-primary/25 text-primary"
                    : workerState === "PAUSED_QUOTA"
                      ? "bg-amber-500/10 border-amber-500/25 text-amber-700 dark:text-amber-300"
                      : "bg-emerald-500/10 border-emerald-500/20 text-emerald-700 dark:text-emerald-400"
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                    workerState === "ACTIVE"
                      ? "bg-primary animate-pulse"
                      : workerState === "PAUSED_QUOTA"
                        ? "bg-amber-500"
                        : "bg-emerald-500"
                  }`}
                />
                {workerState === "ACTIVE"
                  ? `Grading Active (${activeJobs} left)`
                  : workerState === "PAUSED_QUOTA"
                    ? `Quota Paused (${activeJobs})`
                    : "Worker Dormant"}
              </span>

              {/* 7D/range AI Reliability Pill */}
              <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-surface border border-hairline text-[11px] font-mono tabular-nums text-ink-secondary">
                {aiSuccess.toFixed(1)}% AI OK
              </span>

              {updatedStr && (
                <span className="text-[11px] text-ink-faint tabular-nums">
                  Updated {updatedStr}
                </span>
              )}
            </div>

            <h1 className="notion-heading-2 text-2xl sm:text-[26px] text-ink">
              Operations &amp; Telemetry Overview
            </h1>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <Link href="/exams/new" className="notion-btn-primary justify-center">
              <GraduationCap className="h-3.5 w-3.5 shrink-0" />
              <span>Create Exam</span>
            </Link>
            <Link href="/admin/tenancy" className="notion-btn-utility justify-center">
              <Building2 className="h-3.5 w-3.5 text-primary shrink-0" />
              <span>Tenancy</span>
            </Link>
            <Link href="/telemetry" className="notion-btn-utility justify-center">
              <BarChart3 className="h-3.5 w-3.5 text-ink-secondary shrink-0" />
              <span>Telemetry</span>
            </Link>
          </div>
        </div>

        {/* Global Dashboard Controls */}
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex flex-wrap items-center gap-2">
            {/* Time Range Switcher */}
            <div className="inline-flex p-0.5 rounded-md bg-canvas-soft border border-hairline">
              {RANGE_OPTIONS.map((opt) => (
                <button
                  key={opt}
                  type="button"
                  onClick={() => setDays(opt)}
                  className={`px-2.5 py-1 rounded text-xs font-medium transition-colors cursor-pointer ${
                    days === opt
                      ? "bg-surface text-ink border border-hairline shadow-xs"
                      : "text-ink-muted hover:text-ink border border-transparent"
                  }`}
                >
                  {opt}D
                </button>
              ))}
            </div>

            {/* Exclude Test Institute Toggle */}
            <button
              type="button"
              onClick={() => setExcludeTest((v) => !v)}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border text-xs font-medium transition-colors cursor-pointer ${
                excludeTest
                  ? "bg-surface border-primary/40 text-primary"
                  : "bg-canvas-soft border-hairline text-ink-muted hover:text-ink"
              }`}
              title="Exclude TEST INSTITUTE from KPIs, charts, and exam board"
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  excludeTest ? "bg-primary" : "bg-ink-faint"
                }`}
              />
              <span>{excludeTest ? "Prod Only" : "Including Test"}</span>
            </button>
          </div>

          <button
            type="button"
            onClick={handleManualRefresh}
            disabled={isRefreshing}
            className="notion-btn-utility min-h-0 h-8 px-2.5 text-xs disabled:opacity-50"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 shrink-0 ${isRefreshing || isFetching ? "animate-spin text-primary" : ""}`}
            />
            <span>{isRefreshing ? "Refreshing..." : "Refresh"}</span>
          </button>
        </div>
      </header>

      {isError && !data && (
        <div className="notion-card p-6 text-center text-xs text-rose-600">
          Failed to load Command Center metrics. Click Refresh to try again.
        </div>
      )}

      {/* Tier 1: Live Operational Triage Strip */}
      <AdminTriageStrip
        triage={data?.triage}
        isLoading={isLoading}
        onFilterReadyToPublish={handleFilterReadyToPublish}
      />

      {/* Tier 2: Paper Throughput + Pipeline Funnel & AI Engine Health */}
      <AdminThroughputSection
        throughput={data?.throughput}
        funnel={data?.pipeline_funnel}
        aiHealth={data?.ai_health}
        activeModel={data?.meta?.active_model}
        days={days}
        isLoading={isLoading}
      />

      {/* Tier 3: Branch Adoption Matrix + Mark AI & Infra Guardrails */}
      <AdminAdoptionAndInfraSection
        branches={data?.branch_matrix || []}
        markAi={data?.mark_ai}
        infra={data?.infra_health}
        days={days}
        isLoading={isLoading}
        onOpenBranch={handleOpenBranch}
      />

      {/* Tier 4: Filterable Exam Operations Board */}
      <AdminExamsBoard
        exams={data?.exams_board || []}
        filter={boardFilter}
        onFilterChange={setBoardFilter}
        isLoading={isLoading}
        onInspectExam={handleInspectExam}
      />
    </div>
  );
}
