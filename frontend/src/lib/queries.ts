"use client";

import { useQuery, keepPreviousData } from "@tanstack/react-query";
import { api, type WindowStatus } from "@/lib/api";
import type { Exam, Submission, Batch } from "@/lib/types";
import { queryKeys } from "@/lib/queryKeys";

// ============================================================================
// 1. AUTHENTICATION, IDENTITY & OAUTH QUERIES
// ============================================================================

export function useAuthMe(enabled = true) {
  return useQuery({
    queryKey: queryKeys.auth.me(),
    queryFn: () => api.getMe(true),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 30 * 1000,
  });
}

export function useActiveSessions(enabled = true) {
  return useQuery({
    queryKey: queryKeys.auth.sessions(),
    queryFn: () => api.listActiveSessions(),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 30 * 1000,
  });
}

export function useGoogleConnectionStatus(enabled = true) {
  return useQuery({
    queryKey: queryKeys.oauth.googleStatus(),
    queryFn: () => api.getGoogleConnectionStatus(),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 30 * 1000,
  });
}

export function useGoogleDriveQuota(enabled = false) {
  return useQuery({
    queryKey: queryKeys.oauth.googleQuota(),
    queryFn: () => api.getGoogleDriveQuota(),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 15 * 60 * 1000,
    gcTime: 30 * 60 * 1000,
    refetchOnWindowFocus: false,
    refetchOnMount: false,
  });
}

// ============================================================================
// 2. TENANCY QUERIES
// Stale-while-revalidate caching for instant tenancy selector rendering.
// ============================================================================

export function useTenancyInstitutes(forceRefresh = false) {
  return useQuery({
    queryKey: queryKeys.tenancy.institutes(),
    queryFn: () => api.listInstitutes(forceRefresh),
    staleTime: 60 * 1000,
  });
}

export function useTenancyBranches(instituteId?: string, forceRefresh = false) {
  return useQuery({
    queryKey: queryKeys.tenancy.branches(instituteId),
    queryFn: () => api.listBranches(instituteId, forceRefresh),
    staleTime: 60 * 1000,
  });
}

export function useTenancyBatches(branchId?: string, forceRefresh = false) {
  return useQuery({
    queryKey: queryKeys.tenancy.batches(branchId),
    queryFn: () => api.listBatches(branchId, forceRefresh),
    staleTime: 30 * 1000,
  });
}

// ============================================================================
// 3. EXAMS & CONDUCTION QUERIES
// ============================================================================

export function useExamsList(branchId?: string) {
  return useQuery<Exam[]>({
    queryKey: queryKeys.exams.list(branchId),
    queryFn: () => api.listExams(branchId),
    placeholderData: keepPreviousData,
    staleTime: 60 * 1000,
  });
}

export function useExamDetail(examId: string, forceRefresh = false) {
  return useQuery<Exam>({
    queryKey: queryKeys.exams.detail(examId),
    queryFn: () => api.getExam(examId, forceRefresh),
    enabled: Boolean(examId),
    placeholderData: keepPreviousData,
    staleTime: 30 * 1000,
  });
}

export function useSubmissionsForExam(examId?: string) {
  return useQuery<Submission[]>({
    queryKey: queryKeys.submissions.forExam(examId),
    queryFn: () => (examId ? api.getSubmissionsForExam(examId) : Promise.resolve([])),
    enabled: Boolean(examId),
    placeholderData: keepPreviousData,
    staleTime: 30 * 1000,
  });
}

/**
 * Real-time Evaluation Progress Poller
 * Polls status every 3 seconds only while grading queue is actively processing.
 */
export function useExamEvaluationStatus(examId: string, isEvalActive: boolean) {
  return useQuery({
    queryKey: queryKeys.exams.evaluationStatus(examId),
    queryFn: () => api.getExamEvaluationStatus(examId),
    enabled: Boolean(examId) && isEvalActive,
    refetchInterval: () => (isEvalActive ? Math.round(2500 + Math.random() * 1000) : false),
    staleTime: 1000,
  });
}

/**
 * Submission Window Status with Gated Server Background Sync
 * Only polls periodically when the exam is unpublished and the window is currently open.
 */
export function useWindowStatus(examId: string, isPublished = false) {
  return useQuery<WindowStatus>({
    queryKey: queryKeys.windows.status(examId),
    queryFn: () => api.getWindowStatus(examId),
    enabled: Boolean(examId),
    refetchInterval: (query) => {
      if (isPublished) return false;
      return query.state.data?.is_active ? Math.round(8500 + Math.random() * 3000) : false;
    },
    refetchOnWindowFocus: !isPublished,
    staleTime: 5 * 1000,
  });
}

// ============================================================================
// 4. SUBMISSIONS QUERIES (Shared across Student & Faculty)
// ============================================================================

export function useSubmissionsList(examId?: string, forceRefresh = false) {
  return useQuery<Submission[]>({
    queryKey: queryKeys.submissions.list(examId),
    queryFn: () => api.listSubmissions(examId, forceRefresh),
    placeholderData: keepPreviousData,
    staleTime: 30 * 1000,
  });
}

export function useSubmissionDetail(submissionId: string, forceRefresh = false) {
  return useQuery<Submission>({
    queryKey: queryKeys.submissions.detail(submissionId),
    queryFn: () => api.getSubmission(submissionId, forceRefresh),
    enabled: Boolean(submissionId),
    placeholderData: keepPreviousData,
    staleTime: 30 * 1000,
  });
}

/**
 * Consolidated Student Portal State Query
 * Leverages weak ETag W/"g-b-u-bucket" caching for sub-0.2ms 304 fast paths.
 */
export function useStudentPortalState(options: { poll?: boolean } = {}) {
  const poll = options.poll !== false;
  return useQuery({
    queryKey: queryKeys.submissions.studentPortalState(),
    queryFn: () => api.getStudentPortalState(),
    placeholderData: keepPreviousData,
    staleTime: 5 * 1000,
    gcTime: 5 * 60 * 1000,
    // Only the dashboard polls; analytics pages read the cached list instead of
    // hitting the API every ~17s for a snapshot they do not update live.
    refetchInterval: poll ? () => Math.round(30000 + Math.random() * 10000) : false,
    refetchIntervalInBackground: false,
    // Returning to the app after a window alert immediately checks the ETag fast-path (304 = 0 DB egress)
    refetchOnWindowFocus: true,
  });
}

// ============================================================================
// 5. BATCHES & STUDENT ROSTER QUERIES
// ============================================================================

export function useBatchDetail(batchId: string) {
  return useQuery<Batch>({
    queryKey: queryKeys.batches.detail(batchId),
    queryFn: () => api.getBatch(batchId),
    enabled: Boolean(batchId),
    placeholderData: keepPreviousData,
    staleTime: 30 * 1000,
  });
}

export function useBatchStudents(batchId: string) {
  return useQuery({
    queryKey: queryKeys.batches.students(batchId),
    queryFn: () => api.listStudentsInBatch(batchId),
    enabled: Boolean(batchId),
    placeholderData: keepPreviousData,
    staleTime: 30 * 1000,
  });
}

export function useStudentPerformance(studentId: string | null) {
  return useQuery({
    queryKey: queryKeys.batches.studentPerformance(studentId || ""),
    queryFn: () => api.getStudentPerformance(studentId!),
    enabled: Boolean(studentId),
    staleTime: 30 * 1000,
  });
}

export function usePasswordResets(statusFilter = "PENDING", targetType: "staff" | "student" = "student") {
  return useQuery({
    queryKey: queryKeys.batches.passwordResets(targetType),
    queryFn: () => api.listPasswordResets(statusFilter, targetType),
    placeholderData: keepPreviousData,
    staleTime: 15 * 1000,
    refetchInterval: 120 * 1000,
  });
}

// ============================================================================
// 6. GRIEVANCES & REVALUATIONS QUERIES
// ============================================================================

export function useRevaluationsList(examId?: string, branchId?: string) {
  return useQuery({
    queryKey: queryKeys.revaluations.list(branchId),
    queryFn: () => api.listRevaluations(examId, branchId),
    placeholderData: keepPreviousData,
    staleTime: 20 * 1000,
  });
}

export function useMyAppeals() {
  return useQuery({
    queryKey: queryKeys.revaluations.myAppeals(),
    queryFn: () => api.getMyRevaluations(),
    placeholderData: keepPreviousData,
    staleTime: 20 * 1000,
  });
}

// ============================================================================
// 7. TECHNICAL REPORTS QUERY
// ============================================================================

export function useTechnicalReports(statusFilter?: string, roleFilter?: string, branchId?: string, originFilter?: string, categoryFilter?: string) {
  return useQuery({
    queryKey: queryKeys.reports.technical(statusFilter, roleFilter, branchId, originFilter, categoryFilter),
    queryFn: () => api.listTechnicalReports(statusFilter, roleFilter, branchId, originFilter, categoryFilter),
    placeholderData: keepPreviousData,
    staleTime: 30 * 1000,
  });
}

// ============================================================================
// 8. TELEMETRY & SYSTEM HEALTH QUERIES
// ============================================================================

export function useTelemetryMetrics() {
  return useQuery({
    queryKey: queryKeys.telemetry.usage(),
    queryFn: () => api.getUsageMetrics(),
    placeholderData: keepPreviousData,
    staleTime: 60 * 1000,
  });
}

export function useSystemStatus() {
  return useQuery({
    queryKey: queryKeys.telemetry.systemStatus(),
    queryFn: () => api.getStatus(),
    placeholderData: keepPreviousData,
    staleTime: 60 * 1000,
  });
}

export function useBenchmarks(examId: string) {
  return useQuery({
    queryKey: queryKeys.telemetry.benchmarks(examId),
    queryFn: () => api.getBenchmarks(examId),
    enabled: Boolean(examId),
    placeholderData: keepPreviousData,
    staleTime: 30 * 1000,
  });
}

// ============================================================================
// EMAIL AUDIT LOG
// ============================================================================

export function useEmailLogs(params: {
  direction?: string;
  email_type?: string;
  status?: string;
  search?: string;
  page?: number;
  page_size?: number;
} = {}) {
  return useQuery({
    queryKey: queryKeys.emailLogs.list(
      params.direction,
      params.email_type,
      params.status,
      params.search,
      params.page,
    ),
    queryFn: () => api.getEmailLogs(params),
    placeholderData: keepPreviousData,
    staleTime: 15 * 1000,
  });
}

// ============================================================================
// 13. ANALYTICS QUERIES (Student, Parent, Branch, Executive, AI Briefings)
// Snapshot-backed data: a 60s fresh window makes portal <-> analytics
// navigation instant while still revalidating stale rolls in the background.
// ============================================================================

export function useStudentAnalytics() {
  return useQuery({
    queryKey: queryKeys.analytics.student(),
    queryFn: () => api.getStudentAnalytics(),
    placeholderData: keepPreviousData,
    staleTime: 60 * 1000,
  });
}

export function useStaffStudentAnalytics(studentId: string | null, enabled = true) {
  return useQuery({
    queryKey: queryKeys.analytics.staffStudent(studentId || ""),
    queryFn: () => api.getStaffStudentAnalytics(studentId!),
    enabled: Boolean(studentId) && enabled,
    staleTime: 60 * 1000,
  });
}

export function useAdminCommandCenter(days: number, excludeTest: boolean, enabled = true) {
  return useQuery({
    queryKey: queryKeys.analytics.adminCommandCenter(days, excludeTest),
    queryFn: () => api.getAdminCommandCenter({ days, excludeTest }),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 45 * 1000,
    refetchOnWindowFocus: false,
  });
}

export function useParentAnalytics(studentId?: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.analytics.parent(studentId),
    queryFn: () => api.getParentAnalytics(studentId as string),
    enabled: enabled && Boolean(studentId),
    placeholderData: keepPreviousData,
    staleTime: 60 * 1000,
  });
}

export function useParentPortalState(studentId?: string) {
  return useQuery({
    queryKey: queryKeys.analytics.parentPortalState(studentId),
    queryFn: () => api.getParentPortalState(studentId),
    placeholderData: keepPreviousData,
    staleTime: 30 * 1000,
  });
}

export function useParentPastSubmissions(params: {
  studentId?: string;
  page?: number;
  limit?: number;
  enabled?: boolean;
}) {
  const page = params.page || 1;
  const limit = params.limit || 50;
  return useQuery({
    queryKey: queryKeys.analytics.parentPastSubmissions(params.studentId, page, limit),
    queryFn: () => api.getParentPastSubmissions({ ...params, page, limit }),
    enabled: params.enabled !== false,
    placeholderData: keepPreviousData,
    staleTime: 60 * 1000,
  });
}

export function useBranchAnalytics(branchId?: string, batchId?: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.analytics.branch(branchId, batchId),
    queryFn: () => api.getBranchAnalytics(branchId, batchId),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 60 * 1000,
  });
}

export function useExamItemAnalysis(examId?: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.analytics.itemAnalysis(examId || "none"),
    queryFn: () => api.getExamItemAnalysis(examId as string),
    enabled: enabled && Boolean(examId),
    placeholderData: keepPreviousData,
    staleTime: 60 * 1000,
  });
}

export function useExecutiveAnalytics(enabled = true) {
  return useQuery({
    queryKey: queryKeys.analytics.executive(),
    queryFn: () => api.getExecutiveAnalytics(),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 60 * 1000,
  });
}

/**
 * AI briefing text is generated server-side and is expensive, so keep it fresh
 * for five minutes and share it across every page that shows the same scope.
 */
export function useAiOverview(params: {
  scope_type: string;
  scope_id?: string;
  exam_id?: string;
  lang?: string;
  enabled?: boolean;
}) {
  const scopeId = params.scope_id || "";
  return useQuery({
    queryKey: queryKeys.analytics.aiOverview(params.scope_type, scopeId, params.exam_id, params.lang),
    queryFn: () =>
      api.getAiOverview({
        scope_type: params.scope_type,
        scope_id: scopeId,
        exam_id: params.exam_id,
        lang: params.lang,
      }),
    enabled: (params.enabled !== false) && Boolean(scopeId),
    staleTime: 5 * 60 * 1000,
    refetchOnWindowFocus: false,
  });
}

export function useStudentTopics(examId?: string, subject?: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.analytics.studentTopics(examId, subject),
    queryFn: () => api.getStudentTopics({ exam_id: examId, subject }),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 60 * 1000,
  });
}

export function useParentTopics(studentId?: string, examId?: string, subject?: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.analytics.parentTopics(studentId, examId, subject),
    queryFn: () => api.getParentTopics({ student_id: studentId as string, exam_id: examId, subject }),
    enabled: enabled && Boolean(studentId),
    placeholderData: keepPreviousData,
    staleTime: 60 * 1000,
  });
}

export function useCohortTopics(params: {
  branchId?: string;
  batchId?: string;
  subject?: string;
  examId?: string;
  mistakeType?: string;
  enabled?: boolean;
}) {
  return useQuery({
    queryKey: queryKeys.analytics.cohortTopics(
      params.branchId,
      params.batchId,
      params.subject,
      params.examId,
      params.mistakeType
    ),
    queryFn: () =>
      api.getBranchTopics({
        branch_id: params.branchId,
        batch_id: params.batchId,
        subject: params.subject,
        exam_id: params.examId,
        mistake_type: params.mistakeType,
      }),
    enabled: params.enabled !== false,
    placeholderData: keepPreviousData,
    staleTime: 60 * 1000,
  });
}

export function useCohortTopicStudents(params: {
  chapterName?: string;
  subtopic?: string;
  subject?: string;
  branchId?: string;
  batchId?: string;
  examId?: string;
  mode?: "attention" | "mastered";
  enabled?: boolean;
}) {
  return useQuery({
    queryKey: queryKeys.analytics.cohortTopicStudents(
      params.chapterName || "",
      params.subtopic,
      params.subject,
      params.branchId,
      params.batchId,
      params.examId,
      params.mode
    ),
    queryFn: () =>
      api.getBranchTopicStudents({
        chapter_name: params.chapterName as string,
        subtopic: params.subtopic,
        subject: params.subject,
        branch_id: params.branchId,
        batch_id: params.batchId,
        exam_id: params.examId,
        mode: params.mode,
      }),
    enabled: Boolean(params.chapterName) && params.enabled !== false,
    staleTime: 60 * 1000,
  });
}

export function useExecutiveTopics(instituteId?: string, subject?: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.analytics.executiveTopics(instituteId, subject),
    queryFn: () => api.getExecutiveTopics({ institute_id: instituteId, subject }),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 60 * 1000,
  });
}

export function useInstituteSettings(instituteId?: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.instituteSettings.detail(instituteId || ""),
    queryFn: () => api.getInstituteSettings(instituteId as string),
    enabled: Boolean(instituteId) && enabled,
    staleTime: 30 * 1000,
  });
}

export function useEffectiveInstituteSettings(enabled = true, instituteId?: string) {
  return useQuery({
    queryKey: queryKeys.instituteSettings.effective(instituteId),
    queryFn: () => api.getEffectiveInstituteSettings(instituteId),
    enabled,
    staleTime: 60 * 1000,
  });
}

export function useKbDocuments(
  instituteId?: string,
  enabled = true,
  includeUnassignedLibrary = false
) {
  return useQuery({
    queryKey: queryKeys.kb.documents(instituteId, includeUnassignedLibrary),
    queryFn: () => api.listKbDocuments(instituteId, includeUnassignedLibrary),
    enabled: Boolean(instituteId) && enabled,
    staleTime: 15 * 1000,
    refetchInterval: (query) => {
      const rows = query.state.data;
      if (Array.isArray(rows) && rows.some((d) => d.status === "PROCESSING")) {
        return 4000;
      }
      return false;
    },
  });
}

export function useKbStatus(instituteId?: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.kb.status(instituteId),
    queryFn: () => api.getKbStatus(instituteId),
    enabled: Boolean(instituteId) && enabled,
    staleTime: 15 * 1000,
  });
}

export function useStudentResources(
  params?: { subject?: string; doc_type?: string; q?: string },
  enabled = true
) {
  return useQuery({
    queryKey: queryKeys.resources.list(params),
    queryFn: () => api.listStudentResources(params),
    enabled,
    staleTime: 60 * 1000,
  });
}
