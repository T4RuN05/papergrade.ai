"use client";

import React, { useState, useMemo, useEffect } from "react";
import Link from "next/link";
import {
  RotateCcw,
  ShieldCheck,
  CheckCircle2,
  Award,
  Image as ImageIcon,
  ChevronDown,
  ChevronUp,
  Sliders,
  Cpu,
  Clock,
  Lock,
} from "lucide-react";
import { GradedAnswer } from "@/lib/types";
import { api } from "@/lib/api";
import { BadgePill, ModalCard, StickerColor, MathText, KatexTextarea } from "./ui";
import { ClippedAnswerCrop } from "./ClippedAnswerCrop";
import { useToast } from "@/lib/ToastContext";
import { RevaluationWindowPill } from "./student/RevaluationWindowPill";
import {
  answerQuestionToken,
  decisionForAnswer,
  parseQuestionIds,
  pendingQuestionTokens,
  resolvedQuestionTokens,
  tokenForAnswer,
} from "@/lib/revaluationTokens";

interface StudentQuestionModalProps {
  submissionId: string;
  answer: GradedAnswer | null;
  isOpen: boolean;
  onClose: () => void;
  onRevaluationSubmitted?: (answerId: string, revalData: any) => void;
  revaluationWindowOpen?: boolean | null;
  revaluationClosesAt?: string | null;
  revaluationSecondsRemaining?: number | null;
  revaluationRequests?: any[];
  readOnly?: boolean;
}

export function StudentQuestionModal({
  submissionId,
  answer,
  isOpen,
  onClose,
  onRevaluationSubmitted,
  revaluationWindowOpen,
  revaluationClosesAt,
  revaluationSecondsRemaining,
  revaluationRequests,
  readOnly = false,
}: StudentQuestionModalProps) {
  const { toast } = useToast();
  const [revalReason, setRevalReason] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [showAppealForm, setShowAppealForm] = useState(false);
  const [showFullCrop, setShowFullCrop] = useState(false);
  const [selectedRegionIndex, setSelectedRegionIndex] = useState(0);

  // Pristine reset of all interactive states (appeal form expansion, grievance text, crop expansion, region index)
  // whenever the modal opens or a different answer is inspected
  useEffect(() => {
    if (isOpen) {
      setSelectedRegionIndex(0);
      setShowFullCrop(false);
      setShowAppealForm(false);
      setRevalReason("");
      setIsSubmitting(false);
    }
  }, [isOpen, answer]);

  const handleClose = () => {
    setShowAppealForm(false);
    setShowFullCrop(false);
    setRevalReason("");
    setIsSubmitting(false);
    onClose();
  };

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

  const scorePct =
    answer.max_marks > 0
      ? Math.round((Number(answer.awarded_marks || 0) / Number(answer.max_marks)) * 100)
      : 0;

  const scoreBadgeColor: StickerColor =
    scorePct >= 75 ? "green" : scorePct >= 50 ? "teal" : scorePct > 0 ? "orange" : "gray";

  const reval = answer.revaluation;
  const hasActiveReval = reval && (reval.status === "SUBMITTED" || reval.status === "UNDER_REVIEW");
  const isRevalResolved = reval && reval.status === "RESOLVED";
  const requestList: any[] = Array.isArray(revaluationRequests)
    ? [...revaluationRequests]
    : [];
  if (reval && !requestList.some((r: any) => r?.id === reval.id)) {
    requestList.push(reval);
  }
  const resolvedTokens = resolvedQuestionTokens(requestList);
  const pendingTokens = pendingQuestionTokens(requestList);
  const resolvedMatchToken = tokenForAnswer(
    resolvedTokens,
    answer.question_id,
    answer.subquestion_id
  );
  const resolvedLocked = Boolean(isRevalResolved) || Boolean(resolvedMatchToken);
  const pendingLocked =
    Boolean(hasActiveReval) ||
    Boolean(tokenForAnswer(pendingTokens, answer.question_id, answer.subquestion_id));
  // A finalized verdict always takes precedence over a newer open duplicate.
  const resolvedRequest =
    requestList.find((r: any) => {
      if (!r) return false;
      if (decisionForAnswer(r, answer)) return true;
      return (
        r.status === "RESOLVED" &&
        (r.id === reval?.id ||
          Boolean(
            tokenForAnswer(
              parseQuestionIds(r?.question_ids_json),
              answer.question_id,
              answer.subquestion_id
            )
          ))
      );
    }) || null;
  const resolvedDecision = decisionForAnswer(resolvedRequest, answer);
  const resolvedReval = resolvedDecision || resolvedRequest || (isRevalResolved ? reval : null);
  const showResolvedBanner = Boolean(resolvedLocked && resolvedReval);
  const showActiveBanner = !resolvedLocked && Boolean(hasActiveReval || pendingLocked);
  const activeReval =
    requestList.find(
      (r: any) =>
        (r?.status === "SUBMITTED" || r?.status === "UNDER_REVIEW") &&
        tokenForAnswer(parseQuestionIds(r?.question_ids_json), answer.question_id, answer.subquestion_id)
    ) ||
    requestList.find(
      (r: any) => r?.status === "SUBMITTED" || r?.status === "UNDER_REVIEW"
    ) ||
    reval || null;
  const revalClosesAtMs = revaluationClosesAt ? Date.parse(revaluationClosesAt) : NaN;
  const revalHasClosesAt = !Number.isNaN(revalClosesAtMs);
  const revalWindowClosed =
    revaluationWindowOpen === false ||
    (revalHasClosesAt && revalClosesAtMs <= Date.now()) ||
    (typeof revaluationSecondsRemaining === "number" && revaluationSecondsRemaining <= 0);

  const handleAppealSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (resolvedLocked || pendingLocked) return;
    if (!revalReason.trim()) {
      toast.warning("Please provide an academic justification for your revaluation request.", {
        title: "Reason Required",
      });
      return;
    }

    setIsSubmitting(true);
    try {
      const questionToken = answerQuestionToken(answer) || answer.question_id;
      const result = await api.requestRevaluation(submissionId, {
        question_ids: [questionToken],
        student_reason: revalReason.trim(),
      });

      const newReval = {
        id: result.request_id || `rev_${Date.now()}`,
        status: "SUBMITTED",
        decision: null,
        question_id: questionToken,
        question_ids_json: JSON.stringify(
          Array.isArray(result?.questions_selected)
            ? result.questions_selected
            : [questionToken]
        ),
        student_reason: revalReason.trim(),
        reviewer_notes: null,
        requested_at: new Date().toISOString(),
        resolved_at: null,
        question_decisions: [],
        resolved_question_count: 0,
        total_question_count: 1,
        fully_resolved: false,
      };

      toast.success(
        `Revaluation requested for Question ${questionToken}. Faculty will manually verify step marks.`,
        { title: "Appeal Submitted", duration: 4000 }
      );

      if (onRevaluationSubmitted) {
        onRevaluationSubmitted(answer.id, newReval);
      }

      setRevalReason("");
      setShowAppealForm(false);
    } catch (err: any) {
      toast.error(err.message || "Failed to submit revaluation request.", {
        title: "Submission Error",
      });
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <ModalCard
      isOpen={isOpen}
      onClose={handleClose}
      title={`Question ${answer.question_id} • Score & Review`}
      maxWidth="max-w-md"
    >
      <div className="space-y-3 text-xs">
        {/* Compact Score & Status Summary Bar */}
        <div className="flex items-center justify-between p-3 rounded-lg bg-canvas-soft border border-hairline">
          <div>
            <span className="notion-eyebrow text-ink-muted block leading-none">
              Awarded Marks
            </span>
            <div className="text-base sm:text-xl font-bold text-ink font-mono mt-1 leading-tight tabular-nums">
              {Number(answer.awarded_marks || 0).toFixed(1)}{" "}
              <span className="text-xs font-normal text-ink-muted">/ {answer.max_marks} marks</span>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-end gap-1.5">
            <BadgePill
              label={`${scorePct}% Score`}
              color={scoreBadgeColor}
              className="text-xs px-2.5 py-0.5 font-semibold"
            />
            {answer.is_manual_override && (
              <span className="inline-flex items-center gap-1.5 rounded-md bg-surface text-ink-secondary border border-hairline px-2 py-0.5 text-[11px] font-medium">
                <span className="h-1.5 w-1.5 rounded-full bg-[#1aae39]" />
                <span>Override</span>
              </span>
            )}
          </div>
        </div>

        {/* Active Revaluation Status Banner */}
        {showActiveBanner && (
          <div className="p-3 rounded-lg bg-surface border border-hairline border-l-2 border-l-[#dd5b00] space-y-1.5">
            <div className="flex items-center justify-between font-semibold text-xs text-ink">
              <span className="flex items-center gap-1.5">
                <Clock className="h-3.5 w-3.5 text-[#dd5b00]" />
                <span>Revaluation In Progress</span>
              </span>
              <span className="text-[11px] font-medium bg-canvas-soft border border-hairline text-ink-muted px-2 py-0.5 rounded-xs">
                Under Review
              </span>
            </div>
            <div className="text-xs text-ink-secondary leading-relaxed italic bg-canvas-soft p-2.5 rounded-xs border border-hairline overflow-x-auto">
              <MathText text={activeReval?.student_reason || ""} rich />
            </div>
          </div>
        )}

        {/* Resolved Revaluation Status Banner */}
        {showResolvedBanner && (
          <div
            className={`p-3 rounded-lg bg-surface border border-hairline border-l-2 space-y-1.5 ${
              resolvedReval.decision === "MARKS_REVISED" ? "border-l-[#1aae39]" : "border-l-ink-muted"
            }`}
          >
            <div className="flex items-center justify-between font-semibold text-xs text-ink">
              <span className="flex items-center gap-1.5">
                {resolvedReval.decision === "MARKS_REVISED" ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-[#1aae39]" />
                ) : (
                  <ShieldCheck className="h-3.5 w-3.5 text-ink-muted" />
                )}
                <span>Decision: {resolvedReval.decision === "MARKS_REVISED" ? "Marks Revised" : "Marks Upheld"}</span>
              </span>
              <span className="text-[11px] font-medium bg-canvas-soft border border-hairline text-ink-muted px-2 py-0.5 rounded-xs">
                Finalized
              </span>
            </div>
            {resolvedReval.reviewer_notes && (
              <div className="text-xs text-ink-secondary leading-relaxed bg-canvas-soft p-2.5 rounded-xs border border-hairline overflow-x-auto space-y-1">
                <span className="font-semibold text-ink block">Examiner Remarks</span>
                <MathText text={resolvedReval.reviewer_notes} rich />
              </div>
            )}
          </div>
        )}

        {/* Student Handwriting Crop Preview (Compact & Expandable with Multi-Page/Part Support) */}
        <div className="space-y-1.5 rounded-lg border border-hairline bg-surface p-2.5">
          <div className="flex items-center justify-between text-ink-muted">
            <span className="font-semibold flex items-center gap-1.5 text-xs text-ink">
              <ImageIcon className="h-3.5 w-3.5 text-primary" />
              <span>Detected Student Handwriting</span>
            </span>
            <div className="flex items-center gap-2">
              {allRegions.length > 1 && (
                <span className="text-[11px] text-ink-muted font-mono font-medium hidden sm:inline">
                  Part {selectedRegionIndex + 1}/{allRegions.length} • Page {activePage}
                </span>
              )}
              <button
                type="button"
                onClick={() => setShowFullCrop((prev) => !prev)}
                className="text-xs text-primary hover:underline flex items-center gap-0.5 cursor-pointer font-medium"
              >
                {showFullCrop ? (
                  <>
                    <ChevronUp className="h-3.5 w-3.5" /> Collapse
                  </>
                ) : (
                  <>
                    <ChevronDown className="h-3.5 w-3.5" /> Expand
                  </>
                )}
              </button>
            </div>
          </div>

          {/* Multi-Page / Multi-Part Region Selector Tabs (Mobile & Touch Responsive) */}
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

          <div
            className={`rounded bg-canvas-soft/60 overflow-hidden flex items-center justify-center transition-all ${
              showFullCrop ? "max-h-72 p-2" : "max-h-28 sm:max-h-36 p-1.5"
            }`}
          >
            <ClippedAnswerCrop
              submissionId={submissionId}
              pageNumber={activePage}
              region={activeRegion}
              alt={`Answer Crop ${answer.question_id}${allRegions.length > 1 ? ` - Part ${selectedRegionIndex + 1}` : ""}`}
              maxContainerHeight={showFullCrop ? "280px" : "140px"}
            />
          </div>

          {allRegions.length > 1 && (
            <p className="text-[10px] text-ink-muted leading-tight">
              Showing Part {selectedRegionIndex + 1} of {allRegions.length} (Page {activePage}). Tap pills above to switch pages.
            </p>
          )}
        </div>

        {/* Faculty Rubric Commentary & Feedback */}
        <div className="space-y-1">
          <div className="font-semibold text-ink flex items-center gap-1 text-[10.5px]">
            <Award className="h-3 w-3 text-primary" />
            Evaluation Feedback & Remarks:
          </div>
          <div className="rounded-md bg-canvas-soft border border-hairline p-2 text-ink-secondary leading-relaxed text-[10.5px] sm:text-[11px]">
            {answer.grading_rationale || answer.feedback ? (
              <MathText text={answer.grading_rationale || answer.feedback} />
            ) : (
              <span className="italic text-ink-muted">
                Official marks awarded according to institutional scheme. Full points allotted for correct derivation steps.
              </span>
            )}
          </div>
        </div>

        {/* Step-by-Step Criterion Scores if Available */}
        {answer.criterion_scores && answer.criterion_scores.length > 0 && (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between font-semibold text-ink text-[10.5px]">
              <span className="flex items-center gap-1">
                <Sliders className="h-3 w-3 text-primary" />
                <span>Criteria Breakdown ({answer.criterion_scores.length}):</span>
              </span>
            </div>

            <div className="space-y-1.5 max-h-48 overflow-y-auto pr-0.5">
              {answer.criterion_scores.map((crit, idx) => {
                const critAwarded = Number(crit.awarded_marks || 0);
                const critMax = Number(crit.max_marks || 1);
                const isFull = critAwarded >= critMax;
                const isZero = critAwarded === 0;

                return (
                  <div
                    key={crit.id || crit.criterion_id || idx}
                    className="p-2 rounded-md bg-canvas-soft/80 border border-hairline space-y-1"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="text-[11px] font-medium text-ink leading-snug">
                        <span className="font-semibold text-ink-secondary mr-1">
                          {crit.criterion_id ? `[${crit.criterion_id}]` : `Step ${idx + 1}:`}
                        </span>
                        <MathText text={crit.description} />
                      </div>
                      <span
                        className={`inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-mono font-bold shrink-0 border whitespace-nowrap ${
                          isFull
                            ? "bg-[#edf5f0] text-[#1e613b] border-[#c8e2d2] shadow-[inset_0_1px_0_rgba(255,255,255,0.7)] dark:bg-[#13231a] dark:text-[#86d4a4] dark:border-[#1d3d2a] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]"
                            : isZero
                            ? "bg-[#fbf0f0] text-[#872323] border-[#ecd0d0] shadow-[inset_0_1px_0_rgba(255,255,255,0.7)] dark:bg-[#261212] dark:text-[#e87878] dark:border-[#491f1f] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]"
                            : "bg-[#faf4ec] text-[#7a4e18] border-[#e8dac5] shadow-[inset_0_1px_0_rgba(255,255,255,0.7)] dark:bg-[#241a10] dark:text-[#e5ad68] dark:border-[#422c17] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]"
                        }`}
                      >
                        {critAwarded.toFixed(1)} / {critMax}m
                      </span>
                    </div>

                    {crit.evidence && (
                      <div className="text-[10.5px] text-ink-muted bg-canvas-soft p-2 rounded border border-hairline leading-relaxed">
                        <span className="font-semibold text-ink mr-1">AI Finding / Evidence:</span>
                        <MathText text={crit.evidence} />
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* Student Handwriting Transcribed vs Official Model Solution */}
        {(answer.extracted_text || answer.official_answer) && (
          <div className="grid grid-cols-1 gap-2 pt-0.5">
            {/* Student's Transcribed Text */}
            {answer.extracted_text && (
              <div className="p-3 rounded-lg bg-surface border border-hairline space-y-1.5">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                  <Cpu className="h-3.5 w-3.5 text-primary shrink-0" />
                  <span>Transcribed Student Answer (AI Vision)</span>
                </div>
                <div className="text-xs text-ink leading-relaxed whitespace-pre-wrap bg-canvas-soft p-2.5 rounded-xs border border-hairline max-h-28 overflow-y-auto">
                  <MathText text={answer.extracted_text} />
                </div>
              </div>
            )}

            {/* Official Model Solution if available */}
            {answer.official_answer && (
              <div className="p-3 rounded-lg bg-surface border border-hairline border-l-2 border-l-[#1aae39] space-y-1.5">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                  <CheckCircle2 className="h-3.5 w-3.5 text-[#1aae39] shrink-0" />
                  <span>Official Model Solution</span>
                </div>
                <div className="text-xs text-ink font-mono leading-relaxed whitespace-pre-wrap bg-canvas-soft p-2.5 rounded-xs border border-hairline max-h-28 overflow-y-auto">
                  <MathText text={answer.official_answer} />
                </div>
              </div>
            )}
          </div>
        )}

        {/* Revaluation Appeal Action Section */}
        {!readOnly && (
          <div className="pt-2 border-t border-hairline space-y-2">
            {revalWindowClosed ? (
              <div className="p-3 rounded-lg bg-canvas-soft border border-hairline space-y-1.5">
                <div className="flex items-center gap-2 font-semibold text-ink text-xs">
                  <Lock className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
                  <span>Revaluation window for this exam was closed</span>
                </div>
                <p className="text-[11px] text-ink-muted leading-relaxed">
                  {revalHasClosesAt
                    ? `Appeals for this paper closed on ${new Date(revalClosesAtMs).toLocaleString()}. `
                    : "The appeal window for this paper has ended. "}
                  Your marks stay available, but a new revaluation request can no longer be raised for this
                  exam.
                </p>
                <RevaluationWindowPill
                  closesAt={revaluationClosesAt}
                  secondsRemaining={revaluationSecondsRemaining}
                  isOpen={false}
                />
              </div>
            ) : resolvedLocked ? (
              <div className="p-3 rounded-lg bg-canvas-soft border border-hairline space-y-1.5">
                <div className="flex items-center justify-between gap-2 font-semibold text-ink text-xs">
                  <span className="flex items-center gap-1.5">
                    <Lock className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
                    <span>Question already revaluated</span>
                  </span>
                  <Link
                    href="/student/revaluation"
                    className="text-[11px] font-medium text-primary hover:underline shrink-0"
                  >
                    Revaluation &amp; Appeals →
                  </Link>
                </div>
                <p className="text-[11px] text-ink-muted leading-relaxed">
                  Faculty has already resolved this question, so it cannot be challenged again. Your
                  current marks and review remarks remain available on this paper.
                </p>
              </div>
            ) : pendingLocked ? (
              <div className="p-3 rounded-lg bg-canvas-soft border border-hairline space-y-1.5">
                <div className="flex items-center justify-between gap-2 font-semibold text-ink text-xs">
                  <span className="flex items-center gap-1.5">
                    <Clock className="h-3.5 w-3.5 shrink-0 text-[#dd5b00]" />
                    <span>Revaluation request pending</span>
                  </span>
                  <Link
                    href="/student/revaluation"
                    className="text-[11px] font-medium text-primary hover:underline shrink-0"
                  >
                    Revaluation &amp; Appeals →
                  </Link>
                </div>
                <p className="text-[11px] text-ink-muted leading-relaxed">
                  This question is already under faculty review. You can submit another request for
                  different questions from the Revaluation &amp; Appeals drawer.
                </p>
              </div>
            ) : !showAppealForm ? (
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 p-3 rounded-lg bg-surface border border-hairline">
                <div className="space-y-0.5">
                  <div className="font-semibold text-ink text-xs">Challenging this question?</div>
                  <div className="text-[11px] text-ink-muted">
                    Request manual review by senior faculty examiner.
                  </div>
                  <RevaluationWindowPill
                    closesAt={revaluationClosesAt}
                    secondsRemaining={revaluationSecondsRemaining}
                    isOpen={true}
                    className="mt-1"
                  />
                </div>
                <button
                  type="button"
                  onClick={() => setShowAppealForm(true)}
                  className="notion-btn-utility text-primary w-full sm:w-auto"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  <span>Request Revaluation</span>
                </button>
              </div>
            ) : (
              <form
                onSubmit={handleAppealSubmit}
                className="space-y-2.5 p-3 rounded-lg border border-hairline bg-canvas-soft"
              >
                <div className="flex items-start gap-2 text-primary font-semibold text-xs">
                  <ShieldCheck className="h-4 w-4 shrink-0 mt-0.5" />
                  <div>
                    <span>Submit Appeal for Question {answer.question_id}</span>
                    <p className="text-[11px] font-normal text-ink-muted">
                      Evaluated manually by senior examiners. Strictly zero AI adjustments.
                    </p>
                  </div>
                </div>

                <KatexTextarea
                  label="Academic Grievance"
                  required
                  rows={2}
                  placeholder="State reason (KaTeX supported, e.g. Step 2 $\\Delta H = -54.2$ kJ was marked incorrect)..."
                  value={revalReason}
                  onChange={setRevalReason}
                />

                <div className="grid grid-cols-2 sm:flex sm:items-center sm:justify-end gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => {
                      setShowAppealForm(false);
                      setRevalReason("");
                    }}
                    className="notion-btn-utility w-full sm:w-auto"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={isSubmitting || !revalReason.trim()}
                    className="notion-btn-primary w-full sm:w-auto disabled:opacity-50"
                  >
                    {isSubmitting ? "Submitting..." : "Submit Appeal"}
                  </button>
                </div>
              </form>
            )}
          </div>
        )}

        {/* Footer */}
        <div className="flex items-center justify-between pt-1 border-t border-hairline text-[10px] text-ink-muted">
          <button
            type="button"
            onClick={handleClose}
            className="text-xs font-medium text-ink-secondary hover:text-ink px-2 py-1 rounded hover:bg-canvas-soft transition-colors cursor-pointer"
          >
            Close
          </button>
        </div>
      </div>
    </ModalCard>
  );
}
