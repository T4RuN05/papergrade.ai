"use client";

import React, { useState, useEffect, useRef, useCallback } from "react";
import {
  AlertTriangle,
  Upload,
  X,
  CheckCircle2,
  Clock,
  Image as ImageIcon,
  Send,
  FileText,
  MessageSquareWarning,
  MessageSquare,
  ChevronLeft,
  ChevronRight,
  Sparkles,
} from "lucide-react";
import { api } from "@/lib/api";
import { ModalCard, ButtonPrimary, ButtonUtility, AppleSelect, Skeleton } from "./ui";
import { useToast } from "@/lib/ToastContext";

export type MarkReportPreset = {
  sessionRef: string;
  referenceType: "TURN" | "SESSION";
  turnRef?: string;
  queryPreview: string;
  answerPreview: string;
  capturedAt?: string;
};

interface ReportIssueModalProps {
  isOpen: boolean;
  onClose: () => void;
  userRole?: string;
  preset?: MarkReportPreset | null;
}

const MAX_SCREENSHOTS = 3;
const MAX_FILE_SIZE_BYTES = 500 * 1024; // 500 KB
const MAX_DESC_CHARS = 1000;

const AI_CATEGORY = "AI_ASSISTANT_ANSWER";
const CHAT_CAPABLE_ROLES = new Set([
  "STUDENT",
  "PARENT",
  "BRANCH_MANAGER",
  "INSTITUTE_DIRECTOR",
]);

const ISSUE_CATEGORIES = [
  { value: "PDF_UPLOAD", label: "PDF Upload / Submission Problem" },
  { value: "MARKS_EVALUATION", label: "Marks & Evaluation Display Issue" },
  { value: "AUTH_LOGIN", label: "Login & Authentication Problem" },
  { value: "UI_BUG", label: "Page Visual Glitch / Mobile Layout" },
  { value: "OTHER", label: "Other Technical Issue" },
];

const AI_CATEGORY_OPTION = {
  value: AI_CATEGORY,
  label: "AI Assistant Response",
};

const AI_REASONS = [
  { value: "WRONG_FACT", label: "Wrong fact, mark, or number" },
  { value: "MISSING_CONTEXT", label: "Missed the paper / student / context" },
  { value: "WRONG_LANGUAGE", label: "Wrong language or script" },
  { value: "UNSAFE", label: "Unsafe or overpromised" },
  { value: "BROKEN_LINK_CARD", label: "Broken link or card" },
  { value: "OTHER", label: "Something else" },
];

type Evidence = {
  sessionRef: string;
  referenceType: "TURN" | "SESSION";
  turnRef?: string;
  queryPreview: string;
  answerPreview: string;
  capturedAt?: string;
};

function reasonLabel(value?: string | null) {
  return AI_REASONS.find((r) => r.value === value)?.label || value || "";
}

function HistorySkeleton() {
  return (
    <div className="space-y-3">
      {Array.from({ length: 3 }).map((_, i) => (
        <div key={i} className="p-3.5 rounded-lg border border-hairline bg-surface space-y-2.5">
          <div className="flex items-start justify-between gap-2">
            <div className="space-y-1.5 flex-1">
              <Skeleton className="h-3.5 w-44" rounded="xs" />
              <Skeleton className="h-2.5 w-28" rounded="xs" />
            </div>
            <Skeleton className="h-5 w-16" rounded="full" />
          </div>
          <Skeleton className="h-14 w-full" rounded="md" />
        </div>
      ))}
    </div>
  );
}

function EvidenceCard({
  evidence,
  onChange,
}: {
  evidence: Evidence;
  onChange?: () => void;
}) {
  return (
    <div className="rounded-lg border border-hairline bg-canvas-soft/60 p-2.5 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-ink">
          <MessageSquareWarning className="h-3.5 w-3.5 text-primary" />
          Conversation evidence
        </span>
        {onChange && (
          <button
            type="button"
            onClick={onChange}
            className="text-[10.5px] font-semibold text-primary hover:underline"
          >
            Change
          </button>
        )}
      </div>
      <div className="space-y-1.5">
        <div>
          <span className="text-[10px] font-semibold uppercase tracking-wide text-ink-muted">
            Your question
          </span>
          <p className="text-[11px] text-ink-secondary whitespace-pre-wrap break-words leading-relaxed">
            {evidence.queryPreview || "—"}
          </p>
        </div>
        <div>
          <span className="text-[10px] font-semibold uppercase tracking-wide text-ink-muted">
            Assistant answer
          </span>
          <p className="text-[11px] text-ink-secondary whitespace-pre-wrap break-words leading-relaxed max-h-32 overflow-y-auto">
            {evidence.answerPreview || "—"}
          </p>
        </div>
        {evidence.referenceType === "SESSION" && (
          <p className="text-[10px] text-ink-muted">
            Reporting the whole conversation. The full session is attached as evidence.
          </p>
        )}
      </div>
    </div>
  );
}

export function ReportIssueModal({ isOpen, onClose, userRole, preset }: ReportIssueModalProps) {
  const { toast } = useToast();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [activeTab, setActiveTab] = useState<"submit" | "history">("submit");
  const [subject, setSubject] = useState("");
  const [category, setCategory] = useState("PDF_UPLOAD");
  const [description, setDescription] = useState("");
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [filePreviews, setFilePreviews] = useState<string[]>([]);
  const filePreviewsRef = useRef<string[]>([]);

  // AI answer reporting state
  const [reason, setReason] = useState("");
  const [evidence, setEvidence] = useState<Evidence | null>(null);
  const [sessions, setSessions] = useState<any[]>([]);
  const [turns, setTurns] = useState<any[]>([]);
  const [pickedSession, setPickedSession] = useState<any | null>(null);
  const [loadingSessions, setLoadingSessions] = useState(false);
  const [loadingTurns, setLoadingTurns] = useState(false);
  const [pickerError, setPickerError] = useState<string | null>(null);

  const canUseAi = !!userRole && CHAT_CAPABLE_ROLES.has(userRole);
  const isAi = category === AI_CATEGORY;

  const categoryOptions = canUseAi
    ? [...ISSUE_CATEGORIES, AI_CATEGORY_OPTION]
    : ISSUE_CATEGORIES;

  useEffect(() => {
    filePreviewsRef.current = filePreviews;
  }, [filePreviews]);

  useEffect(() => {
    return () => {
      filePreviewsRef.current.forEach((url) => URL.revokeObjectURL(url));
    };
  }, []);
  const [isSubmitting, setIsSubmitting] = useState(false);

  // My past reports state
  const [myReports, setMyReports] = useState<any[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [isTransitioning, setIsTransitioning] = useState(false);
  const transitionTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const handleTabSwitch = useCallback((newTab: "submit" | "history") => {
    if (newTab === activeTab) return;
    setIsTransitioning(true);
    setActiveTab(newTab);
    if (transitionTimerRef.current) clearTimeout(transitionTimerRef.current);
    transitionTimerRef.current = setTimeout(() => {
      setIsTransitioning(false);
    }, 280);
  }, [activeTab]);

  useEffect(() => {
    return () => {
      if (transitionTimerRef.current) clearTimeout(transitionTimerRef.current);
    };
  }, []);

  // Mobile horizontal swipe gesture tracking
  const touchStartX = useRef<number | null>(null);
  const touchStartY = useRef<number | null>(null);
  const touchAxis = useRef<"horizontal" | "vertical" | null>(null);

  const handleTouchStart = (e: React.TouchEvent) => {
    if (e.touches.length !== 1) return;
    const target = e.target as HTMLElement;
    if (target.closest("input, textarea, select, button, label, .no-swipe")) {
      touchStartX.current = null;
      touchStartY.current = null;
      touchAxis.current = null;
      return;
    }
    touchStartX.current = e.touches[0].clientX;
    touchStartY.current = e.touches[0].clientY;
    touchAxis.current = null;
  };

  const handleTouchMove = (e: React.TouchEvent) => {
    if (touchStartX.current === null) return;
    const currentX = e.touches[0].clientX;
    const currentY = e.touches[0].clientY;
    const dx = currentX - touchStartX.current;
    const dy = currentY - (touchStartY.current || currentY);

    if (touchAxis.current === null) {
      if (Math.abs(dy) > 8 && Math.abs(dy) >= Math.abs(dx)) {
        touchAxis.current = "vertical";
        return;
      }
      if (Math.abs(dx) > 8 && Math.abs(dx) > Math.abs(dy)) {
        touchAxis.current = "horizontal";
      }
    }
  };

  const handleTouchEnd = (e: React.TouchEvent) => {
    if (touchAxis.current === "horizontal" && touchStartX.current !== null) {
      const endX = e.changedTouches[0].clientX;
      const dx = endX - touchStartX.current;
      if (dx < -45 && activeTab === "submit") {
        handleTabSwitch("history");
      } else if (dx > 45 && activeTab === "history") {
        handleTabSwitch("submit");
      }
    }
    touchStartX.current = null;
    touchStartY.current = null;
    touchAxis.current = null;
  };

  const loadHistory = useCallback(async () => {
    try {
      setLoadingHistory(true);
      const res = await api.getMyTechnicalReports();
      setMyReports(res.reports || []);
    } catch {
      // Ignore background error
    } finally {
      setLoadingHistory(false);
    }
  }, []);

  const loadSessions = useCallback(async () => {
    try {
      setLoadingSessions(true);
      setPickerError(null);
      const res = await api.listReportChatSessions();
      setSessions(res.sessions || []);
    } catch (err: any) {
      setPickerError(err.message || "Could not load your conversations.");
    } finally {
      setLoadingSessions(false);
    }
  }, []);

  const loadTurns = useCallback(async (sessionRef: string) => {
    try {
      setLoadingTurns(true);
      setPickerError(null);
      const res = await api.listReportChatTurns(sessionRef);
      setTurns(res.turns || []);
    } catch (err: any) {
      setPickerError(err.message || "Could not load this conversation.");
    } finally {
      setLoadingTurns(false);
    }
  }, []);

  useEffect(() => {
    if (isOpen) {
      setActiveTab("submit");
      setSubject("");
      setDescription("");
      setSelectedFiles([]);
      setCategory(preset ? AI_CATEGORY : "PDF_UPLOAD");
      setReason("");
      setSessions([]);
      setTurns([]);
      setPickedSession(null);
      setPickerError(null);
      if (preset) {
        setEvidence({ ...preset });
      } else {
        setEvidence(null);
      }
      setFilePreviews((prev) => {
        prev.forEach((url) => URL.revokeObjectURL(url));
        return [];
      });
      loadHistory();
    } else {
      setFilePreviews((prev) => {
        prev.forEach((url) => URL.revokeObjectURL(url));
        return prev.length > 0 ? [] : prev;
      });
    }
  }, [isOpen, loadHistory, preset]);

  // Load sessions lazily when the AI category is selected without a preset.
  useEffect(() => {
    if (isOpen && isAi && !preset && !pickedSession && !evidence && sessions.length === 0) {
      loadSessions();
    }
  }, [isOpen, isAi, preset, pickedSession, evidence, sessions.length, loadSessions]);

  const handleCategoryChange = (val: string) => {
    setCategory(val);
    if (val !== AI_CATEGORY) {
      setReason("");
      setEvidence(null);
      setPickedSession(null);
      setTurns([]);
    } else if (!preset) {
      setEvidence(null);
      setPickedSession(null);
      setTurns([]);
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || []);
    if (!files.length) return;

    const remainingSlots = MAX_SCREENSHOTS - selectedFiles.length;
    if (remainingSlots <= 0) {
      toast.warning(`Maximum ${MAX_SCREENSHOTS} screenshots allowed.`, {
        title: "Screenshot Limit Reached",
      });
      return;
    }

    const validNewFiles: File[] = [];
    const validNewPreviews: string[] = [];

    for (const file of files) {
      if (validNewFiles.length >= remainingSlots) {
        toast.warning(`Only ${MAX_SCREENSHOTS} screenshots can be attached per report.`, {
          title: "Limit Exceeded",
        });
        break;
      }

      if (!file.type.startsWith("image/")) {
        toast.error(`"${file.name}" is not an image. Only PNG, JPEG, and WebP are supported.`, {
          title: "Unsupported Format",
        });
        continue;
      }

      if (file.size > MAX_FILE_SIZE_BYTES) {
        const sizeKb = Math.round(file.size / 1024);
        toast.error(`"${file.name}" is ${sizeKb} KB. Maximum allowed size is 500 KB per image.`, {
          title: "File Too Large",
        });
        continue;
      }

      validNewFiles.push(file);
      validNewPreviews.push(URL.createObjectURL(file));
    }

    if (validNewFiles.length > 0) {
      setSelectedFiles((prev) => [...prev, ...validNewFiles]);
      setFilePreviews((prev) => [...prev, ...validNewPreviews]);
    }

    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  const handleRemoveFile = (index: number) => {
    setSelectedFiles((prev) => prev.filter((_, i) => i !== index));
    setFilePreviews((prev) => {
      URL.revokeObjectURL(prev[index]);
      return prev.filter((_, i) => i !== index);
    });
  };

  const pickSession = async (session: any) => {
    setPickedSession(session);
    setEvidence(null);
    setTurns([]);
    await loadTurns(session.session_ref);
  };

  const pickTurn = (turn: any) => {
    if (!pickedSession) return;
    setEvidence({
      sessionRef: pickedSession.session_ref,
      referenceType: "TURN",
      turnRef: turn.turn_ref,
      queryPreview: turn.query,
      answerPreview: turn.answer_excerpt,
      capturedAt: turn.created_at,
    });
  };

  const pickWholeSession = () => {
    if (!pickedSession) return;
    setEvidence({
      sessionRef: pickedSession.session_ref,
      referenceType: "SESSION",
      queryPreview: pickedSession.last_query_preview,
      answerPreview: pickedSession.last_answer_preview,
      capturedAt: pickedSession.updated_at,
    });
  };

  const resetAiPicker = () => {
    if (preset) {
      setEvidence({ ...preset });
      return;
    }
    setEvidence(null);
    setPickedSession(null);
    setTurns([]);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    const cleanSubject = subject.trim();
    const cleanDesc = description.trim();

    if (isAi) {
      if (!reason) {
        toast.warning("Please choose what went wrong with the assistant answer.", {
          title: "Reason Required",
        });
        return;
      }
      if (!evidence) {
        toast.warning("Please select the AI answer you want to report.", {
          title: "Answer Required",
        });
        return;
      }
      if (reason === "OTHER" && !cleanDesc) {
        toast.warning("Please describe what went wrong.", { title: "Details Required" });
        return;
      }
    } else {
      if (!cleanSubject) {
        toast.warning("Please provide a short summary of the issue.", { title: "Subject Required" });
        return;
      }
      if (!cleanDesc) {
        toast.warning("Please describe what went wrong in detail.", { title: "Description Required" });
        return;
      }
    }

    if (cleanDesc.length > MAX_DESC_CHARS) {
      toast.error(`Description exceeds 1000 characters (${cleanDesc.length} characters).`, {
        title: "Text Too Long",
      });
      return;
    }

    try {
      setIsSubmitting(true);
      const formData = new FormData();
      formData.append("subject", cleanSubject);
      formData.append("category", category);
      formData.append("description", cleanDesc);

      if (isAi && evidence) {
        formData.append("subcategory", reason);
        formData.append("reference_type", evidence.referenceType);
        formData.append("session_ref", evidence.sessionRef);
        if (evidence.referenceType === "TURN") {
          formData.append("turn_ref", evidence.turnRef || "");
        }
      }

      selectedFiles.forEach((file) => {
        formData.append("screenshots", file);
      });

      const res = await api.submitTechnicalReport(formData);
      toast.success(res.message || "Report sent! Root administrators have been alerted.", {
        title: "Report Submitted",
        duration: 5000,
      });

      setSubject("");
      setDescription("");
      setSelectedFiles([]);
      setFilePreviews([]);
      setReason("");
      setEvidence(null);
      setPickedSession(null);
      setTurns([]);

      await loadHistory();
      setActiveTab("history");
    } catch (err: any) {
      const msg = err.message || "Failed to submit technical report.";
      toast.error(msg, { title: "Submission Error" });
    } finally {
      setIsSubmitting(false);
    }
  };

  const charsRemaining = MAX_DESC_CHARS - description.length;
  const isNearLimit = charsRemaining <= 100;
  const isOverLimit = charsRemaining < 0;

  const canSubmit =
    !isSubmitting &&
    !isOverLimit &&
    (isAi
      ? !!reason && !!evidence && (reason !== "OTHER" || !!description.trim())
      : !!subject.trim() && !!description.trim());

  return (
    <ModalCard
      isOpen={isOpen}
      onClose={onClose}
      title="Technical Support & Issue Report"
      maxWidth="max-w-xl"
    >
      <div className="flex flex-col w-full max-w-full text-xs">
        {/* Navigation Tabs with Smooth Animated Gliding Pill */}
        <div className="relative flex items-center p-1 rounded-lg bg-canvas-soft border border-hairline shrink-0 mb-3">
          <div
            className={`absolute top-1 bottom-1 w-[calc(50%-4px)] rounded-md bg-surface border border-hairline transition-transform duration-250 ease-out pointer-events-none ${
              activeTab === "submit" ? "translate-x-0" : "translate-x-[calc(100%+0px)]"
            }`}
          />

          <button
            type="button"
            onClick={() => handleTabSwitch("submit")}
            className={`relative z-10 flex-1 py-1.5 px-3 rounded-md font-medium transition-colors cursor-pointer text-center flex items-center justify-center gap-1.5 ${
              activeTab === "submit"
                ? "text-ink font-semibold"
                : "text-ink-secondary hover:text-ink"
            }`}
          >
            <AlertTriangle className={`h-3.5 w-3.5 ${activeTab === "submit" ? "text-primary" : "text-ink-muted"}`} />
            <span>Report an Issue</span>
          </button>

          <button
            type="button"
            onClick={() => handleTabSwitch("history")}
            className={`relative z-10 flex-1 py-1.5 px-3 rounded-md font-medium transition-colors cursor-pointer text-center flex items-center justify-center gap-1.5 ${
              activeTab === "history"
                ? "text-ink font-semibold"
                : "text-ink-secondary hover:text-ink"
            }`}
          >
            <Clock className={`h-3.5 w-3.5 ${activeTab === "history" ? "text-primary" : "text-ink-muted"}`} />
            <span>My Reports</span>
            {myReports.length > 0 && (
              <span className="ml-1 text-[10px] font-bold px-1.5 py-0.2 rounded-full bg-primary/10 text-primary">
                {myReports.length}
              </span>
            )}
          </button>
        </div>

        {/* 2-Page Horizontal Sliding Track with Native Swipe Gesture */}
        <div
          onTouchStart={handleTouchStart}
          onTouchMove={handleTouchMove}
          onTouchEnd={handleTouchEnd}
          className="w-full overflow-hidden"
        >
          <div
            className="flex items-start w-[200%] transition-transform duration-280 ease-out will-change-transform"
            style={{
              transform:
                activeTab === "submit"
                  ? "translate3d(0%, 0, 0)"
                  : "translate3d(-50%, 0, 0)",
            }}
          >
            {/* TAB 1: SUBMIT NEW REPORT */}
            <div
              className={`w-1/2 shrink-0 min-w-0 px-1 pr-1.5 ${
                activeTab === "submit"
                  ? "block opacity-100"
                  : isTransitioning
                  ? "block opacity-100"
                  : "h-0 max-h-0 overflow-hidden opacity-0 pointer-events-none"
              }`}
            >
              <form onSubmit={handleSubmit} className="space-y-3.5 max-h-[68vh] overflow-y-auto pr-1">
                {/* Category & Subject */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <div className="space-y-1">
                    <label className="font-semibold text-ink text-[11px] block">
                      Issue Category <span className="text-rose-500">*</span>
                    </label>
                    <AppleSelect
                      size="sm"
                      value={category}
                      onChange={handleCategoryChange}
                      options={categoryOptions.map((cat) => ({
                        value: cat.value,
                        label: cat.label,
                      }))}
                      className="w-full"
                    />
                  </div>

                  <div className="space-y-1">
                    <label className="font-semibold text-ink text-[11px] block">
                      Subject / Summary {isAi ? "(optional)" : <span className="text-rose-500">*</span>}
                    </label>
                    <input
                      type="text"
                      value={subject}
                      onChange={(e) => setSubject(e.target.value)}
                      placeholder={isAi ? "Auto-generated if left blank" : "e.g. Blank page on Physics Q2 upload"}
                      maxLength={120}
                      className="w-full px-2.5 py-1.5 rounded-xs border border-[#dddddd] dark:border-[#333333] bg-surface text-xs text-ink placeholder:text-ink-faint focus:outline-none focus:border-primary"
                      required={!isAi}
                    />
                  </div>
                </div>

                {isAi && (
                  <div className="space-y-3">
                    <div className="space-y-1.5">
                      <label className="font-semibold text-ink text-[11px] block">
                        What went wrong? <span className="text-rose-500">*</span>
                      </label>
                      <div className="flex flex-wrap gap-1.5">
                        {AI_REASONS.map((r) => (
                          <button
                            key={r.value}
                            type="button"
                            onClick={() => setReason(r.value)}
                            className={`px-2.5 py-1 rounded-full border text-[10.5px] font-medium transition-colors ${
                              reason === r.value
                                ? "bg-primary text-white border-primary"
                                : "bg-surface text-ink-secondary border-hairline hover:border-primary/50"
                            }`}
                          >
                            {r.label}
                          </button>
                        ))}
                      </div>
                    </div>

                    {evidence ? (
                      <EvidenceCard
                        evidence={evidence}
                        onChange={preset ? undefined : resetAiPicker}
                      />
                    ) : pickedSession ? (
                      <div className="rounded-lg border border-hairline bg-surface p-2.5 space-y-2 no-swipe">
                        <div className="flex items-center justify-between gap-2">
                          <button
                            type="button"
                            onClick={() => {
                              setPickedSession(null);
                              setTurns([]);
                            }}
                            className="inline-flex items-center gap-1 text-[10.5px] font-semibold text-ink-secondary hover:text-ink"
                          >
                            <ChevronLeft className="h-3 w-3" /> All conversations
                          </button>
                          <button
                            type="button"
                            onClick={pickWholeSession}
                            className="text-[10.5px] font-semibold text-primary hover:underline"
                          >
                            Report whole conversation
                          </button>
                        </div>
                        {loadingTurns ? (
                          <div className="flex items-center justify-center py-6 text-ink-muted">
                            <Sparkles className="h-4 w-4 animate-pulse mr-2" /> Loading answers…
                          </div>
                        ) : turns.length === 0 ? (
                          <p className="text-[11px] text-ink-muted py-3 text-center">
                            No reportable answers in this conversation.
                          </p>
                        ) : (
                          <div className="space-y-1.5 max-h-52 overflow-y-auto pr-1">
                            {turns.map((t) => (
                              <button
                                key={t.turn_ref}
                                type="button"
                                onClick={() => pickTurn(t)}
                                className="w-full text-left p-2 rounded-md border border-hairline bg-canvas-soft/50 hover:border-primary/50 hover:bg-canvas-soft transition-colors"
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <span className="text-[10px] font-semibold text-ink-muted">
                                    Turn {t.index}
                                  </span>
                                  {t.artifact_types?.length > 0 && (
                                    <span className="inline-flex items-center gap-1 text-[9.5px] text-ink-muted">
                                      <MessageSquare className="h-2.5 w-2.5" /> {t.artifact_types.length} card(s)
                                    </span>
                                  )}
                                </div>
                                <div className="text-[11px] font-medium text-ink truncate mt-0.5">
                                  {t.query}
                                </div>
                                <div className="text-[10.5px] text-ink-muted line-clamp-2 mt-0.5">
                                  {t.answer_excerpt}
                                </div>
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    ) : (
                      <div className="rounded-lg border border-hairline bg-surface p-2.5 space-y-2 no-swipe">
                        <div className="flex items-center justify-between gap-2">
                          <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-ink">
                            <MessageSquare className="h-3.5 w-3.5 text-primary" />
                            Choose a conversation
                          </span>
                          <span className="text-[10px] text-ink-muted">Recent first</span>
                        </div>
                        {loadingSessions ? (
                          <div className="flex items-center justify-center py-6 text-ink-muted">
                            <Sparkles className="h-4 w-4 animate-pulse mr-2" /> Loading conversations…
                          </div>
                        ) : pickerError ? (
                          <div className="py-4 text-center space-y-2">
                            <p className="text-[11px] text-rose-600">{pickerError}</p>
                            <ButtonUtility size="sm" onClick={loadSessions}>
                              Retry
                            </ButtonUtility>
                          </div>
                        ) : sessions.length === 0 ? (
                          <p className="text-[11px] text-ink-muted py-4 text-center">
                            No assistant conversations yet.
                          </p>
                        ) : (
                          <div className="space-y-1.5 max-h-52 overflow-y-auto pr-1">
                            {sessions.map((s) => (
                              <button
                                key={s.session_ref}
                                type="button"
                                onClick={() => pickSession(s)}
                                className="w-full text-left p-2 rounded-md border border-hairline bg-canvas-soft/50 hover:border-primary/50 hover:bg-canvas-soft transition-colors"
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <span className="text-[11px] font-medium text-ink truncate">
                                    {s.title}
                                  </span>
                                  <ChevronRight className="h-3.5 w-3.5 text-ink-muted shrink-0" />
                                </div>
                                <div className="text-[10px] text-ink-muted mt-0.5">
                                  {s.turn_count} turn(s)
                                  {s.updated_at ? ` • ${new Date(s.updated_at).toLocaleDateString()}` : ""}
                                </div>
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}

                {/* Description Textarea with Live 1000 chars counter */}
                <div className="space-y-1">
                  <div className="flex items-center justify-between">
                    <label className="font-semibold text-ink text-[11px]">
                      {isAi ? "Additional details" : "Detailed Description"}{" "}
                      {isAi
                        ? reason === "OTHER"
                          ? <span className="text-rose-500">*</span>
                          : "(optional)"
                        : <span className="text-rose-500">*</span>}
                    </label>
                    <span
                      className={`text-[10px] font-mono font-semibold ${
                        isOverLimit
                          ? "text-rose-600 font-bold"
                          : isNearLimit
                          ? "text-amber-600"
                          : "text-ink-muted"
                      }`}
                    >
                      {description.length} / {MAX_DESC_CHARS}
                    </span>
                  </div>
                  <textarea
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder={
                      isAi
                        ? "Anything else the reviewer should know? (optional)"
                        : "Explain what steps caused the problem, what you expected, and any error message you saw..."
                    }
                    maxLength={MAX_DESC_CHARS}
                    rows={3}
                    className="w-full p-2.5 rounded-xs border border-[#dddddd] dark:border-[#333333] bg-surface text-xs text-ink placeholder:text-ink-faint focus:outline-none focus:border-primary leading-relaxed resize-none"
                    required={!isAi || reason === "OTHER"}
                  />
                </div>

                {/* Screenshots Uploader (Max 3, Max 500KB each) */}
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 min-w-0">
                      <ImageIcon className="h-3.5 w-3.5 text-primary shrink-0" />
                      <label className="font-semibold text-ink text-[11px] whitespace-nowrap">
                        Attach Screenshots
                      </label>
                      <span className="text-[10.5px] text-ink-muted font-normal hidden sm:inline">
                        (Optional • Max 3)
                      </span>
                    </div>
                    <span className="text-[10px] font-mono text-ink-muted font-medium shrink-0">
                      {selectedFiles.length} / {MAX_SCREENSHOTS}
                    </span>
                  </div>
                  <p className="text-[10.5px] text-ink-muted sm:hidden">
                    Optional: Upload up to 3 images (Max 500KB each)
                  </p>

                  {filePreviews.length > 0 && (
                    <div className="grid grid-cols-3 gap-2 p-2 rounded-lg bg-canvas-soft border border-hairline">
                      {filePreviews.map((previewUrl, idx) => (
                        <div
                          key={idx}
                          className="relative rounded-md overflow-hidden border border-hairline aspect-video bg-surface group"
                        >
                          <img
                            src={previewUrl}
                            alt={`Attachment preview ${idx + 1}`}
                            className="w-full h-full object-cover"
                          />
                          <button
                            type="button"
                            onClick={() => handleRemoveFile(idx)}
                            className="absolute top-1 right-1 h-5 w-5 rounded-full bg-black/70 hover:bg-rose-600 text-white flex items-center justify-center transition-colors cursor-pointer"
                            title="Remove screenshot"
                          >
                            <X className="h-3 w-3" />
                          </button>
                          <span className="absolute bottom-1 left-1 px-1 rounded-xs text-[9px] font-mono bg-black/60 text-white">
                            {Math.round(selectedFiles[idx]?.size / 1024)} KB
                          </span>
                        </div>
                      ))}
                    </div>
                  )}

                  {selectedFiles.length < MAX_SCREENSHOTS && (
                    <div>
                      <input
                        ref={fileInputRef}
                        type="file"
                        accept="image/png,image/jpeg,image/webp"
                        multiple
                        onChange={handleFileChange}
                        className="hidden"
                        id="report-screenshot-input"
                      />
                      <label
                        htmlFor="report-screenshot-input"
                        className="flex items-center justify-center gap-2 p-3 rounded-lg border border-dashed border-hairline bg-surface hover:bg-canvas-soft hover:border-primary/50 transition-colors cursor-pointer text-ink-secondary hover:text-ink"
                      >
                        <Upload className="h-4 w-4 text-primary" />
                        <span className="font-medium text-xs">
                          Click to attach screenshot ({MAX_SCREENSHOTS - selectedFiles.length} remaining)
                        </span>
                      </label>
                    </div>
                  )}
                </div>

                {/* Actions */}
                <div className="flex flex-col-reverse sm:flex-row items-stretch sm:items-center justify-end gap-2.5 pt-3 border-t border-hairline">
                  <ButtonUtility
                    size="md"
                    type="button"
                    onClick={onClose}
                    disabled={isSubmitting}
                    className="w-full sm:w-auto justify-center"
                  >
                    Cancel
                  </ButtonUtility>
                  <ButtonPrimary
                    size="md"
                    type="submit"
                    isLoading={isSubmitting}
                    icon={<Send className="h-3.5 w-3.5" />}
                    disabled={!canSubmit}
                    className="w-full sm:w-auto justify-center"
                  >
                    <span>{isSubmitting ? "Submitting..." : "Submit Technical Report"}</span>
                  </ButtonPrimary>
                </div>
              </form>
            </div>

            {/* TAB 2: MY PAST REPORTS */}
            <div
              className={`w-1/2 shrink-0 min-w-0 px-1 pr-1.5 ${
                activeTab === "history"
                  ? "block opacity-100"
                  : isTransitioning
                  ? "block opacity-100"
                  : "h-0 max-h-0 overflow-hidden opacity-0 pointer-events-none"
              }`}
            >
              <div className="space-y-3">
                {loadingHistory ? (
                  <HistorySkeleton />
                ) : myReports.length === 0 ? (
                  <div className="py-10 text-center text-ink-muted space-y-2">
                    <CheckCircle2 className="h-8 w-8 text-emerald-500 mx-auto opacity-70" />
                    <div className="font-semibold text-ink text-xs">No issue reports submitted</div>
                    <p className="text-[11px] text-ink-muted max-w-xs mx-auto">
                      Everything looks clear! If you ever face an issue, use the &ldquo;Report an Issue&rdquo; tab.
                    </p>
                  </div>
                ) : (
                  <div className="space-y-2.5 max-h-[55vh] overflow-y-auto pr-1">
                    {myReports.map((rep) => {
                      const isResolved = rep.status === "RESOLVED";
                      const isInProgress = rep.status === "IN_PROGRESS";
                      const isAiReport = rep.origin === "AI_ASSISTANT" || rep.category === AI_CATEGORY;
                      const dateStr = rep.created_at
                        ? new Date(rep.created_at).toLocaleDateString(undefined, {
                            month: "short",
                            day: "numeric",
                            hour: "2-digit",
                            minute: "2-digit",
                          })
                        : "Recently";

                      return (
                        <div
                          key={rep.id}
                          className="p-3 rounded-lg border border-hairline bg-surface space-y-2"
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div>
                              <div className="font-bold text-ink text-xs leading-snug">
                                {rep.subject}
                              </div>
                              <div className="text-[10px] text-ink-muted mt-0.5">
                                Category:{" "}
                                <span className="font-medium text-ink-secondary">
                                  {isAiReport ? "AI Assistant Response" : rep.category?.replace(/_/g, " ")}
                                </span>{" "}
                                • {dateStr}
                              </div>
                              {isAiReport && rep.subcategory && (
                                <div className="mt-1">
                                  <span className="inline-flex items-center px-1.5 py-0.5 rounded-full bg-primary/10 text-primary text-[9.5px] font-semibold">
                                    {reasonLabel(rep.subcategory)}
                                  </span>
                                </div>
                              )}
                            </div>

                            <span
                              className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold border shrink-0 ${
                                isResolved
                                  ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                                  : isInProgress
                                  ? "bg-blue-50 text-blue-700 border-blue-200"
                                  : "bg-amber-50 text-amber-700 border-amber-200"
                              }`}
                            >
                              {isResolved && <CheckCircle2 className="h-2.5 w-2.5 mr-1" />}
                              {isInProgress && <Clock className="h-2.5 w-2.5 mr-1" />}
                              {rep.status?.replace("_", " ")}
                            </span>
                          </div>

                          {isAiReport && rep.evidence_preview?.query ? (
                            <div className="text-[11px] text-ink-secondary leading-relaxed bg-canvas-soft/60 p-2 rounded border border-hairline/60 space-y-1">
                              <p className="line-clamp-2">
                                <span className="font-semibold text-ink-muted">Q: </span>
                                {rep.evidence_preview.query}
                              </p>
                              <p className="line-clamp-2">
                                <span className="font-semibold text-ink-muted">A: </span>
                                {rep.evidence_preview.answer_excerpt}
                              </p>
                            </div>
                          ) : (
                            <p className="text-[11px] text-ink-secondary leading-relaxed bg-canvas-soft/60 p-2 rounded border border-hairline/60">
                              {rep.description}
                            </p>
                          )}

                          {rep.screenshots && rep.screenshots.length > 0 && (
                            <div className="flex items-center gap-1.5 text-[10.5px] text-ink-muted">
                              <ImageIcon className="h-3.5 w-3.5 text-primary" />
                              <span>{rep.screenshots.length} screenshot(s) attached</span>
                            </div>
                          )}

                          {rep.admin_notes && (
                            <div className="p-2 rounded bg-emerald-50/80 border border-emerald-200 text-emerald-950 text-[11px] space-y-0.5">
                              <span className="font-bold text-emerald-900 block flex items-center gap-1">
                                <CheckCircle2 className="h-3 w-3 text-emerald-600" />
                                Admin Resolution Response:
                              </span>
                              <p className="leading-relaxed">{rep.admin_notes}</p>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="flex justify-end pt-3 mt-3 border-t border-hairline shrink-0">
                <ButtonUtility onClick={onClose}>Close</ButtonUtility>
              </div>
            </div>
          </div>
        </div>
      </div>
    </ModalCard>
  );
}
