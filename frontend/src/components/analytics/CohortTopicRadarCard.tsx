"use client";

import React, { useMemo, useState } from "react";
import { BookOpen, ChevronRight, Users } from "lucide-react";
import { FeatureCard, Skeleton } from "@/components/ui";
import { useCohortTopics } from "@/lib/queries";
import { TeacherRevisionDrawer, type TeacherDrawerTarget } from "./TeacherRevisionDrawer";

interface CohortTopicRadarCardProps {
  branchId?: string;
}

const MISTAKE_FILTERS = [
  { id: "all", label: "All Modes" },
  { id: "concept_gaps", label: "Concept Gaps" },
  { id: "execution_slips", label: "Silly Slips" },
  { id: "unattempted", label: "Skipped" },
] as const;

function actionBadgeClass(action: string): string {
  if (action === "Re-teach Concept") {
    return "bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/20";
  }
  if (action === "Timed Numerical Drill") {
    return "bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/20";
  }
  return "bg-canvas-soft text-ink-muted border-hairline";
}

export const CohortTopicRadarCard = React.memo(function CohortTopicRadarCard({
  branchId,
}: CohortTopicRadarCardProps) {
  const [batchId, setBatchId] = useState("");
  const [subject, setSubject] = useState("");
  const [examId, setExamId] = useState("");
  const [mistakeType, setMistakeType] = useState("all");
  const [showAll, setShowAll] = useState(false);
  const [drawerTarget, setDrawerTarget] = useState<TeacherDrawerTarget | null>(null);

  const query = useCohortTopics({
    branchId,
    batchId: batchId || undefined,
    subject: subject || undefined,
    examId: examId || undefined,
    mistakeType,
    enabled: Boolean(branchId),
  });

  const data = query.data ?? null;
  const topics: any[] = useMemo(() => (Array.isArray(data?.topics) ? data.topics : []), [data]);
  const batches: Array<{ batch_id: string; name: string }> = Array.isArray(data?.available_batches)
    ? data.available_batches
    : [];
  const subjects: string[] = Array.isArray(data?.available_subjects) ? data.available_subjects : [];
  const exams: Array<{ exam_id: string; title: string }> = Array.isArray(data?.available_exams)
    ? data.available_exams
    : [];

  return (
    <>
      <FeatureCard className="p-4 space-y-3.5 overflow-hidden">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-2.5">
          <div className="space-y-0.5">
            <div className="flex items-center gap-2 text-xs font-semibold text-ink">
              <BookOpen className="h-4 w-4 text-primary shrink-0" />
              <span>Cohort Topic Attention Radar</span>
              {topics.length > 0 && (
                <span className="text-[10px] font-mono px-1.5 py-0.5 rounded-full bg-canvas-soft border border-hairline text-ink-muted">
                  {topics.length}
                </span>
              )}
            </div>
            <p className="text-[11px] text-ink-muted">
              Chapters & subtopics students are missing across published exams — click any row to inspect affected students.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {batches.length > 0 && (
              <select
                value={batchId}
                onChange={(e) => setBatchId(e.target.value)}
                aria-label="Filter by batch"
                className="h-8 rounded-md border border-hairline bg-canvas-soft px-2.5 text-[11px] text-ink focus:outline-none focus:ring-1 focus:ring-primary"
              >
                <option value="">All Batches</option>
                {batches.map((b) => (
                  <option key={b.batch_id} value={b.batch_id}>
                    {b.name}
                  </option>
                ))}
              </select>
            )}
            {exams.length > 0 && (
              <select
                value={examId}
                onChange={(e) => setExamId(e.target.value)}
                aria-label="Filter by exam"
                className="h-8 rounded-md border border-hairline bg-canvas-soft px-2.5 text-[11px] text-ink focus:outline-none focus:ring-1 focus:ring-primary max-w-[200px] truncate"
              >
                <option value="">All Published Exams</option>
                {exams.map((ex) => (
                  <option key={ex.exam_id} value={ex.exam_id}>
                    {ex.title}
                  </option>
                ))}
              </select>
            )}
          </div>
        </div>

        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          {subjects.length > 0 && (
            <div className="flex items-center gap-1.5 flex-wrap">
              <button
                type="button"
                onClick={() => setSubject("")}
                className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors ${
                  !subject
                    ? "bg-ink text-surface border-ink"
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
                  className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors ${
                    subject === s
                      ? "bg-ink text-surface border-ink"
                      : "bg-canvas-soft text-ink-muted border-hairline hover:text-ink"
                  }`}
                >
                  {s}
                </button>
              ))}
            </div>
          )}

          <div className="flex items-center gap-1 flex-wrap">
            {MISTAKE_FILTERS.map((mf) => (
              <button
                key={mf.id}
                type="button"
                onClick={() => setMistakeType(mf.id)}
                className={`px-2 py-1 rounded-md text-[10px] font-medium border transition-colors ${
                  mistakeType === mf.id
                    ? "bg-primary/10 text-primary border-primary/30"
                    : "bg-canvas-soft text-ink-muted border-hairline hover:text-ink"
                }`}
              >
                {mf.label}
              </button>
            ))}
          </div>
        </div>

        {query.isPending ? (
          <div className="space-y-2">
            {[1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-16 w-full rounded-lg" />
            ))}
          </div>
        ) : topics.length === 0 ? (
          <p className="text-xs text-ink-muted py-6 text-center">
            No tagged cohort topic gaps match the selected filters yet.
          </p>
        ) : (
          <div className="space-y-2">
            {(showAll ? topics : topics.slice(0, 8)).map((t, idx) => {
              const ms = t.mistake_split || {};
              return (
                <button
                  key={`${t.subject}-${t.chapter_name}-${t.subtopic}-${idx}`}
                  type="button"
                  onClick={() =>
                    setDrawerTarget({
                      chapterName: t.chapter_name,
                      subtopic: t.subtopic,
                      subject: t.subject,
                      branchId,
                      batchId: batchId || undefined,
                      examId: examId || undefined,
                    })
                  }
                  className="w-full text-left rounded-lg border border-hairline bg-canvas-soft/50 hover:bg-canvas-soft p-3 transition-colors space-y-2 cursor-pointer"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-surface border border-hairline text-ink">
                          {t.subject}
                        </span>
                        <span className="text-xs font-semibold text-ink truncate">
                          {t.chapter_name}
                        </span>
                        <span
                          className={`text-[10px] font-medium px-1.5 py-0.5 rounded-full border ${actionBadgeClass(
                            t.recommended_action
                          )}`}
                        >
                          {t.recommended_action}
                        </span>
                      </div>
                      <div className="flex flex-wrap items-center gap-2 text-[11px] text-ink-secondary">
                        {t.subtopic && t.subtopic !== t.chapter_name && (
                          <span className="truncate">{t.subtopic}</span>
                        )}
                        {(t.book_title || t.textbook_pages) && (
                          <span className="text-[10px] font-mono text-ink-muted">
                            {[t.book_title, t.textbook_pages].filter(Boolean).join(" · ")}
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="flex items-center gap-1.5 shrink-0">
                      <div className="text-right">
                        <div className="text-xs font-mono tabular-nums font-semibold text-ink flex items-center justify-end gap-1">
                          <Users className="h-3 w-3 text-amber-600" />
                          <span>
                            {t.students_struggling}/{t.students_tested} ({t.struggling_pct}%)
                          </span>
                        </div>
                        <div className="text-[10px] font-mono tabular-nums text-ink-muted">
                          {t.avg_mastery_pct}% avg mastery · −{t.total_marks_lost}m
                        </div>
                      </div>
                      <ChevronRight className="h-3.5 w-3.5 text-ink-muted" />
                    </div>
                  </div>

                  {/* Stacked Mistake-Mode Split Bar */}
                  <div className="space-y-1">
                    <div className="h-1.5 w-full rounded-full bg-surface overflow-hidden flex">
                      {ms.concept_pct > 0 && (
                        <div
                          className="h-full bg-rose-500"
                          style={{ width: `${ms.concept_pct}%` }}
                          title={`Concept Gaps: ${ms.concept_pct}%`}
                        />
                      )}
                      {ms.execution_pct > 0 && (
                        <div
                          className="h-full bg-amber-500"
                          style={{ width: `${ms.execution_pct}%` }}
                          title={`Silly Slips: ${ms.execution_pct}%`}
                        />
                      )}
                      {ms.unattempted_pct > 0 && (
                        <div
                          className="h-full bg-slate-400"
                          style={{ width: `${ms.unattempted_pct}%` }}
                          title={`Skipped: ${ms.unattempted_pct}%`}
                        />
                      )}
                    </div>
                    <div className="flex items-center gap-3 text-[10px] text-ink-muted flex-wrap">
                      <span>Concept {ms.concept_pct ?? 0}%</span>
                      <span>Silly Slips {ms.execution_pct ?? 0}%</span>
                      <span>Skipped {ms.unattempted_pct ?? 0}%</span>
                    </div>
                  </div>
                </button>
              );
            })}
            {topics.length > 8 && (
              <button
                type="button"
                onClick={() => setShowAll((prev) => !prev)}
                className="w-full py-2 text-[11px] font-medium text-primary hover:underline cursor-pointer"
              >
                {showAll ? "Show top 8 attention topics" : `Show all ${topics.length} topics`}
              </button>
            )}
          </div>
        )}
      </FeatureCard>

      <TeacherRevisionDrawer target={drawerTarget} onClose={() => setDrawerTarget(null)} />
    </>
  );
});
