"use client";

import React, { useState, useEffect, useMemo } from "react";
import {
  RotateCcw,
  ShieldCheck,
  CheckCircle2,
  Award,
  Image as ImageIcon,
  Sliders,
  User,
  Edit3,
  FileText,
  HelpCircle,
} from "lucide-react";
import { GradedAnswer, CriterionScore } from "@/lib/types";
import { api } from "@/lib/api";
import { syncCriteriaOnTotalChange, distributeTotalAcrossCriteria } from "@/lib/criteriaSync";
import {
  answerDisplayLabel,
  canonicalQuestionKey,
  parseQuestionIds,
  tokenForAnswer,
} from "@/lib/revaluationTokens";
import { ModalCard, MathText, KatexTextarea, useConfirm } from "./ui";
import { ClippedAnswerCrop } from "./ClippedAnswerCrop";
import { useToast } from "@/lib/ToastContext";

interface AdminRevaluationModalProps {
  submissionId: string;
  answer: GradedAnswer | null;
  isOpen: boolean;
  onClose: () => void;
  revaluationRequest?: any;
  questionDecision?: any;
  studentName?: string;
  rollNumber?: string;
  examTitle?: string;
  onStartAdjustBox?: (answerId: string) => void;
  onResolved?: (
    requestId: string,
    decision: "MARKS_REVISED" | "MARKS_UPHELD",
    revisedMarks: number,
    notes: string
  ) => void;
}

export function AdminRevaluationModal({
  submissionId,
  answer,
  isOpen,
  onClose,
  revaluationRequest,
  questionDecision,
  studentName,
  rollNumber,
  examTitle,
  onStartAdjustBox,
  onResolved,
}: AdminRevaluationModalProps) {
  const { toast } = useToast();
  const { confirm } = useConfirm();
  const [isUpholdingRemaining, setIsUpholdingRemaining] = useState(false);

  const [decision, setDecision] = useState<"MARKS_REVISED" | "MARKS_UPHELD">("MARKS_REVISED");
  const [revisedMarks, setRevisedMarks] = useState<number>(0);
  const [criterionScores, setCriterionScores] = useState<CriterionScore[]>([]);
  const [reviewerNotes, setReviewerNotes] = useState<string>("");
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [selectedRegionIndex, setSelectedRegionIndex] = useState(0);

  const requestedTokens = useMemo(
    () => parseQuestionIds(revaluationRequest?.question_ids_json),
    [revaluationRequest?.question_ids_json]
  );
  const activeQuestionToken = useMemo(() => {
    if (questionDecision?.question_id) return String(questionDecision.question_id);
    const matched = tokenForAnswer(
      requestedTokens,
      answer?.question_id,
      answer?.subquestion_id
    );
    return matched || (answer ? answerDisplayLabel(answer) : null);
  }, [questionDecision, requestedTokens, answer]);
  const matchingDecision = useMemo(() => {
    if (questionDecision?.question_id) return questionDecision;
    const decisions = Array.isArray(revaluationRequest?.question_decisions)
      ? revaluationRequest.question_decisions
      : [];
    const key = canonicalQuestionKey(activeQuestionToken);
    return (
      decisions.find(
        (d: any) => canonicalQuestionKey(d.question_id) === key
      ) || null
    );
  }, [
    questionDecision,
    revaluationRequest?.question_decisions,
    activeQuestionToken,
  ]);

  // Cleanly initialize and reset form and region selection when modal opens or answer changes
  useEffect(() => {
    if (isOpen) {
      setSelectedRegionIndex(0);
      setIsSubmitting(false);
      if (answer) {
        setRevisedMarks(Number(answer.awarded_marks || 0));
        setCriterionScores(
          Array.isArray(answer.criterion_scores)
            ? answer.criterion_scores.map((c) => ({ ...c }))
            : []
        );
      }
      if (matchingDecision) {
        setDecision(matchingDecision.decision || "MARKS_REVISED");
        setReviewerNotes(matchingDecision.reviewer_notes || "");
      } else if (revaluationRequest) {
        setDecision(revaluationRequest.decision || "MARKS_REVISED");
        setReviewerNotes(revaluationRequest.reviewer_notes || "");
      } else {
        setDecision("MARKS_REVISED");
        setReviewerNotes("");
      }
    }
  }, [isOpen, answer, revaluationRequest, matchingDecision]);

  const allRegions = useMemo(() => {
    if (!answer) return [];
    if (Array.isArray(answer.regions) && answer.regions.length > 0) {
      return answer.regions;
    }
    if ((answer as any).x !== undefined && (answer as any).width !== undefined) {
      return [
        {
          id: answer.id,
          page_number: answer.page_number || 1,
          x: (answer as any).x,
          y: (answer as any).y,
          width: (answer as any).width,
          height: (answer as any).height,
        },
      ];
    }
    return [];
  }, [answer]);

  const activeRegion = allRegions[selectedRegionIndex] || allRegions[0] || null;
  const activePage = activeRegion?.page_number || answer?.page_number || 1;

  if (!isOpen || !answer) return null;

  const baseReval = answer.revaluation || revaluationRequest;
  const reval = matchingDecision
    ? {
        ...(revaluationRequest || baseReval || {}),
        status: "RESOLVED",
        decision: matchingDecision.decision,
        reviewer_notes: matchingDecision.reviewer_notes,
        resolved_at: matchingDecision.resolved_at,
      }
    : baseReval;
  const isResolved = Boolean(matchingDecision) || Boolean(reval && reval.status === "RESOLVED");
  const isFlaggedForReval = !isResolved && Boolean(
    reval && (reval.status === "SUBMITTED" || reval.status === "UNDER_REVIEW")
  );

  const scorePct =
    answer.max_marks > 0
      ? Math.round((Number(answer.awarded_marks || 0) / Number(answer.max_marks)) * 100)
      : 0;

  const criteriaSum = criterionScores.reduce((sum, c) => sum + Number(c.awarded_marks || 0), 0);
  const hasCriteriaMismatch =
    criterionScores.length > 0 && Math.abs(criteriaSum - Number(revisedMarks || 0)) > 0.01;

  const handleRevisedMarksChange = (rawVal: number) => {
    const clamped = Math.max(0, Math.min(Number.isFinite(rawVal) ? rawVal : 0, Number(answer.max_marks || 0)));
    setRevisedMarks(clamped);
    setCriterionScores((prev) => syncCriteriaOnTotalChange(prev, clamped, Number(answer.max_marks || 0)));
  };

  const handleCriterionChange = (criterionId: string, rawMarks: number) => {
    const updated = criterionScores.map((c) =>
      c.criterion_id === criterionId
        ? { ...c, awarded_marks: Math.max(0, Math.min(Number.isFinite(rawMarks) ? rawMarks : 0, Number(c.max_marks || 0))) }
        : c
    );
    setCriterionScores(updated);
    const totalCrit = updated.reduce((sum, c) => sum + Number(c.awarded_marks || 0), 0);
    setRevisedMarks(Math.min(totalCrit, Number(answer.max_marks || 0)));
  };

  const handleResolveSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reval || !reval.id) {
      toast.error("No active revaluation request associated with this question.", {
        title: "Missing Request",
      });
      return;
    }
    if (!reviewerNotes.trim()) {
      toast.warning("Please provide official evaluator audit notes before committing.", {
        title: "Notes Required",
      });
      return;
    }

    setIsSubmitting(true);
    try {
      const revisedAnswers =
        decision === "MARKS_REVISED"
          ? [
            {
              question_id: answer.question_id,
              subquestion_id: answer.subquestion_id,
              revised_marks: Number(revisedMarks),
              comment: reviewerNotes.trim(),
              criterion_scores:
                criterionScores.length > 0
                  ? criterionScores.map((c) => ({
                      criterion_id: c.criterion_id,
                      awarded_marks: Number(c.awarded_marks || 0),
                    }))
                  : undefined,
            },
          ]
          : undefined;

      await api.resolveRevaluation(reval.id, {
        decision,
        reviewer_notes: reviewerNotes.trim(),
        question_id: activeQuestionToken || undefined,
        revised_answers: revisedAnswers,
      });

      const outcomeText =
        decision === "MARKS_REVISED"
          ? `Marks revised to ${revisedMarks} / ${answer.max_marks}`
          : "Original score upheld";

      toast.success(`Question ${answer.question_id}: ${outcomeText}`, {
        title: "Revaluation Finalized",
        duration: 4000,
      });

      if (onResolved) {
        onResolved(reval.id, decision, Number(revisedMarks), reviewerNotes.trim());
      }

      onClose();
    } catch (err: any) {
      toast.error(err.message || "Failed to resolve revaluation request.", {
        title: "Resolution Failed",
      });
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleAdjustBoxClick = () => {
    if (onStartAdjustBox) {
      onStartAdjustBox(answer.id);
    }
    onClose();
  };

  return (
    <ModalCard
      isOpen={isOpen}
      onClose={onClose}
      title={`Revaluation Desk • ${activeQuestionToken || answer.question_id}`}
      maxWidth="max-w-lg lg:max-w-5xl"
    >
      <div className="space-y-4 text-xs">
        {/* Header Metadata Banner */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3.5 rounded-lg bg-canvas-soft border border-hairline">
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <span className="font-mono text-xs font-semibold bg-surface border border-hairline px-2 py-0.5 rounded-xs text-ink">
                {answer.question_id}
              </span>
              {rollNumber && (
                <span className="text-xs text-ink-muted">
                  Roll: <strong className="text-ink font-medium">{rollNumber}</strong>
                </span>
              )}
              {studentName && (
                <span className="text-xs text-ink-muted hidden sm:inline">
                  • {studentName}
                </span>
              )}
            </div>
            <div className="text-base sm:text-lg font-bold text-ink font-mono mt-1.5 tabular-nums">
              Current Marks: {Number(answer.awarded_marks || 0).toFixed(1)}{" "}
              <span className="text-xs font-normal text-ink-muted">/ {answer.max_marks} marks</span>
              <span className="text-xs font-semibold text-ink-secondary ml-2 font-sans">
                ({scorePct}%)
              </span>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {isFlaggedForReval ? (
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-medium bg-surface text-ink border border-hairline">
                <span className="h-2 w-2 rounded-full bg-[#dd5b00] shrink-0" />
                <span>Appeal Pending</span>
              </span>
            ) : isResolved ? (
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-medium bg-surface text-ink border border-hairline">
                <span
                  className={`h-2 w-2 rounded-full shrink-0 ${
                    reval.decision === "MARKS_REVISED" ? "bg-[#1aae39]" : "bg-ink-muted"
                  }`}
                />
                <span>{reval.decision === "MARKS_REVISED" ? "Marks Revised" : "Marks Upheld"}</span>
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 text-xs font-medium text-ink-muted bg-surface px-2.5 py-1 rounded-md border border-hairline">
                Standard Question
              </span>
            )}
          </div>
        </div>

        {/* Desktop 2-column layout (mobile remains single-column vertical stack) */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 lg:gap-5 items-start">
        <div className="lg:col-span-6 space-y-4">

        {/* Student Grievance Reason Callout */}
        {reval && reval.student_reason && (
          <div className="p-3.5 rounded-lg bg-canvas-soft border border-hairline space-y-1.5">
            <div className="flex items-center justify-between font-semibold text-xs text-ink">
              <span className="flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-[#dd5b00] shrink-0" />
                <User className="h-3.5 w-3.5 text-ink-secondary" />
                <span>Student Academic Grievance</span>
              </span>
              <span className="text-[11px] font-medium text-ink-muted">
                Submitted by student
              </span>
            </div>
            <div className="text-xs text-ink-secondary leading-relaxed bg-surface p-2.5 rounded-xs border border-hairline overflow-x-auto">
              <MathText text={reval.student_reason} rich />
            </div>
          </div>
        )}

        {/* Bounding Box Verification & Adjustment Card */}
        <div className="p-3.5 rounded-lg bg-surface border border-hairline space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 font-semibold text-xs text-ink">
              <Sliders className="h-3.5 w-3.5 text-primary" />
              <span>Bounding Box Region Verification</span>
            </div>
            <span className="text-xs text-ink-muted shrink-0">
              Page {answer.page_number || 1} • {answer.regions?.length || 1} Region(s)
            </span>
          </div>

          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-canvas-soft p-3 rounded-md border border-hairline">
            <div className="text-xs text-ink-secondary leading-snug">
              <p className="font-semibold text-ink">Did AI misplace the answer boundary?</p>
              <p className="text-ink-muted mt-0.5">
                Activate interactive drag handles directly on the PDF canvas to resize or reposition.
              </p>
            </div>

            <button
              type="button"
              onClick={handleAdjustBoxClick}
              className="notion-btn-utility text-primary shrink-0 w-full sm:w-auto"
            >
              <Edit3 className="h-3.5 w-3.5" />
              <span>Adjust Box on Canvas</span>
            </button>
          </div>
        </div>

        {/* Question Statement */}
        {answer.question_text && (
          <div className="space-y-1.5">
            <div className="font-semibold text-ink flex items-center gap-1.5 text-xs">
              <HelpCircle className="h-3.5 w-3.5 text-primary" />
              <span>Question Statement</span>
            </div>
            <div className="rounded-md bg-canvas-soft border border-hairline p-3 text-xs text-ink leading-relaxed overflow-x-auto">
              <MathText text={answer.question_text} />
            </div>
          </div>
        )}

        {/* Student Handwriting Crop Preview (with Multi-Page/Part Support) */}
        <div className="space-y-2 rounded-lg border border-hairline bg-surface p-3">
          <div className="flex items-center justify-between text-ink-muted">
            <span className="font-semibold flex items-center gap-1.5 text-xs text-ink">
              <ImageIcon className="h-3.5 w-3.5 text-primary" />
              <span>Detected Student Handwriting</span>
            </span>
            <div className="flex items-center gap-2">
              {allRegions.length > 1 && (
                <span className="text-[11px] font-mono text-ink-muted">
                  Part {selectedRegionIndex + 1}/{allRegions.length} • Page {activePage}
                </span>
              )}
              <span className="text-[11px] text-ink-muted">Crop Region</span>
            </div>
          </div>

          {/* Multi-Page / Multi-Part Region Selector Tabs */}
          {allRegions.length > 1 && (
            <div className="flex items-center gap-1.5 overflow-x-auto pb-1 no-scrollbar pt-0.5">
              {allRegions.map((reg, rIdx) => {
                const isSelected = selectedRegionIndex === rIdx;
                return (
                  <button
                    key={reg.id || rIdx}
                    type="button"
                    onClick={() => setSelectedRegionIndex(rIdx)}
                    className={`min-h-0 h-7 px-2.5 rounded-md text-xs font-medium whitespace-nowrap shrink-0 cursor-pointer ${
                      isSelected ? "notion-btn-primary" : "notion-btn-utility text-ink-secondary"
                    }`}
                  >
                    Part {rIdx + 1} (Page {reg.page_number || 1})
                  </button>
                );
              })}
            </div>
          )}

          <div className="rounded-md border border-hairline bg-canvas-soft p-2 overflow-hidden flex items-center justify-center max-h-52">
            <ClippedAnswerCrop
              submissionId={submissionId}
              pageNumber={activePage}
              region={activeRegion}
              alt={`Crop of Question ${answer.question_id}${allRegions.length > 1 ? ` - Part ${selectedRegionIndex + 1}` : ""}`}
              maxContainerHeight="200px"
            />
          </div>

          {allRegions.length > 1 && (
            <p className="text-[11px] text-ink-muted leading-tight">
              Showing Part {selectedRegionIndex + 1} of {allRegions.length} (Page {activePage}). Tap tabs above to switch pages.
            </p>
          )}
        </div>

        {/* Extracted Student Text */}
        <div className="space-y-1.5">
          <div className="font-semibold text-ink flex items-center gap-1.5 text-xs">
            <FileText className="h-3.5 w-3.5 text-primary" />
            <span>Extracted Student Text</span>
          </div>
          <div className="rounded-md bg-canvas-soft border border-hairline p-3 text-ink-secondary text-xs leading-relaxed max-h-40 overflow-y-auto overflow-x-auto">
            {answer.extracted_text ? (
              <MathText text={answer.extracted_text} rich />
            ) : (
              <span className="italic text-ink-muted">No transcribed student text available.</span>
            )}
          </div>
        </div>

        </div>

        <div className="lg:col-span-6 space-y-4">

        {/* Rubric Commentary & Grading Feedback */}
        <div className="space-y-1.5">
          <div className="font-semibold text-ink flex items-center gap-1.5 text-xs">
            <Award className="h-3.5 w-3.5 text-primary" />
            <span>Grading Rationale &amp; Remarks</span>
          </div>
          <div className="rounded-md bg-canvas-soft border border-hairline p-3 text-ink-secondary text-xs leading-relaxed overflow-x-auto">
            {answer.grading_rationale || answer.feedback ? (
              <MathText text={String(answer.grading_rationale || answer.feedback)} rich />
            ) : (
              <span className="italic text-ink-muted">No specific rubric remarks recorded.</span>
            )}
          </div>
        </div>

        {/* Evaluator Resolution Form (100% Human, ZERO AI) */}
        <div className="pt-3 border-t border-hairline space-y-3">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-ink">
            <ShieldCheck className="h-4 w-4 text-primary" />
            <span>Evaluator Resolution</span>
          </div>

          {isResolved ? (
            <div className="p-3.5 rounded-lg bg-canvas-soft border border-hairline text-xs text-ink space-y-1.5">
              <div className="font-semibold flex items-center gap-1.5">
                <CheckCircle2 className="h-4 w-4 text-[#1aae39]" />
                <span>Question {activeQuestionToken || answer.question_id} Formally Resolved</span>
              </div>
              <p className="text-ink-secondary">
                Decision: <strong className="text-ink">{reval.decision || "MARKS_REVISED"}</strong>
                {matchingDecision?.revised_marks != null && (
                  <span className="ml-2 font-mono">
                    · Final marks {Number(matchingDecision.revised_marks).toFixed(1)} / {answer.max_marks}
                  </span>
                )}
              </p>
              {reval.reviewer_notes && (
                <div className="text-xs bg-surface p-2.5 rounded-xs border border-hairline text-ink-secondary overflow-x-auto space-y-1">
                  <span className="font-medium text-ink block">Notes</span>
                  <MathText text={reval.reviewer_notes} rich />
                </div>
              )}
              {revaluationRequest && !revaluationRequest.fully_resolved && (
                <p className="text-[11px] text-ink-muted">
                  {revaluationRequest.resolved_question_count ?? 0} of{" "}
                  {revaluationRequest.total_question_count ?? 0} challenged questions decided.
                  Other questions stay pending until faculty review them.
                </p>
              )}
            </div>
          ) : (
            <form onSubmit={handleResolveSubmit} className="space-y-3">
              {/* Decision Choice */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <button
                  type="button"
                  onClick={() => setDecision("MARKS_REVISED")}
                  className={`p-3 rounded-lg border text-left text-xs transition-colors cursor-pointer ${
                    decision === "MARKS_REVISED"
                      ? "bg-primary/[0.04] border-primary text-ink ring-1 ring-primary/25"
                      : "bg-surface border-hairline text-ink-muted hover:bg-canvas-soft"
                  }`}
                >
                  <div className="font-semibold text-ink flex items-center gap-1.5">
                    <span className="h-2 w-2 rounded-full bg-[#1aae39] shrink-0" />
                    <span>Revise Marks</span>
                  </div>
                  <div className="text-[11px] font-normal text-ink-muted mt-0.5">
                    Adjust score &amp; republish paper
                  </div>
                </button>

                <button
                  type="button"
                  onClick={() => setDecision("MARKS_UPHELD")}
                  className={`p-3 rounded-lg border text-left text-xs transition-colors cursor-pointer ${
                    decision === "MARKS_UPHELD"
                      ? "bg-primary/[0.04] border-primary text-ink ring-1 ring-primary/25"
                      : "bg-surface border-hairline text-ink-muted hover:bg-canvas-soft"
                  }`}
                >
                  <div className="font-semibold text-ink flex items-center gap-1.5">
                    <span className="h-2 w-2 rounded-full bg-primary shrink-0" />
                    <span>Uphold Original Score</span>
                  </div>
                  <div className="text-[11px] font-normal text-ink-muted mt-0.5">
                    Confirm score is accurate
                  </div>
                </button>
              </div>

              {/* Revised Marks Input if MARKS_REVISED */}
              {decision === "MARKS_REVISED" && (
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between gap-3 p-3 rounded-lg bg-canvas-soft border border-hairline">
                    <div>
                      <label className="font-semibold text-ink text-xs block">
                        New Awarded Marks
                      </label>
                      <span className="text-[11px] text-ink-muted">
                        Max marks for question: {answer.max_marks}
                      </span>
                    </div>

                    <div className="flex items-center gap-2 shrink-0">
                      <input
                        type="number"
                        step="0.5"
                        min="0"
                        max={answer.max_marks}
                        required
                        value={revisedMarks}
                        onChange={(e) => handleRevisedMarksChange(parseFloat(e.target.value) || 0)}
                        className="w-20 sm:w-24 rounded-xs border border-hairline bg-surface px-2.5 py-1.5 text-sm font-mono font-semibold text-ink focus:border-primary focus:outline-none text-center tabular-nums"
                      />
                      <span className="font-mono text-xs text-ink-muted font-medium">
                        / {answer.max_marks}
                      </span>
                    </div>
                  </div>

                  {criterionScores.length > 0 && (
                    <div className="space-y-2 p-3 rounded-lg bg-canvas-soft/60 border border-hairline">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[11px] font-semibold text-ink">
                          Criteria-wise Breakdown
                        </span>
                        {hasCriteriaMismatch && (
                          <div className="flex items-center gap-2">
                            <span className="text-[11px] font-medium text-amber-700 dark:text-amber-300 tabular-nums">
                              Criteria sum ({criteriaSum}) &ne; final ({revisedMarks})
                            </span>
                            <button
                              type="button"
                              onClick={() =>
                                setCriterionScores((prev) =>
                                  distributeTotalAcrossCriteria(prev, Number(revisedMarks || 0))
                                )
                              }
                              className="notion-btn-utility h-6 px-2 text-[10px] font-medium"
                            >
                              Auto-distribute
                            </button>
                          </div>
                        )}
                      </div>
                      <div className="space-y-1.5">
                        {criterionScores.map((c) => (
                          <div
                            key={c.criterion_id}
                            className="flex flex-col sm:flex-row sm:items-start justify-between gap-2 p-2.5 rounded-md bg-surface border border-hairline"
                          >
                            <div className="min-w-0 flex-1 space-y-1">
                              <div>
                                <span className="font-mono text-[11px] font-semibold text-primary mr-1.5">
                                  {c.criterion_id}
                                </span>
                                <span className="text-[11px] text-ink font-medium">
                                  <MathText text={c.description} />
                                </span>
                              </div>
                              {c.evidence && (
                                <div className="text-[11px] text-ink-secondary leading-relaxed overflow-x-auto">
                                  <span className="font-medium text-ink-muted">Evidence: </span>
                                  <span className="italic">
                                    <MathText text={c.evidence} />
                                  </span>
                                </div>
                              )}
                            </div>
                            <div className="flex items-center gap-1.5 shrink-0 self-end sm:self-center">
                              <input
                                type="number"
                                step="0.5"
                                min="0"
                                max={c.max_marks}
                                value={c.awarded_marks}
                                onChange={(e) =>
                                  handleCriterionChange(c.criterion_id, parseFloat(e.target.value) || 0)
                                }
                                className="w-16 rounded-xs border border-hairline bg-canvas-soft px-2 py-1 text-center font-mono text-xs font-semibold text-ink focus:border-primary focus:outline-none tabular-nums"
                              />
                              <span className="font-mono text-[11px] text-ink-muted">/ {c.max_marks}</span>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* Evaluator Notes Textarea with KaTeX Editor & Preview Canvas */}
              <KatexTextarea
                label="Official Evaluator Audit Notes / Rationale"
                required
                rows={3}
                maxHeight={220}
                placeholder="Explain justification (KaTeX supported, e.g. Correct formula $E = h\\nu$ step identified, awarded +1.0 mark)..."
                value={reviewerNotes}
                onChange={setReviewerNotes}
              />

              <div className="grid grid-cols-2 sm:flex sm:items-center sm:justify-between gap-2.5 pt-3 border-t border-hairline">
                <button
                  type="button"
                  onClick={onClose}
                  className="notion-btn-utility w-full sm:w-auto"
                >
                  Cancel
                </button>

                <div className="flex flex-wrap items-center justify-end gap-2">
                  {(() => {
                    if (!revaluationRequest || revaluationRequest.fully_resolved) return null;
                    const remCount = Math.max(
                      0,
                      Number(revaluationRequest.total_question_count ?? 0) -
                        Number(revaluationRequest.resolved_question_count ?? 0)
                    );
                    if (remCount < 2) return null;
                    const otherCount = Math.max(0, remCount - 1);
                    const qLabel = activeQuestionToken || answer.question_id;

                    if (decision === "MARKS_REVISED") {
                      return (
                        <button
                          type="button"
                          disabled={isSubmitting || isUpholdingRemaining || !reviewerNotes.trim()}
                          onClick={async () => {
                            if (!reval || !reval.id) {
                              toast.error("No active revaluation request associated with this question.", {
                                title: "Missing Request",
                              });
                              return;
                            }
                            if (!reviewerNotes.trim()) {
                              toast.warning("Please provide official evaluator audit notes before committing.", {
                                title: "Notes Required",
                              });
                              return;
                            }
                            const ok = await confirm({
                              title: `Revise ${qLabel} & Uphold Other ${otherCount} Question${otherCount === 1 ? "" : "s"}?`,
                              message: `${qLabel} will be revised to ${Number(revisedMarks)} / ${answer.max_marks} marks with your audit notes, and the remaining ${otherCount} undecided question${otherCount === 1 ? "" : "s"} will be marked as Marks Upheld to close the appeal.`,
                              confirmText: `Revise & Uphold (${otherCount})`,
                              variant: "primary",
                            });
                            if (!ok) return;
                            setIsUpholdingRemaining(true);
                            try {
                              await api.resolveRevaluation(reval.id, {
                                decision: "MARKS_REVISED",
                                reviewer_notes: reviewerNotes.trim(),
                                question_id: activeQuestionToken || undefined,
                                revised_answers: [
                                  {
                                    question_id: answer.question_id,
                                    subquestion_id: answer.subquestion_id,
                                    revised_marks: Number(revisedMarks),
                                    comment: reviewerNotes.trim(),
                                    criterion_scores:
                                      criterionScores.length > 0
                                        ? criterionScores.map((c) => ({
                                            criterion_id: c.criterion_id,
                                            awarded_marks: Number(c.awarded_marks || 0),
                                          }))
                                        : undefined,
                                  },
                                ],
                              });

                              try {
                                await api.upholdRemainingRevaluation(reval.id);
                              } catch (upholdErr: any) {
                                toast.error(
                                  upholdErr?.message ||
                                    `${qLabel} was revised, but upholding the remaining ${otherCount} question(s) failed.`,
                                  { title: "Partial Update" }
                                );
                                onResolved?.(
                                  reval.id,
                                  "MARKS_REVISED",
                                  Number(revisedMarks),
                                  reviewerNotes.trim()
                                );
                                return;
                              }

                              toast.success(
                                `Revised ${qLabel} to ${revisedMarks} / ${answer.max_marks} and upheld remaining ${otherCount} question(s).`,
                                { title: "Appeal Resolved" }
                              );
                              onResolved?.(
                                reval.id,
                                "MARKS_REVISED",
                                Number(revisedMarks),
                                reviewerNotes.trim()
                              );
                              onClose();
                            } catch (err: any) {
                              toast.error(err?.message || "Failed to revise question marks.");
                            } finally {
                              setIsUpholdingRemaining(false);
                            }
                          }}
                          className="notion-btn-utility w-full sm:w-auto disabled:opacity-50"
                        >
                          {isUpholdingRemaining
                            ? "Finalizing..."
                            : `Revise ${qLabel} & Uphold Other (${otherCount})`}
                        </button>
                      );
                    }

                    return (
                      <button
                        type="button"
                        disabled={isSubmitting || isUpholdingRemaining}
                        onClick={async () => {
                          const ok = await confirm({
                            title: `Uphold Remaining ${remCount} Questions?`,
                            message:
                              "All undecided questions on this appeal will be marked as Marks Upheld with no change, and the appeal will be closed with a single summary notification.",
                            confirmText: `Uphold ${remCount} Questions`,
                            variant: "primary",
                          });
                          if (!ok) return;
                          setIsUpholdingRemaining(true);
                          try {
                            await api.upholdRemainingRevaluation(reval.id);
                            toast.success(
                              `Upheld remaining ${remCount} question(s) and closed appeal.`,
                              { title: "Appeal Resolved" }
                            );
                            onResolved?.(
                              reval.id,
                              "MARKS_UPHELD",
                              answer.awarded_marks,
                              "Original evaluation upheld for remaining questions."
                            );
                            onClose();
                          } catch (err: any) {
                            toast.error(err?.message || "Failed to uphold remaining questions.");
                          } finally {
                            setIsUpholdingRemaining(false);
                          }
                        }}
                        className="notion-btn-utility w-full sm:w-auto disabled:opacity-50"
                      >
                        {isUpholdingRemaining
                          ? "Closing..."
                          : `Uphold All Remaining (${remCount})`}
                      </button>
                    );
                  })()}

                  <button
                    type="submit"
                    disabled={isSubmitting || isUpholdingRemaining || !reviewerNotes.trim()}
                    className="notion-btn-primary w-full sm:w-auto disabled:opacity-50"
                  >
                    {isSubmitting ? "Finalizing..." : "Finalize & Publish"}
                  </button>
                </div>
              </div>
            </form>
          )}
        </div>
        </div>
        </div>
      </div>
    </ModalCard>
  );
}
