"use client";

import React, { useState, useEffect } from "react";
import { createPortal } from "react-dom";
import {
  X,
  Check,
  HelpCircle,
  Edit3,
  History,
  Sparkles,
  Flag,
  Image as ImageIcon,
  FileText,
  Save,
  Move,
  Plus,
  Loader2,
  ArrowRight,
  Wand2,
} from "lucide-react";
import { GradedAnswer, Submission, CriterionScore } from "@/lib/types";
import { api } from "@/lib/api";
import { syncCriteriaOnTotalChange, distributeTotalAcrossCriteria } from "@/lib/criteriaSync";
import { BadgePill, MathText, hasLatexMath, StatusWell } from "./ui";
import { ClippedAnswerCrop } from "./ClippedAnswerCrop";
import { lockPageScroll } from "@/lib/scrollLock";
import { useToast } from "@/lib/ToastContext";
import { useDrawerDrag } from "@/hooks/useDrawerDrag";

interface GradingModalProps {
  submission: Submission;
  answer: GradedAnswer | null;
  isOpen: boolean;
  onClose: () => void;
  onUpdated: (updatedSub: Submission) => void;
  onAdjustOnCanvas?: (answer: GradedAnswer, pageNum?: number) => void;
  currentPage?: number;
}

export function GradingModal({
  submission,
  answer,
  isOpen,
  onClose,
  onUpdated,
  onAdjustOnCanvas,
  currentPage,
}: GradingModalProps) {
  const { toast } = useToast();
  const [awardedMarks, setAwardedMarks] = useState<number>(answer?.awarded_marks || 0);
  const [extractedText, setExtractedText] = useState<string>(answer?.extracted_text || "");
  const [rationale, setRationale] = useState<string>(answer?.grading_rationale || "");
  const [revaluationNote, setRevaluationNote] = useState<string>(answer?.revaluation_note || "");
  const [needsReview, setNeedsReview] = useState<boolean>(answer?.needs_review || false);
  const [editReason, setEditReason] = useState<string>("");
  const [showTranscriptionMath, setShowTranscriptionMath] = useState<boolean>(true);
  const [activeTab, setActiveTab] = useState<"verification" | "rubric" | "reeval" | "audit">("verification");
  const [isSaving, setIsSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);

  // Secondary Evaluator / AI Second Opinion State (Gemini 3.5 Flash Lite)
  const [teacherGuidancePrompt, setTeacherGuidancePrompt] = useState<string>("");
  const [isReevaluating, setIsReevaluating] = useState(false);
  const [reevalElapsedSec, setReevalElapsedSec] = useState(0);
  const [reevalResult, setReevalResult] = useState<any | null>(null);

  // Criteria score state
  const [criterionScores, setCriterionScores] = useState<CriterionScore[]>(
    answer?.criterion_scores || []
  );
  const [selectedRegionIndex, setSelectedRegionIndex] = useState(0);
  const [showAddPageDropdown, setShowAddPageDropdown] = useState(false);
  const [mounted, setMounted] = useState(false);
  const [isRendered, setIsRendered] = useState(isOpen);
  const [isExiting, setIsExiting] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    if (isOpen) {
      setIsRendered(true);
      setIsExiting(false);
    } else if (isRendered) {
      setIsExiting(true);
      const timer = setTimeout(() => {
        setIsRendered(false);
        setIsExiting(false);
      }, 340);
      return () => clearTimeout(timer);
    }
  }, [isOpen, isRendered]);

  const resetStylesRef = React.useRef<() => void>(() => {});
  const saveTimerRef = React.useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
    };
  }, []);

  const handleRequestClose = React.useCallback((fromDrag?: any) => {
    if (isExiting) return;
    const resetModalTransientState = () => {
      setActiveTab("verification");
      setShowAddPageDropdown(false);
      setTeacherGuidancePrompt("");
      setReevalResult(null);
      setReevalElapsedSec(0);
      setEditReason("");
      setSaveSuccess(false);
    };
    if (fromDrag === true) {
      onClose();
      setIsRendered(false);
      resetModalTransientState();
      return;
    }
    // Clean up any gesture inline styles so CSS slide-down animation takes over immediately
    resetStylesRef.current();
    setIsExiting(true);
    setTimeout(() => {
      onClose();
      setIsRendered(false);
      setIsExiting(false);
      resetModalTransientState();
    }, 340);
  }, [isExiting, onClose]);

  const { sheetRef, backdropRef, handleProps, resetStyles } = useDrawerDrag({
    onClose: handleRequestClose,
  });

  resetStylesRef.current = resetStyles;

  // Lock body scroll while modal is open & Escape to close
  useEffect(() => {
    if (!isRendered || !mounted) return;
    const unlockScroll = lockPageScroll();

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        handleRequestClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);

    return () => {
      unlockScroll();
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [isRendered, mounted, handleRequestClose]);

  // Pristine reset of all modal states whenever modal opens or inspected answer changes
  useEffect(() => {
    if (isOpen && answer) {
      resetStyles();
      setAwardedMarks(answer.awarded_marks || 0);
      setExtractedText(answer.extracted_text || "");
      setRationale(answer.grading_rationale || "");
      setRevaluationNote(answer.revaluation_note || "");
      setNeedsReview(Boolean(answer.needs_review));
      setCriterionScores(answer.criterion_scores || []);
      setEditReason("");
      setSaveSuccess(false);
      setSelectedRegionIndex(0);
      setActiveTab("verification"); // Clean reset to Handwriting tab
      setTeacherGuidancePrompt(""); // Reset AI Second Opinion guidance prompt
      setIsReevaluating(false);
      setReevalResult(null); // Clear previous AI reevaluation proposals
      setShowAddPageDropdown(false);
      setShowTranscriptionMath(true);
    }
    // Depend on the answer's identity, not the object: the parent re-hydrates the
    // submission after every region edit / status poll and passes a new object,
    // which used to re-run this reset and silently discard an applied AI proposal
    // (or a typed mark) before the teacher could save it.
  }, [isOpen, answer?.id, resetStyles]);

  // Secondary Evaluator Timer
  useEffect(() => {
    let interval: any;
    if (isReevaluating) {
      const startTime = Date.now();
      interval = setInterval(() => {
        setReevalElapsedSec((Date.now() - startTime) / 1000);
      }, 100);
    } else {
      setReevalElapsedSec(0);
    }
    return () => clearInterval(interval);
  }, [isReevaluating]);

  if (!isOpen || !answer) return null;

  const handleCriterionChange = (criterionId: string, newMarks: number) => {
    const updated = criterionScores.map((c) =>
      c.criterion_id === criterionId
        ? { ...c, awarded_marks: Math.max(0, Math.min(newMarks, c.max_marks)) }
        : c
    );
    setCriterionScores(updated);
    const totalCrit = updated.reduce((sum, c) => sum + (c.awarded_marks || 0), 0);
    setAwardedMarks(Math.min(totalCrit, answer.max_marks));
  };

  const handleAwardedMarksChange = (rawVal: number) => {
    const clamped = Math.max(0, Math.min(Number.isFinite(rawVal) ? rawVal : 0, answer.max_marks));
    setAwardedMarks(clamped);
    setCriterionScores((prev) => syncCriteriaOnTotalChange(prev, clamped, answer.max_marks));
  };

  const criteriaSum = criterionScores.reduce((sum, c) => sum + Number(c.awarded_marks || 0), 0);
  const hasCriteriaMismatch =
    criterionScores.length > 0 && Math.abs(criteriaSum - Number(awardedMarks || 0)) > 0.01;

  const handleSave = async () => {
    setIsSaving(true);
    try {
      const updatedSubmission = await api.editAnswer(submission.id, answer.id, {
        awarded_marks: Number(awardedMarks),
        extracted_text: extractedText,
        grading_rationale: rationale,
        revaluation_note: revaluationNote,
        needs_review: needsReview,
        reason: editReason || "Teacher manual correction in grading modal",
        criterion_scores: criterionScores,
      });
      setIsSaving(false);
      setSaveSuccess(true);
      if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
      saveTimerRef.current = setTimeout(() => setSaveSuccess(false), 2000);
      toast.success(
        `Marks override saved for Question ${answer.question_id}: ${Number(awardedMarks)}/${answer.max_marks} marks`,
        { title: "Marks Updated" }
      );
      onUpdated(updatedSubmission);
    } catch (err: any) {
      setIsSaving(false);
      toast.error(err.message || "Failed to save edits", { title: "Override Failed" });
    }
  };

  const handleRunReevaluation = async () => {
    if (!answer) return;
    setIsReevaluating(true);
    setReevalResult(null);
    try {
      const allRegions = answer.regions || [];
      const activeRegion = allRegions[selectedRegionIndex] || allRegions[0];
      const result = await api.reevaluateAnswer(submission.id, answer.id, {
        teacher_prompt: teacherGuidancePrompt,
        region_id: activeRegion?.id,
      });
      setReevalResult(result);
      toast.success(
        `AI Second Opinion completed! Proposed marks: ${result.proposed_awarded_marks}/${result.max_marks}`,
        { title: "Targeted Re-evaluation Complete" }
      );
    } catch (err: any) {
      toast.error(err.message || "Failed to re-evaluate with AI", { title: "Re-evaluation Failed" });
    } finally {
      setIsReevaluating(false);
    }
  };

  const handleApplyReevaluation = async () => {
    if (!reevalResult || !answer || isSaving) return;

    const nextMarks = Number(reevalResult.proposed_awarded_marks);
    const nextText = reevalResult.proposed_extracted_text || extractedText;
    const nextRationale = reevalResult.proposed_rationale || rationale;
    const nextRevalNote = reevalResult.proposed_guidance_explanation || revaluationNote;
    const nextReason = `AI Second Opinion (Gemini 3.5 Flash Lite): ${reevalResult.adjustment_summary || "Adjusted with teacher guidance"}`;

    let mergedCriteria: CriterionScore[] = [...criterionScores];
    if (
      Array.isArray(reevalResult.proposed_criteria_scores) &&
      reevalResult.proposed_criteria_scores.length > 0
    ) {
      const existingIds = new Set(criterionScores.map((cs) => String(cs.criterion_id)));
      mergedCriteria = criterionScores.map((cs) => {
        const found = reevalResult.proposed_criteria_scores.find(
          (p: any) => String(p.criterion_id) === String(cs.criterion_id)
        );
        if (found) {
          return {
            ...cs,
            awarded_marks: Number(found.awarded_marks),
            evidence: found.evidence || cs.evidence,
          };
        }
        return cs;
      });
      for (const p of reevalResult.proposed_criteria_scores) {
        const cid = String(p.criterion_id || "");
        if (!cid || existingIds.has(cid)) continue;
        mergedCriteria.push({
          criterion_id: cid,
          description: String(p.description || cid),
          max_marks: Number(p.max_marks || 0),
          awarded_marks: Number(p.awarded_marks || 0),
          evidence: String(p.evidence || ""),
          is_manual_override: true,
        });
      }
    }

    setAwardedMarks(nextMarks);
    setExtractedText(nextText);
    setRationale(nextRationale);
    setRevaluationNote(nextRevalNote);
    setEditReason(nextReason);
    setCriterionScores(mergedCriteria);

    setIsSaving(true);
    try {
      const updatedSubmission = await api.editAnswer(submission.id, answer.id, {
        awarded_marks: nextMarks,
        extracted_text: nextText,
        grading_rationale: nextRationale,
        revaluation_note: nextRevalNote,
        needs_review: needsReview,
        reason: nextReason,
        criterion_scores: mergedCriteria,
      });
      setSaveSuccess(true);
      if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
      saveTimerRef.current = setTimeout(() => setSaveSuccess(false), 2000);
      toast.success(
        `AI proposal applied & saved for Question ${answer.question_id}: ${nextMarks}/${answer.max_marks} marks`,
        { title: "Proposal Saved" }
      );
      onUpdated(updatedSubmission);
      setActiveTab("rubric");
    } catch (err: any) {
      toast.error(
        err?.message || "Failed to save AI proposal. Click 'Save & Update Marks' to retry.",
        { title: "Save Failed" }
      );
    } finally {
      setIsSaving(false);
    }
  };

  const relevantAuditLogs = (submission.audit_logs || []).filter(
    (log) => log.answer_id === answer.id
  );

  if (!isRendered || !answer || !mounted) return null;

  const allRegions = answer.regions || [];
  const activeRegion = allRegions[selectedRegionIndex] || allRegions[0];
  const activePage =
    activeRegion?.page_number ||
    (allRegions.length > 0 ? answer.page_number : undefined);

  return createPortal(
    <div className="fixed inset-0 z-[100] flex items-end sm:items-center justify-center p-0 sm:p-4 md:p-6 overflow-hidden pointer-events-auto">
      <div
        ref={backdropRef}
        className={`fixed inset-0 bg-black/50 backdrop-blur-xs ${
          isExiting ? "animate-modal-backdrop-out" : "animate-modal-backdrop-in"
        }`}
        onClick={handleRequestClose}
        aria-hidden="true"
      />
      <div
        ref={sheetRef}
        className={`relative w-full max-w-4xl h-[92vh] sm:h-auto sm:max-h-[90vh] flex flex-col rounded-t-2xl sm:rounded-lg border-t border-x sm:border border-hairline bg-surface shadow-notion-modal overflow-hidden text-ink z-10 ${isExiting ? "animate-drawer-out" : "animate-drawer-in"
          }`}
      >
        {/* Mobile Drawer Drag Handle Pill */}
        <div
          {...handleProps}
          data-drawer-handle="true"
          className="sm:hidden w-full flex items-center justify-center pt-3 pb-2 cursor-grab active:cursor-grabbing touch-none select-none shrink-0"
          title="Drag down to close"
          aria-label="Drag down to close"
        >
          <div className="w-12 h-1.5 bg-ink-muted/30 hover:bg-ink-muted/50 rounded-full transition-colors pointer-events-none" />
        </div>

        {/* Header - Clean Notion Style with Uncluttered Badges & Fixed Close Button */}
        <div className="flex items-start justify-between border-b border-hairline bg-canvas-soft/80 px-3.5 sm:px-6 py-2.5 sm:py-3.5 shrink-0 gap-3">
          <div className="flex items-start sm:items-center gap-2.5 sm:gap-3 min-w-0 flex-1">
            <span className="flex h-7 w-7 sm:h-8 sm:w-8 items-center justify-center rounded-md bg-primary/10 text-primary font-bold text-xs sm:text-sm border border-primary/20 shrink-0 font-mono shadow-2xs mt-0.5 sm:mt-0">
              {answer.question_id}
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-1.5 sm:gap-2">
                <h3 className="text-xs sm:text-base font-bold text-ink tracking-tight">
                  {answer.question_id} Assessment
                </h3>
                {Boolean(answer.is_manual_override) && (
                  <BadgePill label="Overridden" color="orange" rounded="full" className="text-[10px] py-0" />
                )}
                {Boolean(answer.is_missing) && (
                  <BadgePill label="Unattempted" color="orange" rounded="full" className="text-[10px] py-0" />
                )}
                {Boolean(answer.is_extra_attempt) && (
                  <BadgePill label="Extra Attempt" color="purple" rounded="full" className="text-[10px] py-0" />
                )}
                {(answer.regions || []).length > 1 && (
                  <BadgePill label={`Spans ${(answer.regions || []).length} Regions`} color="teal" rounded="full" className="text-[10px] py-0" />
                )}
              </div>
              <p className="text-[11px] sm:text-xs text-ink-muted truncate mt-0.5">
                Student: <span className="text-ink font-semibold">{submission.student_name}</span>{" "}
                <span className="font-mono text-[10px] sm:text-xs text-ink-muted">({submission.roll_number})</span>{" "}
                • Page {answer.page_number}
                {(answer.regions || []).length > 1 && (
                  <span className="text-ink-muted/80">
                    {" "}(Pages: {Array.from(new Set((answer.regions || []).map((r) => r.page_number))).join(", ")})
                  </span>
                )}
              </p>
            </div>
          </div>

          <button
            onClick={handleRequestClose}
            className="hidden sm:inline-flex rounded-md p-1 text-ink-muted hover:bg-surface hover:text-ink transition-colors shrink-0 cursor-pointer -mr-1"
            title="Close dialog"
            aria-label="Close dialog"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Navigation Tabs - Streamlined Labels for Mobile to Prevent Clipping */}
        <div className="flex border-b border-hairline bg-surface px-3 sm:px-6 gap-1 sm:gap-6 text-xs overflow-x-auto whitespace-nowrap scrollbar-none shrink-0">
          <button
            onClick={() => setActiveTab("verification")}
            className={`py-2.5 sm:py-3 font-semibold border-b-2 transition-colors flex items-center gap-1.5 sm:gap-2 text-xs shrink-0 px-2 sm:px-0 cursor-pointer ${activeTab === "verification"
              ? "border-primary text-primary"
              : "border-transparent text-ink-muted hover:text-ink"
              }`}
          >
            <ImageIcon className="h-3.5 w-3.5 sm:h-4 sm:w-4" />
            <span className="sm:hidden">Handwriting</span>
            <span className="hidden sm:inline">Handwriting &amp; Transcription</span>
          </button>
          <button
            onClick={() => setActiveTab("rubric")}
            className={`py-2.5 sm:py-3 font-semibold border-b-2 transition-colors flex items-center gap-1.5 sm:gap-2 text-xs shrink-0 px-2 sm:px-0 cursor-pointer ${activeTab === "rubric"
              ? "border-primary text-primary"
              : "border-transparent text-ink-muted hover:text-ink"
              }`}
          >
            <Sparkles className="h-3.5 w-3.5 sm:h-4 sm:w-4" />
            <span className="sm:hidden">Rubric</span>
            <span className="hidden sm:inline">Rubric &amp; Criteria</span>
          </button>
          <button
            onClick={() => setActiveTab("reeval")}
            className={`py-2.5 sm:py-3 font-semibold border-b-2 transition-colors flex items-center gap-1.5 sm:gap-2 text-xs shrink-0 px-2 sm:px-0 cursor-pointer ${activeTab === "reeval"
              ? "border-primary text-primary"
              : "border-transparent text-ink-muted hover:text-ink"
              }`}
          >
            <Wand2 className="h-3.5 w-3.5 sm:h-4 sm:w-4" />
            <span className="sm:hidden">AI Opinion</span>
            <span className="hidden sm:inline">AI Second Opinion</span>
            <span className="hidden sm:inline-flex ml-1 px-1.5 py-0.5 rounded-xs text-[10px] font-mono font-medium bg-canvas-soft text-ink-muted border border-hairline">
              3.5 Flash Lite
            </span>
          </button>
          <button
            onClick={() => setActiveTab("audit")}
            className={`py-2.5 sm:py-3 font-semibold border-b-2 transition-colors flex items-center gap-1.5 sm:gap-2 text-xs shrink-0 px-2 sm:px-0 cursor-pointer ${activeTab === "audit"
              ? "border-primary text-primary"
              : "border-transparent text-ink-muted hover:text-ink"
              }`}
          >
            <History className="h-3.5 w-3.5 sm:h-4 sm:w-4" />
            <span className="sm:hidden">Audit ({relevantAuditLogs.length})</span>
            <span className="hidden sm:inline">Audit History ({relevantAuditLogs.length})</span>
          </button>
        </div>

        {/* Scrollable Content Body */}
        <div className="flex-1 overflow-y-auto p-4 sm:p-6 space-y-5 bg-canvas-soft/40">
          {activeTab === "verification" && (
            <div className="space-y-4">
              {/* Question Statement */}
              {answer.question_text && (
                <div className="rounded-md border border-hairline bg-surface p-3.5">
                  <span className="notion-eyebrow text-ink-muted block">
                    Question Statement
                  </span>
                  <div className="mt-1 text-xs font-medium text-ink leading-relaxed">
                    <MathText text={answer.question_text} />
                  </div>
                </div>
              )}

              {/* Side-by-Side: Handwriting Crop vs Extracted Text */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {/* 1. Original Answer Crop */}
                <div className="notion-card p-4 flex flex-col">
                  {(() => {
                    const allRegions = answer.regions || [];
                    const activeRegion = allRegions[selectedRegionIndex] || allRegions[0];
                    const activePage =
                      activeRegion?.page_number ||
                      (allRegions.length > 0 ? answer.page_number : undefined);

                    return (
                      <>
                        <div className="flex items-center justify-between gap-1.5 sm:gap-2 mb-2.5">
                          <div className="flex items-center gap-2 min-w-0">
                            <span className="text-xs font-semibold text-ink flex items-center gap-1.5 shrink-0">
                              <ImageIcon className="h-3.5 w-3.5 text-primary" />
                              Handwriting Crop
                            </span>
                            {allRegions.length <= 1 && activePage && (
                              <span className="hidden sm:inline-flex text-[11px] text-ink-muted font-mono bg-canvas-soft border border-hairline px-1.5 py-0.5 rounded-xs whitespace-nowrap">
                                Page {activePage}
                              </span>
                            )}
                          </div>
                          {onAdjustOnCanvas && (
                            <div className="flex items-center gap-1.5 shrink-0">
                              <button
                                type="button"
                                onClick={() => {
                                  onClose();
                                  if (allRegions.length === 0) {
                                    onAdjustOnCanvas(answer, currentPage || undefined);
                                  } else {
                                    onAdjustOnCanvas(answer, activePage || undefined);
                                  }
                                }}
                                className="notion-btn-utility min-h-0 h-7 px-2.5 text-[11px]"
                                title="Close modal and adjust box handles directly on canvas"
                              >
                                <Move className="h-3 w-3 text-primary" />
                                <span>{allRegions.length === 0 ? "Place Box" : "Adjust Box"}</span>
                              </button>
                              <div className="relative">
                                <button
                                  type="button"
                                  onClick={() => setShowAddPageDropdown((prev) => !prev)}
                                  className="notion-btn-utility min-h-0 h-7 px-2.5 text-[11px]"
                                  title="Add an additional bounding box continuation on another sheet"
                                >
                                  <Plus className="h-3 w-3 text-primary" />
                                  <span>Add Sheet</span>
                                </button>
                                {showAddPageDropdown && (
                                  <div className="absolute top-full right-0 mt-1 w-48 bg-surface border border-hairline shadow-notion-modal rounded-lg p-1.5 z-50 space-y-1">
                                    <div className="text-xs font-semibold text-ink-muted px-2 py-1 border-b border-hairline flex items-center justify-between">
                                      <span>Link on Sheet</span>
                                      <button
                                        type="button"
                                        onClick={() => setShowAddPageDropdown(false)}
                                        className="text-ink-muted hover:text-ink cursor-pointer"
                                      >
                                        <X className="h-3 w-3" />
                                      </button>
                                    </div>
                                    <div className="max-h-40 overflow-y-auto space-y-0.5">
                                      {Array.from({ length: submission.page_count || 1 }).map((_, pIdx) => {
                                        const pNum = pIdx + 1;
                                        const hasRegOnP = allRegions.some((r) => r.page_number === pNum);
                                        return (
                                          <button
                                            key={pNum}
                                            type="button"
                                            onClick={() => {
                                              setShowAddPageDropdown(false);
                                              onClose();
                                              onAdjustOnCanvas(answer, pNum);
                                            }}
                                            className="w-full flex items-center justify-between px-2 py-1 rounded-sm text-xs hover:bg-canvas-soft transition-colors cursor-pointer"
                                          >
                                            <span className="font-medium text-ink">Page {pNum}</span>
                                            <span className={`text-[11px] ${hasRegOnP ? "text-[#1aae39] font-medium" : "text-ink-muted"}`}>
                                              {hasRegOnP ? "(Has Box)" : "+ Add Box"}
                                            </span>
                                          </button>
                                        );
                                      })}
                                    </div>
                                  </div>
                                )}
                              </div>
                            </div>
                          )}
                        </div>

                        {allRegions.length > 1 && (
                          <div className="flex items-center gap-1.5 mb-2.5 p-1 bg-canvas-soft rounded-md border border-hairline overflow-x-auto scrollbar-none">
                            <span className="text-[11px] font-medium text-ink-muted px-1.5 shrink-0">
                              Sheets:
                            </span>
                            {allRegions.map((reg, rIdx) => (
                              <button
                                key={reg.id || rIdx}
                                type="button"
                                onClick={() => setSelectedRegionIndex(rIdx)}
                                className={`px-2.5 py-1 rounded-sm text-[11px] font-medium transition-colors whitespace-nowrap cursor-pointer shrink-0 ${selectedRegionIndex === rIdx
                                  ? "bg-primary text-white font-semibold"
                                  : "text-ink-secondary hover:text-ink hover:bg-surface"
                                  }`}
                              >
                                Part {rIdx + 1} (Page {reg.page_number})
                              </button>
                            ))}
                          </div>
                        )}

                        <div className="flex-1 flex flex-col items-center justify-center rounded-md bg-canvas-soft border border-hairline p-1.5 sm:p-2 overflow-hidden">
                          {!answer.is_missing ? (
                            <ClippedAnswerCrop
                              submissionId={submission.id}
                              pageNumber={activePage || 1}
                              region={activeRegion}
                              alt="Student Handwriting Crop"
                              maxContainerHeight="280px"
                            />
                          ) : (
                            <div className="text-center py-6 px-4">
                              <FileText className="h-8 w-8 text-ink-muted mx-auto mb-1.5 opacity-60" />
                              <span className="text-xs text-ink font-semibold block">
                                {answer.is_missing ? "Unattempted Question (No Region Detected)" : "Handwriting crop not available"}
                              </span>
                              <span className="text-[11px] text-ink-muted block mt-0.5">
                                Check transcription on the right or view the page in document viewer.
                              </span>
                            </div>
                          )}
                        </div>
                        <p className="mt-2 text-[11px] text-ink-muted text-center">
                          {allRegions.length > 1
                            ? `Showing Part ${selectedRegionIndex + 1} of ${allRegions.length}. Click tabs above to switch pages.`
                            : `Page ${activePage || answer.page_number} • Cropped directly from student script using bounding box.`}
                        </p>
                      </>
                    );
                  })()}
                </div>

                {/* 2. Extracted Student Answer (Editable) */}
                <div className="notion-card p-4 flex flex-col">
                  <div className="flex items-center justify-between mb-2">
                    <span className="text-xs font-semibold text-ink flex items-center gap-1.5">
                      <Edit3 className="h-3.5 w-3.5 text-primary" />
                      Extracted Student Transcription
                    </span>
                    <div className="flex items-center gap-1.5">
                      {hasLatexMath(extractedText) && (
                        <button
                          type="button"
                          onClick={() => setShowTranscriptionMath((prev) => !prev)}
                          className="text-[11px] font-medium px-2 py-0.5 rounded-xs border border-hairline text-primary bg-canvas-soft hover:bg-surface transition-colors cursor-pointer"
                        >
                          {showTranscriptionMath ? "Edit Raw" : "KaTeX View"}
                        </button>
                      )}
                      <span className="text-[11px] text-ink-muted bg-canvas-soft border border-hairline px-1.5 py-0.5 rounded-xs font-mono font-medium">
                        Editable
                      </span>
                    </div>
                  </div>

                  {showTranscriptionMath && hasLatexMath(extractedText) ? (
                    <div className="w-full flex-1 rounded-xs border border-hairline bg-canvas-soft p-3 text-xs text-ink leading-relaxed whitespace-pre-wrap overflow-y-auto min-h-[160px] max-h-72">
                      <MathText text={extractedText} />
                    </div>
                  ) : (
                    <textarea
                      rows={8}
                      value={extractedText}
                      onChange={(e) => setExtractedText(e.target.value)}
                      placeholder="Student's extracted response text..."
                      className="w-full flex-1 rounded-xs border border-hairline bg-canvas-soft focus:bg-surface p-3 text-xs text-ink placeholder:text-ink-faint focus:border-primary focus:outline-none font-mono leading-relaxed transition-colors"
                    />
                  )}

                  {!showTranscriptionMath && hasLatexMath(extractedText) && (
                    <div className="mt-2 rounded-xs border border-hairline bg-canvas-soft p-2.5 text-xs text-ink leading-relaxed whitespace-pre-wrap max-h-36 overflow-y-auto">
                      <div className="notion-eyebrow text-primary mb-1">
                        Live KaTeX Preview
                      </div>
                      <MathText text={extractedText} />
                    </div>
                  )}

                  <div className="mt-2 flex items-center justify-between text-[11px] text-ink-muted">
                    <span>
                      {showTranscriptionMath && hasLatexMath(extractedText)
                        ? "Displaying KaTeX formatted equations. Click 'Edit Raw' to edit text."
                        : "Correct transcription errors here if handwriting was misread."}
                    </span>
                  </div>
                </div>
              </div>

              {/* Official Solution / Model Answer */}
              {answer.official_answer && (
                <div className="notion-card border-l-2 border-l-[#1aae39] p-4 text-xs space-y-2">
                  <div className="flex items-center gap-2 font-semibold text-ink">
                    <span className="h-2 w-2 rounded-full bg-[#1aae39] shrink-0" />
                    <span>Official Solution / Model Answer</span>
                  </div>
                  <div className="text-ink-secondary font-mono leading-relaxed whitespace-pre-wrap bg-canvas-soft p-3 rounded-xs border border-hairline">
                    <MathText text={answer.official_answer} />
                  </div>
                </div>
              )}
            </div>
          )}

          {activeTab === "rubric" && (
            <div className="space-y-4">
              {/* Criterion Level Breakdown */}
              <div className="notion-card p-4 space-y-3">
                <h4 className="notion-section-title text-sm text-ink flex items-center gap-2">
                  <Sparkles className="h-4 w-4 text-primary" />
                  Approved Marking Criteria Breakdown
                </h4>

                <StatusWell
                  variant="neutral"
                  icon={<Wand2 className="h-3.5 w-3.5 text-primary" />}
                  title="Alternate derivation or strict evaluation?"
                  description="Request targeted second opinion on handwriting crop with custom teacher hints."
                  badge={
                    <button
                      type="button"
                      onClick={() => setActiveTab("reeval")}
                      className="notion-btn-utility min-h-0 h-7 px-2.5 text-primary"
                    >
                      <span>AI Second Opinion</span>
                      <span>&rarr;</span>
                    </button>
                  }
                />

                {criterionScores.length === 0 ? (
                  <p className="text-xs text-ink-muted py-4 text-center">
                    No granular sub-criteria defined for this question. Overall question mark applies.
                  </p>
                ) : (
                  <div className="space-y-2.5">
                    {hasCriteriaMismatch && (
                      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-md border border-amber-500/30 bg-amber-500/10 text-xs">
                        <span className="text-amber-700 dark:text-amber-300 font-medium tabular-nums">
                          Criteria sum ({criteriaSum}) &ne; final marks ({awardedMarks})
                        </span>
                        <button
                          type="button"
                          onClick={() =>
                            setCriterionScores((prev) => distributeTotalAcrossCriteria(prev, Number(awardedMarks || 0)))
                          }
                          className="notion-btn-utility h-7 px-2.5 text-[11px] font-medium"
                        >
                          Auto-distribute
                        </button>
                      </div>
                    )}
                    {criterionScores.map((c) => (
                      <div
                        key={c.criterion_id}
                        className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3 rounded-md bg-canvas-soft border border-hairline"
                      >
                        <div className="flex-1">
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-xs font-semibold text-primary">
                              {c.criterion_id}
                            </span>
                            <span className="text-xs font-medium text-ink">
                              <MathText text={c.description} />
                            </span>
                          </div>
                          {c.evidence && (
                            <div className="mt-1 text-xs text-ink-secondary leading-relaxed">
                              <span className="font-medium text-ink-muted">Evidence: </span>
                              <span className="italic">
                                <MathText text={c.evidence} />
                              </span>
                            </div>
                          )}
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          <span className="text-xs text-ink-muted">Awarded:</span>
                          <input
                            type="number"
                            step="0.5"
                            min="0"
                            max={c.max_marks}
                            value={c.awarded_marks}
                            onChange={(e) =>
                              handleCriterionChange(c.criterion_id, parseFloat(e.target.value) || 0)
                            }
                            className="w-16 rounded-xs border border-hairline bg-surface px-2 py-1 text-center font-mono text-xs font-semibold text-ink focus:border-primary focus:outline-none tabular-nums"
                          />
                          <span className="text-xs text-ink-muted font-mono font-medium">/ {c.max_marks}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* AI Grading Rationale & Explanation */}
              <div className="notion-card p-4 space-y-2">
                <span className="notion-section-title text-sm text-ink flex items-center gap-2">
                  <Edit3 className="h-4 w-4 text-primary" />
                  Grading Explanation &amp; Rationale
                </span>
                <textarea
                  rows={4}
                  value={rationale}
                  onChange={(e) => setRationale(e.target.value)}
                  placeholder="Grading explanation..."
                  className="w-full rounded-xs border border-hairline bg-canvas-soft focus:bg-surface p-3 text-xs text-ink focus:border-primary focus:outline-none leading-relaxed transition-colors font-sans"
                />
                {hasLatexMath(rationale) && (
                  <div className="mt-1.5 rounded-xs border border-hairline bg-canvas-soft p-2.5 text-xs text-ink leading-relaxed">
                    <div className="notion-eyebrow text-ink-muted mb-1">
                      Live KaTeX Preview
                    </div>
                    <MathText text={rationale} />
                  </div>
                )}
              </div>

              {/* Re-evaluation note: what the teacher's request changed, kept out of the rationale */}
              {(revaluationNote || reevalResult?.proposed_guidance_explanation) && (
                <div className="notion-card p-4 space-y-2">
                  <span className="notion-section-title text-sm text-ink flex items-center gap-2">
                    <HelpCircle className="h-4 w-4 text-primary" />
                    Re-evaluation Note (Teacher Request)
                  </span>
                  <p className="text-[11px] text-ink-muted leading-relaxed">
                    How the guidance request was interpreted and what it changed. This is kept separate from the general grading explanation above.
                  </p>
                  <textarea
                    rows={3}
                    value={revaluationNote}
                    onChange={(e) => setRevaluationNote(e.target.value)}
                    placeholder="e.g. Handwriting re-read; criterion C2 moved from PARTIAL to PASS..."
                    className="w-full rounded-xs border border-hairline bg-canvas-soft focus:bg-surface p-3 text-xs text-ink focus:border-primary focus:outline-none leading-relaxed transition-colors font-sans"
                  />
                </div>
              )}

              {/* Uncertainty Gauges */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="notion-card p-3.5">
                  <div className="flex justify-between text-xs mb-1.5">
                    <span className="text-ink-muted">Transcription Uncertainty</span>
                    <span className="font-mono font-semibold text-ink tabular-nums">
                      {Math.round((answer.transcription_uncertainty || 0) * 100)}%
                    </span>
                  </div>
                  <div className="h-1.5 w-full rounded-full bg-canvas-soft border border-hairline overflow-hidden">
                    <div
                      className={`h-full transition-all duration-300 ${(answer.transcription_uncertainty || 0) > 0.4
                        ? "bg-[#c93b3b]"
                        : (answer.transcription_uncertainty || 0) > 0.15
                          ? "bg-[#dd5b00]"
                          : "bg-[#1aae39]"
                        }`}
                      style={{ width: `${Math.round((answer.transcription_uncertainty || 0) * 100)}%` }}
                    />
                  </div>
                </div>

                <div className="notion-card p-3.5">
                  <div className="flex justify-between text-xs mb-1.5">
                    <span className="text-ink-muted">Grading Uncertainty</span>
                    <span className="font-mono font-semibold text-ink tabular-nums">
                      {Math.round((answer.grading_uncertainty || 0) * 100)}%
                    </span>
                  </div>
                  <div className="h-1.5 w-full rounded-full bg-canvas-soft border border-hairline overflow-hidden">
                    <div
                      className={`h-full transition-all duration-300 ${(answer.grading_uncertainty || 0) > 0.4
                        ? "bg-[#c93b3b]"
                        : (answer.grading_uncertainty || 0) > 0.15
                          ? "bg-[#dd5b00]"
                          : "bg-[#1aae39]"
                        }`}
                      style={{ width: `${Math.round((answer.grading_uncertainty || 0) * 100)}%` }}
                    />
                  </div>
                </div>
              </div>
            </div>
          )}

          {activeTab === "reeval" && (
            <div className="space-y-4">
              {/* Context & Description Banner */}
              <div className="notion-card p-4 sm:p-5 space-y-3.5">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
                  <div className="flex items-center gap-2.5">
                    <div className="h-8 w-8 rounded-md bg-canvas-soft border border-hairline flex items-center justify-center text-primary shrink-0">
                      <Wand2 className="h-4 w-4" />
                    </div>
                    <div>
                      <h4 className="notion-section-title text-sm text-ink flex items-center gap-2 flex-wrap">
                        <span>Targeted AI Re-evaluation &amp; Second Opinion</span>
                        <span className="px-1.5 py-0.5 rounded-xs text-[10px] font-mono font-medium bg-canvas-soft border border-hairline text-ink-muted">
                          3.5 Flash Lite
                        </span>
                      </h4>
                      <p className="text-xs text-ink-muted leading-relaxed">
                        Evaluates only this question&apos;s cropped handwriting region across your active API key pool with low latency.
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2 self-start sm:self-auto">
                    <span className="text-xs font-mono font-semibold px-2.5 py-1 rounded-xs bg-canvas-soft border border-hairline text-ink tabular-nums">
                      Current: {awardedMarks} / {answer.max_marks} marks
                    </span>
                  </div>
                </div>

                {/* Question Statement preview */}
                {answer.question_text && (
                  <div className="p-3 rounded-xs bg-canvas-soft border border-hairline text-xs text-ink leading-relaxed">
                    <span className="notion-eyebrow text-ink-muted block mb-1">
                      Question Statement
                    </span>
                    <MathText text={answer.question_text} />
                  </div>
                )}
              </div>

              {/* Teacher Guidance Input Section */}
              <div className="notion-card p-4 sm:p-5 space-y-3.5">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1.5">
                  <label className="text-xs font-semibold text-ink flex items-center gap-1.5">
                    <Edit3 className="h-3.5 w-3.5 text-primary" />
                    Teacher Guidance &amp; Correction Instructions
                  </label>
                  <span className="text-xs text-ink-muted">Optional: Direct the AI model on what to consider</span>
                </div>

                {/* Quick Suggestion Chips */}
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-xs text-ink-muted mr-1 font-medium">Suggestions:</span>
                  {[
                    { label: "Alternate Method", text: "Student used an alternative mathematical derivation not in official key. Evaluate if the method is mathematically sound and award full/partial marks." },
                    { label: "Lenient on Minor Slip", text: "Be lenient on minor arithmetic slip or unsimplified fraction; award partial credit if conceptual steps and formulas are correct." },
                    { label: "Re-read Handwriting", text: "Handwriting in the crop was ambiguous. Carefully re-examine handwritten mathematical symbols and indices." },
                    { label: "Verify Final Answer", text: "Verify whether the student's final boxed expression is mathematically equivalent to the required solution." },
                  ].map((chip) => (
                    <button
                      key={chip.label}
                      type="button"
                      onClick={() => {
                        setTeacherGuidancePrompt((prev) => (prev ? `${prev}\n${chip.text}` : chip.text));
                      }}
                      className="notion-btn-utility min-h-0 h-7 px-2.5 text-xs"
                    >
                      {chip.label}
                    </button>
                  ))}
                  {teacherGuidancePrompt && (
                    <button
                      type="button"
                      onClick={() => setTeacherGuidancePrompt("")}
                      className="text-xs text-[#c93b3b] hover:underline ml-1 font-medium cursor-pointer"
                    >
                      Clear
                    </button>
                  )}
                </div>

                {/* Textarea */}
                <textarea
                  rows={3}
                  value={teacherGuidancePrompt}
                  onChange={(e) => setTeacherGuidancePrompt(e.target.value)}
                  placeholder="E.g., Student substituted u = tan(x/2); check if step 2 is valid... or be lenient on minor arithmetic slip in C2..."
                  className="w-full rounded-xs border border-hairline bg-canvas-soft focus:bg-surface p-3 font-mono text-xs text-ink placeholder:text-ink-faint focus:border-primary focus:outline-none"
                />

                {/* Execution Button */}
                <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-2.5 pt-1">
                  <span className="text-xs text-ink-muted font-sans">
                    Cropped region from Page {activePage || answer.page_number}
                  </span>
                  <button
                    type="button"
                    onClick={handleRunReevaluation}
                    disabled={isReevaluating}
                    className="notion-btn-primary disabled:opacity-50"
                  >
                    {isReevaluating ? (
                      <>
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        <span>Evaluating with 3.5 Flash Lite... ({reevalElapsedSec.toFixed(1)}s)</span>
                      </>
                    ) : (
                      <>
                        <Wand2 className="h-3.5 w-3.5" />
                        <span>Run AI Second Opinion</span>
                      </>
                    )}
                  </button>
                </div>
              </div>

              {/* Proposal Result View (if available) */}
              {reevalResult && (
                <div className="notion-card border-l-2 border-l-[#1aae39] p-4 sm:p-5 space-y-4">
                  {/* Proposal Header Status Well */}
                  <StatusWell
                    variant="neutral"
                    icon={<span className="h-2.5 w-2.5 rounded-full bg-[#1aae39]" />}
                    title="AI Second Opinion Ready"
                    description={reevalResult.adjustment_summary}
                    badge={
                      <div className="flex items-center gap-2 bg-canvas-soft px-3 py-1.5 rounded-xs border border-hairline font-mono text-xs self-start sm:self-auto tabular-nums">
                        <span className="text-ink-muted line-through">
                          {reevalResult.previous_awarded_marks} / {reevalResult.max_marks}
                        </span>
                        <ArrowRight className="h-3.5 w-3.5 text-ink-muted" />
                        <span className="font-semibold text-[#1aae39]">
                          {reevalResult.proposed_awarded_marks} / {reevalResult.max_marks}
                        </span>
                        {(() => {
                          const diff = Number(reevalResult.proposed_awarded_marks) - Number(reevalResult.previous_awarded_marks);
                          if (diff > 0) {
                            return <span className="text-[11px] font-semibold text-[#1aae39]">+{diff}</span>;
                          } else if (diff < 0) {
                            return <span className="text-[11px] font-semibold text-[#c93b3b]">{diff}</span>;
                          }
                          return <span className="text-[11px] font-medium text-ink-muted">0.0</span>;
                        })()}
                      </div>
                    }
                  />

                  {/* Proposed Criteria Breakdown */}
                  {reevalResult.proposed_criteria_scores && reevalResult.proposed_criteria_scores.length > 0 && (
                    <div className="space-y-2">
                      <span className="text-xs font-semibold text-ink flex items-center gap-1.5">
                        <Sparkles className="h-3.5 w-3.5 text-primary" />
                        Proposed Marking Criteria Breakdown
                      </span>
                      <div className="divide-y divide-hairline rounded-md border border-hairline bg-canvas-soft overflow-hidden">
                        {reevalResult.proposed_criteria_scores.map((cs: any, idx: number) => {
                          const origCrit = criterionScores.find((c) => c.criterion_id === cs.criterion_id);
                          const maxM = origCrit?.max_marks || 1;
                          return (
                            <div key={cs.criterion_id || idx} className="p-3 text-xs space-y-1.5">
                              <div className="flex items-center justify-between gap-2">
                                <span className="font-semibold text-ink">
                                  Criterion {cs.criterion_id}
                                </span>
                                <span className="font-mono text-xs font-semibold px-2 py-0.5 rounded-xs bg-surface border border-hairline text-ink tabular-nums">
                                  Awarded: {cs.awarded_marks} / {maxM}
                                </span>
                              </div>
                              {cs.evidence && (
                                <div className="text-xs text-ink-muted leading-relaxed font-mono">
                                  <span className="font-semibold text-primary mr-1">Evidence:</span>
                                  <MathText text={cs.evidence} />
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {/* Refined Student Transcription */}
                  {reevalResult.proposed_extracted_text && (
                    <div className="space-y-1.5">
                      <span className="text-xs font-semibold text-ink flex items-center gap-1.5">
                        <FileText className="h-3.5 w-3.5 text-primary" />
                        Refined Student Transcription (KaTeX)
                      </span>
                      <div className="p-3 rounded-xs border border-hairline bg-canvas-soft text-xs text-ink font-mono whitespace-pre-wrap leading-relaxed max-h-40 overflow-y-auto">
                        <MathText text={reevalResult.proposed_extracted_text} />
                      </div>
                    </div>
                  )}

                  {/* Proposed Rationale */}
                  {reevalResult.proposed_rationale && (
                    <div className="space-y-1.5">
                      <span className="text-xs font-semibold text-ink flex items-center gap-1.5">
                        <HelpCircle className="h-3.5 w-3.5 text-primary" />
                        Updated Explanation &amp; Rationale
                      </span>
                      <div className="p-3 rounded-xs border border-hairline bg-canvas-soft text-xs text-ink leading-relaxed">
                        <MathText text={reevalResult.proposed_rationale} />
                      </div>
                    </div>
                  )}

                  {/* Teacher Guidance Applied */}
                  {reevalResult.proposed_guidance_explanation && (
                    <div className="space-y-1.5">
                      <span className="text-xs font-semibold text-ink flex items-center gap-1.5">
                        <HelpCircle className="h-3.5 w-3.5 text-primary" />
                        Teacher Guidance Applied
                      </span>
                      <div className="p-3 rounded-xs border border-hairline bg-canvas-soft text-xs text-ink leading-relaxed">
                        <MathText text={reevalResult.proposed_guidance_explanation} />
                      </div>
                    </div>
                  )}

                  {/* Apply / Discard Actions */}
                  <div className="grid grid-cols-2 sm:flex sm:items-center sm:justify-end gap-2.5 pt-2 border-t border-hairline">
                    <button
                      type="button"
                      onClick={() => setReevalResult(null)}
                      className="notion-btn-utility w-full sm:w-auto"
                    >
                      Discard Proposal
                    </button>
                    <button
                      type="button"
                      disabled={isSaving}
                      onClick={handleApplyReevaluation}
                      className="notion-btn-primary w-full sm:w-auto disabled:opacity-50"
                    >
                      <Check className="h-3.5 w-3.5" />
                      <span>{isSaving ? "Saving..." : "Apply & Save Proposal"}</span>
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          {activeTab === "audit" && (
            <div className="space-y-3">
              <h4 className="notion-section-title text-sm text-ink">
                Audit Trail for Question {answer.question_id}
              </h4>
              {relevantAuditLogs.length === 0 ? (
                <div className="notion-card p-8 text-center text-xs text-ink-muted">
                  No manual overrides recorded. Values reflect pristine AI evaluation.
                </div>
              ) : (
                <div className="divide-y divide-hairline rounded-lg border border-hairline bg-surface overflow-hidden">
                  {relevantAuditLogs.map((log) => (
                    <div key={log.id} className="p-3.5 text-xs space-y-1">
                      <div className="flex items-center justify-between text-ink-muted">
                        <span className="font-semibold text-primary">{log.field_name}</span>
                        <span className="text-[11px] text-ink-muted">
                          {new Date(log.created_at).toLocaleTimeString()} by {log.edited_by}
                        </span>
                      </div>
                      <div className="flex items-center gap-2 text-ink">
                        <span className="line-through text-ink-muted font-mono">{log.old_value}</span>
                        <span>→</span>
                        <span className="font-semibold text-[#1aae39] font-mono">{log.new_value}</span>
                      </div>
                      {log.reason && (
                        <p className="text-xs text-ink-secondary italic">Reason: {log.reason}</p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Footer / Action Bar - Compact & Non-Leaking Responsive Layout */}
        <div className="border-t border-hairline bg-canvas-soft px-3.5 sm:px-6 py-3 shrink-0 flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-2.5 sm:gap-4">
          {/* Controls: Marks, Review Flag, & AI Second Opinion Shortcut */}
          <div className="flex items-center justify-between sm:justify-start gap-2 sm:gap-4">
            <div className="flex items-center gap-1.5 sm:gap-2">
              <label className="text-xs font-semibold text-ink whitespace-nowrap">Marks:</label>
              <input
                type="number"
                step="0.5"
                min="0"
                max={answer.max_marks}
                value={awardedMarks}
                onChange={(e) => handleAwardedMarksChange(parseFloat(e.target.value) || 0)}
                className="w-16 h-8 rounded-xs border border-hairline bg-surface px-2 text-center font-mono text-xs sm:text-sm font-semibold text-ink focus:border-primary focus:outline-none tabular-nums"
              />
              <span className="text-xs font-medium text-ink-muted whitespace-nowrap">
                / {answer.max_marks} <span className="hidden sm:inline">Max</span>
              </span>
            </div>

            <div className="flex items-center gap-1.5">
              {/* Needs Review Toggle Pill */}
              <button
                type="button"
                onClick={() => setNeedsReview((prev) => !prev)}
                className={`notion-btn-utility min-h-0 h-8 px-2.5 ${needsReview
                  ? "border-primary text-primary bg-primary/[0.06] font-semibold"
                  : "text-ink-muted"
                  }`}
                title="Flag this question for senior review"
              >
                <Flag className={`h-3.5 w-3.5 ${needsReview ? "text-primary fill-primary" : "text-ink-muted"}`} />
                <span>Review</span>
              </button>

              {/* AI Second Opinion Shortcut */}
              <button
                type="button"
                onClick={() => setActiveTab("reeval")}
                className={`notion-btn-utility min-h-0 h-8 px-2.5 ${activeTab === "reeval"
                  ? "border-primary text-primary bg-primary/[0.06] font-semibold"
                  : "text-ink-secondary"
                  }`}
                title="Open targeted AI Second Opinion re-evaluator"
              >
                <Wand2 className="h-3.5 w-3.5 text-primary shrink-0" />
                <span>AI Opinion</span>
              </button>
            </div>
          </div>

          {/* Action Row: Optional Reason & Save Button */}
          <div className="flex items-center gap-2 sm:gap-2.5 w-full sm:w-auto">
            <input
              type="text"
              value={editReason}
              onChange={(e) => setEditReason(e.target.value)}
              placeholder="Edit reason (optional)..."
              className="flex-1 sm:w-52 md:w-60 h-8 rounded-xs border border-hairline bg-surface px-2.5 text-xs text-ink placeholder:text-ink-faint focus:border-primary focus:outline-none"
            />

            <button
              type="button"
              onClick={handleSave}
              disabled={isSaving}
              className="notion-btn-primary min-h-0 h-8 px-3.5 shrink-0 disabled:opacity-50"
            >
              {isSaving ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  <span>Saving...</span>
                </>
              ) : saveSuccess ? (
                <>
                  <Check className="h-3.5 w-3.5" />
                  <span>Saved!</span>
                </>
              ) : (
                <>
                  <Save className="h-3.5 w-3.5" />
                  <span className="sm:hidden">Save</span>
                  <span className="hidden sm:inline">Save &amp; Update Marks</span>
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>,
    document.body
  );
}
