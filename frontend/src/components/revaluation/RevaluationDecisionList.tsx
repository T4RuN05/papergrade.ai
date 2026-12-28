"use client";

import React, { useMemo, useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import { MathText } from "@/components/ui";

export interface RevaluationDecisionItem {
  id?: string;
  question_id: string;
  decision: string;
  revised_marks?: number | null;
  reviewer_notes?: string | null;
  resolved_at?: string | null;
}

const GENERIC_UPHELD_NOTES = new Set([
  "",
  "no change — original evaluation upheld.",
  "no change - original evaluation upheld.",
]);

function isGenericUpheldNote(note?: string | null): boolean {
  const normalized = (note || "").trim().toLowerCase();
  return GENERIC_UPHELD_NOTES.has(normalized);
}

export function formatCompactQuestionList(qids: string[]): string {
  if (!qids || qids.length === 0) return "Entire Paper";
  if (qids.length <= 6) return `Question ${qids.join(", ")}`;
  return `Questions ${qids.slice(0, 5).join(", ")} + ${qids.length - 5} more`;
}

function DecisionRow({
  d,
  formatDate,
}: {
  d: RevaluationDecisionItem;
  formatDate: (v?: string | null) => string;
}) {
  return (
    <div className="rounded-xs border border-hairline bg-surface p-2.5 space-y-1">
      <div className="flex items-center justify-between gap-2 font-medium text-ink">
        <span className="flex items-center gap-1.5">
          <span
            className={`w-1.5 h-1.5 rounded-full shrink-0 ${
              d.decision === "MARKS_REVISED" ? "bg-emerald-500" : "bg-ink-faint"
            }`}
          />
          <span>Question {d.question_id}</span>
          <span className="text-[11px] font-normal text-ink-muted">
            {d.decision === "MARKS_REVISED" ? "Marks Revised" : "Marks Upheld"}
          </span>
        </span>
        {d.revised_marks != null && (
          <span className="font-mono text-[11px] text-ink-secondary">
            {Number(d.revised_marks).toFixed(1)}m
          </span>
        )}
      </div>
      {d.reviewer_notes && (
        <div className="text-ink-secondary leading-relaxed overflow-x-auto">
          <MathText text={d.reviewer_notes} rich />
        </div>
      )}
      {d.resolved_at && (
        <p className="text-[11px] text-ink-muted">{formatDate(d.resolved_at)}</p>
      )}
    </div>
  );
}

export function RevaluationDecisionList({
  decisions,
  resolvedQuestions,
  totalQuestions,
  formatDate,
}: {
  decisions: RevaluationDecisionItem[];
  resolvedQuestions: number;
  totalQuestions: number;
  formatDate: (v?: string | null) => string;
}) {
  const [showGenericUpheld, setShowGenericUpheld] = useState(false);

  const { revised, upheldWithCustomNote, upheldGeneric } = useMemo(() => {
    const rev: RevaluationDecisionItem[] = [];
    const customUpheld: RevaluationDecisionItem[] = [];
    const genericUpheld: RevaluationDecisionItem[] = [];

    for (const d of decisions) {
      if (d.decision === "MARKS_REVISED") {
        rev.push(d);
      } else if (!isGenericUpheldNote(d.reviewer_notes)) {
        customUpheld.push(d);
      } else {
        genericUpheld.push(d);
      }
    }

    return {
      revised: rev,
      upheldWithCustomNote: customUpheld,
      upheldGeneric: genericUpheld,
    };
  }, [decisions]);

  const shouldCollapseGeneric = upheldGeneric.length > 3;

  return (
    <div className="p-3.5 rounded-md border border-hairline bg-canvas-soft text-xs space-y-2">
      <div className="flex items-center justify-between font-semibold text-ink">
        <span className="flex items-center gap-1.5">
          <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 shrink-0" />
          <span>Faculty Review Decisions</span>
        </span>
        <span className="text-[11px] font-normal text-ink-muted">
          {resolvedQuestions} of {totalQuestions} questions
        </span>
      </div>

      <div className="space-y-2">
        {revised.map((d) => (
          <DecisionRow key={d.id || d.question_id} d={d} formatDate={formatDate} />
        ))}

        {upheldWithCustomNote.map((d) => (
          <DecisionRow key={d.id || d.question_id} d={d} formatDate={formatDate} />
        ))}

        {!shouldCollapseGeneric &&
          upheldGeneric.map((d) => (
            <DecisionRow key={d.id || d.question_id} d={d} formatDate={formatDate} />
          ))}

        {shouldCollapseGeneric && (
          <div className="space-y-2">
            <button
              type="button"
              onClick={() => setShowGenericUpheld((prev) => !prev)}
              className="w-full flex items-center justify-between gap-2 px-3 py-2 rounded-xs border border-hairline bg-surface text-xs font-medium text-ink-secondary hover:text-ink hover:bg-canvas-soft transition-colors cursor-pointer"
            >
              <span>
                {showGenericUpheld
                  ? `Hide ${upheldGeneric.length} upheld questions`
                  : `Show ${upheldGeneric.length} upheld questions (no change)`}
              </span>
              {showGenericUpheld ? (
                <ChevronUp className="h-3.5 w-3.5 shrink-0" />
              ) : (
                <ChevronDown className="h-3.5 w-3.5 shrink-0" />
              )}
            </button>

            {showGenericUpheld && (
              <div className="space-y-2">
                {upheldGeneric.map((d) => (
                  <DecisionRow key={d.id || d.question_id} d={d} formatDate={formatDate} />
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
