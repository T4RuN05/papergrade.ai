"use client";

import React, { useMemo, useState, useCallback, useEffect, useRef } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  ArrowUpRight,
  Calendar,
  ChevronDown,
  ChevronRight,
  Download,
  Eye,
  FileText,
  Layers,
  Award,
  TrendingUp,
  CheckCircle2,
  Pencil,
  BookOpen,
  Sparkles,
  Target,
  Loader2,
  Save,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import {
  AnimatedNumber,
  FeatureCard,
  FormInput,
  MathText,
  ModalCard,
  MetricValue,
  NumberFlowGroup,
  Skeleton,
} from "@/components/ui";
import { StaffAvatar } from "@/components/tenancy/StaffAvatar";
import { StudentMarksTrajectory } from "@/components/student/StudentMarksTrajectory";
import { AiBriefingCard } from "@/components/analytics/AiBriefingCard";
import { LostMarksAutopsyCard } from "@/components/analytics/LostMarksAutopsyCard";
import { useAiOverview, useStaffStudentAnalytics, useStudentPerformance } from "@/lib/queries";
import { api } from "@/lib/api";
import { formatExamDate, resolveExamDate } from "@/lib/dateFormat";
import type { StudentUpdatePayload } from "./ParentPhoneModal";

export type StudentPerformanceTab = "overview" | "analytics";

type ModalSlideView =
  | { type: "main" }
  | { type: "edit" }
  | { type: "autopsy"; bucket: string }
  | { type: "topic"; topic: any };

const MISTAKE_LABEL: Record<string, string> = {
  CONCEPT_GAP: "Concept Gap",
  EXECUTION_SLIP: "Silly Slip",
  UNATTEMPTED: "Skipped",
  PRESENTATION: "Presentation",
  MASTERED: "Mastered",
};

export interface StudentPerformanceModalProps {
  isOpen: boolean;
  studentId: string | null;
  initialStudent?: any | null;
  returnUrl: string;
  activeTab?: StudentPerformanceTab;
  onTabChange?: (tab: StudentPerformanceTab) => void;
  onClose: () => void;
  onEditStudent?: (student: any) => void;
  onSaveStudent?: (studentId: string, data: StudentUpdatePayload) => Promise<boolean>;
  onDeleteStudent?: (studentId: string, studentName: string) => void;
}

const ExamAccordionRow = React.memo(function ExamAccordionRow({
  sub,
  isExpanded,
  onToggle,
  gradingHref,
}: {
  sub: any;
  isExpanded: boolean;
  onToggle: (id: string) => void;
  gradingHref: string;
}) {
  const isAbsent = Boolean(
    sub.is_absent ||
      sub.submission_status === "ABSENT" ||
      sub.status === "ABSENT" ||
      String(sub.id || "").startsWith("absent_")
  );
  const isPublished = Boolean(sub.is_published || sub.publication_status === "PUBLISHED");
  const isPurged = Boolean(sub.is_document_purged);
  const awarded = Number(sub.total_awarded_marks ?? 0);
  const maxMarks = Number(sub.max_marks ?? sub.exam_total_marks ?? 0);
  const pct = sub.percentage != null ? Number(sub.percentage) : maxMarks > 0 ? (awarded / maxMarks) * 100 : 0;
  const revStatus = String(sub.revaluation?.status || "").toUpperCase();
  const isRevalPending =
    Boolean(sub.revaluation) &&
    !sub.revaluation.fully_resolved &&
    ["SUBMITTED", "UNDER_REVIEW", "IN_REVIEW", "PENDING"].includes(revStatus);
  const isMarksRevised =
    Boolean(sub.revaluation?.decision === "MARKS_REVISED") ||
    Boolean(sub.revaluation?.question_decisions?.some((d: any) => d.decision === "MARKS_REVISED"));

  const statusLabel = isAbsent
    ? "Absent"
    : isRevalPending
      ? "In Revaluation"
      : isMarksRevised
        ? "Marks Revised"
        : isPublished
          ? "Published"
          : "Grading in Progress";

  const statusDot = isAbsent
    ? "bg-rose-500"
    : isRevalPending
      ? "bg-amber-500"
      : isMarksRevised || isPublished
        ? "bg-emerald-500"
        : "bg-amber-500";

  const dateLabel = formatExamDate(resolveExamDate(sub));

  return (
    <div
      className={`rounded-lg border transition-colors ${
        isExpanded ? "border-primary/40 bg-surface" : "border-hairline bg-surface hover:border-ink-faint/60"
      }`}
    >
      <button
        type="button"
        onClick={() => onToggle(sub.id)}
        className="w-full text-left p-3 sm:p-3.5 flex items-center justify-between gap-3 cursor-pointer"
        aria-expanded={isExpanded}
      >
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs">
            <span className="font-semibold text-ink truncate max-w-full">
              {sub.exam_title || "Examination"}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-ink-muted">
            <span>{sub.exam_subject || "General"}</span>
            {dateLabel && (
              <>
                <span className="text-ink-faint">•</span>
                <span className="inline-flex items-center gap-1 tabular-nums">
                  <Calendar className="h-3 w-3 text-ink-faint shrink-0" />
                  <span>{dateLabel}</span>
                </span>
              </>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
            <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-canvas-soft border border-hairline text-[11px] font-medium text-ink-secondary">
              <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${statusDot}`} />
              <span>{statusLabel}</span>
            </span>
            {!isAbsent && isPublished && (
              <span className="inline-flex items-center px-2 py-0.5 rounded-full bg-canvas-soft border border-hairline text-[11px] font-mono tabular-nums font-medium text-ink">
                {awarded.toFixed(1)} / {maxMarks}m ({pct.toFixed(0)}%)
              </span>
            )}
          </div>
        </div>
        <ChevronDown
          className={`h-4 w-4 text-ink-muted shrink-0 transition-transform duration-200 ease-out ${
            isExpanded ? "rotate-180 text-primary" : "rotate-0"
          }`}
        />
      </button>

      <div
        className={`grid transition-[grid-template-rows] duration-250 ease-[cubic-bezier(0.16,1,0.3,1)] ${
          isExpanded ? "grid-rows-[1fr]" : "grid-rows-[0fr]"
        }`}
      >
        <div className="overflow-hidden min-h-0">
          <div className="px-3 pb-3 sm:px-3.5 sm:pb-3.5 pt-2.5 border-t border-hairline space-y-2.5">
            {isAbsent ? (
              <p className="text-xs text-ink-muted leading-relaxed">
                No answer sheet was submitted before the window closed for this examination.
              </p>
            ) : (
              <>
                <div className="grid grid-cols-3 gap-2 rounded-md bg-canvas-soft border border-hairline p-2.5 text-center sm:text-left">
                  <div>
                    <span className="text-[10px] text-ink-muted block">Total Score</span>
                    <span className="font-mono tabular-nums text-xs sm:text-sm font-semibold text-ink">
                      {isPublished || sub.total_awarded_marks != null
                        ? `${awarded.toFixed(1)} / ${maxMarks}`
                        : "Pending"}
                    </span>
                  </div>
                  <div>
                    <span className="text-[10px] text-ink-muted block">Percentage</span>
                    <span className="font-mono tabular-nums text-xs sm:text-sm font-semibold text-ink">
                      {isPublished || sub.percentage != null ? `${pct.toFixed(1)}%` : "—"}
                    </span>
                  </div>
                  <div>
                    <span className="text-[10px] text-ink-muted block">Paper Status</span>
                    <span className="text-xs font-medium text-ink-secondary">
                      {isPurged ? "Archived" : statusLabel}
                    </span>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  <Link
                    href={gradingHref}
                    className="notion-btn-primary justify-center text-xs"
                  >
                    <Eye className="h-3.5 w-3.5 shrink-0" />
                    <span>{isPurged ? "View Marks Ledger" : "Inspect Script"}</span>
                  </Link>
                  {isPublished && !isPurged && (
                    <a
                      href={api.getAnnotatedPdfUrl(sub.id)}
                      target="_blank"
                      rel="noreferrer"
                      className="notion-btn-utility justify-center text-xs"
                    >
                      <Download className="h-3.5 w-3.5 text-primary shrink-0" />
                      <span>Download Graded PDF</span>
                    </a>
                  )}
                </div>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
});

export const StudentPerformanceModal = React.memo(function StudentPerformanceModal({
  isOpen,
  studentId,
  initialStudent,
  returnUrl,
  activeTab,
  onTabChange,
  onClose,
  onEditStudent,
  onSaveStudent,
  onDeleteStudent,
}: StudentPerformanceModalProps) {
  const router = useRouter();
  const [localTab, setLocalTab] = useState<StudentPerformanceTab>("overview");
  const tab = activeTab ?? localTab;
  const setTab = useCallback(
    (next: StudentPerformanceTab) => {
      if (onTabChange) onTabChange(next);
      else setLocalTab(next);
    },
    [onTabChange]
  );

  // In-modal horizontal slide navigation (keeps single modal mounted on mobile & desktop)
  const [slideView, setSlideView] = useState<ModalSlideView>({ type: "main" });
  const slideContainerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (slideView.type !== "main") {
      slideContainerRef.current?.parentElement?.scrollTo({ top: 0 });
    }
  }, [slideView.type]);

  // Edit Details inline state (used when onSaveStudent is provided)
  const [editFullName, setEditFullName] = useState("");
  const [editEmail, setEditEmail] = useState("");
  const [editPhone, setEditPhone] = useState("");
  const [editParentPhone, setEditParentPhone] = useState("");
  const [editSaving, setEditSaving] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);

  const { data, isLoading, isError } = useStudentPerformance(isOpen ? studentId : null);
  const analyticsEnabled = isOpen && tab === "analytics" && Boolean(studentId);
  const staffAnalyticsQuery = useStaffStudentAnalytics(studentId, analyticsEnabled);
  const overviewQuery = useAiOverview({
    scope_type: "STUDENT_EXAM",
    scope_id: studentId ?? undefined,
    enabled: analyticsEnabled,
  });

  const activeAutopsyBucket = slideView.type === "autopsy" ? slideView.bucket : null;
  const autopsyDetailQuery = useQuery({
    queryKey: ["analytics", "autopsy", "staff", studentId || "self", activeAutopsyBucket],
    queryFn: () => api.getStaffStudentAutopsy(studentId!, activeAutopsyBucket!),
    enabled: Boolean(isOpen && studentId && activeAutopsyBucket),
    staleTime: 60_000,
  });

  const analyticsData = staffAnalyticsQuery.data?.analytics ?? null;
  const topicsData = staffAnalyticsQuery.data?.topics ?? null;
  const weakTopics: any[] = Array.isArray(topicsData?.topics) ? topicsData.topics.slice(0, 6) : [];
  const masteredTopics: any[] = Array.isArray(topicsData?.mastered_topics)
    ? topicsData.mastered_topics.slice(0, 4)
    : [];
  const overview = overviewQuery.data ?? null;

  const [expandedExamId, setExpandedExamId] = useState<string | null>(null);

  useEffect(() => {
    setExpandedExamId(null);
    setSlideView({ type: "main" });
  }, [studentId, isOpen]);

  const student = data?.student || initialStudent;
  const summary = data?.summary;
  const submissions = useMemo(() => data?.submissions || [], [data?.submissions]);

  const initialEditName = (student?.full_name || student?.student_name || "").trim();
  const initialEditEmail = (student?.email || "").trim();
  const initialEditPhone = (student?.phone || "").trim();
  const initialEditParentPhone = (student?.parent_phone || "").trim();

  const openEditSlide = useCallback(() => {
    if (!student) return;
    if (!onSaveStudent && onEditStudent) {
      onEditStudent(student);
      return;
    }
    setEditFullName(student.full_name || student.student_name || "");
    setEditEmail(student.email || "");
    setEditPhone(student.phone || "");
    setEditParentPhone(student.parent_phone || "");
    setEditError(null);
    setEditSaving(false);
    setSlideView({ type: "edit" });
  }, [student, onSaveStudent, onEditStudent]);

  const editParentDigits = editParentPhone.replace(/\D/g, "").slice(0, 10);
  const editDirty =
    editFullName.trim() !== initialEditName ||
    editEmail.trim() !== initialEditEmail ||
    editPhone.trim() !== initialEditPhone ||
    editParentDigits !== initialEditParentPhone;

  const handleSaveEdit = useCallback(async () => {
    if (!student || !onSaveStudent || editSaving) return;
    const nameTrim = editFullName.trim();
    if (!nameTrim) {
      setEditError("Student full name cannot be empty.");
      return;
    }
    if (editParentDigits.length > 0 && editParentDigits.length !== 10) {
      setEditError("Enter a 10-digit parent mobile number, or leave it blank to remove access.");
      return;
    }
    const payload: StudentUpdatePayload = {};
    if (nameTrim !== initialEditName) payload.full_name = nameTrim;
    if (editEmail.trim() !== initialEditEmail) payload.email = editEmail.trim();
    if (editPhone.trim() !== initialEditPhone) payload.phone = editPhone.trim();
    if (editParentDigits !== initialEditParentPhone) payload.parent_phone = editParentDigits;

    setEditSaving(true);
    setEditError(null);
    try {
      const ok = await onSaveStudent(student.id, payload);
      if (ok) {
        setSlideView({ type: "main" });
      } else {
        setEditError("Could not save student details. Please try again.");
      }
    } finally {
      setEditSaving(false);
    }
  }, [
    student,
    onSaveStudent,
    editSaving,
    editFullName,
    editEmail,
    editPhone,
    editParentDigits,
    initialEditName,
    initialEditEmail,
    initialEditPhone,
    initialEditParentPhone,
  ]);

  const handleToggleExam = useCallback((id: string) => {
    setExpandedExamId((prev) => (prev === id ? null : id));
  }, []);

  const buildGradingHref = useCallback(
    (subId: string) => `/grading/${subId}?returnTo=${encodeURIComponent(returnUrl)}`,
    [returnUrl]
  );

  const handleInspectFromChart = useCallback(
    (sub: any) => {
      if (!sub?.id || sub.is_absent || String(sub.id).startsWith("absent_")) return;
      router.push(buildGradingHref(sub.id));
    },
    [router, buildGradingHref]
  );

  const studentName = student?.full_name || student?.student_name || "Student";
  const isClaimed = Boolean(student?.account_claimed);
  const isDetailSlide = slideView.type !== "main";

  const modalTitle =
    slideView.type === "edit"
      ? "Student & Parent Details"
      : slideView.type === "autopsy"
        ? slideView.bucket
        : slideView.type === "topic"
          ? slideView.topic?.chapter_name || "Topic Details"
          : "Student Performance Report";

  const autopsyItems: any[] = Array.isArray(autopsyDetailQuery.data?.items)
    ? autopsyDetailQuery.data.items
    : [];

  return (
    <ModalCard
      isOpen={isOpen}
      onClose={() => {
        if (editSaving) return;
        if (isDetailSlide) setSlideView({ type: "main" });
        else onClose();
      }}
      title={modalTitle}
      maxWidth="max-w-3xl"
      disableClose={editSaving}
      preventBackdropClose={editSaving}
    >
      <div ref={slideContainerRef} className="relative overflow-x-clip shrink-0">
        {/* Sliding 2-Pane Track (Main <-> Detail) */}
        <div
          className={`flex w-[200%] items-start transition-transform duration-[280ms] ease-[cubic-bezier(0.22,1,0.36,1)] ${
            isDetailSlide ? "-translate-x-1/2" : "translate-x-0"
          }`}
        >
          {/* PANE 0: Main Student Performance Report */}
          <div className={`w-1/2 shrink-0 pr-0.5 space-y-5 ${isDetailSlide ? "pointer-events-none select-none opacity-0 h-0 overflow-hidden" : ""}`}>
            {/* Profile Header Strip */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3.5 rounded-lg bg-canvas-soft border border-hairline">
          <div className="flex items-center gap-3 min-w-0">
            <StaffAvatar
              name={studentName}
              pictureUrl={student?.google_picture}
              fallback="S"
              size="md"
            />
            <div className="min-w-0 space-y-0.5">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-sm sm:text-base font-semibold text-ink truncate">
                  {studentName}
                </h3>
                {student?.roll_number && (
                  <span className="font-mono text-[11px] font-medium px-2 py-0.5 rounded-xs bg-surface border border-hairline text-ink-secondary">
                    {student.roll_number}
                  </span>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-ink-muted">
                <span className="inline-flex items-center gap-1">
                  <span className={`w-1.5 h-1.5 rounded-full ${isClaimed ? "bg-emerald-500" : "bg-ink-faint"}`} />
                  {isClaimed ? "PWA Claimed" : "Unclaimed"}
                </span>
                <span className="text-ink-faint">•</span>
                <span className="inline-flex items-center gap-1">
                  <span className={`w-1.5 h-1.5 rounded-full ${student?.parent_registered ? "bg-emerald-500" : "bg-ink-faint"}`} />
                  {student?.parent_registered ? "Parent Active" : student?.parent_phone ? "Parent Not Joined" : "No Parent Phone"}
                </span>
              </div>
            </div>
          </div>

          {(onSaveStudent || onEditStudent) && student && (
            <button
              type="button"
              onClick={openEditSlide}
              className="notion-btn-utility justify-center text-xs shrink-0 w-full sm:w-auto"
            >
              <Pencil className="h-3.5 w-3.5 text-ink-secondary shrink-0" />
              <span>Edit Details</span>
            </button>
          )}
        </div>

        {/* 2-Tab Segmented Switcher */}
        <div
          role="tablist"
          aria-label="Student report view"
          className="grid grid-cols-2 p-1 rounded-lg bg-canvas-soft border border-hairline gap-1"
        >
          <button
            type="button"
            role="tab"
            aria-selected={tab === "overview"}
            onClick={() => setTab("overview")}
            className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors cursor-pointer ${
              tab === "overview"
                ? "bg-surface text-ink border border-hairline shadow-xs"
                : "text-ink-muted hover:text-ink border border-transparent"
            }`}
          >
            Overview &amp; Exams
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "analytics"}
            onClick={() => setTab("analytics")}
            className={`inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium transition-colors cursor-pointer ${
              tab === "analytics"
                ? "bg-surface text-ink border border-hairline shadow-xs"
                : "text-ink-muted hover:text-ink border border-transparent"
            }`}
          >
            <Sparkles className="h-3 w-3 text-primary shrink-0" />
            <span>Analytics &amp; AI Plan</span>
          </button>
        </div>

        {tab === "overview" ? (
          <>
            {/* Academic Snapshot KPI Grid */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
          <div className="rounded-lg border border-hairline bg-surface p-3 space-y-1">
            <div className="flex items-center justify-between text-[11px] text-ink-muted">
              <span>Submitted</span>
              <Layers className="h-3.5 w-3.5 text-ink-faint" />
            </div>
            <MetricValue
              isLoading={isLoading}
              value={summary?.submitted_count ?? 0}
              className="notion-heading-3 text-lg text-ink tabular-nums"
              width="w-8"
            />
            <div className="text-[10px] text-ink-muted">Answer sheets</div>
          </div>

          <div className="rounded-lg border border-hairline bg-surface p-3 space-y-1">
            <div className="flex items-center justify-between text-[11px] text-ink-muted">
              <span>Published</span>
              <Award className="h-3.5 w-3.5 text-ink-faint" />
            </div>
            <MetricValue
              isLoading={isLoading}
              value={summary?.published_count ?? 0}
              className="notion-heading-3 text-lg text-ink tabular-nums"
              width="w-8"
            />
            <div className="text-[10px] text-ink-muted">Official scores</div>
          </div>

          <div className="rounded-lg border border-hairline bg-surface p-3 space-y-1">
            <div className="flex items-center justify-between text-[11px] text-ink-muted">
              <span>Average</span>
              <TrendingUp className="h-3.5 w-3.5 text-ink-faint" />
            </div>
            <MetricValue
              isLoading={isLoading}
              value={`${(summary?.average_pct ?? 0).toFixed(1)}%`}
              className="notion-heading-3 text-lg text-ink tabular-nums"
              width="w-12"
            />
            <div className="text-[10px] text-ink-muted">Across published</div>
          </div>

          <div className="rounded-lg border border-hairline bg-surface p-3 space-y-1">
            <div className="flex items-center justify-between text-[11px] text-ink-muted">
              <span>Attendance</span>
              <CheckCircle2 className="h-3.5 w-3.5 text-ink-faint" />
            </div>
            <MetricValue
              isLoading={isLoading}
              value={`${(summary?.attendance_pct ?? 0).toFixed(0)}%`}
              className="notion-heading-3 text-lg text-ink tabular-nums"
              width="w-12"
            />
            <div className="text-[10px] text-ink-muted tabular-nums">
              {summary ? `${summary.submitted_count}/${summary.total_exams} exams` : "—"}
            </div>
          </div>
        </div>

        {/* Performance & Attendance Graph (exact Student Portal component) */}
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <h4 className="text-xs font-semibold text-ink">Performance &amp; Attendance</h4>
            <span className="text-[11px] text-ink-muted">Tap a point to open grading view</span>
          </div>
          <StudentMarksTrajectory
            submissions={submissions}
            readOnly={true}
            isLoading={isLoading}
            onInspectSubmission={handleInspectFromChart}
          />
        </div>

        {/* Exam-wise Expandable Cards */}
        <div className="space-y-2.5">
          <div className="flex items-center justify-between">
            <h4 className="text-xs font-semibold text-ink">
              Exam-wise History ({submissions.length})
            </h4>
            <span className="text-[11px] text-ink-muted">Expand to inspect script</span>
          </div>

          {isLoading ? (
            <div className="space-y-2">
              {[1, 2, 3].map((i) => (
                <div key={i} className="p-3.5 rounded-lg border border-hairline bg-surface space-y-2">
                  <Skeleton className="h-4 w-1/2 rounded" />
                  <Skeleton className="h-3 w-1/3 rounded" />
                </div>
              ))}
            </div>
          ) : isError ? (
            <div className="p-4 rounded-lg border border-hairline bg-canvas-soft text-xs text-ink-muted text-center">
              Could not load student performance report. Please try again.
            </div>
          ) : submissions.length === 0 ? (
            <div className="p-6 rounded-lg border border-dashed border-hairline bg-canvas-soft text-center space-y-1.5">
              <FileText className="h-5 w-5 text-ink-faint mx-auto" />
              <p className="text-xs font-medium text-ink">No exam records yet</p>
              <p className="text-[11px] text-ink-muted">
                Submissions and attendance will appear once exams are conducted for this batch.
              </p>
            </div>
          ) : (
            <div className="space-y-2">
              {submissions.map((sub: any) => (
                <ExamAccordionRow
                  key={sub.id}
                  sub={sub}
                  isExpanded={expandedExamId === sub.id}
                  onToggle={handleToggleExam}
                  gradingHref={buildGradingHref(sub.id)}
                />
              ))}
            </div>
          )}
        </div>
          </>
        ) : (
          <div className="space-y-4">
            <AiBriefingCard
              title="AI Action Plan"
              overview={overview}
              loading={overviewQuery.isPending}
            />

            {staffAnalyticsQuery.isPending ? (
              <div className="space-y-3">
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                  {[1, 2, 3, 4].map((i) => (
                    <Skeleton key={i} className="h-[72px] rounded-lg" />
                  ))}
                </div>
                <Skeleton className="h-44 rounded-lg" />
                <Skeleton className="h-36 rounded-lg" />
              </div>
            ) : staffAnalyticsQuery.isError ? (
              <div className="p-4 rounded-lg border border-hairline bg-canvas-soft text-xs text-ink-muted text-center">
                Could not load student analytics. Please try again.
              </div>
            ) : (
              <>
                <NumberFlowGroup>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                    <FeatureCard className="p-3">
                      <div className="text-[11px] text-ink-muted">Average Score</div>
                      <div className="text-lg font-bold text-ink mt-0.5 font-mono tabular-nums">
                        <AnimatedNumber
                          value={Number(analyticsData?.average_pct ?? 0)}
                          format={{ maximumFractionDigits: 1 }}
                          suffix="%"
                        />
                      </div>
                    </FeatureCard>
                    <FeatureCard className="p-3">
                      <div className="text-[11px] text-ink-muted">Consistency</div>
                      <div className="text-lg font-bold text-ink mt-0.5 font-mono tabular-nums">
                        <AnimatedNumber
                          value={Number(analyticsData?.consistency_score ?? 0)}
                          format={{ maximumFractionDigits: 1 }}
                          suffix="%"
                        />
                      </div>
                    </FeatureCard>
                    <FeatureCard className="p-3">
                      <div className="text-[11px] text-ink-muted">Attempt Rate</div>
                      <div className="text-lg font-bold text-ink mt-0.5 font-mono tabular-nums">
                        <AnimatedNumber
                          value={Number(analyticsData?.attempt_rate_pct ?? 0)}
                          format={{ maximumFractionDigits: 1 }}
                          suffix="%"
                        />
                      </div>
                    </FeatureCard>
                    <FeatureCard className="p-3">
                      <div className="text-[11px] text-ink-muted">Accuracy</div>
                      <div className="text-lg font-bold text-ink mt-0.5 font-mono tabular-nums">
                        <AnimatedNumber
                          value={Number(analyticsData?.accuracy_pct ?? 0)}
                          format={{ maximumFractionDigits: 1 }}
                          suffix="%"
                        />
                      </div>
                    </FeatureCard>
                  </div>
                </NumberFlowGroup>

                <LostMarksAutopsyCard
                  rows={analyticsData?.lost_marks_autopsy || []}
                  mode="staff"
                  studentId={studentId || undefined}
                  returnTo={returnUrl}
                  onSelectBucket={(bucket) => setSlideView({ type: "autopsy", bucket })}
                />

                {/* Inline Topic Revision Radar */}
                <FeatureCard className="p-4 space-y-3 overflow-hidden">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-xs font-semibold text-ink">
                      <BookOpen className="h-4 w-4 text-primary shrink-0" />
                      <span>Topic Revision Radar</span>
                    </div>
                    <span className="text-[10px] text-ink-faint">Tap a topic to inspect</span>
                  </div>

                  {weakTopics.length === 0 && masteredTopics.length === 0 ? (
                    <p className="text-xs text-ink-muted py-4 text-center">
                      No chapter-level topic breakdown available yet.
                    </p>
                  ) : (
                    <div className="space-y-3">
                      {weakTopics.length > 0 && (
                        <div className="space-y-2">
                          <div className="text-[10px] font-semibold uppercase tracking-wide text-ink-muted">
                            Needs Attention
                          </div>
                          <div className="space-y-1.5">
                            {weakTopics.map((t: any, idx: number) => (
                              <button
                                key={`${t.subject || "sub"}-${t.chapter_name || idx}-${t.subtopic || idx}-${idx}`}
                                type="button"
                                onClick={() => setSlideView({ type: "topic", topic: t })}
                                className="w-full text-left flex items-center justify-between gap-3 rounded-md border border-hairline bg-canvas-soft/60 hover:bg-canvas-soft px-3 py-2.5 text-xs transition-colors cursor-pointer"
                              >
                                <div className="min-w-0 flex-1 space-y-0.5">
                                  <div className="flex flex-wrap items-center gap-1.5">
                                    <span className="font-medium text-ink truncate">
                                      {t.chapter_name || t.subtopic || "Topic"}
                                    </span>
                                    {t.subject && (
                                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-surface border border-hairline text-ink-muted">
                                        {t.subject}
                                      </span>
                                    )}
                                  </div>
                                  <div className="text-[10px] text-ink-muted truncate">
                                    {[
                                      t.subtopic && t.subtopic !== t.chapter_name ? t.subtopic : null,
                                      MISTAKE_LABEL[t.dominant_mistake] || t.dominant_mistake || null,
                                    ]
                                      .filter(Boolean)
                                      .join(" · ")}
                                  </div>
                                </div>
                                <div className="flex items-center gap-1.5 shrink-0">
                                  <div className="text-right space-y-0.5">
                                    <div className="font-mono tabular-nums text-[11px] font-semibold text-amber-600">
                                      −{Number(t.marks_lost ?? 0)}m
                                    </div>
                                    {t.mastery_pct != null && (
                                      <div className="font-mono tabular-nums text-[10px] text-ink-muted">
                                        {Number(t.mastery_pct).toFixed(0)}% mastery
                                      </div>
                                    )}
                                  </div>
                                  <ChevronRight className="h-3.5 w-3.5 text-ink-muted shrink-0" />
                                </div>
                              </button>
                            ))}
                          </div>
                        </div>
                      )}

                      {masteredTopics.length > 0 && (
                        <div className="space-y-2">
                          <div className="text-[10px] font-semibold uppercase tracking-wide text-ink-muted">
                            Mastered
                          </div>
                          <div className="flex flex-wrap gap-1.5">
                            {masteredTopics.map((t: any, idx: number) => (
                              <button
                                key={`m-${t.subject || "sub"}-${t.chapter_name || idx}-${idx}`}
                                type="button"
                                onClick={() => setSlideView({ type: "topic", topic: t })}
                                className="inline-flex items-center gap-1.5 rounded-full border border-hairline bg-canvas-soft hover:border-ink-faint/60 px-2.5 py-1 text-[11px] text-ink-secondary transition-colors cursor-pointer"
                              >
                                <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 shrink-0" />
                                <span className="truncate max-w-[180px]">
                                  {t.subtopic && t.subtopic !== t.chapter_name
                                    ? `${t.chapter_name} · ${t.subtopic}`
                                    : t.chapter_name || "Chapter"}
                                </span>
                                {t.mastery_pct != null && (
                                  <span className="font-mono tabular-nums text-[10px] text-ink-muted">
                                    {Number(t.mastery_pct).toFixed(0)}%
                                  </span>
                                )}
                              </button>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </FeatureCard>
              </>
            )}
          </div>
        )}
          </div>

          {/* PANE 1: Slide-in Detail View (Edit Details / Autopsy / Topic Radar) */}
          <div className={`w-1/2 shrink-0 pl-0.5 space-y-4 ${!isDetailSlide ? "pointer-events-none select-none opacity-0 h-0 overflow-hidden" : ""}`}>
            <button
              type="button"
              disabled={editSaving}
              onClick={() => setSlideView({ type: "main" })}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-ink-muted hover:text-ink transition-colors cursor-pointer disabled:opacity-50"
            >
              <ArrowLeft className="h-3.5 w-3.5 shrink-0" />
              <span>Back to Report</span>
            </button>

            {slideView.type === "edit" && student && (
              <div className="space-y-4">
                <div className="rounded-lg border border-hairline bg-canvas-soft p-3.5 space-y-1.5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="font-mono text-xs font-semibold text-ink">{student.roll_number}</div>
                      <div className="text-sm font-semibold text-ink truncate mt-0.5">{studentName}</div>
                    </div>
                    <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-medium bg-surface border border-hairline text-ink-secondary shrink-0">
                      <span
                        className={`w-1.5 h-1.5 rounded-full ${isClaimed ? "bg-emerald-500" : "bg-ink-faint"}`}
                      />
                      {isClaimed ? "Claimed" : "Unclaimed"}
                    </span>
                  </div>
                  {!isClaimed && student.student_id_num && (
                    <div className="text-[11px] text-ink-muted">
                      Claim ID: <span className="font-mono font-semibold text-ink">{student.student_id_num}</span>
                    </div>
                  )}
                  <div className="text-[11px] text-ink-muted">
                    {student.parent_registered
                      ? "Parent portal active (parent has signed in)."
                      : "Parent has not signed in to the portal yet."}
                  </div>
                </div>

                <div className="space-y-3">
                  <FormInput
                    label="Full Name"
                    required
                    value={editFullName}
                    onChange={(e) => {
                      setEditFullName(e.target.value);
                      setEditError(null);
                    }}
                    placeholder="Student full name"
                  />

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <FormInput
                      label="Student Email"
                      type="email"
                      value={editEmail}
                      onChange={(e) => {
                        setEditEmail(e.target.value);
                        setEditError(null);
                      }}
                      placeholder="student@example.com"
                    />
                    <FormInput
                      label="Student Phone"
                      type="tel"
                      inputMode="numeric"
                      value={editPhone}
                      onChange={(e) => {
                        setEditPhone(e.target.value);
                        setEditError(null);
                      }}
                      placeholder="Optional phone"
                    />
                  </div>

                  <FormInput
                    label="Parent Mobile Number"
                    type="tel"
                    inputMode="numeric"
                    placeholder="10-digit mobile number"
                    value={editParentPhone}
                    maxLength={10}
                    onChange={(e) => {
                      setEditParentPhone(e.target.value.replace(/\D/g, "").slice(0, 10));
                      setEditError(null);
                    }}
                  />
                </div>

                <p className="flex gap-1.5 text-[11px] text-ink-muted leading-relaxed">
                  <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-primary mt-0.5" />
                  <span>
                    The parent signs in at <code className="font-mono text-ink">/parent/login</code> using this
                    student&apos;s roll number and parent mobile number. Changing or clearing the parent number
                    immediately revokes the previous parent&apos;s access.
                  </span>
                </p>

                {editError && <p className="text-xs text-red-600 dark:text-[#f28b82]">{editError}</p>}

                <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 pt-3 border-t border-hairline">
                  {onDeleteStudent ? (
                    <button
                      type="button"
                      disabled={editSaving}
                      onClick={() => {
                        onClose();
                        onDeleteStudent(student.id, studentName);
                      }}
                      className="notion-btn-danger justify-center text-xs disabled:opacity-50"
                    >
                      <Trash2 className="h-3.5 w-3.5 shrink-0" />
                      <span>Remove Student</span>
                    </button>
                  ) : (
                    <div />
                  )}
                  <div className="grid grid-cols-2 sm:flex sm:items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setSlideView({ type: "main" })}
                      disabled={editSaving}
                      className="notion-btn-utility justify-center"
                    >
                      Cancel
                    </button>
                    <button
                      type="button"
                      onClick={handleSaveEdit}
                      disabled={!editDirty || editSaving}
                      className="notion-btn-primary justify-center disabled:opacity-50"
                    >
                      {editSaving ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
                      ) : (
                        <Save className="h-3.5 w-3.5 shrink-0" />
                      )}
                      <span>{editSaving ? "Saving..." : "Save Changes"}</span>
                    </button>
                  </div>
                </div>
              </div>
            )}

            {slideView.type === "autopsy" && (
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2 px-3 py-2 rounded-lg bg-canvas-soft border border-hairline">
                  <div className="flex items-center gap-2 text-xs font-semibold text-ink min-w-0">
                    <Target className="h-4 w-4 text-amber-600 shrink-0" />
                    <span className="truncate">{slideView.bucket}</span>
                  </div>
                  <span className="text-[11px] font-mono tabular-nums text-amber-600 shrink-0">
                    {autopsyDetailQuery.isPending
                      ? "Loading..."
                      : `${autopsyItems.length} item${autopsyItems.length === 1 ? "" : "s"} · −${autopsyDetailQuery.data?.total_lost_marks ?? 0}m`}
                  </span>
                </div>

                {autopsyDetailQuery.isPending ? (
                  <div className="space-y-2.5">
                    {[1, 2, 3].map((i) => (
                      <div key={i} className="rounded-lg border border-hairline p-3 space-y-2">
                        <Skeleton className="h-4 w-40 rounded" />
                        <Skeleton className="h-3 w-full rounded" />
                      </div>
                    ))}
                  </div>
                ) : autopsyDetailQuery.isError ? (
                  <p className="text-xs text-rose-600 text-center py-8">
                    Could not load lost-marks details. Please try again.
                  </p>
                ) : autopsyItems.length === 0 ? (
                  <p className="text-xs text-ink-muted text-center py-8">
                    No deductions found in this category.
                  </p>
                ) : (
                  <div className="space-y-2.5">
                    {autopsyItems.map((item, idx) => {
                      const qp = new URLSearchParams();
                      if (returnUrl) qp.set("returnTo", returnUrl);
                      if (item.answer_id) qp.set("answer", item.answer_id);
                      if (item.question_number) qp.set("q", item.question_number);
                      if (item.page_number && item.page_number >= 1) qp.set("page", String(item.page_number));
                      const qs = qp.toString();
                      return (
                        <div
                          key={`${item.submission_id || "sub"}-${idx}`}
                          className="rounded-lg border border-hairline bg-canvas-soft/60 p-3 space-y-1.5 text-xs"
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-1.5">
                                {item.question_number && (
                                  <span className="font-mono text-[10px] font-semibold px-1.5 py-0.5 rounded bg-surface border border-hairline text-ink">
                                    {item.question_number}
                                  </span>
                                )}
                                <span className="font-medium text-ink truncate">{item.exam_title}</span>
                              </div>
                              {item.subject && (
                                <div className="text-[10px] text-ink-muted mt-0.5">{item.subject}</div>
                              )}
                            </div>
                            <span className="font-mono tabular-nums text-[11px] font-semibold text-amber-600 shrink-0 whitespace-nowrap">
                              −{item.lost_marks}m
                            </span>
                          </div>
                          <div className="text-[11px] text-ink-secondary leading-relaxed break-words">
                            <MathText text={String(item.reason || "")} />
                          </div>
                          {item.submission_id && (
                            <div className="pt-0.5 flex justify-end">
                              <Link
                                href={`/grading/${item.submission_id}${qs ? `?${qs}` : ""}`}
                                className="inline-flex items-center gap-1 text-[11px] font-medium text-primary hover:underline"
                              >
                                <span>Inspect Script</span>
                                <ArrowUpRight className="h-3 w-3" />
                              </Link>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {slideView.type === "topic" && slideView.topic && (
              <div className="space-y-3">
                <div className="rounded-lg border border-hairline bg-canvas-soft p-3 space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-xs font-semibold text-ink min-w-0">
                      <BookOpen className="h-4 w-4 text-primary shrink-0" />
                      <span className="truncate">{slideView.topic.chapter_name}</span>
                    </div>
                    {slideView.topic.subject && (
                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-surface border border-hairline text-ink-muted shrink-0">
                        {slideView.topic.subject}
                      </span>
                    )}
                  </div>
                  <p className="text-[11px] text-ink-muted leading-snug">
                    {[
                      slideView.topic.subtopic && slideView.topic.subtopic !== slideView.topic.chapter_name
                        ? slideView.topic.subtopic
                        : null,
                      slideView.topic.book_title,
                      slideView.topic.textbook_pages,
                      slideView.topic.mastery_pct != null
                        ? `${Number(slideView.topic.mastery_pct).toFixed(0)}% mastery`
                        : null,
                      Number(slideView.topic.marks_lost ?? 0) > 0
                        ? `−${slideView.topic.marks_lost}m lost`
                        : null,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                </div>

                {(slideView.topic.items || []).length === 0 ? (
                  <p className="text-xs text-ink-muted text-center py-8">
                    No question-level details available for this topic.
                  </p>
                ) : (
                  <div className="space-y-2.5">
                    {(slideView.topic.items || []).map((item: any, idx: number) => {
                      const qp = new URLSearchParams();
                      if (returnUrl) qp.set("returnTo", returnUrl);
                      if (item.answer_id) qp.set("answer", item.answer_id);
                      if (item.question_id) qp.set("q", item.question_id);
                      if (item.page_number && item.page_number >= 1) qp.set("page", String(item.page_number));
                      const qs = qp.toString();
                      return (
                        <div
                          key={`${item.submission_id || "sub"}-${item.question_id || idx}-${idx}`}
                          className="rounded-lg border border-hairline bg-canvas-soft/60 p-3.5 space-y-2 text-xs"
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div className="min-w-0 flex-1 space-y-1">
                              <div className="flex flex-wrap items-center gap-1.5">
                                {item.question_label && (
                                  <span className="font-mono text-[10px] font-semibold px-1.5 py-0.5 rounded bg-surface border border-hairline text-ink whitespace-nowrap">
                                    {item.question_label}
                                  </span>
                                )}
                                {item.mistake_type && (
                                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-surface border border-hairline text-ink-muted whitespace-nowrap">
                                    {MISTAKE_LABEL[item.mistake_type] || item.mistake_type}
                                  </span>
                                )}
                              </div>
                              <div className="font-medium text-ink leading-snug">{item.exam_title}</div>
                            </div>
                            <span className="font-mono tabular-nums text-[11px] font-semibold text-amber-600 shrink-0 whitespace-nowrap">
                              {item.awarded_marks}/{item.max_marks}m
                            </span>
                          </div>
                          {item.rationale && (
                            <div className="text-[11px] text-ink-secondary leading-relaxed break-words">
                              <MathText text={String(item.rationale)} />
                            </div>
                          )}
                          {item.submission_id && (
                            <div className="pt-0.5 flex justify-end">
                              <Link
                                href={`/grading/${item.submission_id}${qs ? `?${qs}` : ""}`}
                                className="inline-flex items-center gap-1 text-[11px] font-medium text-primary hover:underline whitespace-nowrap"
                              >
                                <span>Inspect Script</span>
                                <ArrowUpRight className="h-3 w-3" />
                              </Link>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </ModalCard>
  );
});
