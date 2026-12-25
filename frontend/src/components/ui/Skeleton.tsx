import React from "react";
import { FeatureCard } from "./index";
import { AnimatedMetricValue, AnimatedNumber, NumberFlowGroup } from "./AnimatedNumber";
import type { Format, Trend } from "@number-flow/react";

export { AnimatedNumber, NumberFlowGroup };

// ==========================================
// 1. Core Skeleton Primitives
// ==========================================

interface SkeletonProps extends React.HTMLAttributes<HTMLDivElement> {
  className?: string;
  rounded?: "xs" | "sm" | "md" | "lg" | "xl" | "full" | "none";
}

export function Skeleton({
  className = "",
  rounded = "md",
  ...props
}: SkeletonProps) {
  const roundedClasses = {
    none: "rounded-none",
    xs: "rounded-xs",
    sm: "rounded-sm",
    md: "rounded-md",
    lg: "rounded-lg",
    xl: "rounded-xl",
    full: "rounded-full",
  }[rounded];

  return (
    <div
      className={`animate-shimmer ${roundedClasses} ${className}`}
      aria-hidden="true"
      {...props}
    />
  );
}

export function MetricValue({
  value,
  isLoading,
  width = "w-14",
  height = "h-7",
  className = "",
  format,
  locales,
  prefix,
  suffix,
  trend,
  animateOnMount = true,
  useContinuous = false,
}: {
  value?: string | number | null;
  isLoading?: boolean;
  width?: string;
  height?: string;
  className?: string;
  format?: Format;
  locales?: Intl.LocalesArgument;
  prefix?: string;
  suffix?: string;
  trend?: Trend;
  animateOnMount?: boolean;
  useContinuous?: boolean;
}) {
  if (isLoading || value === undefined || value === null) {
    return <Skeleton className={`${height} ${width} rounded-md font-mono inline-block ${className}`} />;
  }
  return (
    <AnimatedMetricValue
      value={value}
      className={className}
      format={format}
      locales={locales}
      prefix={prefix}
      suffix={suffix}
      trend={trend}
      animateOnMount={animateOnMount}
      useContinuous={useContinuous}
    />
  );
}

export function TableSkeletonRows({
  columns,
  rowCount = 6,
}: {
  columns: { width: string; align?: "left" | "center" | "right" }[];
  rowCount?: number;
}) {
  return (
    <>
      {Array.from({ length: rowCount }).map((_, i) => (
        <tr key={i} className="h-12 border-b border-hairline/60">
          {columns.map((col, idx) => (
            <td
              key={idx}
              className={`px-4 py-3 ${
                col.align === "right"
                  ? "text-right"
                  : col.align === "center"
                  ? "text-center"
                  : "text-left"
              }`}
            >
              <Skeleton
                className={`h-3.5 ${col.width} inline-block ${
                  col.align === "right"
                    ? "ml-auto"
                    : col.align === "center"
                    ? "mx-auto"
                    : ""
                }`}
              />
            </td>
          ))}
        </tr>
      ))}
    </>
  );
}

// ==========================================
// 3. Tenancy Skeleton (/admin/tenancy)
// ==========================================

export function TenancySkeleton() {
  return (
    <div className="space-y-6 sm:space-y-8 animate-in fade-in duration-200">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-hairline">
        <div className="space-y-2">
          <Skeleton className="h-6 w-56 sm:w-72" />
          <Skeleton className="h-4 w-72 sm:w-96" />
        </div>
        <Skeleton className="h-9 w-44 rounded-full" />
      </div>

      {/* Institute Cards */}
      <div className="space-y-6">
        {[1, 2].map((i) => (
          <FeatureCard key={i} className="p-5 sm:p-6 space-y-5">
            {/* Institute Header */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-4 border-b border-hairline">
              <div className="flex items-center gap-3">
                <Skeleton className="h-10 w-10 shrink-0" rounded="lg" />
                <div className="space-y-1.5">
                  <div className="flex items-center gap-2">
                    <Skeleton className="h-5 w-44" />
                    <Skeleton className="h-4 w-16 rounded-xs" />
                  </div>
                  <Skeleton className="h-3 w-32" />
                </div>
              </div>
              <div className="flex items-center gap-2">
                <Skeleton className="h-7 w-24 rounded-md" />
                <Skeleton className="h-7 w-20 rounded-md" />
              </div>
            </div>

            {/* Nested Branches Grid */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {[1, 2].map((b) => (
                <div key={b} className="p-4 rounded-lg bg-canvas-soft border border-hairline space-y-3">
                  <div className="flex items-center justify-between">
                    <Skeleton className="h-4 w-32" />
                    <Skeleton className="h-5 w-16 rounded-full" />
                  </div>
                  <div className="space-y-1">
                    <Skeleton className="h-3 w-28" />
                    <Skeleton className="h-3 w-40" />
                  </div>
                  <div className="pt-2 border-t border-hairline/60 flex items-center justify-between">
                    <Skeleton className="h-3 w-24" />
                    <Skeleton className="h-6 w-16 rounded" />
                  </div>
                </div>
              ))}
            </div>
          </FeatureCard>
        ))}
      </div>
    </div>
  );
}

// ==========================================
// 4. Batches & Roster Skeleton (/branch/batches)
// ==========================================

export function BatchesRosterSkeleton() {
  return (
    <div className="space-y-6 sm:space-y-8 animate-in fade-in duration-200">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-hairline">
        <div className="space-y-2">
          <Skeleton className="h-6 w-56 sm:w-72" />
          <Skeleton className="h-4 w-72 sm:w-96" />
        </div>
        <div className="flex items-center gap-2">
          <Skeleton className="h-9 w-32 rounded-full" />
          <Skeleton className="h-9 w-32 rounded-full" />
        </div>
      </div>

      {/* 3 Metric Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        {[1, 2, 3].map((i) => (
          <FeatureCard key={i} className="p-4 space-y-2">
            <Skeleton className="h-3 w-24" />
            <Skeleton className="h-8 w-16 font-mono" />
            <Skeleton className="h-3 w-36" />
          </FeatureCard>
        ))}
      </div>

      {/* Two Column Layout: Batches List (1 col) + Roster Table (2 col) */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        {/* Left Column: Batches */}
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <Skeleton className="h-4 w-28" />
            <Skeleton className="h-6 w-6 rounded" />
          </div>
          <div className="space-y-2">
            {[1, 2, 3, 4].map((i) => (
              <div key={i} className="p-3.5 rounded-lg bg-surface border border-hairline space-y-2">
                <Skeleton className="h-4 w-32" />
                <Skeleton className="h-3 w-40" />
              </div>
            ))}
          </div>
        </div>

        {/* Right Column: Roster Table */}
        <div className="md:col-span-2 space-y-4">
          <FeatureCard className="p-5 sm:p-6 space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-hairline">
              <div className="space-y-1.5">
                <Skeleton className="h-5 w-40" />
                <Skeleton className="h-3.5 w-48" />
              </div>
              <div className="flex items-center gap-2">
                <Skeleton className="h-8 w-24 rounded-md" />
                <Skeleton className="h-8 w-24 rounded-md" />
              </div>
            </div>

            {/* Search Input Skeleton */}
            <div className="flex items-center justify-between gap-4">
              <Skeleton className="h-8 flex-1 max-w-sm rounded-md" />
              <Skeleton className="h-4 w-20" />
            </div>

            {/* Table Skeleton */}
            <div className="rounded-lg border border-hairline overflow-hidden">
              <div className="h-9 bg-canvas-soft border-b border-hairline flex items-center px-4 gap-4">
                <Skeleton className="h-3 w-20" />
                <Skeleton className="h-3 w-32" />
                <Skeleton className="h-3 w-24" />
                <Skeleton className="h-3 w-20" />
                <Skeleton className="h-3 w-16 ml-auto" />
              </div>
              <div className="divide-y divide-hairline bg-surface">
                {[1, 2, 3, 4, 5].map((i) => (
                  <div key={i} className="h-12 flex items-center px-4 gap-4">
                    <Skeleton className="h-3.5 w-16 font-mono" />
                    <Skeleton className="h-3.5 w-36" />
                    <Skeleton className="h-4 w-20 rounded font-mono" />
                    <Skeleton className="h-5 w-24 rounded-full" />
                    <Skeleton className="h-6 w-8 rounded ml-auto" />
                  </div>
                ))}
              </div>
            </div>
          </FeatureCard>
        </div>
      </div>
    </div>
  );
}

// ==========================================
// 6b. Batch Detail Skeleton (/batches/[id])
// ==========================================

export function BatchDetailSkeleton() {
  return (
    <div className="space-y-6 max-w-6xl mx-auto pb-16 animate-in fade-in duration-200">
      <FeatureCard className="p-6 sm:p-8 space-y-6 border-hairline bg-surface shadow-xs">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-6 pb-6 border-b border-hairline">
          <div className="space-y-2 max-w-2xl">
            <div className="flex flex-wrap items-center gap-2">
              <Skeleton className="h-5.5 w-32 rounded-full" />
              <Skeleton className="h-5.5 w-20 rounded-full" />
            </div>
            <Skeleton className="h-8 w-48 sm:w-64 rounded-md" />
            <Skeleton className="h-4 w-72 sm:w-[420px] rounded" />
          </div>
          <div className="flex flex-wrap items-center gap-2.5 sm:self-start lg:self-center">
            <Skeleton className="h-8 w-32 rounded-md" />
            <Skeleton className="h-8 w-32 rounded-md" />
            <Skeleton className="h-8 w-44 rounded-md" />
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs bg-canvas-soft rounded-lg p-4 border border-hairline">
          <div className="flex items-start gap-2.5">
            <Skeleton className="h-4 w-4 rounded-xs shrink-0 mt-0.5" />
            <div className="space-y-1.5 flex-1">
              <Skeleton className="h-2.5 w-32 rounded-xs" />
              <Skeleton className="h-3.5 w-28 rounded" />
              <Skeleton className="h-2.5 w-24 rounded-xs" />
            </div>
          </div>
          <div className="flex items-start gap-2.5">
            <Skeleton className="h-4 w-4 rounded-xs shrink-0 mt-0.5" />
            <div className="space-y-1.5 flex-1">
              <Skeleton className="h-2.5 w-24 rounded-xs" />
              <Skeleton className="h-3.5 w-32 rounded" />
              <Skeleton className="h-2.5 w-28 rounded-xs" />
            </div>
          </div>
          <div className="flex items-start gap-2.5">
            <Skeleton className="h-4 w-4 rounded-xs shrink-0 mt-0.5" />
            <div className="space-y-1.5 flex-1">
              <Skeleton className="h-2.5 w-24 rounded-xs" />
              <Skeleton className="h-3.5 w-28 rounded" />
            </div>
          </div>
        </div>

        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="rounded-lg border border-hairline bg-surface p-4 shadow-2xs space-y-2">
              <div className="flex items-center justify-between">
                <Skeleton className="h-3 w-24 rounded" />
                <Skeleton className="h-4 w-4 rounded-full" />
              </div>
              <Skeleton className="h-7 w-16 rounded font-mono" />
              <Skeleton className="h-2.5 w-28 rounded" />
            </div>
          ))}
        </div>
      </FeatureCard>

      <FeatureCard className="p-6 space-y-5 border-hairline bg-surface shadow-xs">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-hairline">
          <Skeleton className="h-5 w-48 rounded" />
          <div className="flex items-center gap-2">
            <Skeleton className="h-8 w-44 rounded-md" />
            <Skeleton className="h-8 w-28 rounded-md" />
          </div>
        </div>
        <div className="overflow-x-auto rounded-lg border border-hairline">
          <div className="h-10 bg-canvas-soft border-b border-hairline flex items-center px-4 gap-4">
            <Skeleton className="h-3 w-20 rounded" />
            <Skeleton className="h-3 w-32 rounded" />
            <Skeleton className="h-3 w-16 ml-auto rounded" />
            <Skeleton className="h-3 w-20 ml-auto rounded" />
          </div>
          <div className="divide-y divide-hairline bg-surface">
            {[1, 2, 3, 4, 5].map((i) => (
              <div key={i} className="h-12 flex items-center px-4 gap-4">
                <Skeleton className="h-3.5 w-20 rounded font-mono" />
                <Skeleton className="h-3.5 w-36 rounded" />
                <Skeleton className="h-3.5 w-16 ml-auto rounded font-mono" />
                <Skeleton className="h-5.5 w-20 ml-auto rounded-full" />
              </div>
            ))}
          </div>
        </div>
      </FeatureCard>
    </div>
  );
}

// ==========================================
// 7. Rubric Skeleton (/exams/[id]/rubric)
// ==========================================

export function RubricSkeleton() {
  return (
    <div className="space-y-6 max-w-5xl mx-auto pb-12 animate-in fade-in duration-200">
      <FeatureCard className="p-6 space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-6 border-b border-hairline">
          <div className="space-y-2">
            <Skeleton className="h-6 w-64" />
            <Skeleton className="h-4 w-44" />
          </div>
          <div className="flex items-center gap-3">
            <Skeleton className="h-9 w-28 rounded-md" />
            <Skeleton className="h-9 w-36 rounded-md" />
          </div>
        </div>

        {/* 3 Question Criteria Cards */}
        <div className="space-y-4">
          {[1, 2, 3].map((i) => (
            <div key={i} className="p-4 sm:p-5 rounded-lg border border-hairline bg-surface space-y-4">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Skeleton className="h-5 w-32" />
                  <Skeleton className="h-4 w-16 rounded-full" />
                </div>
                <Skeleton className="h-6 w-20 rounded" />
              </div>
              <Skeleton className="h-3.5 w-full max-w-xl" />
              <div className="rounded border border-hairline p-3 space-y-2 bg-canvas-soft">
                <Skeleton className="h-3 w-40" />
                <Skeleton className="h-3 w-3/4" />
                <Skeleton className="h-3 w-1/2" />
              </div>
            </div>
          ))}
        </div>
      </FeatureCard>
    </div>
  );
}

// ==========================================
// 8. Marks Matrix Skeleton (/marks)
// ==========================================

export function MarksMatrixSkeleton() {
  return (
    <div className="space-y-6 sm:space-y-8 animate-in fade-in duration-200">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-hairline">
        <div className="space-y-2">
          <Skeleton className="h-6 w-56 sm:w-72" />
          <Skeleton className="h-4 w-72 sm:w-96" />
        </div>
        <div className="flex items-center gap-2">
          <Skeleton className="h-9 w-44 rounded-md" />
          <Skeleton className="h-9 w-32 rounded-full" />
        </div>
      </div>

      {/* Table Card */}
      <FeatureCard className="p-5 sm:p-6 space-y-4">
        <div className="flex items-center justify-between gap-4">
          <Skeleton className="h-8 flex-1 max-w-xs rounded-md" />
          <Skeleton className="h-4 w-28" />
        </div>

        <div className="rounded-lg border border-hairline overflow-hidden">
          <div className="h-10 bg-canvas-soft border-b border-hairline flex items-center px-4 gap-4">
            <Skeleton className="h-3 w-20" />
            <Skeleton className="h-3 w-36" />
            <Skeleton className="h-3 w-12" />
            <Skeleton className="h-3 w-12" />
            <Skeleton className="h-3 w-12" />
            <Skeleton className="h-3 w-16 font-mono ml-auto" />
            <Skeleton className="h-3 w-16 font-mono" />
          </div>
          <div className="divide-y divide-hairline bg-surface">
            {[1, 2, 3, 4, 5, 6].map((i) => (
              <div key={i} className="h-12 flex items-center px-4 gap-4">
                <Skeleton className="h-3.5 w-16 font-mono" />
                <Skeleton className="h-3.5 w-36" />
                <Skeleton className="h-3.5 w-10 font-mono" />
                <Skeleton className="h-3.5 w-10 font-mono" />
                <Skeleton className="h-3.5 w-10 font-mono" />
                <Skeleton className="h-4 w-16 font-mono font-bold ml-auto" />
                <Skeleton className="h-5 w-14 rounded-full" />
              </div>
            ))}
          </div>
        </div>
      </FeatureCard>
    </div>
  );
}

// ==========================================
// 10. Analytics Skeleton (/analytics)
// ==========================================

export function AnalyticsSkeleton() {
  return (
    <div className="space-y-8 max-w-6xl mx-auto pb-12 animate-in fade-in duration-200">
      {/* Header */}
      <div className="pb-3 border-b border-hairline space-y-2">
        <Skeleton className="h-4 w-48 rounded-full" />
        <Skeleton className="h-7 w-80 sm:w-96" />
        <Skeleton className="h-3.5 w-full max-w-xl" />
      </div>

      {/* 4 Metric KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {[1, 2, 3, 4].map((i) => (
          <FeatureCard key={i} className="p-4 space-y-2">
            <div className="flex items-center justify-between">
              <Skeleton className="h-3 w-28" />
              <Skeleton className="h-6 w-6 rounded" />
            </div>
            <Skeleton className="h-7 w-24 font-mono" />
            <Skeleton className="h-2.5 w-32" />
          </FeatureCard>
        ))}
      </div>

      {/* Config Box */}
      <FeatureCard className="p-5 sm:p-6 space-y-4">
        <div className="flex items-center justify-between pb-3 border-b border-hairline">
          <Skeleton className="h-5 w-48" />
          <Skeleton className="h-6 w-28 rounded-full" />
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          {[1, 2, 3].map((i) => (
            <div key={i} className="space-y-1.5">
              <Skeleton className="h-3 w-32" />
              <Skeleton className="h-9 w-full rounded-md" />
            </div>
          ))}
        </div>
        <div className="pt-2 flex justify-end">
          <Skeleton className="h-9 w-32 rounded-full" />
        </div>
      </FeatureCard>

      {/* Feasibility Projections */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
        {[1, 2].map((i) => (
          <FeatureCard key={i} className="p-5 space-y-3">
            <div className="flex items-center justify-between">
              <Skeleton className="h-5 w-40" />
              <Skeleton className="h-5 w-16 rounded-full" />
            </div>
            <div className="space-y-2 p-3 bg-canvas-soft rounded-lg">
              <Skeleton className="h-3 w-full" />
              <Skeleton className="h-3 w-4/5" />
            </div>
          </FeatureCard>
        ))}
      </div>
    </div>
  );
}

// ==========================================
// 11. Student Portal Skeleton (/student/portal)
// ==========================================

export function StudentPortalSkeleton() {
  return (
    <div className="w-full max-w-5xl mx-auto space-y-5 sm:space-y-7 pt-5 sm:pt-8 pb-16 px-3 sm:px-6 overflow-x-hidden animate-in fade-in duration-200">
      {/* Header Profile Greeting Skeleton */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 sm:gap-4 pb-3 border-b border-hairline">
        <div className="space-y-1.5">
          <div className="flex items-center gap-2">
            <Skeleton className="h-6 sm:h-7 w-48 sm:w-56 max-w-[70vw]" />
            <Skeleton className="h-5 w-20 rounded-full shrink-0" />
          </div>
          <div className="flex items-center gap-2">
            <Skeleton className="h-3.5 w-28" />
            <Skeleton className="h-3.5 w-32" />
          </div>
        </div>
        <div className="flex items-center shrink-0 self-start sm:self-auto">
          <Skeleton className="h-8 w-28 rounded-md" />
        </div>
      </div>

      {/* Portal Top Navigation Switcher Skeleton (Segmented Control) */}
      <div className="flex items-center gap-1.5 p-1 rounded-lg bg-canvas-soft border border-hairline w-full sm:w-auto overflow-hidden">
        <div className="flex-1 sm:flex-initial h-8 sm:w-32 rounded-md bg-surface border border-hairline flex items-center justify-center gap-1.5 px-3.5">
          <Skeleton className="h-3.5 w-3.5 rounded" />
          <Skeleton className="h-3.5 w-16" />
        </div>
        <div className="flex-1 sm:flex-initial h-8 sm:w-32 rounded-md flex items-center justify-center gap-1.5 px-3.5">
          <Skeleton className="h-3.5 w-3.5 rounded" />
          <Skeleton className="h-3.5 w-16" />
        </div>
      </div>

      {/* Top Academic Summary Counters Skeleton (2 cols on mobile, 4 on sm+) */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 sm:gap-3">
        {[1, 2, 3, 4].map((i) => (
          <div key={i} className="rounded-lg border border-hairline bg-surface p-2.5 sm:p-3.5 shadow-2xs space-y-1">
            <div className="flex items-center justify-between">
              <Skeleton className="h-2.5 sm:h-3 w-14 sm:w-16" />
              <Skeleton className="h-3.5 w-3.5 rounded" />
            </div>
            <Skeleton className="h-6 sm:h-7 w-12 sm:w-14" />
            <Skeleton className="h-2.5 w-20" />
          </div>
        ))}
      </div>

      {/* Marks Trajectory Graph Card Skeleton (Minimized) */}
      <FeatureCard className="p-3.5 sm:p-4 space-y-3 overflow-hidden">
        {/* Graph Header: Minimized */}
        <div className="flex items-center justify-between gap-2.5">
          <Skeleton className="h-4 sm:h-5 w-36 sm:w-44" />
        </div>

        {/* Subject Filter Tabs Skeleton */}
        <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar pb-0.5">
          <Skeleton className="h-6 w-20 rounded-md shrink-0" />
          <Skeleton className="h-6 w-16 rounded-md shrink-0" />
          <Skeleton className="h-6 w-18 rounded-md shrink-0" />
        </div>

        {/* Graph Chart Canvas Skeleton */}
        <div className="h-[180px] sm:h-[220px] w-full rounded-md border border-hairline/60 bg-canvas-soft/40 relative overflow-hidden flex flex-col justify-between p-3 sm:p-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="flex items-center opacity-30 min-w-0">
              <Skeleton className="h-2 w-6 shrink-0" />
              <div className="h-px flex-1 bg-hairline mx-2" />
            </div>
          ))}
          <div className="flex justify-between pt-1 gap-1">
            {[1, 2, 3, 4, 5, 6].map((idx) => (
              <Skeleton key={idx} className="h-2 w-7 sm:w-10 shrink-0" />
            ))}
          </div>
        </div>
      </FeatureCard>

      {/* Past Exam Submissions Section Skeleton */}
      <div className="space-y-4">
        {/* Section Title */}
        <div className="flex items-center justify-between gap-3">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <Skeleton className="h-5 sm:h-6 w-48 sm:w-56" />
              <Skeleton className="h-5 w-16 rounded-full" />
            </div>
            <Skeleton className="h-3 w-64 sm:w-80" />
          </div>
        </div>

        {/* Submission Cards (2 cards for realistic preview) */}
        <div className="space-y-4">
          {[1, 2].map((i) => (
            <FeatureCard key={i} className="p-4 sm:p-5 space-y-4">
              {/* Card Top Header */}
              <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-2.5 sm:gap-4 pb-3 border-b border-hairline">
                <div className="space-y-1.5 min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Skeleton className="h-4 sm:h-5 w-48 sm:w-64" />
                    <Skeleton className="h-4 w-16 rounded-md" />
                  </div>
                  <div className="flex items-center gap-2">
                    <Skeleton className="h-3 w-32" />
                    <Skeleton className="h-3 w-20 rounded" />
                  </div>
                </div>
                <Skeleton className="h-6 w-28 rounded-md shrink-0 self-start sm:self-auto" />
              </div>

              {/* Score Metric Wells / Progress Banner Skeleton */}
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3 rounded-lg bg-canvas-soft border border-hairline">
                <div className="flex items-center gap-5 sm:gap-8">
                  <div className="space-y-1">
                    <Skeleton className="h-2.5 w-14" />
                    <Skeleton className="h-5 w-16" />
                  </div>
                  <div className="space-y-1">
                    <Skeleton className="h-2.5 w-14" />
                    <Skeleton className="h-5 w-14" />
                  </div>
                  <div className="space-y-1">
                    <Skeleton className="h-2.5 w-14" />
                    <Skeleton className="h-4 w-20" />
                  </div>
                </div>
              </div>

              {/* Card Actions Row */}
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 pt-1">
                <div className="flex flex-col sm:flex-row sm:items-center gap-2 w-full sm:w-auto">
                  <Skeleton className="h-9 w-full sm:w-44 rounded-md" />
                  <Skeleton className="h-9 w-full sm:w-32 rounded-md" />
                </div>
                <div className="flex items-center gap-2 justify-end">
                  <Skeleton className="h-7 w-24 rounded" />
                  <Skeleton className="h-7 w-24 rounded" />
                </div>
              </div>
            </FeatureCard>
          ))}
        </div>
      </div>
    </div>
  );
}

export function PastExamsCardsSkeleton({ count = 3 }: { count?: number }) {
  return (
    <div className="space-y-3 animate-in fade-in duration-150">
      {Array.from({ length: count }).map((_, idx) => (
        <FeatureCard
          key={idx}
          className="p-3.5 sm:p-4 border border-hairline bg-surface space-y-3 animate-cascade"
          style={{ animationDelay: `${idx * 40}ms` }}
        >
          {/* Header row: title, subject, status */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="min-w-0 flex-1 space-y-1.5">
              <div className="flex flex-wrap items-center gap-2">
                <Skeleton className="h-4.5 sm:h-5 w-44 sm:w-64 rounded-md" />
                <Skeleton className="h-4 w-16 rounded-md shrink-0" />
              </div>
              <div className="flex flex-wrap items-center gap-2.5">
                <Skeleton className="h-3 w-32 rounded-md" />
                <Skeleton className="h-3 w-20 rounded-md" />
              </div>
            </div>
            <div className="flex items-center gap-2 self-start sm:self-auto shrink-0">
              <Skeleton className="h-6 w-24 rounded-md" />
              <Skeleton className="h-6 w-6 rounded-md" />
            </div>
          </div>

          {/* Score / Action preview row */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-2 border-t border-hairline/60">
            <div className="flex items-center gap-4">
              <div className="space-y-1">
                <Skeleton className="h-2.5 w-12 rounded-xs" />
                <Skeleton className="h-4 w-16 rounded-md" />
              </div>
              <div className="h-6 w-px bg-hairline" />
              <div className="space-y-1">
                <Skeleton className="h-2.5 w-14 rounded-xs" />
                <Skeleton className="h-4 w-12 rounded-md" />
              </div>
            </div>
            <div className="flex items-center gap-2 self-end sm:self-auto">
              <Skeleton className="h-8 w-28 rounded-md" />
            </div>
          </div>
        </FeatureCard>
      ))}
    </div>
  );
}

// ==========================================
// 12. Evaluation / Submission Viewer Skeleton
//     (/grading/[id] & /student/submissions/[id])
// ==========================================

export function DocumentCanvasSkeleton() {
  return (
    <div className="h-full w-full flex flex-col overflow-hidden bg-surface">
      {/* Responsive compact toolbar skeleton */}
      <div className="flex items-center justify-between gap-2 border-b border-hairline bg-canvas-soft px-3 py-2 shrink-0">
        <div className="flex items-center gap-1.5 min-w-0">
          <Skeleton className="h-7 w-7 rounded shrink-0" />
          <Skeleton className="h-4 w-14 sm:w-20 rounded shrink-0" />
          <Skeleton className="h-7 w-7 rounded shrink-0" />
          <div className="hidden sm:flex items-center gap-1 ml-1">
            {[1, 2, 3, 4].map((p) => (
              <Skeleton key={p} className="h-6 w-6 rounded shrink-0" />
            ))}
          </div>
        </div>
        <div className="flex items-center gap-1 bg-surface rounded-md p-0.5 border border-hairline shrink-0">
          <Skeleton className="h-6 w-6 rounded shrink-0" />
          <Skeleton className="h-4 w-8 rounded shrink-0" />
          <Skeleton className="h-6 w-6 rounded shrink-0" />
        </div>
      </div>

      {/* Centered fluid paper sheet skeleton */}
      <div className="flex-1 bg-canvas-soft p-3 sm:p-6 overflow-hidden flex items-start justify-center min-h-0">
        <div className="w-full max-w-[600px] h-full bg-surface rounded-lg border border-hairline p-4 sm:p-6 space-y-4 overflow-hidden">
          <div className="flex items-start justify-between gap-3 pb-3 border-b border-hairline">
            <div className="space-y-2 flex-1 min-w-0">
              <Skeleton className="h-4 w-3/5 max-w-[180px] rounded" />
              <Skeleton className="h-3 w-2/5 max-w-[120px] rounded" />
            </div>
            <Skeleton className="h-10 w-16 rounded-md shrink-0" />
          </div>
          <div className="space-y-3">
            {[1, 2, 3].map((idx) => (
              <div
                key={idx}
                className="p-3 rounded-lg bg-canvas-soft/60 border border-hairline space-y-2"
              >
                <div className="flex items-center justify-between gap-2">
                  <Skeleton className="h-3.5 w-16 rounded" />
                  <Skeleton className="h-3.5 w-10 rounded" />
                </div>
                <Skeleton className="h-2.5 w-full rounded" />
                <Skeleton className="h-2.5 w-4/5 rounded" />
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

export function EvaluationViewerSkeleton({ isStudent = false }: { isStudent?: boolean }) {
  return (
    <div className="space-y-6 max-w-7xl mx-auto pb-16 animate-in fade-in duration-200 overflow-hidden">
      {/* Top Page Action (Export Button) */}
      {!isStudent && (
        <div className="flex items-center justify-end pb-1 border-b border-hairline">
          <Skeleton className="h-8 w-44 sm:w-56 max-w-full rounded-full" />
        </div>
      )}

      {/* Student Overview Banner Card */}
      <div className="p-4 sm:p-6 rounded-lg border border-hairline bg-surface shadow-xs">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 sm:gap-6">
          {/* Left Student Info */}
          <div className="flex items-center gap-3 sm:gap-4 min-w-0 flex-1">
            <Skeleton className="h-11 w-11 sm:h-12 sm:w-12 rounded-lg shrink-0" />
            <div className="space-y-2 min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <Skeleton className="h-5 sm:h-6 w-36 max-w-full rounded" />
                <Skeleton className="h-5 w-20 sm:w-24 rounded-md" />
              </div>
              <Skeleton className="h-3.5 w-full max-w-[16rem] rounded" />
            </div>
          </div>

          {/* Right Marks & Status Summary */}
          <div className="flex flex-wrap items-center justify-start sm:justify-end gap-4 sm:gap-5 border-t md:border-t-0 md:border-l border-hairline pt-4 md:pt-0 md:pl-6 shrink-0">
            <div className="space-y-1.5 text-left sm:text-right">
              <Skeleton className="h-2.5 w-20 sm:ml-auto rounded" />
              <Skeleton className="h-7 w-24 rounded" />
            </div>

            <div className="space-y-1.5 text-left sm:text-right">
              <Skeleton className="h-2.5 w-16 sm:ml-auto rounded" />
              <Skeleton className="h-7 w-16 rounded-full" />
            </div>

            <div className="sm:pl-2 flex flex-wrap items-center gap-2 max-w-full">
              <Skeleton className="h-7 w-28 rounded-full" />
              {!isStudent && <Skeleton className="h-7 w-36 sm:w-48 max-w-full rounded-full" />}
            </div>
          </div>
        </div>
      </div>

      {/* Main Workspace: Document Viewer (3 cols) + Right Sidebar (1 col) */}
      <div className="grid grid-cols-1 lg:grid-cols-4 gap-6 items-start">
        {/* Left: Document Viewer (3 cols on lg) */}
        <div className="lg:col-span-3 h-[560px] sm:h-[680px] lg:h-[820px] rounded-lg overflow-hidden border border-hairline bg-surface shadow-xs flex flex-col">
          {/* Document Viewer Top Toolbar */}
          <div className="flex flex-wrap items-center justify-between gap-2 sm:gap-3 border-b border-hairline bg-canvas-soft px-3 sm:px-4 py-2 sm:py-2.5 shrink-0">
            {/* Page navigation controls & quick pills */}
            <div className="flex items-center gap-1.5 sm:gap-2">
              <Skeleton className="h-7 w-7 rounded" />
              <Skeleton className="h-4 w-20 rounded" />
              <Skeleton className="h-7 w-7 rounded" />
              <div className="hidden sm:flex items-center gap-1 ml-2">
                {[1, 2, 3, 4, 5, 6, 7, 8].map((p) => (
                  <Skeleton key={p} className="h-6 w-6 rounded" />
                ))}
              </div>
            </div>

            {/* Instruction pill */}
            <div className="hidden xl:flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-surface border border-hairline">
              <Skeleton className="h-3 w-52 rounded" />
            </div>

            {/* Legend dots */}
            <div className="hidden lg:flex items-center gap-3.5">
              <div className="flex items-center gap-1.5">
                <div className="h-2.5 w-2.5 rounded-full bg-emerald-500/40" />
                <Skeleton className="h-2.5 w-8 rounded" />
              </div>
              <div className="flex items-center gap-1.5">
                <div className="h-2.5 w-2.5 rounded-full bg-amber-500/40" />
                <Skeleton className="h-2.5 w-10 rounded" />
              </div>
              <div className="flex items-center gap-1.5">
                <div className="h-2.5 w-2.5 rounded-full bg-rose-500/40" />
                <Skeleton className="h-2.5 w-12 rounded" />
              </div>
              <div className="flex items-center gap-1.5">
                <div className="h-2.5 w-2.5 rounded-full bg-purple-500/40" />
                <Skeleton className="h-2.5 w-10 rounded" />
              </div>
            </div>

            {/* Zoom Controls */}
            <div className="flex items-center gap-1 bg-surface rounded-md p-1 border border-hairline">
              <Skeleton className="h-6 w-6 rounded" />
              <Skeleton className="h-4 w-10 rounded" />
              <Skeleton className="h-6 w-6 rounded" />
              <Skeleton className="h-6 w-6 rounded" />
            </div>
          </div>

          {/* Canvas Area with Clean Paper Sheet Skeleton */}
          <div className="flex-1 bg-canvas-soft p-4 sm:p-6 overflow-hidden flex items-start justify-center">
            {/* Clean White Paper Sheet */}
            <div className="w-full max-w-[620px] h-[720px] bg-surface rounded-lg border border-hairline p-6 sm:p-8 relative space-y-5">
              {/* Top Header Placeholder */}
              <div className="flex items-start justify-between gap-4 pb-4 border-b border-hairline">
                <div className="space-y-2 flex-1">
                  <Skeleton className="h-5 w-44 rounded" />
                  <Skeleton className="h-3 w-32 rounded" />
                  <Skeleton className="h-3 w-48 rounded" />
                </div>
                <div className="h-14 w-24 rounded-lg bg-canvas-soft border border-hairline p-2 flex flex-col items-center justify-center space-y-1 shrink-0">
                  <Skeleton className="h-2 w-12 rounded" />
                  <Skeleton className="h-4 w-14 rounded" />
                </div>
              </div>

              {/* Clean Question Skeleton Blocks */}
              <div className="space-y-4 pt-2">
                {[1, 2, 3].map((idx) => (
                  <div key={idx} className="p-3.5 rounded-lg bg-canvas-soft/60 border border-hairline space-y-2.5">
                    <div className="flex items-center justify-between">
                      <Skeleton className="h-4 w-20 rounded" />
                      <Skeleton className="h-4 w-12 rounded font-mono" />
                    </div>
                    <Skeleton className="h-3 w-full rounded" />
                    <Skeleton className="h-3 w-4/5 rounded" />
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>

        {/* Right: Question Breakdown Sidebar (1 col on lg) */}
        <div className="lg:col-span-1 space-y-4">
          {/* Card 1: Detected Answers */}
          <div className="p-4 rounded-lg bg-surface border border-hairline shadow-xs space-y-3">
            <div className="flex items-center justify-between pb-2 border-b border-hairline">
              <Skeleton className="h-3.5 w-36 rounded" />
              <Skeleton className="h-2.5 w-16 rounded" />
            </div>

            {/* Flagged Banner Callout */}
            {!isStudent && (
              <div className="p-2.5 rounded-md border border-purple-200 bg-purple-50/60 flex items-center justify-between">
                <div className="flex items-center gap-1.5">
                  <Skeleton className="h-3 w-3 rounded-full" />
                  <Skeleton className="h-3 w-28 rounded" />
                </div>
                <Skeleton className="h-3 w-12 rounded" />
              </div>
            )}

            {/* Answer Rows List */}
            <div className="space-y-1.5">
              {[1, 2, 3, 4, 5, 6, 7].map((item) => (
                <div
                  key={item}
                  className="w-full flex items-center justify-between p-2.5 rounded-md border border-hairline bg-surface"
                >
                  <div className="space-y-1">
                    <Skeleton className="h-3.5 w-10 rounded" />
                    <Skeleton className="h-2.5 w-8 rounded" />
                  </div>
                  <Skeleton className="h-5 w-10 rounded-md" />
                </div>
              ))}
            </div>
          </div>

          {/* Card 2: Unattempted / Missing Questions */}
          <div className="rounded-lg border border-rose-200/80 dark:border-rose-900/40 bg-rose-50/40 dark:bg-rose-950/20 p-4 space-y-2.5">
            <div className="flex items-center gap-1.5">
              <Skeleton className="h-3.5 w-3.5 rounded-full" />
              <Skeleton className="h-3.5 w-36 rounded" />
            </div>
            <Skeleton className="h-2.5 w-full rounded" />
            <Skeleton className="h-2.5 w-4/5 rounded" />
            <div className="pt-1">
              <div className="w-full flex items-center justify-between p-2.5 rounded-lg border border-rose-200/80 dark:border-rose-900/40 bg-surface">
                <div className="space-y-1">
                  <Skeleton className="h-3.5 w-10 rounded" />
                  <Skeleton className="h-2 w-8 rounded" />
                </div>
                <Skeleton className="h-5 w-10 rounded-md" />
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

// ==========================================
// 13. Notification Drawer Skeleton
// ==========================================

export function NotificationDrawerSkeleton() {
  return (
    <div className="divide-y divide-hairline">
      {[1, 2, 3, 4].map((i) => (
        <div key={i} className="p-4 flex gap-3">
          <Skeleton className="h-7 w-7 rounded-full shrink-0" />
          <div className="flex-1 space-y-2 min-w-0">
            <div className="flex items-center justify-between gap-2">
              <Skeleton className="h-3.5 w-32" />
              <Skeleton className="h-2.5 w-12 shrink-0" />
            </div>
            <Skeleton className="h-3 w-full" />
            <Skeleton className="h-3 w-4/5" />
          </div>
        </div>
      ))}
    </div>
  );
}

