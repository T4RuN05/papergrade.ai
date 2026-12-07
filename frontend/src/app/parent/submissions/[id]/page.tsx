"use client";

import React, { useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { AlertTriangle, ArrowLeft, CheckCircle2, Clock, Download, ShieldCheck, X } from "lucide-react";
import dynamic from "next/dynamic";
import { api } from "@/lib/api";
import { formatExamDate, resolveExamDate } from "@/lib/dateFormat";
import { useSubmissionDetail } from "@/lib/queries";
import { useSlideDrawer } from "@/hooks/useSlideDrawer";
import { useDrawerDrag } from "@/hooks/useDrawerDrag";
import { GradedAnswer } from "@/lib/types";
import {
  ButtonUtility,
  EvaluationViewerSkeleton,
  FeatureCard,
  PageBackBar,
  Skeleton,
} from "@/components/ui";

const DocumentViewer = dynamic(
  () => import("@/components/DocumentViewer").then((mod) => mod.DocumentViewer),
  { ssr: false, loading: () => <EvaluationViewerSkeleton isStudent /> }
);

export default function ParentSubmissionViewerPage() {
  const params = useParams();
  const submissionId = params.id as string;

  const { data: submission, isLoading, error } = useSubmissionDetail(submissionId);
  const [selectedAnswer, setSelectedAnswer] = useState<GradedAnswer | null>(null);
  const [displayAnswer, setDisplayAnswer] = useState<GradedAnswer | null>(null);
  const [currentPage, setCurrentPage] = useState(1);

  const { isRendered: drawerRendered, isVisible: drawerVisible } = useSlideDrawer(
    Boolean(selectedAnswer),
    340
  );
  const { sheetRef, backdropRef, handleProps, resetStyles } = useDrawerDrag({
    onClose: () => setSelectedAnswer(null),
  });

  useEffect(() => {
    if (selectedAnswer) {
      setDisplayAnswer(selectedAnswer);
      resetStyles();
    }
  }, [selectedAnswer, resetStyles]);

  const answers: GradedAnswer[] = submission?.answers || [];
  const pct = Number(submission?.percentage || 0);
  const isPurged = Boolean(submission?.is_document_purged);

  const maxScore = submission?.max_marks || submission?.exam?.total_marks || 25;
  const retentionDays = useMemo(() => {
    if (!submission?.retention_expires_at) return null;
    return Math.max(
      0,
      Math.ceil((new Date(submission.retention_expires_at).getTime() - Date.now()) / 86_400_000)
    );
  }, [submission?.retention_expires_at]);

  if (!isLoading && error) {
    return (
      <div className="max-w-xl mx-auto py-16 px-4">
        <FeatureCard className="p-8 text-center space-y-4">
          <div className="mx-auto h-12 w-12 rounded-full bg-red-50 border border-red-200 flex items-center justify-center text-red-600">
            <AlertTriangle className="h-6 w-6" />
          </div>
          <h2 className="text-base font-bold text-ink">Result Not Available</h2>
          <p className="text-xs text-ink-muted">
            {(error as any)?.message || "This result could not be opened."}
          </p>
          <ButtonUtility href="/parent/portal">
            <ArrowLeft className="h-3.5 w-3.5 mr-1.5" />
            Back to Parent Portal
          </ButtonUtility>
        </FeatureCard>
      </div>
    );
  }

  return (
    <div className="space-y-4 max-w-5xl mx-auto pt-5 pb-20 px-4 sm:px-6">
      <PageBackBar
        backHref="/parent/portal"
        backLabel="Back to Parent Portal"
        actions={
          isLoading ? (
            <Skeleton className="h-8 w-40 rounded-md" />
          ) : submission && !isPurged ? (
            <a
              href={api.getAnnotatedPdfUrl(submission.id)}
              target="_blank"
              rel="noreferrer"
              className="notion-btn-utility !min-h-8 h-8 px-3 text-xs"
            >
              <Download className="h-3.5 w-3.5 text-primary" />
              <span>Download Graded PDF</span>
              {retentionDays != null && (
                <span className="text-[11px] text-ink-muted font-mono tabular-nums">({retentionDays}d)</span>
              )}
            </a>
          ) : null
        }
      />

      <FeatureCard className="p-4 sm:p-5 rounded-lg">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="notion-heading-3 text-ink truncate">
                {(submission as any)?.exam?.title || (submission as any)?.exam_title || "Examination Answer Sheet"}
              </h1>
              {submission?.roll_number && (
                <span className="font-mono text-xs rounded-xs bg-canvas-soft border border-hairline px-2 py-0.5 text-ink-secondary">
                  {submission.roll_number}
                </span>
              )}
              {formatExamDate(resolveExamDate(submission)) && (
                <span className="text-xs text-ink-muted">{formatExamDate(resolveExamDate(submission))}</span>
              )}
            </div>
            <p className="text-xs text-ink-muted">
              {submission?.student_name}
              {isPurged
                ? " · Scanned pages removed after the 15-day retention window. Question marks remain available."
                : " · Read-only view. Tap a question box to inspect marks and rubric reasoning."}
            </p>
          </div>

          <div className="grid grid-cols-3 gap-3 shrink-0 border-t md:border-t-0 md:border-l border-hairline pt-3 md:pt-0 md:pl-5">
            <div>
              <span className="text-[11px] text-ink-muted block">Marks</span>
              <span className="font-mono tabular-nums text-base font-semibold text-ink">
                {Number(submission?.total_awarded_marks || 0).toFixed(1)}
                <span className="text-xs text-ink-muted font-normal"> / {maxScore}</span>
              </span>
            </div>
            <div>
              <span className="text-[11px] text-ink-muted block">Score</span>
              <span className="inline-flex items-center px-2 py-0.5 rounded-md bg-canvas-soft border border-hairline text-xs font-mono font-semibold text-ink">
                {pct.toFixed(1)}%
              </span>
            </div>
            <div className="flex items-end">
              <span className="inline-flex items-center gap-1.5 rounded-full bg-canvas-soft border border-hairline px-2.5 py-0.5 text-[11px] text-ink-secondary">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                Published
              </span>
            </div>
          </div>
        </div>
      </FeatureCard>

      <div className="grid grid-cols-1 lg:grid-cols-4 gap-4 items-start">
        <div className="lg:col-span-3 h-[380px] sm:h-[540px] md:h-[680px] lg:h-[780px] rounded-lg overflow-hidden border border-hairline bg-surface relative">
          {isLoading || !submission ? (
            <EvaluationViewerSkeleton isStudent />
          ) : isPurged ? (
            <div className="p-5 overflow-x-auto h-full">
              <h2 className="notion-heading-3 text-ink mb-3">Archived Marks Ledger</h2>
              <table className="w-full min-w-[560px] text-left text-xs border-collapse">
                <thead>
                  <tr className="border-b border-hairline text-ink-muted text-[11px]">
                    <th className="py-2.5 px-2">Question</th>
                    <th className="py-2.5 px-2">Awarded</th>
                    <th className="py-2.5 px-2">Max</th>
                    <th className="py-2.5 px-2">Rationale</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-hairline">
                  {answers.map((ans) => (
                    <tr key={ans.id}>
                      <td className="py-2.5 px-2 font-semibold text-ink whitespace-nowrap">{ans.question_id}</td>
                      <td className="py-2.5 px-2 font-mono tabular-nums">{Number(ans.awarded_marks || 0).toFixed(1)}</td>
                      <td className="py-2.5 px-2 font-mono tabular-nums text-ink-muted">{Number(ans.max_marks || 0).toFixed(1)}</td>
                      <td className="py-2.5 px-2 text-ink-secondary">{ans.grading_rationale || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <DocumentViewer
              submissionId={submission.id}
              pageCount={submission.page_count || 1}
              answers={answers}
              onSelectAnswer={(ans) => setSelectedAnswer(ans)}
              onInspectAnswer={(ans) => setSelectedAnswer(ans)}
              selectedAnswerId={selectedAnswer?.id}
              currentPage={currentPage}
              onPageChange={setCurrentPage}
              totalAwardedMarks={submission.total_awarded_marks}
              maxMarks={submission.max_marks}
              readOnly
              isDocumentPurged={isPurged}
              examDate={resolveExamDate(submission)}
            />
          )}
        </div>

        <div className="space-y-4">
          <FeatureCard className="p-4 rounded-lg space-y-3">
            <div className="flex items-center justify-between pb-2.5 border-b border-hairline">
              <h3 className="text-xs font-semibold text-ink">Questions ({answers.length})</h3>
              <span className="text-[11px] text-ink-muted">Tap to inspect</span>
            </div>
            <div className="space-y-1.5 max-h-[560px] overflow-y-auto pr-1">
              {answers.map((ans) => {
                const score = Number(ans.awarded_marks || 0);
                const max = Number(ans.max_marks || 1);
                return (
                  <button
                    key={ans.id}
                    type="button"
                    onClick={() => setSelectedAnswer(ans)}
                    className={`w-full flex items-center justify-between gap-2 p-2.5 rounded-md border text-left transition-colors ${
                      selectedAnswer?.id === ans.id
                        ? "border-primary bg-primary/5"
                        : "border-hairline bg-surface hover:bg-canvas-soft"
                    }`}
                  >
                    <span className="font-mono text-xs font-semibold text-ink">{ans.question_id}</span>
                    <span
                      className={`font-mono tabular-nums text-xs font-semibold ${
                        score >= max ? "text-emerald-700 dark:text-emerald-300" : score > 0 ? "text-ink" : "text-rose-700 dark:text-rose-300"
                      }`}
                    >
                      {score.toFixed(1)} / {max}m
                    </span>
                  </button>
                );
              })}
            </div>
          </FeatureCard>

          <div className="rounded-lg border border-hairline bg-canvas-soft p-3.5 text-[11px] text-ink-muted space-y-1.5">
            <div className="flex items-center gap-1.5 font-semibold text-ink text-xs">
              <ShieldCheck className="h-3.5 w-3.5 text-primary" />
              Read-only parent access
            </div>
            <p className="leading-relaxed">
              Revaluation requests can only be filed by the student from their own account.
            </p>
          </div>
        </div>
      </div>

      {drawerRendered && displayAnswer && (
        <div
          ref={backdropRef}
          className={`fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/40 p-0 sm:p-4 transition-opacity duration-[340ms] ease-[cubic-bezier(0.22,1,0.36,1)] ${
            drawerVisible ? "opacity-100" : "opacity-0 pointer-events-none"
          }`}
          onClick={() => setSelectedAnswer(null)}
        >
          <div
            ref={sheetRef}
            className={`w-full sm:max-w-lg max-h-[85vh] overflow-y-auto rounded-t-xl sm:rounded-lg bg-surface border border-hairline shadow-xl p-4 space-y-3 transition-all duration-[340ms] ease-[cubic-bezier(0.22,1,0.36,1)] will-change-transform ${
              drawerVisible
                ? "translate-y-0 sm:scale-100 opacity-100"
                : "translate-y-full sm:translate-y-4 sm:scale-95 opacity-0"
            }`}
            onClick={(e) => e.stopPropagation()}
          >
            {/* Mobile Drawer Drag Handle Pill */}
            <div
              {...handleProps}
              data-drawer-handle="true"
              className="sm:hidden flex justify-center pt-0.5 pb-1.5 cursor-grab active:cursor-grabbing touch-none"
            >
              <div className="w-10 h-1 rounded-full bg-hairline" />
            </div>

            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-ink">Question {displayAnswer.question_id}</h3>
              <button type="button" onClick={() => setSelectedAnswer(null)} className="p-1 text-ink-muted hover:text-ink" aria-label="Close">
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex items-center gap-3 text-xs">
              <span className="font-mono tabular-nums font-semibold text-ink">
                {Number(displayAnswer.awarded_marks || 0).toFixed(1)} / {Number(displayAnswer.max_marks || 0).toFixed(1)}
              </span>
              {displayAnswer.page_number ? (
                <span className="text-ink-muted">Page {displayAnswer.page_number}</span>
              ) : null}
            </div>

            {displayAnswer.question_text && (
              <div className="text-xs text-ink-secondary">
                <p className="text-[11px] font-semibold text-ink-muted uppercase tracking-wide mb-1">Question</p>
                {displayAnswer.question_text}
              </div>
            )}

            <div className="text-xs text-ink-secondary">
              <p className="text-[11px] font-semibold text-ink-muted uppercase tracking-wide mb-1">Evaluation</p>
              {displayAnswer.grading_rationale || "Evaluated against the approved rubric."}
            </div>

            {displayAnswer.criterion_scores?.length > 0 && (
              <div className="space-y-2">
                <p className="text-[11px] font-semibold text-ink-muted uppercase tracking-wide">
                  Criteria-wise Evaluation
                </p>
                <div className="space-y-1.5">
                  {displayAnswer.criterion_scores.map((c: any, idx: number) => {
                    const awarded = Number(c.awarded_marks ?? 0);
                    const max = Number(c.max_marks ?? 0);
                    const isFull = max > 0 && awarded >= max;
                    const label =
                      c.criterion_name ||
                      c.name ||
                      c.description ||
                      c.criterion_id ||
                      `Criterion ${idx + 1}`;
                    const detail =
                      c.description && c.description !== label ? c.description : null;
                    const evidence = c.evidence || c.feedback || null;
                    return (
                      <div
                        key={c.id || idx}
                        className="rounded-md border border-hairline bg-canvas-soft p-2.5 space-y-1 text-xs"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <span className="font-medium text-ink leading-snug">{label}</span>
                          <span
                            className={`font-mono tabular-nums font-semibold shrink-0 px-1.5 py-0.5 rounded text-[11px] ${
                              isFull
                                ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                                : "bg-amber-500/10 text-amber-600 dark:text-amber-400"
                            }`}
                          >
                            {awarded.toFixed(1)} / {max.toFixed(1)}
                          </span>
                        </div>
                        {detail && <p className="text-[11px] text-ink-muted leading-snug">{detail}</p>}
                        {evidence && (
                          <p className="text-[11px] text-ink-secondary leading-snug">{evidence}</p>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {displayAnswer.revaluation && (
              <div className="rounded-md border border-hairline bg-canvas-soft p-2.5 text-[11px] text-ink-secondary space-y-0.5">
                <p className="font-semibold text-ink flex items-center gap-1.5">
                  {displayAnswer.revaluation.status === "RESOLVED" ? (
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
                  ) : (
                    <Clock className="h-3.5 w-3.5 text-amber-500" />
                  )}
                  Revaluation {displayAnswer.revaluation.status?.replace("_", " ").toLowerCase()}
                </p>
                {displayAnswer.revaluation.reviewer_notes && <p>{displayAnswer.revaluation.reviewer_notes}</p>}
              </div>
            )}

            <div className="pt-1 border-t border-hairline">
              <Link href="/parent/portal" className="text-[11px] text-primary hover:underline">
                Back to published exams
              </Link>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
