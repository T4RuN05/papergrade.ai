/**
 * Consolidated Enterprise Query Key Factory for PaperGrade AI
 * Single source of truth across Student, Faculty, Academic Ops, and Tenancy domains.
 */
export const queryKeys = {
  // 1. Static Configuration
  config: {
    all: () => ["config"] as const,
    vapidKey: () => ["config", "vapidKey"] as const,
  },

  // 2. Authentication & Identity
  auth: {
    all: () => ["auth"] as const,
    me: () => ["auth", "me"] as const,
    sessions: () => ["auth", "sessions"] as const,
    users: (branchId?: string) => ["auth", "users", branchId || "all"] as const,
    staffResets: () => ["auth", "resets", "staff"] as const,
  },

  // 2b. Google OAuth & BYOS Drive Archival
  oauth: {
    all: () => ["oauth"] as const,
    googleStatus: () => ["oauth", "google-status"] as const,
    googleQuota: () => ["oauth", "google-quota"] as const,
  },

  // 3. Tenancy & Institutional Structure
  tenancy: {
    all: () => ["tenancy"] as const,
    institutes: () => ["tenancy", "institutes"] as const,
    branches: (instituteId?: string) => ["tenancy", "branches", instituteId || "all"] as const,
    batches: (branchId?: string) => ["tenancy", "batches", branchId || "all"] as const,
    subjects: (branchId?: string, instituteId?: string) =>
      ["tenancy", "subjects", branchId || "all", instituteId || "all"] as const,
  },

  // 4. Exams & Conduction
  exams: {
    all: () => ["exams"] as const,
    list: (branchId?: string) => ["exams", "list", branchId || "all"] as const,
    detail: (id: string) => ["exams", "detail", id] as const,
    rubric: (id: string) => ["exams", "rubric", id] as const,
    rankings: (id: string) => ["exams", "rankings", id] as const,
    evaluationStatus: (id: string) => ["exams", "evaluationStatus", id] as const,
    artifactMeta: (id: string, type: "QUESTION_PAPER" | "ANSWER_KEY" | string) =>
      ["exams", "artifactMeta", id, type] as const,
  },

  // 5. Submission Windows
  windows: {
    all: () => ["windows"] as const,
    status: (examId: string) => ["windows", "status", examId] as const,
  },

  // 6. Submissions & Student Evaluations (Shared across Student & Faculty)
  submissions: {
    all: () => ["submissions"] as const,
    list: (examId?: string) => ["submissions", "list", examId || "all"] as const,
    forExam: (examId?: string) => ["submissions", "for-exam", examId || "all"] as const,
    detail: (id: string) => ["submissions", "detail", id] as const,
    studentPortalState: () => ["submissions", "student-portal-state"] as const,
    studentPastSubmissions: (filters: { search?: string; subject?: string; status?: string }) =>
      [
        "submissions",
        "student-past",
        filters.search || "",
        filters.subject || "ALL",
        filters.status || "ALL",
      ] as const,
  },

  // 7. Academic Batches & Student Roster
  batches: {
    all: () => ["batches"] as const,
    list: (branchId?: string) => ["batches", "list", branchId || "all"] as const,
    detail: (id: string) => ["batches", "detail", id] as const,
    students: (batchId: string) => ["batches", "students", batchId] as const,
    studentPerformance: (studentId: string) => ["batches", "student-performance", studentId] as const,
    passwordResets: (branchId?: string) => ["batches", "passwordResets", branchId || "all"] as const,
  },

  // 8. Grievances & Revaluation Desks
  revaluations: {
    all: () => ["revaluations"] as const,
    list: (branchId?: string) => ["revaluations", "list", branchId || "all"] as const,
    detail: (id: string) => ["revaluations", "detail", id] as const,
    myAppeals: () => ["revaluations", "my-appeals"] as const,
  },

  // 9. Real-Time In-App & WebPush Notifications
  notifications: {
    all: () => ["notifications"] as const,
    list: () => ["notifications", "list"] as const,
  },

  // 10. System Health & Telemetry Metrics
  telemetry: {
    all: () => ["telemetry"] as const,
    systemStatus: () => ["telemetry", "system-status"] as const,
    usage: () => ["telemetry", "usage"] as const,
    benchmarks: (examId: string) => ["telemetry", "benchmarks", examId] as const,
  },

  // 11. Technical Issue Reports & Support
  reports: {
    all: () => ["reports"] as const,
    technical: (statusFilter?: string, roleFilter?: string, branchId?: string, originFilter?: string, categoryFilter?: string) =>
      ["reports", "technical", statusFilter || "ALL", roleFilter || "ALL", branchId || "all", originFilter || "ALL", categoryFilter || "ALL"] as const,
  },

  // 12. Analytics (Student, Parent, Branch, Executive, Item Analysis, AI Briefings)
  analytics: {
    all: () => ["analytics"] as const,
    student: () => ["analytics", "student"] as const,
    staffStudent: (studentId: string) => ["analytics", "staff", "student", studentId] as const,
    adminCommandCenter: (days: number, excludeTest: boolean) =>
      ["analytics", "admin-command-center", days, excludeTest] as const,
    parent: (studentId?: string) => ["analytics", "parent", studentId || "active"] as const,
    parentPortalState: (studentId?: string) =>
      ["analytics", "parent-portal-state", studentId || "active"] as const,
    parentPastSubmissions: (studentId: string | undefined, page: number, limit: number) =>
      ["analytics", "parent-past-submissions", studentId || "active", page, limit] as const,
    branch: (branchId?: string, batchId?: string) =>
      ["analytics", "branch", branchId || "all", batchId || "all"] as const,
    itemAnalysis: (examId: string) => ["analytics", "item-analysis", examId] as const,
    executive: () => ["analytics", "executive"] as const,
    aiOverview: (scopeType: string, scopeId: string, examId?: string, lang?: string) =>
      ["analytics", "ai-overview", scopeType, scopeId, examId || "all", lang || "en"] as const,
    studentTopics: (examId?: string, subject?: string) =>
      ["analytics", "student-topics", examId || "all", subject || "all"] as const,
    parentTopics: (studentId?: string, examId?: string, subject?: string) =>
      ["analytics", "parent-topics", studentId || "active", examId || "all", subject || "all"] as const,
    cohortTopics: (
      branchId?: string,
      batchId?: string,
      subject?: string,
      examId?: string,
      mistakeType?: string
    ) =>
      [
        "analytics",
        "cohort-topics",
        branchId || "all",
        batchId || "all",
        subject || "all",
        examId || "all",
        mistakeType || "all",
      ] as const,
    cohortTopicStudents: (
      chapterName: string,
      subtopic?: string,
      subject?: string,
      branchId?: string,
      batchId?: string,
      examId?: string,
      mode?: string
    ) =>
      [
        "analytics",
        "cohort-topic-students",
        chapterName,
        subtopic || "",
        subject || "",
        branchId || "all",
        batchId || "all",
        examId || "all",
        mode || "attention",
      ] as const,
    executiveTopics: (instituteId?: string, subject?: string) =>
      ["analytics", "executive-topics", instituteId || "all", subject || "all"] as const,
  },

  // 13. Email Audit Log
  emailLogs: {
    all: () => ["emailLogs"] as const,
    list: (direction?: string, emailType?: string, status?: string, search?: string, page?: number) =>
      ["emailLogs", "list", direction || "ALL", emailType || "ALL", status || "ALL", search || "", page || 1] as const,
  },

  // 14. Multi-Tenant Institute Settings
  instituteSettings: {
    all: () => ["instituteSettings"] as const,
    detail: (instituteId: string) => ["instituteSettings", "detail", instituteId] as const,
    effective: (instituteId?: string) =>
      ["instituteSettings", "effective", instituteId || "self"] as const,
  },

  // 15. Knowledge Base Library & Ingestion
  kb: {
    all: () => ["kb"] as const,
    documents: (instituteId?: string, includeUnassignedLibrary?: boolean) =>
      ["kb", "documents", instituteId || "all", includeUnassignedLibrary ? "lib" : "assigned"] as const,
    status: (instituteId?: string) => ["kb", "status", instituteId || "all"] as const,
  },

  // 16. Student & Parent Study Resources Library
  resources: {
    all: () => ["resources"] as const,
    list: (params?: { subject?: string; doc_type?: string; q?: string }) =>
      [
        "resources",
        "list",
        params?.subject || "all",
        params?.doc_type || "all",
        params?.q || "",
      ] as const,
  },
} as const;
