"use client";

import React, { useState } from "react";
import { createPortal } from "react-dom";
import { Check, Copy, Download, Users, X } from "lucide-react";
import { Skeleton } from "@/components/ui";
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
};

function csvEscape(val: unknown): string {
  const s = String(val ?? "");
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export const TeacherRevisionDrawer = React.memo(function TeacherRevisionDrawer({
  target,
  onClose,
}: TeacherRevisionDrawerProps) {
  const [copied, setCopied] = useState(false);

  const open = Boolean(target);
  const { isRendered, isVisible } = useSlideDrawer(open, 280);
  const { sheetRef, backdropRef, handleProps } = useDrawerDrag({ onClose });

  const studentsQuery = useCohortTopicStudents({
    chapterName: target?.chapterName,
    subtopic: target?.subtopic,
    subject: target?.subject,
    branchId: target?.branchId,
    batchId: target?.batchId,
    examId: target?.examId,
    enabled: open,
  });

  const data = studentsQuery.data ?? null;
  const students: Array<{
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
  }> = Array.isArray(data?.students) ? data.students : [];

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
      ...students.map(
        (s) =>
          `• ${s.full_name} (${s.roll_number}${s.batch_name ? `, ${s.batch_name}` : ""}) — ${s.mastery_pct}% mastery · ${MISTAKE_LABEL[s.dominant_mistake] || s.dominant_mistake}`
      ),
    ].filter((l) => l !== "");
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Fallback ignored if clipboard permission denied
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
        className={`relative z-10 w-full sm:max-w-xl max-h-[85dvh] flex flex-col rounded-t-2xl sm:rounded-xl bg-surface border border-hairline shadow-2xl overflow-hidden will-change-transform [contain:layout_style_paint] transition-[transform,opacity] duration-[280ms] ease-[cubic-bezier(0.22,1,0.36,1)] ${
          isVisible ? "translate-y-0 opacity-100" : "translate-y-full sm:translate-y-6 opacity-0"
        }`}
      >
        <div
          {...handleProps}
          className="flex items-center justify-center pt-2.5 pb-1 sm:hidden touch-none cursor-grab"
        >
          <div className="h-1 w-10 rounded-full bg-hairline" />
        </div>

        <div className="flex items-start justify-between gap-3 px-4 py-3 border-b border-hairline">
          <div className="min-w-0 space-y-0.5">
            <div className="flex items-center gap-2">
              <Users className="h-4 w-4 text-primary shrink-0" />
              <h3 className="text-sm font-semibold text-ink truncate">{target?.chapterName}</h3>
            </div>
            <p className="text-[11px] text-ink-muted truncate">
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
            className="h-8 w-8 rounded-md flex items-center justify-center text-ink-muted hover:text-ink hover:bg-canvas-soft transition-colors"
            aria-label="Close student revision drawer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex items-center justify-between gap-2 px-4 py-2.5 bg-canvas-soft/60 border-b border-hairline flex-wrap">
          <div className="text-[11px] text-ink-muted">
            {studentsQuery.isPending
              ? "Loading affected students..."
              : `${data?.struggling_count ?? 0} struggling (<50%) · ${students.length} with marks lost`}
            {data?.recommended_action && !studentsQuery.isPending && (
              <span className="ml-2 px-1.5 py-0.5 rounded bg-surface border border-hairline text-ink font-medium">
                {data.recommended_action}
              </span>
            )}
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={!students.length}
              onClick={handleCopyBrief}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-hairline bg-surface hover:bg-canvas-soft text-[11px] font-medium text-ink disabled:opacity-40 transition-colors cursor-pointer"
            >
              {copied ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
              <span>{copied ? "Copied Brief" : "Copy Brief"}</span>
            </button>
            <button
              type="button"
              disabled={!students.length}
              onClick={handleExportCsv}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-hairline bg-surface hover:bg-canvas-soft text-[11px] font-medium text-ink disabled:opacity-40 transition-colors cursor-pointer"
            >
              <Download className="h-3 w-3" />
              <span>Export CSV</span>
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto overscroll-contain p-4 space-y-2">
          {studentsQuery.isPending ? (
            <div className="space-y-2">
              {[1, 2, 3, 4, 5].map((i) => (
                <Skeleton key={i} className="h-14 w-full rounded-lg" />
              ))}
            </div>
          ) : students.length === 0 ? (
            <p className="text-xs text-ink-muted text-center py-8">
              No affected students found for this topic filter.
            </p>
          ) : (
            students.map((s) => (
              <div
                key={s.student_id}
                className="flex items-center justify-between gap-3 rounded-lg border border-hairline bg-canvas-soft/50 px-3 py-2.5 text-xs"
              >
                <div className="min-w-0 flex-1 space-y-0.5">
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <span className="font-medium text-ink truncate">{s.full_name}</span>
                    <span className="font-mono text-[10px] text-ink-muted">{s.roll_number}</span>
                    {s.batch_name && (
                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-surface border border-hairline text-ink-muted">
                        {s.batch_name}
                      </span>
                    )}
                  </div>
                  <div className="text-[10px] text-ink-muted flex items-center gap-2 flex-wrap">
                    <span>{MISTAKE_LABEL[s.dominant_mistake] || s.dominant_mistake}</span>
                    {s.exams?.length > 0 && <span className="truncate">· {s.exams.join(", ")}</span>}
                  </div>
                </div>
                <div className="text-right shrink-0">
                  <div
                    className={`font-mono tabular-nums font-semibold ${
                      s.struggling ? "text-rose-600" : "text-amber-600"
                    }`}
                  >
                    {s.mastery_pct}% mastery
                  </div>
                  <div className="text-[10px] font-mono tabular-nums text-ink-muted">
                    −{s.marks_lost}/{s.max_marks}m
                  </div>
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>,
    document.body
  );
});
