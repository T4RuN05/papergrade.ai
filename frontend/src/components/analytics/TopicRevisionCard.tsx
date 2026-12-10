"use client";

import React, { useMemo, useState } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import { ArrowUpRight, BookOpen, ChevronRight, Sparkles, X } from "lucide-react";
import { FeatureCard, MathText, Skeleton } from "@/components/ui";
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
}

const MISTAKE_LABEL: Record<string, string> = {
  CONCEPT_GAP: "Concept Gap",
  EXECUTION_SLIP: "Silly Slip",
  UNATTEMPTED: "Skipped",
  PRESENTATION: "Presentation",
};

function priorityBadge(tag: string, mistake: string, mode: "student" | "parent") {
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
}: TopicRevisionCardProps) {
  const [selectedExamId, setSelectedExamId] = useState<string>("");
  const [selectedSubject, setSelectedSubject] = useState<string>("");
  const [showAll, setShowAll] = useState(false);
  const [activeTopic, setActiveTopic] = useState<StudentTopicRow | null>(null);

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
  const availableExams: Array<{ exam_id: string; title: string; subject: string }> =
    Array.isArray(data?.available_exams) ? data.available_exams : [];
  const availableSubjects: string[] = Array.isArray(data?.available_subjects)
    ? data.available_subjects
    : [];

  const { isRendered, isVisible } = useSlideDrawer(Boolean(activeTopic), 280);
  const { sheetRef, backdropRef, handleProps } = useDrawerDrag({
    onClose: () => setActiveTopic(null),
  });

  const submissionPrefix = mode === "parent" ? "/parent/submissions" : "/student/submissions";
  const title = mode === "parent" ? "Topics Needing Attention" : "Topics to Revise";

  return (
    <>
      <FeatureCard className="p-4 space-y-3.5 overflow-hidden">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
          <div className="space-y-0.5">
            <div className="flex items-center gap-2 text-xs font-semibold text-ink">
              <BookOpen className="h-4 w-4 text-primary shrink-0" />
              <span>{title}</span>
              {topics.length > 0 && (
                <span className="text-[10px] font-mono px-1.5 py-0.5 rounded-full bg-canvas-soft border border-hairline text-ink-muted">
                  {topics.length}
                </span>
              )}
            </div>
            <p className="text-[11px] text-ink-muted">
              HSC textbook chapters & subtopics where marks were lost — tap any row to inspect & jump to paper.
            </p>
          </div>

          {availableExams.length > 0 && (
            <select
              value={selectedExamId}
              onChange={(e) => setSelectedExamId(e.target.value)}
              aria-label="Filter topics by exam"
              className="h-8 rounded-md border border-hairline bg-canvas-soft px-2.5 text-[11px] text-ink focus:outline-none focus:ring-1 focus:ring-primary max-w-full sm:max-w-[220px] truncate"
            >
              <option value="">All Published Exams</option>
              {availableExams.map((ex) => (
                <option key={ex.exam_id} value={ex.exam_id}>
                  {ex.title}
                </option>
              ))}
            </select>
          )}
        </div>

        {availableSubjects.length > 1 && (
          <div className="flex items-center gap-1.5 flex-wrap">
            <button
              type="button"
              onClick={() => setSelectedSubject("")}
              className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors ${
                !selectedSubject
                  ? "bg-ink text-surface border-ink"
                  : "bg-canvas-soft text-ink-muted border-hairline hover:text-ink"
              }`}
            >
              All Subjects
            </button>
            {availableSubjects.map((subj) => (
              <button
                key={subj}
                type="button"
                onClick={() => setSelectedSubject(subj)}
                className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors ${
                  selectedSubject === subj
                    ? "bg-ink text-surface border-ink"
                    : "bg-canvas-soft text-ink-muted border-hairline hover:text-ink"
                }`}
              >
                {subj}
              </button>
            ))}
          </div>
        )}

        {query.isPending ? (
          <div className="space-y-2.5">
            {[1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-16 w-full rounded-lg" />
            ))}
          </div>
        ) : topics.length === 0 ? (
          <div className="py-6 text-center space-y-1">
            <Sparkles className="h-4 w-4 text-ink-faint mx-auto" />
            <p className="text-xs text-ink-muted">
              No topic-level revision gaps found for the current filter.
            </p>
          </div>
        ) : (
          <div className="space-y-2">
            {(showAll ? topics : topics.slice(0, 8)).map((t, idx) => {
              const badge = priorityBadge(t.priority_tag, t.dominant_mistake, mode);
              const barColor =
                t.mastery_pct < 45
                  ? "bg-rose-500"
                  : t.mastery_pct < 75
                  ? "bg-amber-500"
                  : "bg-emerald-500";
              return (
                <button
                  key={`${t.subject}-${t.chapter_name}-${t.subtopic}-${idx}`}
                  type="button"
                  onClick={() => setActiveTopic(t)}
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
                        <span className={`text-[10px] font-medium px-1.5 py-0.5 rounded-full border ${badge.cls}`}>
                          {badge.text}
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
                        <div className="text-xs font-mono tabular-nums font-semibold text-amber-600">
                          −{t.marks_lost}m
                        </div>
                        <div className="text-[10px] font-mono tabular-nums text-ink-muted">
                          {t.mastery_pct}% mastery
                        </div>
                      </div>
                      <ChevronRight className="h-3.5 w-3.5 text-ink-muted" />
                    </div>
                  </div>

                  <div className="h-1.5 w-full rounded-full bg-surface overflow-hidden">
                    <div
                      className={`h-full rounded-full transition-[width] duration-500 ease-out ${barColor}`}
                      style={{ width: `${Math.max(4, Math.min(100, t.mastery_pct))}%` }}
                    />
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
                {showAll ? "Show top 8 priority topics" : `Show all ${topics.length} topics`}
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
              className={`relative z-10 w-full sm:max-w-lg max-h-[82dvh] flex flex-col rounded-t-2xl sm:rounded-xl bg-surface border border-hairline shadow-2xl overflow-hidden will-change-transform [contain:layout_style_paint] transition-[transform,opacity] duration-[280ms] ease-[cubic-bezier(0.22,1,0.36,1)] ${
                isVisible ? "translate-y-0 opacity-100" : "translate-y-full sm:translate-y-6 opacity-0"
              }`}
            >
              <div
                {...handleProps}
                className="flex items-center justify-center pt-2.5 pb-1 sm:hidden touch-none cursor-grab"
              >
                <div className="h-1 w-10 rounded-full bg-hairline" />
              </div>

              <div className="flex items-center justify-between gap-3 px-4 py-3 border-b border-hairline">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <BookOpen className="h-4 w-4 text-primary shrink-0" />
                    <h3 className="text-sm font-semibold text-ink truncate">
                      {activeTopic?.chapter_name}
                    </h3>
                  </div>
                  <p className="text-[11px] text-ink-muted mt-0.5 truncate">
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
                  className="h-8 w-8 rounded-md flex items-center justify-center text-ink-muted hover:text-ink hover:bg-canvas-soft transition-colors"
                  aria-label="Close topic details"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <div className="flex-1 overflow-y-auto overscroll-contain p-4 space-y-2.5">
                {(activeTopic?.items || []).map((item, idx) => {
                  const qp = new URLSearchParams();
                  if (item.answer_id) qp.set("answer", item.answer_id);
                  if (item.question_id) qp.set("q", item.question_id);
                  if (item.page_number && item.page_number >= 1) qp.set("page", String(item.page_number));
                  const qs = qp.toString();
                  return (
                    <div
                      key={`${item.submission_id || "sub"}-${item.question_id}-${idx}`}
                      className="rounded-lg border border-hairline bg-canvas-soft/60 p-3 space-y-1.5 text-xs"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-mono text-[10px] font-semibold px-1.5 py-0.5 rounded bg-surface border border-hairline text-ink">
                              {item.question_label}
                            </span>
                            <span className="font-medium text-ink truncate">{item.exam_title}</span>
                            <span className="text-[10px] px-1.5 py-0.5 rounded bg-surface border border-hairline text-ink-muted">
                              {MISTAKE_LABEL[item.mistake_type] || item.mistake_type}
                            </span>
                          </div>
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
                            className="inline-flex items-center gap-1 text-[11px] font-medium text-primary hover:underline"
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
