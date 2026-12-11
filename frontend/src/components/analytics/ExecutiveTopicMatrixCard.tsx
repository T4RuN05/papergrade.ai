"use client";

import React, { useMemo, useState } from "react";
import { Building2 } from "lucide-react";
import { FeatureCard, Skeleton } from "@/components/ui";
import { useExecutiveTopics } from "@/lib/queries";
import { TeacherRevisionDrawer, type TeacherDrawerTarget } from "./TeacherRevisionDrawer";

interface ExecutiveTopicMatrixCardProps {
  instituteId?: string;
  initialView?: "attention" | "mastered";
}

const MISTAKE_LABEL: Record<string, string> = {
  CONCEPT_GAP: "Concept Gap",
  EXECUTION_SLIP: "Silly Slip",
  UNATTEMPTED: "Skipped",
  PRESENTATION: "Presentation",
  MASTERED: "Mastered",
};

export const ExecutiveTopicMatrixCard = React.memo(function ExecutiveTopicMatrixCard({
  instituteId,
  initialView = "attention",
}: ExecutiveTopicMatrixCardProps) {
  const [viewMode, setViewMode] = useState<"attention" | "mastered">(initialView);
  const [subject, setSubject] = useState("");
  const [drawerTarget, setDrawerTarget] = useState<TeacherDrawerTarget | null>(null);

  const query = useExecutiveTopics(instituteId, subject || undefined, true);
  const data = query.data ?? null;
  const branches: Array<{ branch_id: string; branch_name: string }> = Array.isArray(data?.branches)
    ? data.branches
    : [];
  const subjects: string[] = Array.isArray(data?.available_subjects) ? data.available_subjects : [];
  const topics: any[] = useMemo(() => (Array.isArray(data?.topics) ? data.topics : []), [data]);
  const masteredTopics: any[] = useMemo(
    () => (Array.isArray(data?.mastered_topics) ? data.mastered_topics : []),
    [data]
  );
  const activeTopics = viewMode === "mastered" ? masteredTopics : topics;

  return (
    <>
      <FeatureCard className="p-4 space-y-3.5 overflow-x-clip">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div className="space-y-0.5">
            <div className="flex items-center gap-2 text-xs font-semibold text-ink">
              <Building2 className="h-4 w-4 text-primary shrink-0" />
              <span>
                {viewMode === "mastered"
                  ? "Cross-Branch Solid Mastery Matrix"
                  : "Cross-Branch Topic Attention Matrix"}
              </span>
            </div>
            <p className="text-[11px] text-ink-muted">
              {viewMode === "mastered"
                ? "Chapters mastered across branches (≥75% avg, <25% struggling). Tap any cell to view top performers."
                : "Distinguishes institute-wide syllabus gaps from branch-specific weaknesses. Tap any cell to view affected students."}
            </p>
          </div>

          <div className="grid grid-cols-2 sm:inline-flex w-full sm:w-auto rounded-lg border border-hairline bg-canvas-soft p-1 gap-1">
            <button
              type="button"
              onClick={() => setViewMode("attention")}
              className={`px-3 py-1 rounded-md text-[11px] font-medium text-center border transition-colors cursor-pointer ${
                viewMode === "attention"
                  ? "bg-surface text-ink border-hairline shadow-2xs"
                  : "text-ink-muted hover:text-ink border-transparent"
              }`}
            >
              Needs Attention ({topics.length})
            </button>
            <button
              type="button"
              onClick={() => setViewMode("mastered")}
              className={`px-3 py-1 rounded-md text-[11px] font-medium text-center border transition-colors cursor-pointer ${
                viewMode === "mastered"
                  ? "bg-surface text-ink border-hairline shadow-2xs"
                  : "text-ink-muted hover:text-ink border-transparent"
              }`}
            >
              Solid Mastery ({masteredTopics.length})
            </button>
          </div>
        </div>

        {subjects.length > 0 && (
          <div className="flex items-center gap-1.5 flex-wrap">
            <button
              type="button"
              onClick={() => setSubject("")}
              className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors cursor-pointer ${
                !subject
                  ? "bg-primary/10 text-primary border-primary/30"
                  : "bg-canvas-soft text-ink-muted border-hairline hover:text-ink"
              }`}
            >
              All Subjects
            </button>
            {subjects.map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => setSubject(s)}
                className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors cursor-pointer ${
                  subject === s
                    ? "bg-primary/10 text-primary border-primary/30"
                    : "bg-canvas-soft text-ink-muted border-hairline hover:text-ink"
                }`}
              >
                {s}
              </button>
            ))}
          </div>
        )}

        {query.isPending ? (
          <div className="space-y-2">
            {[1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-12 w-full rounded-lg" />
            ))}
          </div>
        ) : activeTopics.length === 0 ? (
          <p className="text-xs text-ink-muted py-6 text-center">
            {viewMode === "mastered"
              ? "No cross-branch chapters have reached solid mastery yet."
              : "No cross-branch topic data available yet."}
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-ink-muted border-b border-hairline">
                  <th className="py-2 pr-3">Chapter</th>
                  <th className="py-2 pr-3">Scope</th>
                  <th className="py-2 pr-3">{viewMode === "mastered" ? "Status" : "Dominant Mode"}</th>
                  {branches.map((b) => (
                    <th key={b.branch_id} className="py-2 px-2 text-center whitespace-nowrap">
                      {b.branch_name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {activeTopics.map((t, idx) => (
                  <tr
                    key={`${t.subject}-${t.chapter_name}-${idx}`}
                    className="border-b border-hairline last:border-0"
                  >
                    <td className="py-2.5 pr-3">
                      <button
                        type="button"
                        onClick={() =>
                          setDrawerTarget({
                            chapterName: t.chapter_name,
                            subject: t.subject,
                            mode: viewMode,
                          })
                        }
                        className="text-left hover:underline cursor-pointer"
                      >
                        <div className="font-medium text-ink">
                          {t.subject}: {t.chapter_name}
                        </div>
                        {(t.book_title || t.textbook_pages) && (
                          <div className="text-[10px] font-mono text-ink-muted">
                            {[t.book_title, t.textbook_pages].filter(Boolean).join(" · ")}
                          </div>
                        )}
                      </button>
                    </td>
                    <td className="py-2.5 pr-3 whitespace-nowrap">
                      <span
                        className={`text-[10px] font-medium px-1.5 py-0.5 rounded-full border ${
                          t.scope_signal === "INSTITUTE_WIDE"
                            ? "bg-rose-500/10 text-rose-600 border-rose-500/20"
                            : "bg-amber-500/10 text-amber-700 border-amber-500/20"
                        }`}
                      >
                        {t.scope_signal === "INSTITUTE_WIDE" ? "Institute-Wide" : "Branch-Specific"}
                      </span>
                    </td>
                    <td className="py-2.5 pr-3 text-ink-secondary whitespace-nowrap">
                      {MISTAKE_LABEL[t.dominant_mistake] || t.dominant_mistake}
                    </td>
                    {branches.map((b) => {
                      const cell = t.branch_cells?.[b.branch_id];
                      if (!cell) {
                        return (
                          <td key={b.branch_id} className="py-2.5 px-2 text-center text-ink-faint">
                            —
                          </td>
                        );
                      }
                      const tone =
                        cell.mastery_pct < 45
                          ? "bg-rose-500/10 text-rose-600"
                          : cell.mastery_pct < 70
                          ? "bg-amber-500/10 text-amber-700"
                          : "bg-emerald-500/10 text-emerald-700";
                      return (
                        <td key={b.branch_id} className="py-2 px-1.5 text-center">
                          <button
                            type="button"
                            onClick={() =>
                              setDrawerTarget({
                                chapterName: t.chapter_name,
                                subject: t.subject,
                                branchId: b.branch_id,
                                branchName: b.branch_name,
                                mode: viewMode,
                              })
                            }
                            className={`inline-block rounded-md px-2 py-1 font-mono tabular-nums text-[11px] font-medium hover:opacity-80 cursor-pointer ${tone}`}
                          >
                            {cell.mastery_pct}% ({cell.students_struggling}/{cell.students_tested})
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </FeatureCard>

      <TeacherRevisionDrawer target={drawerTarget} onClose={() => setDrawerTarget(null)} />
    </>
  );
});
