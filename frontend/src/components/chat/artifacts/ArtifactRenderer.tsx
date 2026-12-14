"use client";

import React from "react";
import dynamic from "next/dynamic";
import type { Artifact, ArtifactMeta, ArtifactTone } from "./types";

const TrendLineChart = dynamic(() => import("./TrendLineChart"), {
  ssr: false,
  loading: () => <ChartSkeleton />,
});
const ComparisonBarChart = dynamic(() => import("./ComparisonBarChart"), {
  ssr: false,
  loading: () => <ChartSkeleton />,
});
const StructuredDataTable = dynamic(() => import("./StructuredDataTable"), { ssr: false });
const KpiSummaryStrip = dynamic(() => import("./KpiSummaryStrip"), { ssr: false });
const PrintableBriefCard = dynamic(() => import("./PrintableBriefCard"), { ssr: false });
const ActionLinkCard = dynamic(() => import("./ActionLinkCard"), { ssr: false });
const TextbookFigureCard = dynamic(() => import("./TextbookFigureCard"), { ssr: false });

function ChartSkeleton() {
  return <div className="h-[148px] w-full animate-pulse rounded-md bg-black/[0.04] dark:bg-white/[0.05]" />;
}

const TONE_TEXT: Record<ArtifactTone, string> = {
  neutral: "text-[#787774] dark:text-[#9B9A97]",
  positive: "text-[#2E7D32] dark:text-[#68D391]",
  warning: "text-[#B7791F] dark:text-[#F6AD55]",
  alert: "text-[#C53030] dark:text-[#FC8181]",
};

export function artifactToneText(tone?: ArtifactTone | null) {
  return TONE_TEXT[tone ?? "neutral"];
}

/** Flat Notion-editorial card shell shared by all six payloads. */
export function ArtifactCardShell({
  title,
  subtitle,
  meta,
  children,
}: {
  title: string;
  subtitle?: string | null;
  meta?: ArtifactMeta;
  children: React.ReactNode;
}) {
  return (
    <section
      className="w-full rounded-md border border-black/[0.08] bg-white p-3 text-[#191919] dark:border-white/[0.09] dark:bg-[#202020] dark:text-[#F6F5F4]"
      aria-label={title}
    >
      <header className="mb-2">
        <h3 className="text-[12px] font-semibold leading-snug tracking-tight">{title}</h3>
        {subtitle ? (
          <p className="mt-0.5 text-[10.5px] leading-snug text-[#787774] dark:text-[#9B9A97]">{subtitle}</p>
        ) : null}
      </header>
      {children}
      {meta?.caveat ? (
        <p className="mt-2 border-t border-black/[0.06] pt-1.5 text-[10px] leading-snug text-[#787774] dark:border-white/[0.07] dark:text-[#9B9A97]">
          {meta.caveat}
        </p>
      ) : null}
    </section>
  );
}

function ArtifactItem({
  artifact,
  onNavigate,
}: {
  artifact: Artifact;
  onNavigate?: (href: string) => void;
}) {
  switch (artifact.type) {
    case "trend_line_chart":
      return (
        <ArtifactCardShell title={artifact.title} subtitle={artifact.subtitle} meta={artifact.meta}>
          <TrendLineChart data={artifact.data} />
        </ArtifactCardShell>
      );
    case "comparison_bar_chart":
      return (
        <ArtifactCardShell title={artifact.title} subtitle={artifact.subtitle} meta={artifact.meta}>
          <ComparisonBarChart data={artifact.data} />
        </ArtifactCardShell>
      );
    case "structured_data_table":
      return (
        <ArtifactCardShell title={artifact.title} subtitle={artifact.subtitle} meta={artifact.meta}>
          <StructuredDataTable data={artifact.data} />
        </ArtifactCardShell>
      );
    case "kpi_summary_strip":
      return (
        <ArtifactCardShell title={artifact.title} subtitle={artifact.subtitle} meta={artifact.meta}>
          <KpiSummaryStrip data={artifact.data} />
        </ArtifactCardShell>
      );
    case "printable_brief_card":
      return (
        <ArtifactCardShell title={artifact.title} subtitle={artifact.subtitle} meta={artifact.meta}>
          <PrintableBriefCard data={artifact.data} />
        </ArtifactCardShell>
      );
    case "action_link_card":
      return (
        <ArtifactCardShell title={artifact.title} subtitle={artifact.subtitle} meta={artifact.meta}>
          <ActionLinkCard data={artifact.data} onNavigate={onNavigate} />
        </ArtifactCardShell>
      );
    case "textbook_figure_card":
      return (
        <ArtifactCardShell title={artifact.title} subtitle={artifact.subtitle} meta={artifact.meta}>
          <TextbookFigureCard data={artifact.data} />
        </ArtifactCardShell>
      );
    default:
      // Closed registry: unknown types render nothing.
      return null;
  }
}

export default function ArtifactRenderer({
  artifacts,
  onNavigate,
}: {
  artifacts?: Artifact[] | null;
  onNavigate?: (href: string) => void;
}) {
  if (!artifacts || artifacts.length === 0) return null;
  const known = artifacts.filter((a) => a && typeof a === "object" && a.id && a.type);
  if (known.length === 0) return null;
  return (
    <div className="mt-2 flex flex-col gap-2">
      {known.slice(0, 3).map((artifact) => (
        <ArtifactItem key={artifact.id} artifact={artifact} onNavigate={onNavigate} />
      ))}
    </div>
  );
}
