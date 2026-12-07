"use client";

import React, { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { useRouter } from "next/navigation";
import dynamic from "next/dynamic";
import {
  BookOpen,
  FileText,
  Layers,
  RefreshCw,
  ChevronDown,
} from "lucide-react";
import { api, getAuthToken, getStoredUser } from "@/lib/api";
import {
  PastExamsCardsSkeleton,
  RefetchProgressLine,
} from "@/components/ui";
import { StudentProfileHeader } from "@/components/student/StudentProfileHeader";
import { StudentNotificationBanner } from "@/components/student/StudentNotificationBanner";
import { StudentSectionHeader } from "@/components/student/StudentSectionHeader";
import { StudentAcademicCounters } from "@/components/student/StudentAcademicCounters";
import { StudentMarksTrajectory } from "@/components/student/StudentMarksTrajectory";
import { PastExamCard, PAST_EXAMS_BATCH_SIZE } from "@/components/student/PastExamCard";
import { PastExamsToolbar } from "@/components/student/PastExamsToolbar";
import { StudentSupportCard } from "@/components/student/StudentSupportCard";
import { usePortalTabSwipe, PortalTab } from "@/hooks/usePortalTabSwipe";
import { useToast } from "@/lib/ToastContext";

const StudentQuestionBreakdownModal = dynamic(
  () => import("@/components/student/modals/StudentQuestionBreakdownModal").then((mod) => mod.StudentQuestionBreakdownModal),
  { ssr: false }
);
const StudentRankingsModal = dynamic(
  () => import("@/components/student/modals/StudentRankingsModal").then((mod) => mod.StudentRankingsModal),
  { ssr: false }
);
const ArtifactViewerModal = dynamic(
  () => import("@/components/ArtifactViewerModal").then((mod) => mod.ArtifactViewerModal),
  { ssr: false }
);

export default function ParentPortalPage() {
  const router = useRouter();
  const { toast } = useToast();

  // Auth & Role guard
  useEffect(() => {
    const token = getAuthToken();
    if (!token) {
      window.location.replace("/parent/login");
      return;
    }
    const stored = getStoredUser();
    if (stored?.role && stored.role !== "PARENT") {
      window.location.replace(stored.role === "STUDENT" ? "/student/portal" : "/overview");
    }
  }, []);

  const [selectedStudentId, setSelectedStudentId] = useState<string | undefined>(() => {
    if (typeof window !== "undefined") {
      return new URLSearchParams(window.location.search).get("student_id") || undefined;
    }
    return undefined;
  });

  const [portalState, setPortalState] = useState<any>(null);
  const [allPastItems, setAllPastItems] = useState<any[]>([]);
  const [revalItems, setRevalItems] = useState<any[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isFetching, setIsFetching] = useState(false);

  const loadOverviewData = useCallback(async (sid?: string, initial = false) => {
    if (!initial) setIsFetching(true);
    try {
      const stateRes = await api.getParentPortalState(sid);
      setPortalState(stateRes);
      const activeId = stateRes?.active_student?.id || sid;
      if (activeId) {
        setSelectedStudentId(activeId);
        const [pastRes, revalRes] = await Promise.all([
          api.getParentPastSubmissions({ studentId: activeId, page: 1, limit: 50 }).catch(() => null),
          api.getParentRevaluations(activeId).catch(() => []),
        ]);
        if (pastRes && Array.isArray(pastRes.items)) {
          setAllPastItems(pastRes.items);
        }
        setRevalItems(Array.isArray(revalRes) ? revalRes : []);
      }
    } catch (err: any) {
      if (err?.status === 401 || /unauthor/i.test(err?.message || "")) {
        window.location.replace("/parent/login");
        return;
      }
      toast.error(err?.message || "Could not load parent portal.", { title: "Load Error" });
    } finally {
      setIsLoading(false);
      setIsFetching(false);
    }
  }, [toast]);

  useEffect(() => {
    loadOverviewData(selectedStudentId, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const activeStudent = portalState?.active_student || null;
  const linkedStudents: any[] = portalState?.linked_students || [];
  const summaryKpis = portalState?.summary_kpis || {};

  // Fallback mapping from recent_exams if past-submissions hasn't returned yet
  const rawSubmissions = useMemo(() => {
    if (allPastItems.length > 0) return allPastItems;
    const recent = portalState?.recent_exams || [];
    return recent
      .filter((r: any) => r.submission_id)
      .map((r: any) => ({
        id: r.submission_id,
        exam_id: r.exam_id,
        exam_title: r.title,
        exam_subject: r.subject,
        exam_date: r.exam_date,
        exam_total_marks: r.total_marks,
        exam_is_published: r.status === "GRADED" ? 1 : 0,
        exam_lifecycle_status: r.status === "GRADED" ? "PUBLISHED" : "GRADING",
        exam_status: r.status === "GRADED" ? "PUBLISHED" : "GRADING",
        is_published: r.status === "GRADED",
        publication_status: r.status === "GRADED" ? "PUBLISHED" : "UNPUBLISHED",
        student_name: activeStudent?.full_name,
        roll_number: activeStudent?.roll_number,
        total_awarded_marks: r.awarded_marks,
        max_marks: r.total_marks,
        percentage: r.percentage,
        batch_average_pct: r.batch_average_pct,
        is_document_purged: Boolean(r.is_document_purged),
        revaluation: r.revaluation_status ? { status: r.revaluation_status } : null,
      }));
  }, [allPastItems, portalState?.recent_exams, activeStudent]);

  // Modal states (strictly read-only)
  const [breakdownModalOpen, setBreakdownModalOpen] = useState(false);
  const [breakdownSubmission, setBreakdownSubmission] = useState<any>(null);
  const [isBreakdownLoadingDetails, setIsBreakdownLoadingDetails] = useState(false);

  const [rankingsModalOpen, setRankingsModalOpen] = useState(false);
  const [rankingsExam, setRankingsExam] = useState<{ id: string; title: string; max_marks?: number } | null>(null);
  const [rankingsData, setRankingsData] = useState<any[]>([]);
  const [isRankingsLoading, setIsRankingsLoading] = useState(false);

  const [artifactModalOpen, setArtifactModalOpen] = useState(false);
  const [artifactModalExam, setArtifactModalExam] = useState<any>(null);
  const [artifactModalInitialTab, setArtifactModalInitialTab] = useState<"question-paper" | "answer-key">("question-paper");

  const anyModalOpen = breakdownModalOpen || rankingsModalOpen || artifactModalOpen;

  const {
    activeTab,
    isTransitioning,
    isTouchDragging,
    tabContainerRef,
    tabTrackRef,
    tabIndicatorPillRef,
    handleTabSwitch,
    handlePortalTouchStart,
    handlePortalTouchMove,
    handlePortalTouchEnd,
  } = usePortalTabSwipe({
    isModalOpen: anyModalOpen,
  });

  useEffect(() => {
    const onTabSwitchEvent = (e: Event) => {
      const ce = e as CustomEvent<PortalTab>;
      if (ce.detail) handleTabSwitch(ce.detail);
    };
    window.addEventListener("papergrade:switch-tab", onTabSwitchEvent);
    return () => window.removeEventListener("papergrade:switch-tab", onTabSwitchEvent);
  }, [handleTabSwitch]);

  // Past Exams Filter + Pagination State
  const [searchQuery, setSearchQuery] = useState("");
  const [examSubjectFilter, setExamSubjectFilter] = useState<string>("ALL");
  const [examStatusFilter, setExamStatusFilter] = useState<string>("ALL");
  const [isPastExamsFilterExpanded, setIsPastExamsFilterExpanded] = useState(false);

  const [paginatedPastExams, setPaginatedPastExams] = useState<any[]>([]);
  const [pastExamsPage, setPastExamsPage] = useState<number>(1);
  const [pastExamsTotal, setPastExamsTotal] = useState<number>(0);
  const [hasMorePastExams, setHasMorePastExams] = useState<boolean>(false);
  const [isPastExamsInitialLoading, setIsPastExamsInitialLoading] = useState<boolean>(false);
  const [isLoadingMorePastExams, setIsLoadingMorePastExams] = useState<boolean>(false);

  const pastExamsPageRef = useRef<number>(1);
  const hasMorePastExamsRef = useRef<boolean>(false);
  const isInitialLoadingRef = useRef<boolean>(false);
  const isLoadingMoreRef = useRef<boolean>(false);
  const activeFilterKeyRef = useRef<string>("");
  const loadMoreSentinelRef = useRef<HTMLDivElement | null>(null);

  const [expandedCardIds, setExpandedCardIds] = useState<Record<string, boolean>>({});
  const toggleCard = useCallback((id: string) => {
    setExpandedCardIds((prev) => ({ ...prev, [id]: !prev[id] }));
  }, []);

  const pastSubmissionsList = useMemo(() => {
    const list = [...rawSubmissions];
    list.sort((a, b) => new Date(b.exam_date || 0).getTime() - new Date(a.exam_date || 0).getTime());
    return list;
  }, [rawSubmissions]);

  const uniqueExamSubjects = useMemo(() => {
    const set = new Set<string>();
    pastSubmissionsList.forEach((s) => {
      if (s.exam_subject) set.add(s.exam_subject);
    });
    return Array.from(set).sort();
  }, [pastSubmissionsList]);

  const filteredPastSubmissions = useMemo(() => {
    return pastSubmissionsList.filter((s) => {
      if (examSubjectFilter !== "ALL" && s.exam_subject !== examSubjectFilter) return false;
      if (examStatusFilter === "PUBLISHED") {
        if (s.publication_status !== "PUBLISHED" && !s.is_published) return false;
      } else if (examStatusFilter === "PENDING") {
        if (s.publication_status === "PUBLISHED" || s.is_published) return false;
      }
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase().trim();
        const title = (s.exam_title || "").toLowerCase();
        const subj = (s.exam_subject || "").toLowerCase();
        if (!title.includes(q) && !subj.includes(q)) return false;
      }
      return true;
    });
  }, [pastSubmissionsList, examSubjectFilter, examStatusFilter, searchQuery]);

  const filteredPastSubmissionsRef = useRef(filteredPastSubmissions);
  filteredPastSubmissionsRef.current = filteredPastSubmissions;

  useEffect(() => {
    if (pastSubmissionsList.length > 0 && Object.keys(expandedCardIds).length === 0) {
      setExpandedCardIds({ [pastSubmissionsList[0].id]: true });
    }
  }, [pastSubmissionsList, expandedCardIds]);

  const handleToggleAllCards = useCallback(() => {
    const allOpen =
      paginatedPastExams.length > 0 && paginatedPastExams.every((s) => Boolean(expandedCardIds[s.id]));
    if (allOpen) {
      setExpandedCardIds({});
    } else {
      const next: Record<string, boolean> = {};
      paginatedPastExams.forEach((s) => {
        next[s.id] = true;
      });
      setExpandedCardIds(next);
    }
  }, [paginatedPastExams, expandedCardIds]);

  const fetchPastExamsPage = useCallback(
    async (pageToFetch: number, isReset: boolean = false) => {
      if (isReset) {
        setIsPastExamsInitialLoading(true);
        isInitialLoadingRef.current = true;
      } else {
        if (isLoadingMoreRef.current) return;
        setIsLoadingMorePastExams(true);
        isLoadingMoreRef.current = true;
      }

      try {
        const res = await api.getParentPastSubmissions({
          studentId: selectedStudentId,
          page: pageToFetch,
          limit: PAST_EXAMS_BATCH_SIZE,
          search: searchQuery,
          subject: examSubjectFilter,
          status: examStatusFilter,
        });

        if (res && Array.isArray(res.items)) {
          if (pageToFetch === 1) {
            setPaginatedPastExams(res.items);
          } else {
            setPaginatedPastExams((prev) => {
              const existingIds = new Set(prev.map((i) => i.id));
              const fresh = res.items.filter((i: any) => !existingIds.has(i.id));
              return [...prev, ...fresh];
            });
          }
          const totalCount = typeof res.total === "number" ? res.total : res.items.length;
          setPastExamsTotal(totalCount);
          const hasMore = Boolean(res.has_more);
          setHasMorePastExams(hasMore);
          hasMorePastExamsRef.current = hasMore;
          setPastExamsPage(pageToFetch);
          pastExamsPageRef.current = pageToFetch;
          return;
        }
      } catch (err) {
        console.warn("API parent past submissions fetch failed, falling back to local slice", err);
      } finally {
        if (isReset) {
          setIsPastExamsInitialLoading(false);
          isInitialLoadingRef.current = false;
        } else {
          setIsLoadingMorePastExams(false);
          isLoadingMoreRef.current = false;
        }
      }

      const localSubs = filteredPastSubmissionsRef.current || [];
      const offset = (pageToFetch - 1) * PAST_EXAMS_BATCH_SIZE;
      const slice = localSubs.slice(offset, offset + PAST_EXAMS_BATCH_SIZE);
      if (pageToFetch === 1) {
        setPaginatedPastExams(slice);
      } else {
        setPaginatedPastExams((prev) => {
          const existingIds = new Set(prev.map((i) => i.id));
          const fresh = slice.filter((i: any) => !existingIds.has(i.id));
          return [...prev, ...fresh];
        });
      }
      setPastExamsTotal(localSubs.length);
      const hasMore = offset + slice.length < localSubs.length;
      setHasMorePastExams(hasMore);
      hasMorePastExamsRef.current = hasMore;
      setPastExamsPage(pageToFetch);
      pastExamsPageRef.current = pageToFetch;
    },
    [selectedStudentId, searchQuery, examSubjectFilter, examStatusFilter]
  );

  useEffect(() => {
    if (activeTab !== "exams") return;

    const filterKey = `${selectedStudentId || ""}|${searchQuery.trim().toLowerCase()}|${examSubjectFilter}|${examStatusFilter}`;
    if (activeFilterKeyRef.current === filterKey && paginatedPastExams.length > 0) {
      return;
    }
    activeFilterKeyRef.current = filterKey;

    const timer = setTimeout(() => {
      fetchPastExamsPage(1, true);
    }, 200);
    return () => clearTimeout(timer);
  }, [activeTab, selectedStudentId, searchQuery, examSubjectFilter, examStatusFilter, fetchPastExamsPage, paginatedPastExams.length]);

  useEffect(() => {
    if (activeTab !== "exams") return;
    const node = loadMoreSentinelRef.current;
    if (!node || typeof IntersectionObserver === "undefined") return;

    const observer = new IntersectionObserver(
      (entries) => {
        const first = entries[0];
        if (
          first.isIntersecting &&
          hasMorePastExamsRef.current &&
          !isLoadingMoreRef.current &&
          !isInitialLoadingRef.current
        ) {
          fetchPastExamsPage(pastExamsPageRef.current + 1, false);
        }
      },
      { root: null, rootMargin: "400px", threshold: 0 }
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [activeTab, fetchPastExamsPage, paginatedPastExams.length]);

  // Modal Handlers
  const handleOpenRankingsModal = useCallback(async (sub: any) => {
    const examId = sub.exam_id;
    const examTitle = sub.exam_title || sub.title || "Exam";
    const maxMarks = sub.max_marks || sub.exam_total_marks || 25;

    setRankingsExam({ id: examId, title: examTitle, max_marks: maxMarks });
    setRankingsModalOpen(true);
    setIsRankingsLoading(true);

    try {
      const res = await api.getExamRankings(examId);
      if (res && Array.isArray(res.rankings) && res.is_published !== false) {
        setRankingsData(res.rankings);
      } else {
        setRankingsData([]);
      }
    } catch {
      setRankingsData([]);
    } finally {
      setIsRankingsLoading(false);
    }
  }, []);

  const handleOpenBreakdownModal = useCallback(async (sub: any) => {
    setBreakdownSubmission(sub);
    setBreakdownModalOpen(true);

    const hasDetailsAlready = Boolean(
      sub.answers &&
      sub.answers.length > 0 &&
      sub.answers.some((a: any) => (a.criterion_scores && a.criterion_scores.length > 0) || a.question_text)
    );
    setIsBreakdownLoadingDetails(!hasDetailsAlready);

    try {
      const details = await api.getSubmission(sub.id);
      if (details && details.answers) {
        setBreakdownSubmission((prev: any) => ({
          ...prev,
          ...details,
          answers: details.answers,
        }));
      }
    } finally {
      setIsBreakdownLoadingDetails(false);
    }
  }, []);

  const handleOpenArtifacts = useCallback((sub: any) => {
    setArtifactModalExam({
      id: sub.exam_id,
      title: sub.exam_title || "Examination",
      subject: sub.exam_subject,
      exam_date: sub.exam_date,
      has_question_paper: sub.has_question_paper ?? true,
      has_answer_key: sub.has_answer_key ?? true,
      is_document_purged: sub.is_document_purged,
    });
    setArtifactModalInitialTab("question-paper");
    setArtifactModalOpen(true);
  }, []);

  // Academic Summary KPIs
  const isColdLoading = isLoading && !portalState;
  const totalSubmissionsCount = summaryKpis.exams_submitted ?? pastSubmissionsList.length;
  const publishedSubmissions = pastSubmissionsList.filter(
    (s) => s.publication_status === "PUBLISHED" || s.is_published
  );
  const avgPercentage =
    summaryKpis.overall_average_pct != null
      ? Number(summaryKpis.overall_average_pct).toFixed(1)
      : publishedSubmissions.length > 0
      ? (
          publishedSubmissions.reduce((acc, s) => acc + (Number(s.percentage) || 0), 0) /
          publishedSubmissions.length
        ).toFixed(1)
      : null;
  const activeRevalsCount = revalItems.filter(
    (r) => r.status === "SUBMITTED" || r.status === "UNDER_REVIEW"
  ).length;

  const handleSwitchChild = (sid: string) => {
    if (sid === selectedStudentId) return;
    setSelectedStudentId(sid);
    setExpandedCardIds({});
    setPaginatedPastExams([]);
    activeFilterKeyRef.current = "";
    loadOverviewData(sid, false);
  };

  return (
    <div className="min-h-screen bg-canvas-soft text-ink relative">
      <RefetchProgressLine isFetching={isFetching} />

      <div className="max-w-5xl mx-auto space-y-6 sm:space-y-8 pt-5 sm:pt-8 pb-20 px-4 sm:px-6 cascade-group overflow-x-hidden relative">
        {/* 1. Profile Header (Read-Only Parent View) */}
        <StudentProfileHeader
          user={activeStudent}
          isLoading={isColdLoading}
          readOnly={true}
          eyebrow="Parent Workspace • Read-Only"
          extraContent={
            <>
              {activeStudent?.batch_name && (
                <span className="inline-flex items-center gap-1 whitespace-nowrap">
                  <span className="text-ink-faint">•</span>
                  <span>{activeStudent.batch_name}</span>
                </span>
              )}
              {linkedStudents.length > 1 && (
                <div className="flex flex-wrap items-center gap-1.5 ml-0 sm:ml-2 mt-1 sm:mt-0">
                  {linkedStudents.map((child: any) => (
                    <button
                      key={child.id}
                      type="button"
                      onClick={() => handleSwitchChild(child.id)}
                      className={`px-2 py-0.5 rounded-full text-[11px] font-medium border transition-colors cursor-pointer ${
                        child.id === activeStudent?.id
                          ? "bg-primary text-white border-primary"
                          : "bg-surface text-ink-secondary border-hairline hover:text-ink"
                      }`}
                    >
                      {child.full_name}
                    </button>
                  ))}
                </div>
              )}
            </>
          }
        />

        {/* 2. Portal Top Navigation Switcher */}
        <div className="relative grid grid-cols-2 p-1 rounded-lg bg-canvas-soft border border-hairline w-full sm:w-96 select-none">
          <span
            ref={tabIndicatorPillRef}
            aria-hidden="true"
            className="absolute top-1 bottom-1 left-1 w-[calc(50%-4px)] rounded-[7px] bg-surface border border-hairline pointer-events-none will-change-transform"
            style={{
              transform: activeTab === "dashboard" ? "translate3d(0%, 0, 0)" : "translate3d(100%, 0, 0)",
              transition: isTouchDragging ? "none" : "transform 280ms cubic-bezier(0.2, 0.8, 0.25, 1)",
            }}
          />

          <button
            type="button"
            onClick={() => handleTabSwitch("dashboard")}
            className={`relative z-10 inline-flex items-center justify-center gap-1.5 py-1.5 rounded-[7px] text-xs transition-colors duration-150 cursor-pointer ${
              activeTab === "dashboard"
                ? "font-semibold text-ink"
                : "font-medium text-ink-muted hover:text-ink"
            }`}
          >
            <Layers className={`h-3.5 w-3.5 transition-colors ${activeTab === "dashboard" ? "text-primary" : "text-ink-muted"}`} />
            <span>Overview</span>
          </button>

          <button
            type="button"
            onClick={() => handleTabSwitch("exams")}
            className={`relative z-10 inline-flex items-center justify-center gap-1.5 py-1.5 rounded-[7px] text-xs transition-colors duration-150 cursor-pointer ${
              activeTab === "exams"
                ? "font-semibold text-ink"
                : "font-medium text-ink-muted hover:text-ink"
            }`}
          >
            <BookOpen className={`h-3.5 w-3.5 transition-colors ${activeTab === "exams" ? "text-primary" : "text-ink-muted"}`} />
            <span>Past Exams</span>
            <span
              className={`text-[10.5px] font-mono tabular-nums px-1.5 py-0.2 rounded-xs border transition-colors ${
                activeTab === "exams"
                  ? "bg-canvas-soft border-hairline text-ink font-semibold"
                  : "bg-surface/60 border-hairline/50 text-ink-muted"
              }`}
            >
              {pastSubmissionsList.length}
            </span>
          </button>
        </div>

        {/* 3. 2-Pane Connected Touch Track */}
        <div
          ref={tabContainerRef}
          className="w-full overflow-hidden"
          style={{ touchAction: "pan-y" }}
          onTouchStart={handlePortalTouchStart}
          onTouchMove={handlePortalTouchMove}
          onTouchEnd={handlePortalTouchEnd}
          onTouchCancel={handlePortalTouchEnd}
        >
          <div
            ref={tabTrackRef}
            className="flex items-start w-[200%] will-change-transform"
            style={{
              transform: activeTab === "dashboard" ? "translate3d(0%, 0, 0)" : "translate3d(-50%, 0, 0)",
              transition: isTouchDragging ? "none" : "transform 280ms cubic-bezier(0.2, 0.8, 0.25, 1)",
            }}
          >
            {/* Pane 0: Overview */}
            <div
              className={`w-1/2 shrink-0 min-w-0 space-y-8 px-0.5 ${
                activeTab === "dashboard"
                  ? "block opacity-100"
                  : isTouchDragging || isTransitioning
                  ? "block opacity-100"
                  : "h-0 max-h-0 overflow-hidden opacity-0 pointer-events-none"
              }`}
            >
              {/* Push Notification Banner */}
              <StudentNotificationBanner />

              {/* Academic Snapshot */}
              <section className="space-y-3">
                <StudentSectionHeader
                  title="Academic Snapshot"
                  subtitle="Overall submission record and published score summary."
                />
                <StudentAcademicCounters
                  totalSubmissionsCount={totalSubmissionsCount}
                  publishedCount={publishedSubmissions.length}
                  avgPercentage={avgPercentage}
                  activeRevalsCount={activeRevalsCount}
                  isLoading={isColdLoading}
                />
              </section>

              {/* Performance Trajectory */}
              <section className="space-y-3">
                <StudentSectionHeader
                  title="Performance Trajectory"
                  subtitle="Exam-by-exam score progression across evaluated subjects."
                  actionLabel="Detailed Analytics"
                  onAction={() =>
                    router.push(
                      selectedStudentId
                        ? `/parent/analytics?student_id=${encodeURIComponent(selectedStudentId)}`
                        : "/parent/analytics"
                    )
                  }
                />
                <StudentMarksTrajectory submissions={pastSubmissionsList} />
              </section>

              {/* Recent Submissions Preview */}
              <section className="space-y-3">
                <StudentSectionHeader
                  title="Recent Submissions"
                  subtitle="Review graded answer scripts, step-marking summaries, and revaluations."
                  count={pastSubmissionsList.length}
                  countLabel={pastSubmissionsList.length === 1 ? "Paper" : "Papers"}
                  actionLabel={pastSubmissionsList.length > 0 ? "View All" : undefined}
                  onAction={
                    pastSubmissionsList.length > 0
                      ? () => handleTabSwitch("exams", true)
                      : undefined
                  }
                />

                {isColdLoading ? (
                  <PastExamsCardsSkeleton count={1} />
                ) : pastSubmissionsList.length === 0 ? (
                  <div className="notion-card p-6 sm:p-8 text-center space-y-2">
                    <FileText className="h-7 w-7 text-ink-faint mx-auto" />
                    <h3 className="text-sm font-semibold text-ink">No past exam submissions</h3>
                    <p className="text-xs text-ink-muted max-w-sm mx-auto">
                      Evaluated answer sheets and published marks will appear here once released by faculty.
                    </p>
                  </div>
                ) : (
                  <div className="space-y-3">
                    <div className="grid grid-cols-1 gap-3">
                      {pastSubmissionsList.slice(0, 2).map((sub, idx) => (
                        <PastExamCard
                          key={sub.id}
                          sub={sub}
                          idx={idx}
                          isExpanded={Boolean(expandedCardIds[sub.id])}
                          onToggle={toggleCard}
                          onOpenBreakdown={handleOpenBreakdownModal}
                          onOpenRankings={handleOpenRankingsModal}
                          onOpenArtifacts={handleOpenArtifacts}
                          readOnly={true}
                          submissionHrefPrefix="/parent/submissions"
                          revalHref="/parent/revaluation"
                        />
                      ))}
                    </div>

                    {pastSubmissionsList.length > 0 && (
                      <button
                        type="button"
                        onClick={() => handleTabSwitch("exams", true)}
                        className="notion-btn-utility w-full justify-center py-2.5 text-xs"
                      >
                        <BookOpen className="h-3.5 w-3.5 text-primary shrink-0" />
                        <span>
                          Browse All {pastSubmissionsList.length}{" "}
                          {pastSubmissionsList.length === 1 ? "Past Exam" : "Past Exams"} →
                        </span>
                      </button>
                    )}
                  </div>
                )}
              </section>

              {/* Help & Support (Read-Only) */}
              <section className="space-y-3">
                <StudentSectionHeader
                  title="Help & Support"
                  subtitle="User guides and evaluation policies."
                />
                <StudentSupportCard readOnly={true} />
              </section>
            </div>

            {/* Pane 1: Dedicated Past Exams */}
            <div
              className={`w-1/2 shrink-0 min-w-0 space-y-5 px-0.5 ${
                activeTab === "exams"
                  ? "block opacity-100"
                  : isTouchDragging || isTransitioning
                  ? "block opacity-100"
                  : "h-0 max-h-0 overflow-hidden opacity-0 pointer-events-none"
              }`}
            >
              <StudentSectionHeader
                title="Past Exam Submissions"
                subtitle="Search by title or subject, inspect graded PDFs, and check official answer keys."
                count={pastExamsTotal}
                countLabel={pastExamsTotal === 1 ? "Paper" : "Papers"}
              />

              <PastExamsToolbar
                searchQuery={searchQuery}
                onSearchChange={setSearchQuery}
                examSubjectFilter={examSubjectFilter}
                onSubjectFilterChange={setExamSubjectFilter}
                examStatusFilter={examStatusFilter}
                onStatusFilterChange={setExamStatusFilter}
                uniqueExamSubjects={uniqueExamSubjects}
                isFilterExpanded={isPastExamsFilterExpanded}
                onToggleFilterExpanded={() => setIsPastExamsFilterExpanded((prev) => !prev)}
                loadedCount={paginatedPastExams.length}
                totalCount={pastExamsTotal}
                onToggleAllCards={handleToggleAllCards}
                onResetFilters={() => {
                  setSearchQuery("");
                  setExamSubjectFilter("ALL");
                  setExamStatusFilter("ALL");
                }}
              />

              {isPastExamsInitialLoading ? (
                <PastExamsCardsSkeleton count={3} />
              ) : paginatedPastExams.length === 0 ? (
                <div className="notion-card p-10 text-center space-y-3">
                  <FileText className="h-9 w-9 text-ink-faint mx-auto" />
                  <div className="space-y-1">
                    <h3 className="text-sm font-semibold text-ink">
                      {pastExamsTotal === 0
                        ? "No exam submissions found"
                        : "No matching exams found"}
                    </h3>
                    <p className="text-xs text-ink-muted max-w-md mx-auto">
                      {pastExamsTotal === 0
                        ? "Evaluated answer sheets, AI assessments, and faculty remarks will appear here once published."
                        : `No past exams matched "${searchQuery || examSubjectFilter || examStatusFilter}". Try adjusting or clearing your filters.`}
                    </p>
                  </div>
                  {pastExamsTotal > 0 && (
                    <button
                      type="button"
                      onClick={() => {
                        setSearchQuery("");
                        setExamSubjectFilter("ALL");
                        setExamStatusFilter("ALL");
                      }}
                      className="notion-btn-utility mx-auto"
                    >
                      Reset all filters
                    </button>
                  )}
                </div>
              ) : (
                <>
                  <div className="space-y-3">
                    {paginatedPastExams.map((sub, idx) => (
                      <PastExamCard
                        key={sub.id}
                        sub={sub}
                        idx={idx}
                        isExpanded={Boolean(expandedCardIds[sub.id])}
                        onToggle={toggleCard}
                        onOpenBreakdown={handleOpenBreakdownModal}
                        onOpenRankings={handleOpenRankingsModal}
                        onOpenArtifacts={handleOpenArtifacts}
                        readOnly={true}
                        submissionHrefPrefix="/parent/submissions"
                        revalHref="/parent/revaluation"
                      />
                    ))}
                  </div>

                  <div
                    ref={loadMoreSentinelRef}
                    className="py-4 flex flex-col items-center justify-center min-h-[50px]"
                  >
                    {isLoadingMorePastExams ? (
                      <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-md bg-surface border border-hairline text-xs font-medium text-ink-muted animate-in fade-in duration-200">
                        <RefreshCw className="h-3.5 w-3.5 animate-spin text-primary" />
                        <span>Loading next exams...</span>
                      </div>
                    ) : hasMorePastExams ? (
                      <button
                        type="button"
                        onClick={() => fetchPastExamsPage(pastExamsPageRef.current + 1, false)}
                        className="notion-btn-utility px-4 py-2 text-xs select-none"
                      >
                        <span>Load More Exams</span>
                        {pastExamsTotal > paginatedPastExams.length && (
                          <span className="text-[11px] font-mono tabular-nums text-ink-muted">
                            ({pastExamsTotal - paginatedPastExams.length} remaining)
                          </span>
                        )}
                        <ChevronDown className="h-3.5 w-3.5 text-ink-muted" />
                      </button>
                    ) : paginatedPastExams.length > 0 ? (
                      <span className="text-[11px] font-mono text-ink-faint select-none">
                        All {pastExamsTotal} past exams loaded
                      </span>
                    ) : null}
                  </div>
                </>
              )}

              <section className="space-y-3 pt-2">
                <StudentSectionHeader
                  title="Help & Support"
                  subtitle="User guides and evaluation policies."
                />
                <StudentSupportCard readOnly={true} />
              </section>
            </div>
          </div>
        </div>

        {/* Modals (Read-Only) */}
        <StudentQuestionBreakdownModal
          isOpen={breakdownModalOpen}
          onClose={() => setBreakdownModalOpen(false)}
          submission={breakdownSubmission}
          isLoadingDetails={isBreakdownLoadingDetails}
          onOpenRankings={handleOpenRankingsModal}
        />

        <StudentRankingsModal
          isOpen={rankingsModalOpen}
          onClose={() => setRankingsModalOpen(false)}
          exam={rankingsExam}
          rankingsData={rankingsData}
          isLoading={isRankingsLoading}
          currentStudentRoll={activeStudent?.roll_number}
          currentStudentId={activeStudent?.id}
        />

        {artifactModalExam && (
          <ArtifactViewerModal
            isOpen={artifactModalOpen}
            onClose={() => {
              setArtifactModalOpen(false);
              setArtifactModalExam(null);
            }}
            examId={artifactModalExam.id}
            examTitle={artifactModalExam.title}
            examSubject={artifactModalExam.subject}
            examDate={artifactModalExam.exam_date}
            initialArtifact={artifactModalInitialTab}
            hasQuestionPaper={artifactModalExam.has_question_paper}
            hasAnswerKey={artifactModalExam.has_answer_key}
            isExamDocumentPurged={artifactModalExam.is_document_purged}
          />
        )}
      </div>
    </div>
  );
}
