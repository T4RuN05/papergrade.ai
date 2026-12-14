"use client";

import React from "react";
import { Sparkles, BookOpen, BarChart3, HelpCircle, RotateCw } from "lucide-react";

export type SuggestedChip = {
  id: string;
  label: string;
  prompt: string;
  bucket: "activity" | "topic" | "visual" | "policy" | string;
  mode: "send" | "prefill";
  priority?: number;
};

interface SuggestedPromptChipsProps {
  chips: SuggestedChip[];
  loading?: boolean;
  onSelect: (chip: SuggestedChip) => void;
  onRefresh: () => void;
}

function BucketIcon({ bucket }: { bucket: string }) {
  if (bucket === "topic") return <BookOpen className="h-3 w-3 text-primary shrink-0" />;
  if (bucket === "visual") return <BarChart3 className="h-3 w-3 text-emerald-500 shrink-0" />;
  if (bucket === "policy") return <HelpCircle className="h-3 w-3 text-ink-muted shrink-0" />;
  return <Sparkles className="h-3 w-3 text-amber-500 shrink-0" />;
}

export function SuggestedPromptChips({
  chips,
  loading = false,
  onSelect,
  onRefresh,
}: SuggestedPromptChipsProps) {
  if (!loading && chips.length === 0) return null;

  return (
    <div className="pt-1 space-y-2">
      <div className="flex items-center justify-between">
        <span className="text-[10px] font-medium uppercase tracking-wider text-ink-muted">
          Try asking
        </span>
        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          title="Show different suggestions"
          className="inline-flex items-center gap-1 text-[10px] font-medium text-ink-muted hover:text-ink disabled:opacity-40 cursor-pointer"
        >
          <RotateCw className={`h-2.5 w-2.5 ${loading ? "animate-spin" : ""}`} />
          <span>New ideas</span>
        </button>
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        {loading && chips.length === 0 ? (
          <>
            {[0, 1, 2].map((i) => (
              <div
                key={i}
                className="h-8 w-32 rounded-xl border border-hairline bg-canvas-soft/80 animate-pulse"
              />
            ))}
          </>
        ) : (
          chips.map((chip) => (
            <button
              key={chip.id}
              type="button"
              onClick={() => onSelect(chip)}
              title={chip.prompt}
              className="inline-flex items-center gap-1.5 min-h-[34px] px-3 py-1.5 rounded-xl border border-hairline bg-canvas-soft/70 hover:bg-canvas-soft hover:border-primary/40 text-xs font-medium text-ink transition-colors cursor-pointer text-left"
            >
              <BucketIcon bucket={chip.bucket} />
              <span>{chip.label}</span>
            </button>
          ))
        )}
      </div>
    </div>
  );
}
