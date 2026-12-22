"use client";

import React, { useState, useEffect } from "react";
import Link from "next/link";
import { CheckSquare, Square, Lock, Clock } from "lucide-react";
import { ModalCard, ButtonUtility, ButtonPrimary, Skeleton } from "@/components/ui";
import { api } from "@/lib/api";
import { useToast } from "@/lib/ToastContext";
import { RevaluationWindowPill } from "@/components/student/RevaluationWindowPill";
import {
  pendingQuestionTokens,
  resolvedQuestionTokens,
  tokenMatchesAnswer,
} from "@/lib/revaluationTokens";

export interface StudentRevaluationModalProps {
  isOpen: boolean;
  onClose: () => void;
  submission: any | null;
  isLoadingAnswers?: boolean;
  onAppealSubmitted: (updatedSubmission: any) => void;
}

function naturalCompare(a: string, b: string): number {
  return a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" });
}

function formatQuestionBase(ans: any, idx: number): string {
  return String(ans.question_id || `Q${idx + 1}`).trim().replace(/^q_?/i, "Q");
}

function cleanSubquestionLabel(formattedBase: string, rawSub: string): string {
  let sub = String(rawSub || "").trim();
  if (!sub) return "";
  const baseUpper = formattedBase.toUpperCase();
  const subUpper = sub.toUpperCase();
  if (subUpper === baseUpper) return "";
  if (subUpper.startsWith(`${baseUpper}(`)) {
    sub = sub.slice(formattedBase.length).trim();
  } else if (
    subUpper.startsWith(`${baseUpper}.`) ||
    subUpper.startsWith(`${baseUpper}-`) ||
    subUpper.startsWith(`${baseUpper}_`) ||
    subUpper.startsWith(`${baseUpper} `)
  ) {
    sub = sub.slice(formattedBase.length).replace(/^[\s.\-_/]+/, "").trim();
  } else if (subUpper.startsWith(baseUpper)) {
    // Fused suffix like ``Q1a`` is redundant, but keep ``Q10`` distinct.
    const rest = sub.slice(formattedBase.length);
    if (rest && !/^\d/.test(rest)) {
      sub = rest.trim();
    }
  }
  if (sub.startsWith("(") && sub.endsWith(")")) {
    sub = sub.slice(1, -1).trim();
  }
  return sub;
}

function normalizeQuestionKey(value: any): string {
  return String(value ?? "").trim().toUpperCase().replace(/\s+/g, "");
}

function formatTokenForDisplay(token: string): string {
  const raw = String(token || "").trim();
  const match = raw.match(/^(.+?)\s*\((.+)\)(\s*#\d+)?$/);
  if (!match) return raw;
  const base = match[1].trim();
  const inner = match[2].trim();
  const suffix = match[3] || "";
  const cleanedSub = cleanSubquestionLabel(base, inner);
  return cleanedSub ? `${base} (${cleanedSub})${suffix}` : `${base}${suffix}`;
}

function canonicalQuestionKey(value: any): string {
  const raw = String(value ?? "").trim();
  if (!raw) return "";
  const openIdx = raw.indexOf("(");
  const closeIdx = raw.lastIndexOf(")");
  if (openIdx > 0 && closeIdx > openIdx) {
    const base = raw.slice(0, openIdx).trim();
    const inner = normalizeQuestionKey(
      cleanSubquestionLabel(base, raw.slice(openIdx + 1, closeIdx))
    );
    const suffix = normalizeQuestionKey(raw.slice(closeIdx + 1));
    const key = normalizeQuestionKey(base);
    return inner ? `${key}(${inner})${suffix}` : `${key}${suffix}`;
  }
  return normalizeQuestionKey(raw);
}

interface ParsedQuestionToken {
  base: string;
  sub: string;
  suffix: string;
}

function parseCanonicalToken(value: any): ParsedQuestionToken {
  const key = canonicalQuestionKey(value);
  const openIdx = key.indexOf("(");
  const closeIdx = key.indexOf(")");
  if (openIdx >= 0 && closeIdx > openIdx) {
    return {
      base: key.slice(0, openIdx),
      sub: key.slice(openIdx + 1, closeIdx),
      suffix: key.slice(closeIdx + 1),
    };
  }
  return { base: key, sub: "", suffix: "" };
}

function tokensOverlap(left: any, right: any): boolean {
  const a = parseCanonicalToken(left);
  const b = parseCanonicalToken(right);
  if (!a.base || !b.base) return false;
  if (a.suffix && b.suffix && a.suffix !== b.suffix) return false;
  const leftPath = a.sub ? `${a.base}.${a.sub}` : a.base;
  const rightPath = b.sub ? `${b.base}.${b.sub}` : b.base;
  return (
    leftPath === rightPath ||
    leftPath.startsWith(`${rightPath}.`) ||
    rightPath.startsWith(`${leftPath}.`)
  );
}

interface QuestionItem {
  ans: any;
  idx: number;
  base: string;
  rawSub: string;
  token: string;
  label: string;
}

function buildQuestionItems(answers: any[]): QuestionItem[] {
  const counts = new Map<string, number>();
  const rawItems = answers.map((ans, idx) => {
    const base = formatQuestionBase(ans, idx);
    const rawSub = String(ans.subquestion_id || "").trim();
    const cleanedSub = cleanSubquestionLabel(base, rawSub);
    const candidate = cleanedSub ? `${base} (${cleanedSub})` : base;
    counts.set(candidate, (counts.get(candidate) || 0) + 1);
    return { ans, idx, base, rawSub, cleanedSub, candidate };
  });

  return rawItems
    .map(({ ans, idx, base, rawSub, cleanedSub, candidate }) => {
      const hasDuplicate = (counts.get(candidate) || 0) > 1;
      const token = hasDuplicate ? `${candidate} #${idx + 1}` : candidate;
      const label = hasDuplicate ? `${candidate} #${idx + 1}` : candidate;
      return { ans, idx, base, rawSub, cleanedSub, token, label };
    })
    .sort(
      (a, b) =>
        naturalCompare(a.base, b.base) ||
        naturalCompare(a.cleanedSub, b.cleanedSub) ||
        a.idx - b.idx
    );
}

export function StudentRevaluationModal({
  isOpen,
  onClose,
  submission,
  isLoadingAnswers = false,
  onAppealSubmitted,
}: StudentRevaluationModalProps) {
  const { toast } = useToast();
  const [selectedQuestions, setSelectedQuestions] = useState<string[]>([]);
  const [revalReason, setRevalReason] = useState("");
  const [revalLoading, setRevalLoading] = useState(false);
  const [revalMsg, setRevalMsg] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [allRequests, setAllRequests] = useState<any[]>([]);

  useEffect(() => {
    if (!isOpen) return;
    setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), 30000);
    return () => window.clearInterval(id);
  }, [isOpen]);

  useEffect(() => {
    if (isOpen) {
      setSelectedQuestions([]);
      setRevalReason("");
      setRevalMsg(null);
    }
  }, [isOpen, submission?.id]);

  useEffect(() => {
    if (!isOpen || !submission?.id) {
      setAllRequests([]);
      return;
    }
    const fallbackRequests: any[] = Array.isArray(submission.revaluation_requests)
      ? [...submission.revaluation_requests]
      : [];
    if (
      submission.revaluation &&
      !fallbackRequests.some((r: any) => r?.id === submission.revaluation?.id)
    ) {
      fallbackRequests.push(submission.revaluation);
    }
    setAllRequests(fallbackRequests);
    let cancelled = false;
    api
      .getMyRevaluations()
      .then((rows) => {
        if (cancelled) return;
        const matching = (Array.isArray(rows) ? rows : []).filter(
          (r: any) => r?.submission_id === submission.id
        );
        const merged = [...matching];
        for (const req of fallbackRequests) {
          if (req?.id && !merged.some((r: any) => r?.id === req.id)) {
            merged.push(req);
          }
        }
        setAllRequests(merged);
      })
      .catch(() => {
        // Keep the fallback summary if the list request fails.
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen, submission?.id, submission?.revaluation, submission?.revaluation_requests]);

  if (!submission) return null;
  const questionItems = buildQuestionItems(submission.answers || []);

  const retention = submission.retention || {};
  const revalClosesAt: string | null =
    retention.revaluation_closes_at ?? submission.revaluation_closes_at ?? null;
  const revalSecondsRemaining: number | null =
    retention.revaluation_seconds_remaining ?? submission.revaluation_seconds_remaining ?? null;
  const revalWindowOpen: boolean | null | undefined =
    retention.revaluation_window_open ?? submission.revaluation_window_open;
  const closesAtMs = revalClosesAt ? Date.parse(revalClosesAt) : NaN;
  const hasClosesAt = !Number.isNaN(closesAtMs);
  const secondsLeft = hasClosesAt
    ? Math.max(0, Math.floor((closesAtMs - now) / 1000))
    : typeof revalSecondsRemaining === "number"
      ? Math.max(0, Math.floor(revalSecondsRemaining))
      : null;
  // The window is closed as soon as the deadline passes, even if the cached
  // submission payload still claims it is open.
  const windowClosed =
    revalWindowOpen === false || (secondsLeft !== null && secondsLeft <= 0);

  const pendingRequests = allRequests.filter(
    (r: any) => r?.status === "SUBMITTED" || r?.status === "UNDER_REVIEW"
  );
  const pendingTokens: string[] = pendingQuestionTokens(allRequests).sort(
    (a, b) =>
      naturalCompare(formatTokenForDisplay(a), formatTokenForDisplay(b)) ||
      naturalCompare(a, b)
  );
  const resolvedTokens: string[] = resolvedQuestionTokens(allRequests).sort(
    (a, b) =>
      naturalCompare(formatTokenForDisplay(a), formatTokenForDisplay(b)) ||
      naturalCompare(a, b)
  );
  const pendingLabelsText = pendingTokens.map(formatTokenForDisplay).join(", ");
  const resolvedLabelsText = resolvedTokens.map(formatTokenForDisplay).join(", ");
  const questionByToken = new Map(questionItems.map((item) => [item.token, item]));
  const isPendingQuestionToken = (token: string, ans?: any) =>
    pendingTokens.some(
      (pendingToken) =>
        tokensOverlap(token, pendingToken) ||
        (ans && tokenMatchesAnswer(pendingToken, ans.question_id, ans.subquestion_id))
    );
  const isResolvedQuestionToken = (token: string, ans?: any) =>
    resolvedTokens.some(
      (resolvedToken) =>
        tokensOverlap(token, resolvedToken) ||
        (ans && tokenMatchesAnswer(resolvedToken, ans.question_id, ans.subquestion_id))
    );
  const isLockedQuestionToken = (token: string, ans?: any) =>
    isPendingQuestionToken(token, ans) || isResolvedQuestionToken(token, ans);
  const latestPendingRequestedAt = pendingRequests
    .map((r: any) => r?.requested_at)
    .filter(
      (v: any) =>
        typeof v === "string" &&
        v.trim() &&
        !Number.isNaN(Date.parse(v))
    )
    .sort((a: string, b: string) => Date.parse(b) - Date.parse(a))[0];
  const pendingRequestedAt = latestPendingRequestedAt
    ? new Date(latestPendingRequestedAt).toLocaleString()
    : null;
  const hasPendingRequests = pendingRequests.length > 0;
  const selectableQuestionTokens = questionItems
    .filter((item) => !isLockedQuestionToken(item.token, item.ans))
    .map((item) => item.token);
  const allSelectableSelected =
    selectableQuestionTokens.length > 0 &&
    selectableQuestionTokens.every((token) => selectedQuestions.includes(token));
  const hasSelectedLocked = selectedQuestions.some((token) =>
    isLockedQuestionToken(token, questionByToken.get(token)?.ans)
  );

  const handleRevalSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (
      !submission ||
      selectedQuestions.length === 0 ||
      !revalReason.trim() ||
      hasSelectedLocked
    ) {
      return;
    }

    setRevalLoading(true);
    try {
      await api.requestRevaluation(submission.id, {
        question_ids: selectedQuestions,
        student_reason: revalReason.trim(),
      });
      const successMsg = "Revaluation request submitted. Senior faculty will manually review your paper.";
      setRevalMsg(successMsg);
      toast.success(successMsg, { title: "Request Received", duration: 4000 });

      const updated = {
        ...submission,
        revaluation: {
          id: `rev_pending_${Date.now()}`,
          status: "SUBMITTED",
          question_ids_json: JSON.stringify(selectedQuestions),
          student_reason: revalReason.trim(),
          requested_at: new Date().toISOString(),
        },
      };

      onAppealSubmitted(updated);

      setTimeout(() => {
        onClose();
        setRevalMsg(null);
      }, 1200);
    } catch (err: any) {
      const errorMsg = err.message || "Failed to submit revaluation request.";
      setRevalMsg(errorMsg);
      toast.error(errorMsg, { title: "Submission Failed" });
    } finally {
      setRevalLoading(false);
    }
  };

  return (
    <ModalCard
      isOpen={isOpen}
      onClose={onClose}
      title={`Submit Revaluation Request • ${submission.exam_title || "Examination"}`}
      maxWidth="max-w-lg"
    >
      {hasPendingRequests && (
        <div className="mb-4 rounded-md border border-amber-300/70 bg-amber-50/70 dark:border-amber-900/50 dark:bg-amber-950/40 p-3 space-y-1.5 text-xs">
          <div className="flex items-start justify-between gap-2 flex-wrap">
            <div className="flex items-center gap-2 font-semibold text-amber-800 dark:text-amber-200">
              <Clock className="h-3.5 w-3.5 shrink-0" />
              <span>Earlier revaluation request pending</span>
            </div>
            <Link
              href="/student/revaluation"
              className="text-[11px] font-medium text-primary hover:underline shrink-0"
            >
              Revaluation &amp; Appeals →
            </Link>
          </div>
          <p className="text-ink-secondary leading-relaxed">
            Pending question(s):{" "}
            <strong className="text-ink">{pendingLabelsText || "—"}</strong>
          </p>
          <p className="text-[11px] text-ink-muted leading-relaxed">
            {pendingRequestedAt ? `Requested ${pendingRequestedAt}. ` : ""}
            You can submit another request for different questions below; pending questions are disabled.
          </p>
        </div>
      )}
      {resolvedTokens.length > 0 && (
        <div className="mb-4 rounded-md border border-hairline bg-canvas-soft p-3 space-y-1 text-xs">
          <div className="flex items-center gap-2 font-semibold text-ink">
            <Lock className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
            <span>Resolved question(s) cannot be challenged again</span>
          </div>
          <p className="text-ink-secondary leading-relaxed">
            Already revaluated: <strong className="text-ink">{resolvedLabelsText}</strong>
          </p>
        </div>
      )}
      {windowClosed ? (
        <div className="space-y-4 text-xs">
          <div className="rounded-md border border-hairline bg-canvas-soft p-4 space-y-2">
            <div className="flex items-center gap-2 text-sm font-semibold text-ink">
              <Lock className="h-4 w-4 shrink-0 text-ink-muted" />
              <span>Revaluation window for this exam was closed</span>
            </div>
            <p className="text-ink-muted leading-relaxed">
              {hasClosesAt
                ? `Appeals for this paper closed on ${new Date(closesAtMs).toLocaleString()}. `
                : "The appeal window for this paper has ended. "}
              Your marks and detailed breakdown stay available, but a new revaluation request can no longer be
              raised for this exam.
            </p>
            <RevaluationWindowPill
              closesAt={revalClosesAt}
              secondsRemaining={revalSecondsRemaining}
              isOpen={false}
            />
          </div>
          <div className="flex justify-end pt-3 border-t border-hairline">
            <ButtonUtility type="button" onClick={onClose}>
              Close
            </ButtonUtility>
          </div>
        </div>
      ) : (
      <form onSubmit={handleRevalSubmit} className="space-y-4 text-xs">
        <div className="flex items-center justify-between gap-2">
          <RevaluationWindowPill
            closesAt={revalClosesAt}
            secondsRemaining={revalSecondsRemaining}
            isOpen={true}
          />
          <span className="text-[11px] text-ink-muted">
            Reviewed manually by senior faculty
          </span>
        </div>

        {/* Questions to Challenge */}
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <label className="font-semibold text-ink">
              Select Question(s) to Challenge:
            </label>
            {!isLoadingAnswers && questionItems.length > 0 && selectableQuestionTokens.length > 0 && (
              <button
                type="button"
                onClick={() =>
                  setSelectedQuestions(allSelectableSelected ? [] : selectableQuestionTokens)
                }
                className="text-[11px] text-primary hover:underline font-medium cursor-pointer"
              >
                {allSelectableSelected ? "Deselect All" : "Select All"}
              </button>
            )}
          </div>

          {isLoadingAnswers ? (
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
              {[0, 1, 2, 3, 4, 5].map((i) => (
                <Skeleton key={i} className="h-9 rounded-md" />
              ))}
            </div>
          ) : questionItems.length > 0 ? (
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
              {questionItems.map(({ ans, idx, token, label }) => {
                const isPendingQuestion = isPendingQuestionToken(token, ans);
                const isResolvedQuestion = isResolvedQuestionToken(token, ans);
                const isLockedQuestion = isPendingQuestion || isResolvedQuestion;
                const isSelected = !isLockedQuestion && selectedQuestions.includes(token);
                const reactKey = ans.id ? String(ans.id) : `${token}_${idx}`;
                return (
                  <button
                    type="button"
                    key={reactKey}
                    disabled={isLockedQuestion}
                    title={
                      isResolvedQuestion
                        ? "This question has already been revaluated and resolved."
                        : isPendingQuestion
                        ? "A revaluation request is already pending for this question."
                        : undefined
                    }
                    onClick={() => {
                      if (isLockedQuestion) return;
                      setSelectedQuestions((prev) =>
                        prev.includes(token)
                          ? prev.filter((x) => x !== token)
                          : [...prev, token]
                      );
                    }}
                    className={`flex items-center justify-between p-2.5 rounded-md border text-left transition-colors ${
                      isResolvedQuestion
                        ? "bg-canvas-soft border-hairline text-ink-muted opacity-70 cursor-not-allowed"
                        : isPendingQuestion
                        ? "bg-canvas-soft border-amber-300/60 text-ink-muted opacity-70 cursor-not-allowed"
                        : isSelected
                        ? "bg-surface border-primary ring-1 ring-primary/40 text-ink font-semibold shadow-2xs cursor-pointer"
                        : "bg-surface border-hairline text-ink hover:bg-canvas-soft cursor-pointer"
                    }`}
                  >
                    <div className="flex items-center gap-1.5 min-w-0">
                      {isResolvedQuestion ? (
                        <Lock className="h-3.5 w-3.5 text-ink-muted shrink-0" />
                      ) : isPendingQuestion ? (
                        <Clock className="h-3.5 w-3.5 text-amber-600 shrink-0" />
                      ) : isSelected ? (
                        <CheckSquare className="h-3.5 w-3.5 text-primary shrink-0" />
                      ) : (
                        <Square className="h-3.5 w-3.5 text-ink-muted shrink-0" />
                      )}
                      <span className="truncate">{label}</span>
                    </div>
                    <span
                      className={`text-[10px] font-mono px-1.5 py-0.5 rounded border shrink-0 ${
                        isResolvedQuestion
                          ? "bg-emerald-50 border-emerald-200 text-emerald-700 dark:bg-emerald-950/40 dark:border-emerald-900/50 dark:text-emerald-300"
                          : isPendingQuestion
                          ? "bg-amber-50 border-amber-300/60 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300"
                          : "bg-canvas-soft border-hairline text-ink-muted"
                      }`}
                    >
                      {isResolvedQuestion
                        ? "Resolved"
                        : isPendingQuestion
                        ? "Pending"
                        : `${Number(ans.awarded_marks || 0).toFixed(1)}/${ans.max_marks || 1}m`}
                    </span>
                  </button>
                );
              })}
            </div>
          ) : (
            <div className="rounded-md border border-dashed border-hairline bg-canvas-soft p-3 text-center text-[11px] text-ink-muted">
              No graded question breakdown available for this paper yet.
            </div>
          )}
        </div>

        {/* Academic Justification */}
        <div className="space-y-1.5">
          <label className="font-semibold text-ink">
            Academic Justification / Grievance Details:
          </label>
          <textarea
            required
            rows={3}
            className="w-full rounded-md border border-hairline bg-surface p-2.5 text-xs text-ink placeholder:text-ink-faint focus:border-primary focus:outline-none"
            placeholder="Explain why you believe the step marks, derivation, or criteria require faculty re-verification..."
            value={revalReason}
            onChange={(e) => setRevalReason(e.target.value)}
          />
        </div>

        {revalMsg && (
          <div className="rounded-md bg-canvas-soft border border-hairline p-2 text-xs text-ink font-medium">
            {revalMsg}
          </div>
        )}

        <div className="flex items-center justify-between pt-3 border-t border-hairline">
          <div className="text-[11px] text-ink-muted">
            Selected: <strong className="text-ink">{selectedQuestions.length}</strong> question(s)
          </div>
          <div className="flex items-center gap-2">
            <ButtonUtility type="button" onClick={onClose}>
              Cancel
            </ButtonUtility>
            <ButtonPrimary
              type="submit"
              isLoading={revalLoading}
              disabled={selectedQuestions.length === 0 || !revalReason.trim() || hasSelectedLocked}
            >
              Submit Appeal
            </ButtonPrimary>
          </div>
        </div>
      </form>
      )}
    </ModalCard>
  );
}
