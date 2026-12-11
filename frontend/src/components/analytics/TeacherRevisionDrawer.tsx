"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import { ArrowUpRight, Check, ChevronDown, Copy, Download, Users, X } from "lucide-react";
import { MathText, Skeleton } from "@/components/ui";
import { useCohortTopicStudents } from "@/lib/queries";
import { useSlideDrawer } from "@/hooks/useSlideDrawer";
import { useDrawerDrag } from "@/hooks/useDrawerDrag";

export interface TeacherDrawerTarget {
  chapterName: string;
  subtopic?: string;
  subject?: string;
  branchId?: string;
  branchName?: string;
  batchId?: string;
  examId?: string;
  mode?: "attention" | "mastered";
}

interface FailedCriterion {
  description?: string;
  evidence?: string;
}

interface StudentTopicAttempt {
  submission_id: string;
  answer_id: string;
  exam_title: string;
  question_id: string;
  question_label: string;
  page_number?: number | null;
  awarded_marks: number;
  max_marks: number;
  lost_marks: number;
  is_missing?: boolean;
  mistake_type: string;
  grading_rationale: string;
  extracted_text?: string;
  failed_criteria?: FailedCriterion[];
}

interface CohortTopicStudentRow {
  student_id: string;
  full_name: string;
  roll_number: string;
  batch_name: string;
  branch_name: string;
  marks_lost: number;
  max_marks: number;
  mastery_pct: number;
  struggling: boolean;
  dominant_mistake: string;
  exams: string[];
  attempts?: StudentTopicAttempt[];
}

interface TeacherRevisionDrawerProps {
  target: TeacherDrawerTarget | null;
  onClose: () => void;
}

const MISTAKE_LABEL: Record<string, string> = {
  CONCEPT_GAP: "Concept Gap",
  EXECUTION_SLIP: "Silly Slip",
  UNATTEMPTED: "Skipped",
  PRESENTATION: "Presentation",
  MASTERED: "Mastered",
};

function mistakePillClass(m: string): string {
  if (m === "MASTERED") return "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/20";
  if (m === "CONCEPT_GAP") return "bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/20";
  if (m === "EXECUTION_SLIP") return "bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/20";
  if (m === "PRESENTATION") return "bg-violet-500/10 text-violet-600 dark:text-violet-400 border-violet-500/20";
  return "bg-surface text-ink-muted border-hairline";
}

function csvEscape(val: unknown): string {
  const s = String(val ?? "");
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

const StudentRevisionRow = React.memo(function StudentRevisionRow({
  student,
  idx,
  isExpanded,
  onToggle,
  onNavigate,
}: {
  student: CohortTopicStudentRow;
  idx: number;
  isExpanded: boolean;
  onToggle: (id: string) => void;
  onNavigate: () => void;
}) {
  // Mount heavy MathText content lazily on first expand so drawer open stays 60fps
  const [hasOpened, setHasOpened] = useState(isExpanded);
  useEffect(() => {
    if (isExpanded && !hasOpened) setHasOpened(true);
  }, [isExpanded, hasOpened]);

  // Suppress accidental tap expansion when a finger started on a card to scroll
  const touchOriginRef = useRef<{ x: number; y: number; moved: boolean } | null>(null);

  const handleTouchStart = useCallback((e: React.TouchEvent) => {
    if (e.touches.length !== 1) return;
    const t = e.touches[0];
    touchOriginRef.current = { x: t.clientX, y: t.clientY, moved: false };
  }, []);

  const handleTouchMove = useCallback((e: React.TouchEvent) => {
    const orig = touchOriginRef.current;
    if (!orig || orig.moved || e.touches.length !== 1) return;
    const t = e.touches[0];
    if (Math.abs(t.clientX - orig.x) > 8 || Math.abs(t.clientY - orig.y) > 8) {
      orig.moved = true;
    }
  }, []);

  const handleTouchCancel = useCallback(() => {
    touchOriginRef.current = null;
  }, []);

  const handleClick = useCallback(() => {
    if (touchOriginRef.current?.moved) {
      touchOriginRef.current = null;
      return;
    }
    touchOriginRef.current = null;
    onToggle(student.student_id);
  }, [onToggle, student.student_id]);

  const attempts = Array.isArray(student.attempts) ? student.attempts : [];

  return (
    <div
      style={{ animationDelay: `${Math.min(idx, 8) * 35}ms` }}
      className={`animate-cascade rounded-lg border transition-colors duration-200 overflow-hidden ${
        isExpanded
          ? "border-primary/40 ring-1 ring-primary/15 bg-surface"
          : "border-hairline bg-canvas-soft/50 hover:bg-canvas-soft/80"
      }`}
    >
      <button
        type="button"
        onTouchStart={handleTouchStart}
        onTouchMove={handleTouchMove}
        onTouchCancel={handleTouchCancel}
        onClick={handleClick}
        aria-expanded={isExpanded}
        className="w-full text-left px-3.5 py-3 flex items-start justify-between gap-2.5 cursor-pointer"
      >
        <div className="min-w-0 flex-1 space-y-1">
          <div className="text-[13px] font-semibold text-ink leading-snug truncate">
            {student.full_name}
          </div>
          <div className="flex items-center gap-1.5 flex-wrap text-[10px]">
            <span className="font-mono text-ink-muted whitespace-nowrap">{student.roll_number}</span>
            {student.batch_name && (
              <span className="px-1.5 py-0.5 rounded bg-surface border border-hairline text-ink-muted whitespace-nowrap">
                {student.batch_name}
              </span>
            )}
            <span
              className={`px-1.5 py-0.5 rounded-full border font-medium whitespace-nowrap ${mistakePillClass(
                student.dominant_mistake
              )}`}
            >
              {MISTAKE_LABEL[student.dominant_mistake] || student.dominant_mistake}
            </span>
          </div>
        </div>

        <div className="flex items-center gap-1.5 shrink-0 pt-0.5">
          <div className="text-right">
            <div
              className={`text-xs font-mono tabular-nums font-semibold whitespace-nowrap ${
                student.struggling ? "text-rose-600 dark:text-rose-400" : "text-amber-600 dark:text-amber-400"
              }`}
            >
              {student.mastery_pct}% mastery
            </div>
            <div className="text-[10px] font-mono tabular-nums text-ink-muted whitespace-nowrap">
              −{student.marks_lost}/{student.max_marks}m
            </div>
          </div>
          <ChevronDown
            className={`h-4 w-4 shrink-0 transition-transform duration-300 ease-[cubic-bezier(0.16,1,0.3,1)] will-change-transform ${
              isExpanded ? "rotate-180 text-primary" : "rotate-0 text-ink-muted"
            }`}
          />
        </div>
      </button>

      {/* 60fps CSS grid accordion matching Student Portal PastExamCard */}
      <div
        className={`grid transition-[grid-template-rows] duration-300 ease-[cubic-bezier(0.16,1,0.3,1)] will-change-[grid-template-rows] ${
          isExpanded ? "grid-rows-[1fr]" : "grid-rows-[0fr]"
        }`}
      >
        <div className="overflow-hidden min-h-0">
          <div
            className={`px-3 pb-3 pt-2 border-t border-hairline space-y-2.5 transition-[opacity,transform] duration-250 ease-out will-change-[opacity,transform] ${
              isExpanded
                ? "opacity-100 translate-y-0"
                : "opacity-0 -translate-y-1 pointer-events-none"
            }`}
          >
            {hasOpened && (
              <>
                {attempts.length === 0 ? (
                  <p className="text-[11px] text-ink-muted">
                    No detailed evaluation feedback recorded for this topic attempt.
                  </p>
                ) : (
                  attempts.map((att, aIdx) => (
                    <div
                      key={`${att.submission_id}-${att.question_id}-${aIdx}`}
                      className="rounded-md border border-hairline bg-canvas-soft/70 p-2.5 space-y-1.5 text-[11px]"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0 flex-1 space-y-0.5">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span className="font-mono text-[10px] font-semibold px-1.5 py-0.5 rounded bg-surface border border-hairline text-ink whitespace-nowrap">
                              {att.question_label}
                            </span>
                            <span
                              className={`text-[10px] px-1.5 py-0.5 rounded-full border font-medium whitespace-nowrap ${mistakePillClass(
                                att.mistake_type
                              )}`}
                            >
                              {MISTAKE_LABEL[att.mistake_type] || att.mistake_type}
                            </span>
                          </div>
                          <div className="font-medium text-ink leading-snug">{att.exam_title}</div>
                        </div>
                        <span className="font-mono tabular-nums font-semibold text-amber-600 shrink-0 whitespace-nowrap">
                          {att.awarded_marks}/{att.max_marks}m
                        </span>
                      </div>

                      {att.grading_rationale && (
                        <div className="space-y-0.5">
                          <div className="text-[10px] font-semibold uppercase tracking-wide text-ink-muted">
                            Evaluation Feedback & Remark
                          </div>
                          <div className="text-ink-secondary leading-relaxed break-words">
                            <MathText text={att.grading_rationale} />
                          </div>
                        </div>
                      )}

                      {att.failed_criteria && att.failed_criteria.length > 0 && (
                        <div className="space-y-1 pt-0.5">
                          {att.failed_criteria.map((fc, fcIdx) => (
                            <div
                              key={fcIdx}
                              className="text-[10px] text-ink-muted pl-2 border-l-2 border-amber-500/40 space-y-0.5"
                            >
                              {fc.description && (
                                <div className="font-medium text-ink-secondary">
                                  <MathText text={fc.description} />
                                </div>
                              )}
                              {fc.evidence && (
                                <div className="italic break-words">
                                  <MathText text={fc.evidence} />
                                </div>
                              )}
                            </div>
                          ))}
                        </div>
                      )}

                      {!att.is_missing && att.extracted_text && (
                        <div className="rounded bg-surface border border-hairline px-2 py-1.5 text-[10px] text-ink-muted break-words">
                          <span className="font-semibold text-ink-secondary not-italic">Student wrote: </span>
                          <MathText text={att.extracted_text} />
                        </div>
                      )}

                      {att.submission_id && (() => {
                        const qp = new URLSearchParams();
                        if (att.answer_id) qp.set("answer", att.answer_id);
                        if (att.question_id) qp.set("q", att.question_id);
                        if (att.page_number && att.page_number >= 1) {
                          qp.set("page", String(att.page_number));
                        }
                        const qs = qp.toString();
                        return (
                          <div className="pt-0.5 flex justify-end">
                            <Link
                              href={`/grading/${att.submission_id}${qs ? `?${qs}` : ""}`}
                              onClick={onNavigate}
                              className="inline-flex items-center gap-1 text-[11px] font-medium text-primary hover:underline whitespace-nowrap"
                            >
                              <span>Inspect Paper</span>
                              <ArrowUpRight className="h-3 w-3" />
                            </Link>
                          </div>
                        );
                      })()}
                    </div>
                  ))
                )}
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
});

export const TeacherRevisionDrawer = React.memo(function TeacherRevisionDrawer({
  target,
  onClose,
}: TeacherRevisionDrawerProps) {
  const [copied, setCopied] = useState(false);
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const open = Boolean(target);
  const { isRendered, isVisible } = useSlideDrawer(open, 280);
  const { sheetRef, backdropRef, handleProps, resetStyles } = useDrawerDrag({ onClose });

  useEffect(() => {
    setExpandedId(null);
  }, [target?.chapterName, target?.subtopic, target?.branchId, target?.batchId, target?.examId, target?.mode]);

  useEffect(() => {
    if (!isRendered) resetStyles();
  }, [isRendered, resetStyles]);

  const drawerMode = target?.mode === "mastered" ? "mastered" : "attention";
  const studentsQuery = useCohortTopicStudents({
    chapterName: target?.chapterName,
    subtopic: target?.subtopic,
    subject: target?.subject,
    branchId: target?.branchId,
    batchId: target?.batchId,
    examId: target?.examId,
    mode: drawerMode,
    enabled: open,
  });

  const data = studentsQuery.data ?? null;
  const students: CohortTopicStudentRow[] = Array.isArray(data?.students) ? data.students : [];

  const handleToggleRow = useCallback((id: string) => {
    setExpandedId((prev) => (prev === id ? null : id));
  }, []);

  const handleCopyBrief = async () => {
    if (!target || !students.length) return;
    const tb = [data?.book_title, data?.textbook_pages].filter(Boolean).join(" · ");
    const lines = [
      `*Revision Alert — ${target.subject || ""} | ${target.chapterName}*`,
      target.subtopic && target.subtopic !== target.chapterName ? `Topic: ${target.subtopic}` : "",
      tb ? `Textbook Ref: ${tb}` : "",
      data?.recommended_action ? `Suggested Action: ${data.recommended_action}` : "",
      target.branchName ? `Branch: ${target.branchName}` : "",
      "",
      `Students Needing Revision (${students.length}):`,
      ...students.map((s) => {
        const topNote = s.attempts?.[0]?.grading_rationale
          ? ` (${s.attempts[0].grading_rationale.slice(0, 90)})`
          : "";
        return `• ${s.full_name} (${s.roll_number}${s.batch_name ? `, ${s.batch_name}` : ""}) — ${s.mastery_pct}% mastery · ${MISTAKE_LABEL[s.dominant_mistake] || s.dominant_mistake}${topNote}`;
      }),
    ].filter((l) => l !== "");
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard blocked
    }
  };

  const handleExportCsv = () => {
    if (!target || !students.length) return;
    const header = [
      "Roll Number",
      "Student Name",
      "Batch",
      "Branch",
      "Mastery %",
      "Marks Lost",
      "Max Marks",
      "Dominant Mistake",
      "Evaluation Feedback",
      "Exams",
    ];
    const body = students.map((s) =>
      [
        s.roll_number,
        s.full_name,
        s.batch_name,
        s.branch_name,
        s.mastery_pct,
        s.marks_lost,
        s.max_marks,
        MISTAKE_LABEL[s.dominant_mistake] || s.dominant_mistake,
        (s.attempts || []).map((a) => `${a.question_label}: ${a.grading_rationale}`).join(" | "),
        (s.exams || []).join("; "),
      ]
        .map(csvEscape)
        .join(",")
    );
    const csv = [header.join(","), ...body].join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    const slug = (target.chapterName || "revision").toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 40);
    a.href = url;
    a.download = `revision-roster-${slug}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  if (!isRendered || typeof document === "undefined") return null;

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-end sm:items-center sm:justify-center">
      <div
        ref={backdropRef}
        onClick={onClose}
        className={`fixed inset-0 bg-black/45 backdrop-blur-[2px] transition-opacity duration-200 ${
          isVisible ? "opacity-100" : "opacity-0"
        }`}
      />
      <div
        ref={sheetRef}
        className={`relative z-10 w-full sm:max-w-xl max-h-[88dvh] flex flex-col rounded-t-2xl sm:rounded-xl bg-surface border border-hairline shadow-2xl overflow-hidden will-change-transform [contain:layout_style_paint] transition-[transform,opacity] duration-[280ms] ease-[cubic-bezier(0.22,1,0.36,1)] ${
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
              <Users className="h-4 w-4 text-primary shrink-0" />
              <h3 className="text-sm font-semibold text-ink leading-snug line-clamp-2">
                {target?.chapterName}
              </h3>
            </div>
            <p className="text-[11px] text-ink-muted leading-snug">
              {[
                target?.subtopic && target.subtopic !== target.chapterName ? target.subtopic : null,
                target?.branchName,
                data?.book_title,
                data?.textbook_pages,
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="h-8 w-8 rounded-md flex items-center justify-center text-ink-muted hover:text-ink hover:bg-canvas-soft transition-colors shrink-0"
            aria-label="Close student revision drawer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="px-4 py-2.5 bg-canvas-soft/60 border-b border-hairline space-y-2 shrink-0">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <span className="text-[11px] text-ink-muted">
              {studentsQuery.isPending
                ? "Loading students..."
                : drawerMode === "mastered"
                ? `${data?.mastered_count ?? students.length} mastered (≥75%) · ${students.length} total`
                : `${data?.struggling_count ?? 0} struggling (<50%) · ${students.length} total`}
            </span>
            {data?.recommended_action && !studentsQuery.isPending && (
              <span className="inline-flex items-center px-2 py-0.5 rounded-full bg-surface border border-hairline text-[10px] text-ink font-medium whitespace-nowrap">
                {data.recommended_action}
              </span>
            )}
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <button
              type="button"
              disabled={!students.length}
              onClick={handleCopyBrief}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-hairline bg-surface hover:bg-canvas-soft text-[11px] font-medium text-ink disabled:opacity-40 transition-colors cursor-pointer whitespace-nowrap"
            >
              {copied ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
              <span>{copied ? "Copied Brief" : "Copy Brief"}</span>
            </button>
            <button
              type="button"
              disabled={!students.length}
              onClick={handleExportCsv}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-hairline bg-surface hover:bg-canvas-soft text-[11px] font-medium text-ink disabled:opacity-40 transition-colors cursor-pointer whitespace-nowrap"
            >
              <Download className="h-3 w-3" />
              <span>Export CSV</span>
            </button>
            <span className="text-[10px] text-ink-faint ml-auto hidden sm:inline">
              Tap a student to expand remarks
            </span>
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain touch-pan-y p-3.5 sm:p-4 space-y-2">
          {studentsQuery.isPending ? (
            <div className="space-y-2">
              {[1, 2, 3, 4, 5].map((i) => (
                <Skeleton key={i} className="h-16 w-full rounded-lg" />
              ))}
            </div>
          ) : students.length === 0 ? (
            <p className="text-xs text-ink-muted text-center py-8">
              No affected students found for this topic filter.
            </p>
          ) : (
            students.map((s, idx) => (
              <StudentRevisionRow
                key={s.student_id}
                student={s}
                idx={idx}
                isExpanded={expandedId === s.student_id}
                onToggle={handleToggleRow}
                onNavigate={onClose}
              />
            ))
          )}
        </div>
      </div>
    </div>,
    document.body
  );
});
