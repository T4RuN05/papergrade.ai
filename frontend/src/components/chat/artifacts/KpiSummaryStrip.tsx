"use client";

import React from "react";
import type { ArtifactTone, KpiData } from "./types";

const TONE_CLASS: Record<ArtifactTone, string> = {
  neutral: "text-[#191919] dark:text-[#F6F5F4]",
  positive: "text-[#2E7D32] dark:text-[#68D391]",
  warning: "text-[#B7791F] dark:text-[#F6AD55]",
  alert: "text-[#C53030] dark:text-[#FC8181]",
};

const TONE_DOT: Record<ArtifactTone, string> = {
  neutral: "bg-[#9B9A97]",
  positive: "bg-[#2E7D32] dark:bg-[#68D391]",
  warning: "bg-[#B7791F] dark:bg-[#F6AD55]",
  alert: "bg-[#C53030] dark:bg-[#FC8181]",
};

export default function KpiSummaryStrip({ data }: { data: KpiData }) {
  const items = data.items.slice(0, 4);
  const cols = items.length >= 4 ? "grid-cols-2 sm:grid-cols-4" : items.length === 3 ? "grid-cols-3" : "grid-cols-2";

  return (
    <div className={`grid ${cols} gap-2`}>
      {items.map((item, index) => {
        const tone = (item.tone ?? "neutral") as ArtifactTone;
        return (
          <div
            key={`${item.label}-${index}`}
            className="min-w-0 rounded-md border border-black/[0.06] px-2 py-1.5 dark:border-white/[0.07]"
          >
            <div className="flex items-center gap-1">
              {tone !== "neutral" ? (
                <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${TONE_DOT[tone]}`} />
              ) : null}
              <span className="truncate text-[9.5px] uppercase tracking-wide text-[#787774] dark:text-[#9B9A97]">
                {item.label}
              </span>
            </div>
            <div className={`mt-0.5 truncate text-[15px] font-semibold tabular-nums ${TONE_CLASS[tone]}`}>
              {item.value}
              {item.delta ? (
                <span className="ml-1 text-[9.5px] font-normal text-[#787774] dark:text-[#9B9A97]">{item.delta}</span>
              ) : null}
            </div>
            {item.subtext ? (
              <div className="mt-0.5 truncate text-[9.5px] text-[#787774] dark:text-[#9B9A97]">{item.subtext}</div>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}
