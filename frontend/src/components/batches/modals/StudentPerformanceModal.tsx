"use client";

import React, { useMemo, useState, useCallback, useEffect } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  Calendar,
  ChevronDown,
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
} from "lucide-react";
import { AnimatedNumber, FeatureCard, ModalCard, MetricValue, NumberFlowGroup, Skeleton } from "@/components/ui";
import { StaffAvatar } from "@/components/tenancy/StaffAvatar";
import { StudentMarksTrajectory } from "@/components/student/StudentMarksTrajectory";
import { AiBriefingCard } from "@/components/analytics/AiBriefingCard";
import { LostMarksAutopsyCard } from "@/components/analytics/LostMarksAutopsyCard";
import { useAiOverview, useStaffStudentAnalytics, useStudentPerformance } from "@/lib/queries";
import { api } from "@/lib/api";
import { formatExamDate, resolveExamDate } from "@/lib/dateFormat";

export type StudentPerformanceTab = "overview" | "analytics";

export interface StudentPerformanceModalProps {
  isOpen: boolean;
  studentId: string | null;
  initialStudent?: any | null;
  returnUrl: string;
  activeTab?: StudentPerformanceTab;
  onTabChange?: (tab: StudentPerformanceTab) => void;
  onClose: () => void;
  onEditStudent?: (student: any) => void;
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

  const { data, isLoading, isError } = useStudentPerformance(isOpen ? studentId : null);
  const analyticsEnabled = isOpen && tab === "analytics" && Boolean(studentId);
  const staffAnalyticsQuery = useStaffStudentAnalytics(studentId, analyticsEnabled);
  const overviewQuery = useAiOverview({
    scope_type: "STUDENT_EXAM",
    scope_id: studentId ?? undefined,
    enabled: analyticsEnabled,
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
  }, [studentId, isOpen]);

  const student = data?.student || initialStudent;
  const summary = data?.summary;
  const submissions = useMemo(() => data?.submissions || [], [data?.submissions]);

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

  return (
    <ModalCard
      isOpen={isOpen}
      onClose={onClose}
      title="Student Performance Report"
      maxWidth="max-w-3xl"
    >
      <div className="space-y-5">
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

          {onEditStudent && student && (
            <button
              type="button"
              onClick={() => onEditStudent(student)}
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
                />

                {/* Inline Topic Revision Radar */}
                <FeatureCard className="p-4 space-y-3 overflow-hidden">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-xs font-semibold text-ink">
                      <BookOpen className="h-4 w-4 text-primary shrink-0" />
                      <span>Topic Revision Radar</span>
                    </div>
                    <span className="text-[10px] text-ink-faint">Weak &amp; mastered chapters</span>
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
                              <div
                                key={`${t.subject || "sub"}-${t.chapter_name || idx}-${idx}`}
                                className="flex items-center justify-between gap-3 rounded-md border border-hairline bg-canvas-soft/60 px-3 py-2 text-xs"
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
                                  {t.dominant_mistake && (
                                    <div className="text-[10px] text-ink-muted truncate">
                                      {t.dominant_mistake}
                                    </div>
                                  )}
                                </div>
                                <div className="text-right shrink-0 space-y-0.5">
                                  <div className="font-mono tabular-nums text-[11px] font-semibold text-amber-600">
                                    −{Number(t.marks_lost ?? 0)}m
                                  </div>
                                  {t.mastery_pct != null && (
                                    <div className="font-mono tabular-nums text-[10px] text-ink-muted">
                                      {Number(t.mastery_pct).toFixed(0)}% mastery
                                    </div>
                                  )}
                                </div>
                              </div>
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
                              <span
                                key={`m-${t.subject || "sub"}-${t.chapter_name || idx}-${idx}`}
                                className="inline-flex items-center gap-1.5 rounded-full border border-hairline bg-canvas-soft px-2.5 py-1 text-[11px] text-ink-secondary"
                              >
                                <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 shrink-0" />
                                <span className="truncate max-w-[180px]">
                                  {t.chapter_name || "Chapter"}
                                </span>
                                {t.mastery_pct != null && (
                                  <span className="font-mono tabular-nums text-[10px] text-ink-muted">
                                    {Number(t.mastery_pct).toFixed(0)}%
                                  </span>
                                )}
                              </span>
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
    </ModalCard>
  );
});
