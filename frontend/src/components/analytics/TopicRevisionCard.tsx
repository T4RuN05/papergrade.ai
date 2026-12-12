"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import { ArrowUpRight, BookOpen, ChevronDown, ChevronRight, Sliders, Sparkles, X } from "lucide-react";
import { AppleSelect, FeatureCard, MathText, Skeleton } from "@/components/ui";
import { useParentTopics, useStudentTopics } from "@/lib/queries";
import { useSlideDrawer } from "@/hooks/useSlideDrawer";
import { useDrawerDrag } from "@/hooks/useDrawerDrag";

interface TopicMissedItem {
  submission_id?: string | null;
  answer_id?: string | null;
  exam_id: string;
  exam_title: string;
  question_id: string;
  question_label: string;
  page_number?: number | null;
  awarded_marks: number;
  max_marks: number;
  lost_marks: number;
  mistake_type: string;
  rationale: string;
}

export interface StudentTopicRow {
  subject: string;
  chapter_name: string;
  subtopic: string;
  book_title?: string | null;
  textbook_pages?: string | null;
  max_marks_tested: number;
  awarded_marks: number;
  marks_lost: number;
  mastery_pct: number;
  questions_count: number;
  missed_questions_count: number;
  dominant_mistake: string;
  priority_tag: string;
  items: TopicMissedItem[];
}

interface TopicRevisionCardProps {
  mode: "student" | "parent";
  studentId?: string;
  initialView?: "attention" | "mastered";
}

const MISTAKE_LABEL: Record<string, string> = {
  CONCEPT_GAP: "Concept Gap",
  EXECUTION_SLIP: "Silly Slip",
  UNATTEMPTED: "Skipped",
  PRESENTATION: "Presentation",
  MASTERED: "Mastered",
};

function priorityBadge(tag: string, mistake: string, mode: "student" | "parent") {
  if (tag === "FULL_MASTERY") {
    return {
      text: "Full Mastery",
      cls: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/20",
    };
  }
  if (tag === "SOLID_GRASP") {
    return {
      text: "Solid Grasp",
      cls: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/20",
    };
  }
  if (tag === "REVISE_FIRST") {
    return {
      text: mode === "parent" ? "Needs Concept Revision" : "Revise Concept First",
      cls: "bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/20",
    };
  }
  if (tag === "QUICK_WIN") {
    return {
      text: mode === "parent" ? "Careless / Calculation Slip" : "Quick Win · Silly Slip",
      cls: "bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/20",
    };
  }
  return {
    text: MISTAKE_LABEL[mistake] || "Review",
    cls: "bg-canvas-soft text-ink-muted border-hairline",
  };
}

export const TopicRevisionCard = React.memo(function TopicRevisionCard({
  mode,
  studentId,
  initialView = "attention",
}: TopicRevisionCardProps) {
  const [viewMode, setViewMode] = useState<"attention" | "mastered">(initialView);
  const [selectedExamId, setSelectedExamId] = useState<string>("");
  const [selectedSubject, setSelectedSubject] = useState<string>("");
  const [showAll, setShowAll] = useState(false);
  const [barReady, setBarReady] = useState(false);
  const [activeTopic, setActiveTopic] = useState<StudentTopicRow | null>(null);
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

  const hasActiveFilters = Boolean(selectedExamId || selectedSubject);

  useEffect(() => {
    setViewMode(initialView);
    setShowAll(false);
  }, [initialView]);

  const studentQuery = useStudentTopics(
    selectedExamId || undefined,
    selectedSubject || undefined,
    mode === "student"
  );
  const parentQuery = useParentTopics(
    studentId,
    selectedExamId || undefined,
    selectedSubject || undefined,
    mode === "parent"
  );

  const query = mode === "parent" ? parentQuery : studentQuery;
  const data = query.data ?? null;
  const topics: StudentTopicRow[] = useMemo(
    () => (Array.isArray(data?.topics) ? data.topics : []),
    [data]
  );
  const masteredTopics: StudentTopicRow[] = useMemo(
    () => (Array.isArray(data?.mastered_topics) ? data.mastered_topics : []),
    [data]
  );
  const activeList = viewMode === "mastered" ? masteredTopics : topics;
  const availableExams: Array<{ exam_id: string; title: string; subject: string }> =
    Array.isArray(data?.available_exams) ? data.available_exams : [];
  const availableSubjects: string[] = Array.isArray(data?.available_subjects)
    ? data.available_subjects
    : [];

  const examOptions = useMemo(
    () => [
      { value: "", label: "All Published Exams" },
      ...availableExams.map((ex) => ({
        value: ex.exam_id,
        label: ex.title,
        sublabel: ex.subject || undefined,
      })),
    ],
    [availableExams]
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
  }, [query.isPending, activeList.length, viewMode, selectedExamId, selectedSubject, showAll]);

  const { isRendered, isVisible } = useSlideDrawer(Boolean(activeTopic), 280);
  const { sheetRef, backdropRef, handleProps, resetStyles } = useDrawerDrag({
    onClose: () => setActiveTopic(null),
  });

  useEffect(() => {
    if (!isRendered) resetStyles();
  }, [isRendered, resetStyles]);

  const submissionPrefix = mode === "parent" ? "/parent/submissions" : "/student/submissions";
  const title = viewMode === "mastered" ? "Solid Mastery Topics" : mode === "parent" ? "Topics Needing Attention" : "Topics to Revise";

  const renderFilterControls = () => (
    <div className="space-y-2.5">
      <p className="text-[11px] text-ink-muted leading-relaxed">
        {viewMode === "mastered"
          ? "Topics scoring ≥80% mastery — tap any card to review solved questions."
          : "HSC textbook chapters & subtopics where marks were lost — tap any row to inspect & jump to paper."}
      </p>

      {availableExams.length > 0 && (
        <AppleSelect
          size="sm"
          value={selectedExamId}
          onChange={setSelectedExamId}
          options={examOptions}
          aria-label="Filter topics by exam"
          className="w-full sm:w-auto sm:min-w-[190px] sm:max-w-[240px]"
        />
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

      {availableSubjects.length > 1 && (
        <div className="flex items-center gap-1.5 flex-wrap">
          <button
            type="button"
            onClick={() => {
              setSelectedSubject("");
              setSelectedExamId("");
            }}
            className={`px-2.5 py-1 rounded-full text-[11px] font-medium border whitespace-nowrap transition-colors cursor-pointer ${
              !selectedSubject
                ? "bg-primary/10 text-primary border-primary/30"
                : "bg-canvas-soft text-ink-muted border-hairline hover:text-ink"
            }`}
          >
            All Subjects
          </button>
          {availableSubjects.map((subj) => (
            <button
              key={subj}
              type="button"
              onClick={() => {
                setSelectedSubject(subj);
                setSelectedExamId("");
              }}
              className={`px-2.5 py-1 rounded-full text-[11px] font-medium border whitespace-nowrap transition-colors cursor-pointer ${
                selectedSubject === subj
                  ? "bg-primary/10 text-primary border-primary/30"
                  : "bg-canvas-soft text-ink-muted border-hairline hover:text-ink"
              }`}
            >
              {subj}
            </button>
          ))}
        </div>
      )}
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
              <span className="truncate">{title}</span>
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
          <div className="space-y-2.5">
            {[1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-20 w-full rounded-lg" />
            ))}
          </div>
        ) : activeList.length === 0 ? (
          <div className="py-6 text-center space-y-1">
            <Sparkles className="h-4 w-4 text-ink-faint mx-auto" />
            <p className="text-xs text-ink-muted">
              {viewMode === "mastered"
                ? "No topics have crossed 80% mastery for the current filter yet."
                : "No topic-level revision gaps found for the current filter."}
            </p>
          </div>
        ) : (
          <div className="space-y-2.5">
            {(showAll ? activeList : activeList.slice(0, 8)).map((t, idx) => {
              const badge = priorityBadge(t.priority_tag, t.dominant_mistake, mode);
              const isMasteredCard = viewMode === "mastered";
              const barColor = isMasteredCard
                ? "bg-emerald-500"
                : t.mastery_pct < 45
                ? "bg-rose-500"
                : t.mastery_pct < 75
                ? "bg-amber-500"
                : "bg-emerald-500";
              const textbookRef = [t.book_title, t.textbook_pages].filter(Boolean).join(" · ");
              const targetWidth = Math.max(4, Math.min(100, t.mastery_pct));

              return (
                <button
                  key={`${t.subject}-${t.chapter_name}-${t.subtopic}-${idx}`}
                  type="button"
                  onClick={() => setActiveTopic(t)}
                  className="w-full text-left rounded-lg border border-hairline bg-canvas-soft/50 hover:bg-canvas-soft p-4 transition-colors space-y-2.5 overflow-hidden cursor-pointer"
                >
                  {/* Row 1: Subject pill + non-wrapping priority pill */}
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <span className="inline-flex items-center text-[10px] font-semibold px-2 py-0.5 rounded bg-surface border border-hairline text-ink whitespace-nowrap">
                      {t.subject}
                    </span>
                    <span
                      className={`inline-flex items-center text-[10px] font-medium px-2 py-0.5 rounded-full border whitespace-nowrap ${badge.cls}`}
                    >
                      {badge.text}
                    </span>
                  </div>

                  {/* Row 2: Full-width readable Chapter, Subtopic & Textbook Ref */}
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

                  {/* Row 3: Mastery & Marks Lost / Scored */}
                  <div className="flex items-center justify-between gap-2 text-[11px]">
                    <span className="font-mono tabular-nums text-ink-muted whitespace-nowrap">
                      {t.mastery_pct}% mastery ·{" "}
                      {isMasteredCard
                        ? `${t.questions_count} ${t.questions_count === 1 ? "question" : "questions"}`
                        : `${t.missed_questions_count} missed`}
                    </span>
                    <span
                      className={`inline-flex items-center gap-1 font-mono tabular-nums font-semibold whitespace-nowrap shrink-0 ${
                        isMasteredCard ? "text-emerald-600 dark:text-emerald-400" : "text-amber-600"
                      }`}
                    >
                      <span>
                        {isMasteredCard
                          ? `${t.awarded_marks}/${t.max_marks_tested}m`
                          : `−${t.marks_lost}m`}
                      </span>
                      <ChevronRight className="h-3.5 w-3.5 text-ink-muted" />
                    </span>
                  </div>

                  {/* Row 4: Animated mastery bar */}
                  <div className="h-1.5 w-full rounded-full bg-surface overflow-hidden">
                    <div
                      className={`h-full rounded-full transition-[width] duration-700 ease-out ${barColor}`}
                      style={{
                        width: barReady ? `${targetWidth}%` : "0%",
                        transitionDelay: `${Math.min(idx, 7) * 55}ms`,
                      }}
                    />
                  </div>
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

      {isRendered &&
        typeof document !== "undefined" &&
        createPortal(
          <div className="fixed inset-0 z-50 flex items-end sm:items-center sm:justify-center">
            <div
              ref={backdropRef}
              onClick={() => setActiveTopic(null)}
              className={`fixed inset-0 bg-black/45 backdrop-blur-[2px] transition-opacity duration-200 ${
                isVisible ? "opacity-100" : "opacity-0"
              }`}
            />
            <div
              ref={sheetRef}
              className={`relative z-10 w-full sm:max-w-lg max-h-[86dvh] flex flex-col rounded-t-2xl sm:rounded-xl bg-surface border border-hairline shadow-2xl overflow-hidden will-change-transform [contain:layout_style_paint] transition-[transform,opacity] duration-[280ms] ease-[cubic-bezier(0.22,1,0.36,1)] ${
                isVisible ? "translate-y-0 opacity-100" : "translate-y-full sm:translate-y-6 opacity-0"
              }`}
            >
              <div
                {...handleProps}
                data-drawer-handle="true"
                className="flex items-center justify-center pt-2.5 pb-1.5 sm:hidden touch-none cursor-grab shrink-0"
              >
                <div className="h-1 w-10 rounded-full bg-hairline" />
              </div>

              <div className="flex items-start justify-between gap-3 px-4 py-3 border-b border-hairline shrink-0">
                <div className="min-w-0 space-y-0.5">
                  <div className="flex items-center gap-2">
                    <BookOpen className="h-4 w-4 text-primary shrink-0" />
                    <h3 className="text-sm font-semibold text-ink leading-snug line-clamp-2">
                      {activeTopic?.chapter_name}
                    </h3>
                  </div>
                  <p className="text-[11px] text-ink-muted leading-snug">
                    {[
                      activeTopic?.subtopic,
                      activeTopic?.book_title,
                      activeTopic?.textbook_pages,
                      activeTopic ? `−${activeTopic.marks_lost}m lost` : "",
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setActiveTopic(null)}
                  className="h-8 w-8 rounded-md flex items-center justify-center text-ink-muted hover:text-ink hover:bg-canvas-soft transition-colors shrink-0"
                  aria-label="Close topic details"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain touch-pan-y p-4 space-y-2.5">
                {(activeTopic?.items || []).map((item, idx) => {
                  const qp = new URLSearchParams();
                  if (item.answer_id) qp.set("answer", item.answer_id);
                  if (item.question_id) qp.set("q", item.question_id);
                  if (item.page_number && item.page_number >= 1) qp.set("page", String(item.page_number));
                  const qs = qp.toString();
                  return (
                    <div
                      key={`${item.submission_id || "sub"}-${item.question_id}-${idx}`}
                      style={{ animationDelay: `${Math.min(idx, 8) * 35}ms` }}
                      className="animate-cascade rounded-lg border border-hairline bg-canvas-soft/60 p-3.5 space-y-2 text-xs"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0 flex-1 space-y-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-mono text-[10px] font-semibold px-1.5 py-0.5 rounded bg-surface border border-hairline text-ink whitespace-nowrap">
                              {item.question_label}
                            </span>
                            <span className="text-[10px] px-1.5 py-0.5 rounded bg-surface border border-hairline text-ink-muted whitespace-nowrap">
                              {MISTAKE_LABEL[item.mistake_type] || item.mistake_type}
                            </span>
                          </div>
                          <div className="font-medium text-ink leading-snug">{item.exam_title}</div>
                        </div>
                        <span className="font-mono tabular-nums text-[11px] font-semibold text-amber-600 shrink-0 whitespace-nowrap">
                          {item.awarded_marks}/{item.max_marks}m
                        </span>
                      </div>
                      {item.rationale && (
                        <div className="text-[11px] text-ink-secondary leading-relaxed break-words">
                          <MathText text={item.rationale} />
                        </div>
                      )}
                      {item.submission_id && (
                        <div className="pt-0.5 flex justify-end">
                          <Link
                            href={`${submissionPrefix}/${item.submission_id}${qs ? `?${qs}` : ""}`}
                            onClick={() => setActiveTopic(null)}
                            className="inline-flex items-center gap-1 text-[11px] font-medium text-primary hover:underline whitespace-nowrap"
                          >
                            <span>View Paper</span>
                            <ArrowUpRight className="h-3 w-3" />
                          </Link>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          </div>,
          document.body
        )}
    </>
  );
});
