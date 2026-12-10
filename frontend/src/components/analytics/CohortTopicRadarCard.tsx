"use client";

import React, { useEffect, useMemo, useState } from "react";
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
  const [barReady, setBarReady] = useState(false);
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

  useEffect(() => {
    setBarReady(false);
    if (query.isPending || topics.length === 0) return;
    let raf2: number | null = null;
    const raf1 = requestAnimationFrame(() => {
      raf2 = requestAnimationFrame(() => setBarReady(true));
    });
    return () => {
      cancelAnimationFrame(raf1);
      if (raf2 !== null) cancelAnimationFrame(raf2);
    };
  }, [query.isPending, topics.length, batchId, subject, examId, mistakeType, showAll]);

  return (
    <>
      <FeatureCard className="p-3.5 sm:p-4 space-y-3.5 overflow-hidden">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-2.5">
          <div className="space-y-0.5 min-w-0">
            <div className="flex items-center gap-2 text-xs font-semibold text-ink">
              <BookOpen className="h-4 w-4 text-primary shrink-0" />
              <span>Cohort Topic Attention Radar</span>
              {topics.length > 0 && (
                <span className="text-[10px] font-mono px-1.5 py-0.5 rounded-full bg-canvas-soft border border-hairline text-ink-muted shrink-0">
                  {topics.length}
                </span>
              )}
            </div>
            <p className="text-[11px] text-ink-muted leading-relaxed">
              Chapters & subtopics students are missing — tap any topic to inspect affected students & feedback.
            </p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:flex lg:flex-wrap items-center gap-2">
            {batches.length > 0 && (
              <select
                value={batchId}
                onChange={(e) => setBatchId(e.target.value)}
                aria-label="Filter by batch"
                className="h-8 w-full lg:w-auto rounded-md border border-hairline bg-canvas-soft px-2.5 text-[11px] text-ink focus:outline-none focus:ring-1 focus:ring-primary"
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
                className="h-8 w-full lg:w-auto rounded-md border border-hairline bg-canvas-soft px-2.5 text-[11px] text-ink focus:outline-none focus:ring-1 focus:ring-primary lg:max-w-[220px] truncate"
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
                className={`px-2.5 py-1 rounded-full text-[11px] font-medium border whitespace-nowrap transition-colors cursor-pointer ${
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
                  className={`px-2.5 py-1 rounded-full text-[11px] font-medium border whitespace-nowrap transition-colors cursor-pointer ${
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
                className={`px-2 py-1 rounded-md text-[10px] font-medium border whitespace-nowrap transition-colors cursor-pointer ${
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
              <Skeleton key={i} className="h-24 w-full rounded-lg" />
            ))}
          </div>
        ) : topics.length === 0 ? (
          <p className="text-xs text-ink-muted py-6 text-center">
            No tagged cohort topic gaps match the selected filters yet.
          </p>
        ) : (
          <div className="space-y-2.5">
            {(showAll ? topics : topics.slice(0, 8)).map((t, idx) => {
              const ms = t.mistake_split || {};
              const conceptPct = Number(ms.concept_pct ?? 0);
              const execPct = Number(ms.execution_pct ?? 0);
              const unattPct = Number(ms.unattempted_pct ?? 0);
              const presPct = Number(ms.presentation_pct ?? 0);
              const delayMs = Math.min(idx, 7) * 45;
              const textbookRef = [t.book_title, t.textbook_pages].filter(Boolean).join(" · ");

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
                  className="w-full text-left rounded-lg border border-hairline bg-canvas-soft/50 hover:bg-canvas-soft p-3 sm:p-3.5 transition-colors space-y-2 cursor-pointer"
                >
                  {/* Row 1: Subject badge + non-wrapping Recommended Action pill */}
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <span className="inline-flex items-center text-[10px] font-semibold px-2 py-0.5 rounded bg-surface border border-hairline text-ink whitespace-nowrap">
                      {t.subject}
                    </span>
                    <span
                      className={`inline-flex items-center text-[10px] font-medium px-2 py-0.5 rounded-full border whitespace-nowrap ${actionBadgeClass(
                        t.recommended_action
                      )}`}
                    >
                      {t.recommended_action}
                    </span>
                  </div>

                  {/* Row 2: Full-width readable Chapter & Subtopic */}
                  <div className="space-y-0.5 min-w-0">
                    <div className="text-[13px] sm:text-sm font-semibold text-ink leading-snug line-clamp-2">
                      {t.chapter_name}
                    </div>
                    {t.subtopic && t.subtopic !== t.chapter_name && (
                      <div className="text-xs text-ink-secondary leading-snug line-clamp-2">
                        {t.subtopic}
                      </div>
                    )}
                    {textbookRef && (
                      <div className="text-[11px] font-mono text-ink-muted truncate">
                        {textbookRef}
                      </div>
                    )}
                  </div>

                  {/* Row 3: Struggling stats + avg mastery cleanly laid out */}
                  <div className="flex items-center justify-between gap-2 pt-0.5 text-[11px]">
                    <span className="inline-flex items-center gap-1 font-mono tabular-nums font-semibold text-ink whitespace-nowrap">
                      <Users className="h-3.5 w-3.5 text-amber-600 shrink-0" />
                      <span>
                        {t.students_struggling}/{t.students_tested} struggled ({t.struggling_pct}%)
                      </span>
                    </span>
                    <span className="inline-flex items-center gap-1 font-mono tabular-nums text-ink-muted whitespace-nowrap shrink-0">
                      <span>
                        {t.avg_mastery_pct}% avg · −{t.total_marks_lost}m
                      </span>
                      <ChevronRight className="h-3.5 w-3.5 text-ink-muted" />
                    </span>
                  </div>

                  {/* Row 4: Animated 4-segment stacked mistake-mode bar */}
                  <div className="space-y-1.5">
                    <div className="h-1.5 w-full rounded-full bg-surface overflow-hidden flex">
                      {conceptPct > 0 && (
                        <div
                          className="h-full bg-rose-500 transition-[width] duration-700 ease-out"
                          style={{
                            width: barReady ? `${conceptPct}%` : "0%",
                            transitionDelay: `${delayMs}ms`,
                          }}
                          title={`Concept Gaps: ${conceptPct}%`}
                        />
                      )}
                      {execPct > 0 && (
                        <div
                          className="h-full bg-amber-500 transition-[width] duration-700 ease-out"
                          style={{
                            width: barReady ? `${execPct}%` : "0%",
                            transitionDelay: `${delayMs + 40}ms`,
                          }}
                          title={`Silly Slips: ${execPct}%`}
                        />
                      )}
                      {unattPct > 0 && (
                        <div
                          className="h-full bg-slate-400 transition-[width] duration-700 ease-out"
                          style={{
                            width: barReady ? `${unattPct}%` : "0%",
                            transitionDelay: `${delayMs + 80}ms`,
                          }}
                          title={`Skipped: ${unattPct}%`}
                        />
                      )}
                      {presPct > 0 && (
                        <div
                          className="h-full bg-violet-500 transition-[width] duration-700 ease-out"
                          style={{
                            width: barReady ? `${presPct}%` : "0%",
                            transitionDelay: `${delayMs + 120}ms`,
                          }}
                          title={`Presentation: ${presPct}%`}
                        />
                      )}
                    </div>
                    <div className="flex items-center gap-x-3 gap-y-1 text-[10px] text-ink-muted flex-wrap">
                      <span className="inline-flex items-center gap-1 whitespace-nowrap">
                        <span className="h-1.5 w-1.5 rounded-full bg-rose-500" />
                        Concept {conceptPct}%
                      </span>
                      <span className="inline-flex items-center gap-1 whitespace-nowrap">
                        <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
                        Silly Slips {execPct}%
                      </span>
                      <span className="inline-flex items-center gap-1 whitespace-nowrap">
                        <span className="h-1.5 w-1.5 rounded-full bg-slate-400" />
                        Skipped {unattPct}%
                      </span>
                      {presPct > 0 && (
                        <span className="inline-flex items-center gap-1 whitespace-nowrap">
                          <span className="h-1.5 w-1.5 rounded-full bg-violet-500" />
                          Presentation {presPct}%
                        </span>
                      )}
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
