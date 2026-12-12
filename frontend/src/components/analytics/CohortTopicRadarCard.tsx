"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { BookOpen, ChevronDown, ChevronRight, Sliders, Users } from "lucide-react";
import { AppleSelect, FeatureCard, Skeleton } from "@/components/ui";
import { useCohortTopics } from "@/lib/queries";
import { TeacherRevisionDrawer, type TeacherDrawerTarget } from "./TeacherRevisionDrawer";

interface CohortTopicRadarCardProps {
  branchId?: string;
  initialView?: "attention" | "mastered";
}

const MISTAKE_FILTERS = [
  { id: "all", label: "All Modes" },
  { id: "concept_gaps", label: "Concept Gaps" },
  { id: "execution_slips", label: "Silly Slips" },
  { id: "unattempted", label: "Skipped" },
] as const;

function actionBadgeClass(action: string): string {
  if (action === "Cohort Mastered" || action === "Strong Grasp") {
    return "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/20";
  }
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
  initialView = "attention",
}: CohortTopicRadarCardProps) {
  const [viewMode, setViewMode] = useState<"attention" | "mastered">(initialView);
  const [batchId, setBatchId] = useState("");
  const [subject, setSubject] = useState("");
  const [examId, setExamId] = useState("");
  const [mistakeType, setMistakeType] = useState("all");
  const [showAll, setShowAll] = useState(false);
  const [barReady, setBarReady] = useState(false);
  const [drawerTarget, setDrawerTarget] = useState<TeacherDrawerTarget | null>(null);
  const [isScrolledPastFilters, setIsScrolledPastFilters] = useState(false);
  const [overlayOpen, setOverlayOpen] = useState(false);
  const inlineFiltersRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = inlineFiltersRef.current;
    if (!el || typeof IntersectionObserver === "undefined") return;
    const obs = new IntersectionObserver(
      ([entry]) => {
        const past = !entry.isIntersecting;
        setIsScrolledPastFilters(past);
        if (!past) setOverlayOpen(false);
      },
      { rootMargin: "-104px 0px 0px 0px", threshold: 0 }
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, []);

  const hasActiveFilters = Boolean(
    batchId || examId || subject || (viewMode === "attention" && mistakeType !== "all")
  );

  useEffect(() => {
    setViewMode(initialView);
    setShowAll(false);
  }, [initialView]);

  const handleBatchChange = (nextBatchId: string) => {
    setBatchId(nextBatchId);
    setSubject("");
    setExamId("");
  };

  const handleSubjectChange = (nextSubject: string) => {
    setSubject(nextSubject);
    setExamId("");
  };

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
  const masteredTopics: any[] = useMemo(
    () => (Array.isArray(data?.mastered_topics) ? data.mastered_topics : []),
    [data]
  );
  const activeList = viewMode === "mastered" ? masteredTopics : topics;
  const batches: Array<{ batch_id: string; name: string }> = Array.isArray(data?.available_batches)
    ? data.available_batches
    : [];
  const subjects: string[] = Array.isArray(data?.available_subjects) ? data.available_subjects : [];
  const exams: Array<{ exam_id: string; title: string; subject?: string }> = Array.isArray(data?.available_exams)
    ? data.available_exams
    : [];

  const batchOptions = useMemo(
    () => [
      { value: "", label: "All Batches" },
      ...batches.map((b) => ({ value: b.batch_id, label: b.name })),
    ],
    [batches]
  );

  const examOptions = useMemo(
    () => [
      { value: "", label: "All Published Exams" },
      ...exams.map((ex) => ({
        value: ex.exam_id,
        label: ex.title,
        sublabel: ex.subject || undefined,
      })),
    ],
    [exams]
  );

  useEffect(() => {
    setBarReady(false);
    if (query.isPending || activeList.length === 0) return;
    let raf2: number | null = null;
    const raf1 = requestAnimationFrame(() => {
      raf2 = requestAnimationFrame(() => setBarReady(true));
    });
    return () => {
      cancelAnimationFrame(raf1);
      if (raf2 !== null) cancelAnimationFrame(raf2);
    };
  }, [query.isPending, activeList.length, viewMode, batchId, subject, examId, mistakeType, showAll]);

  const renderFilterControls = () => (
    <div className="space-y-2.5">
      <p className="text-[11px] text-ink-muted leading-relaxed">
        {viewMode === "mastered"
          ? "Chapters where the cohort averages ≥75% mastery (<25% struggling) — tap any topic to view top performers."
          : "Chapters & subtopics students are missing — tap any topic to inspect affected students & feedback."}
      </p>

      {(batches.length > 0 || exams.length > 0 || Boolean(examId)) && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:flex lg:flex-wrap items-center gap-2">
          {batches.length > 0 && (
            <AppleSelect
              size="sm"
              value={batchId}
              onChange={handleBatchChange}
              options={batchOptions}
              aria-label="Filter by batch"
              className="w-full lg:w-auto lg:min-w-[140px]"
            />
          )}
          {(exams.length > 0 || Boolean(examId)) && (
            <AppleSelect
              size="sm"
              value={examId}
              onChange={setExamId}
              options={examOptions}
              aria-label="Filter by exam"
              className="w-full lg:w-auto lg:min-w-[190px] lg:max-w-[240px]"
            />
          )}
        </div>
      )}

      <div className="grid grid-cols-2 sm:inline-flex w-full sm:w-auto rounded-lg border border-hairline bg-canvas-soft p-1 gap-1">
        <button
          type="button"
          onClick={() => {
            setViewMode("attention");
            setShowAll(false);
          }}
          className={`px-3 py-1.5 rounded-md text-xs font-medium text-center border transition-colors cursor-pointer ${
            viewMode === "attention"
              ? "bg-surface text-ink border-hairline shadow-2xs"
              : "text-ink-muted hover:text-ink border-transparent"
          }`}
        >
          Needs Attention ({topics.length})
        </button>
        <button
          type="button"
          onClick={() => {
            setViewMode("mastered");
            setShowAll(false);
          }}
          className={`px-3 py-1.5 rounded-md text-xs font-medium text-center border transition-colors cursor-pointer ${
            viewMode === "mastered"
              ? "bg-surface text-ink border-hairline shadow-2xs"
              : "text-ink-muted hover:text-ink border-transparent"
          }`}
        >
          Solid Mastery ({masteredTopics.length})
        </button>
      </div>

      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        {subjects.length > 0 && (
          <div className="flex items-center gap-1.5 flex-wrap">
            <button
              type="button"
              onClick={() => handleSubjectChange("")}
              className={`px-2.5 py-1 rounded-full text-[11px] font-medium border whitespace-nowrap transition-colors cursor-pointer ${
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
                onClick={() => handleSubjectChange(s)}
                className={`px-2.5 py-1 rounded-full text-[11px] font-medium border whitespace-nowrap transition-colors cursor-pointer ${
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

        {viewMode === "attention" && (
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
        )}
      </div>
    </div>
  );

  return (
    <>
      <FeatureCard className="p-3.5 sm:p-4 space-y-3.5 overflow-x-clip">
        <div
          data-liquid-glass-backdrop
          className="sticky top-14 z-20 -mx-3.5 sm:-mx-4 -mt-3.5 sm:-mt-4 px-3.5 sm:px-4 py-2.5 bg-white/75 dark:bg-[#202020]/75 backdrop-blur-sm border-b border-hairline shadow-[0_1px_8px_rgba(0,0,0,0.04)]"
          style={{
            backgroundColor: "color-mix(in srgb, var(--surface) 74%, transparent)",
            WebkitBackdropFilter: "blur(8px)",
            backdropFilter: "blur(8px)",
          }}
        >
          <div className="flex items-center justify-between gap-2 min-h-[28px]">
            <div className="flex items-center gap-2 text-xs font-semibold text-ink min-w-0">
              <BookOpen className="h-4 w-4 text-primary shrink-0" />
              <span className="truncate">
                {viewMode === "mastered"
                  ? "Cohort Solid Mastery Topics"
                  : "Cohort Topic Attention Radar"}
              </span>
              {activeList.length > 0 && (
                <span className="text-[10px] font-mono px-1.5 py-0.5 rounded-full bg-canvas-soft border border-hairline text-ink-muted shrink-0">
                  {activeList.length}
                </span>
              )}
            </div>

            <button
              type="button"
              onClick={() => setOverlayOpen((prev) => !prev)}
              className={`notion-btn-utility px-2.5 py-1 text-xs shrink-0 select-none transition-[opacity,transform] duration-200 ${
                isScrolledPastFilters
                  ? "opacity-100 scale-100"
                  : "opacity-0 scale-95 pointer-events-none"
              } ${overlayOpen || hasActiveFilters ? "border-primary text-primary" : ""}`}
              title={overlayOpen ? "Close filters" : "Open filters"}
              aria-expanded={overlayOpen}
              tabIndex={isScrolledPastFilters ? 0 : -1}
            >
              <Sliders className="h-3.5 w-3.5" />
              <span>Filters</span>
              {hasActiveFilters && <span className="h-1.5 w-1.5 rounded-full bg-primary shrink-0" />}
              <ChevronDown
                className={`h-3 w-3 transition-transform duration-200 ${
                  overlayOpen ? "rotate-180" : ""
                }`}
              />
            </button>
          </div>

          <div
            data-liquid-glass-backdrop
            className={`absolute left-0 right-0 top-full z-30 px-3.5 sm:px-4 py-3 border-b border-hairline shadow-lg bg-white/90 dark:bg-[#202020]/90 backdrop-blur-md transition-[opacity,transform] duration-200 ease-out ${
              isScrolledPastFilters && overlayOpen
                ? "opacity-100 translate-y-0"
                : "opacity-0 -translate-y-1.5 pointer-events-none"
            }`}
            style={{
              backgroundColor: "color-mix(in srgb, var(--surface) 92%, transparent)",
              WebkitBackdropFilter: "blur(10px)",
              backdropFilter: "blur(10px)",
            }}
          >
            {renderFilterControls()}
            <div className="mt-2.5 pt-2 border-t border-hairline flex justify-end">
              <button
                type="button"
                onClick={() => setOverlayOpen(false)}
                className="notion-btn-utility px-3 py-1 text-xs"
              >
                Done
              </button>
            </div>
          </div>
        </div>

        <div ref={inlineFiltersRef} className="pt-0.5 pb-1">
          {renderFilterControls()}
        </div>

        {query.isPending ? (
          <div className="space-y-2">
            {[1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-24 w-full rounded-lg" />
            ))}
          </div>
        ) : activeList.length === 0 ? (
          <p className="text-xs text-ink-muted py-6 text-center">
            {viewMode === "mastered"
              ? "No cohort topics have crossed ≥75% average mastery for the current filter yet."
              : "No tagged cohort topic gaps match the selected filters yet."}
          </p>
        ) : (
          <div className="space-y-2.5">
            {(showAll ? activeList : activeList.slice(0, 8)).map((t, idx) => {
              const isMasteredCard = viewMode === "mastered";
              const ms = t.mistake_split || {};
              const conceptPct = Number(ms.concept_pct ?? 0);
              const execPct = Number(ms.execution_pct ?? 0);
              const unattPct = Number(ms.unattempted_pct ?? 0);
              const presPct = Number(ms.presentation_pct ?? 0);
              const delayMs = Math.min(idx, 7) * 45;
              const textbookRef = [t.book_title, t.textbook_pages].filter(Boolean).join(" · ");
              const badgeText = isMasteredCard
                ? t.mastery_tag === "COHORT_MASTERED"
                  ? "Cohort Mastered"
                  : "Strong Grasp"
                : t.recommended_action;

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
                      mode: viewMode,
                    })
                  }
                  className="w-full text-left rounded-lg border border-hairline bg-canvas-soft/50 hover:bg-canvas-soft p-4 transition-colors space-y-2.5 overflow-hidden cursor-pointer"
                >
                  {/* Row 1: Subject badge + non-wrapping Status/Action pill */}
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <span className="inline-flex items-center text-[10px] font-semibold px-2 py-0.5 rounded bg-surface border border-hairline text-ink whitespace-nowrap">
                      {t.subject}
                    </span>
                    <span
                      className={`inline-flex items-center text-[10px] font-medium px-2 py-0.5 rounded-full border whitespace-nowrap ${actionBadgeClass(
                        badgeText
                      )}`}
                    >
                      {badgeText}
                    </span>
                  </div>

                  {/* Row 2: Full-width readable Chapter & Subtopic */}
                  <div className="space-y-1 min-w-0">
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

                  {/* Row 3: Two-tier responsive stats strip (never leaks right on narrow screens) */}
                  <div className="space-y-1 pt-0.5">
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <span className="inline-flex items-center gap-1.5 font-mono tabular-nums font-semibold text-ink">
                        <Users
                          className={`h-3.5 w-3.5 shrink-0 ${
                            isMasteredCard ? "text-emerald-600" : "text-amber-600"
                          }`}
                        />
                        <span>
                          {isMasteredCard
                            ? `${t.students_mastered ?? 0}/${t.students_tested} mastered (${t.mastered_pct ?? 0}%)`
                            : `${t.students_struggling}/${t.students_tested} struggled (${t.struggling_pct}%)`}
                        </span>
                      </span>
                      <ChevronRight className="h-4 w-4 text-ink-muted shrink-0" />
                    </div>
                    <div className="flex items-center flex-wrap gap-x-2.5 gap-y-0.5 text-[11px] font-mono tabular-nums text-ink-muted">
                      <span>{t.avg_mastery_pct}% avg mastery</span>
                      {!isMasteredCard && (
                        <>
                          <span>·</span>
                          <span>−{t.total_marks_lost}m lost</span>
                        </>
                      )}
                    </div>
                  </div>

                  {/* Row 4: Emerald mastery bar OR animated 4-segment mistake-mode bar */}
                  {isMasteredCard ? (
                    <div className="h-1.5 w-full rounded-full bg-surface overflow-hidden">
                      <div
                        className="h-full rounded-full bg-emerald-500 transition-[width] duration-700 ease-out"
                        style={{
                          width: barReady ? `${Math.max(5, Math.min(100, t.avg_mastery_pct))}%` : "0%",
                          transitionDelay: `${delayMs}ms`,
                        }}
                      />
                    </div>
                  ) : (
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
                  )}
                </button>
              );
            })}
            {activeList.length > 8 && (
              <button
                type="button"
                onClick={() => setShowAll((prev) => !prev)}
                className="w-full py-2 text-[11px] font-medium text-primary hover:underline cursor-pointer"
              >
                {showAll ? "Show top 8 topics" : `Show all ${activeList.length} topics`}
              </button>
            )}
          </div>
        )}
      </FeatureCard>

      <TeacherRevisionDrawer target={drawerTarget} onClose={() => setDrawerTarget(null)} />
    </>
  );
});
