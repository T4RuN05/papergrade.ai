export interface RubricCriterion {
  criterion_id: string;
  description: string;
  marks: number;
}

export interface ExamSection {
  section_id: string;
  title: string;
  instructions?: string;
  total_questions?: number;
  attempt_limit?: number;
  max_marks: number;
  question_ids?: string[];
}

export interface RubricQuestion {
  question_id: string;
  subquestion_id?: string;
  section_id?: string;
  question_text: string;
  max_marks: number;
  official_answer: string;
  accepted_alternatives?: string[];
  criteria: RubricCriterion[];
  numerical_tolerances?: string;
  grading_notes?: string;
}

export interface ExamRubric {
  exam_title: string;
  subject: string;
  total_marks: number;
  sections?: ExamSection[];
  questions: RubricQuestion[];
}

export type EvaluationMode = "REALTIME" | "VERTEX_BATCH";

export type RealtimeEngine = "GEMINI_POOL" | "AI_GATEWAY_QWEN";

export type VertexBatchModel = "gemini-3.8-flash" | "gemini-3-flash-preview";

export interface Exam {
  id: string;
  title: string;
  subject: string;
  total_marks: number;
  question_paper_path?: string;
  answer_key_path?: string;
  status: "DRAFT" | "RUBRIC_APPROVED" | string;
  evaluation_mode?: EvaluationMode;
  vertex_batch_available?: boolean;
  vertex_batch_model?: VertexBatchModel | string;
  realtime_engine?: RealtimeEngine;
  ai_gateway_available?: boolean;
  ai_gateway_model?: string;
  lifecycle_status?: string;
  is_published?: boolean | number;
  published_at?: string;
  exam_date?: string | null;
  institute_id?: string;
  institute_name?: string;
  institute_code?: string;
  branch_id?: string;
  branch_name?: string;
  branch_code?: string;
  branch_city?: string;
  current_rubric_version_id?: string;
  current_rubric_version_num?: number;
  stale_rubric_count?: number;
  created_at: string;
  updated_at: string;
  has_approved_rubric?: boolean;
  is_rubric_approved?: boolean | number;
  batch_scope?: "ALL" | "SPECIFIC" | string;
  batch_ids?: string;
  scoped_batches?: Array<{
    id: string;
    name: string;
    code: string;
    academic_year?: string;
  }>;
  window_status?: any;
  default_window_duration_minutes?: number;
  pass_percentage?: number;
  distinction_percentage?: number;
  rubric_version?: {
    id: string;
    version_num: number;
    is_approved: boolean;
    rubric_data: ExamRubric;
    created_at: string;
    approved_at?: string;
  };
}

export interface AnswerRegion {
  id?: string;
  page_number: number;
  x: number; // 0.0 to 1.0
  y: number; // 0.0 to 1.0
  width: number;
  height: number;
  is_manual_override?: boolean;
  _lastUpdated?: number;
}

export interface CriterionScore {
  id?: string;
  criterion_id: string;
  description: string;
  max_marks: number;
  awarded_marks: number;
  evidence: string;
  is_manual_override?: boolean;
}

export interface GradedAnswer {
  id: string;
  submission_id: string;
  question_id: string;
  subquestion_id?: string;
  section_id?: string;
  is_extra_attempt?: boolean;
  page_number: number;
  extracted_text: string;
  max_marks: number;
  awarded_marks: number;
  grading_rationale: string;
  revaluation_note?: string;
  transcription_uncertainty: number;
  grading_uncertainty: number;
  needs_review: boolean;
  review_reason?: string;
  is_missing: boolean;
  is_manual_override: boolean;
  official_answer?: string;
  question_text?: string;
  rubric_criteria?: RubricCriterion[];
  regions: AnswerRegion[];
  criterion_scores: CriterionScore[];
  feedback?: string;
  override_reason?: string;
  updated_at?: string;
  _lastUpdated?: number;
  revaluation?: {
    id: string;
    question_id?: string | null;
    status: "SUBMITTED" | "UNDER_REVIEW" | "RESOLVED" | string;
    request_status?: string;
    decision?: "MARKS_REVISED" | "MARKS_UPHELD" | string | null;
    student_reason?: string;
    reviewer_notes?: string | null;
    revised_marks?: number | null;
    requested_at?: string;
    resolved_at?: string | null;
  } | null;
}

export interface AuditLog {
  id: string;
  submission_id: string;
  answer_id?: string;
  field_name: string;
  old_value: string;
  new_value: string;
  reason: string;
  edited_by: string;
  created_at: string;
}

export interface Submission {
  id: string;
  batch_id?: string;
  exam_id: string;
  student_name: string;
  roll_number: string;
  page_count: number;
  status: "UPLOADED" | "QUEUED" | "PROCESSING" | "NEEDS_REVIEW" | "COMPLETED" | "FAILED" | "ABSENT" | string;
  is_absent?: boolean;
  error_message?: string;
  retry_count: number;
  total_awarded_marks: number;
  max_marks: number;
  percentage: number;
  is_manual_override: boolean;
  reviewed_at?: string;
  publication_status?: string;
  is_published?: boolean;
  graded_at?: string;
  ttl_days?: number;
  retention_expires_at?: string;
  is_document_purged?: boolean;
  purged_at?: string;
  days_remaining?: number;
  seconds_remaining?: number;
  revaluation_days_remaining?: number;
  revaluation_seconds_remaining?: number;
  revaluation_closes_at?: string | null;
  revaluation_window_open?: boolean;
  storage_notice?: string;
  annotated_pdf_url?: string | null;
  created_at: string;
  updated_at: string;
  answers?: GradedAnswer[];
  missing_answers?: GradedAnswer[];
  audit_logs?: AuditLog[];
  exam?: {
    id: string;
    title: string;
    subject: string;
    total_marks: number;
  };
  rubric?: ExamRubric;
}

export interface Batch {
  id: string;
  exam_id?: string;
  branch_id?: string;
  name: string;
  academic_year?: string;
  status: "QUEUED" | "PROCESSING" | "COMPLETED" | "PARTIALLY_FAILED" | "PAUSED_QUOTA" | string;
  total_submissions: number;
  completed_submissions: number;
  failed_submissions: number;
  created_at: string;
  updated_at: string;
  submissions: {
    id: string;
    student_name: string;
    roll_number: string;
    page_count: number;
    status: string;
    total_awarded_marks: number;
    max_marks: number;
    percentage: number;
    error_message?: string;
    updated_at: string;
  }[];
}

export interface QuotaSettings {
  id: string;
  rpm_limit: number;
  tpm_limit: number;
  rpd_limit: number;
  updated_at: string;
}

export interface BatchProjection {
  batch_size: number;
  total_calls_including_retries: number;
  estimated_retries: number;
  average_case: {
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
    cost_usd: number;
  };
  conservative_case: {
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
    cost_usd: number;
  };
  feasibility: {
    status: "FEASIBLE" | "EXCEEDS_DAILY_LIMIT" | "PACING_REQUIRED";
    min_pacing_minutes: number;
    recommended_delay_sec: number;
    daily_quota_consumed_pct: number;
    bottlenecks: string[];
  };
}

export interface PerPaperBucketMetrics {
  sample_count: number;
  avg_input_tokens: number | null;
  avg_output_tokens: number | null;
  avg_total_tokens: number | null;
  avg_cost_usd: number | null;
}

export interface UsageMetrics {
  summary: {
    total_requests: number;
    successful_requests: number;
    failed_requests: number;
    retry_count: number;
    retry_rate_pct: number;
    failure_rate_pct: number;
    total_estimated_cost_usd: number;
    priced_request_count: number;
    unpriced_request_count: number;
    pricing_version: string;
    pricing_versions_recorded?: string[];
  };
  latency: {
    average_ms: number;
    median_ms: number;
    p95_ms: number;
  };
  per_paper_metrics: {
    sample_count: number;
    avg_input_tokens: number | null;
    median_input_tokens: number | null;
    avg_output_tokens: number | null;
    median_output_tokens: number | null;
    avg_total_tokens: number | null;
    median_total_tokens: number | null;
    avg_cost_usd: number | null;
    p90_cost_usd: number | null;
    realtime?: PerPaperBucketMetrics;
    batch?: PerPaperBucketMetrics;
  };
  quota_settings: QuotaSettings;
  projections: {
    batch_40: BatchProjection;
    batch_50: BatchProjection;
  };
  active_key_count?: number;
  recent_events: {
    id: string;
    timestamp: string;
    request_purpose: string;
    model_name: string;
    exam_id?: string | null;
    batch_id?: string | null;
    submission_id?: string | null;
    provider_job_name?: string | null;
    provider_request_key?: string | null;
    provider_location?: string | null;
    api_key_masked?: string | null;
    input_tokens?: number | null;
    output_tokens?: number | null;
    total_tokens?: number | null;
    duration_ms: number | null;
    success: number;
    http_status?: number | null;
    error_code?: string | null;
    retry_attempt: number;
    estimated_cost_usd?: number | null;
    pricing_version?: string;
    is_mock: number;
  }[];
  gcp_paid?: {
    is_configured: boolean;
    project_id: string;
    location: string;
    service_account_email: string;
    total_requests: number;
    successful_requests: number;
    failed_requests: number;
    success_rate_pct: number;
    total_spent_usd: number;
    total_estimated_cost_usd: number;
    priced_request_count: number;
    unpriced_request_count: number;
    total_input_tokens: number;
    total_output_tokens: number;
    total_thinking_tokens: number;
    total_cached_tokens: number;
    avg_latency_ms: number;
    error_breakdown: Record<string, number>;
    recent_events: {
      id: string;
      timestamp: string;
      request_purpose: string;
      model_name: string;
      exam_id?: string | null;
      batch_id?: string | null;
      submission_id?: string | null;
      provider_job_name?: string | null;
      provider_request_key?: string | null;
      provider_location?: string | null;
      api_key_masked?: string | null;
      input_tokens?: number | null;
      output_tokens?: number | null;
      total_tokens?: number | null;
      duration_ms: number | null;
      success: number;
      http_status?: number | null;
      error_code?: string | null;
      retry_attempt: number;
      estimated_cost_usd?: number | null;
      pricing_version?: string;
      is_mock: number;
    }[];
  };
}

export interface BenchmarkSummary {
  sample_size: number;
  transcription_accuracy_pct: number;
  question_mapping_accuracy_pct: number;
  localization_acceptance_pct: number;
  exact_score_agreement_pct: number;
  explanation_sufficiency_pct: number;
  manual_intervention_rate_pct: number;
  records: any[];
}

export type EmailDirection = "OUTGOING" | "INCOMING";
export type EmailStatus = "SENT" | "FAILED" | "SKIPPED" | "MOCK";
export type EmailType =
  | "OTP"
  | "ADMIN_ISSUE_ALERT"
  | "ISSUE_RESOLVED"
  | "SECURITY_LINK"
  | "PILOT_INQUIRY"
  | "PILOT_ACK"
  | "CONTACT_ADMIN"
  | "CONTACT_ACK"
  | "OTHER";

export interface EmailLogEntry {
  id: string;
  direction: EmailDirection;
  email_type: EmailType;
  to_email: string;
  to_name?: string | null;
  from_email?: string | null;
  subject: string;
  status: EmailStatus;
  brevo_status_code?: number | null;
  error_detail?: string | null;
  related_user_id?: string | null;
  related_resource_type?: string | null;
  related_resource_id?: string | null;
  institute_name?: string | null;
  branch_name?: string | null;
  created_at: string;
}

export interface EmailLogSummary {
  total: number;
  today_sent: number;
  today_failed: number;
  by_type: Record<string, number>;
  by_status: Record<string, number>;
}

export interface EmailLogResponse {
  summary: EmailLogSummary;
  pagination: {
    page: number;
    page_size: number;
    total: number;
    total_pages: number;
  };
  logs: EmailLogEntry[];
}

export interface BatchInvite {
  id: string;
  token: string;
  join_url: string;
  institute_id: string;
  institute_name: string;
  branch_id: string;
  branch_name: string;
  batch_id: string;
  batch_name: string;
  label?: string | null;
  expires_at: string;
  max_uses?: number | null;
  use_count: number;
  remaining_slots?: number | null;
  is_revoked: boolean;
  is_expired: boolean;
  is_full: boolean;
  is_active: boolean;
  revoked_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface BatchInviteRecentStudent {
  id: string;
  full_name: string;
  roll_number: string;
  created_at: string;
}

export interface ActiveBatchInviteResponse {
  invite: BatchInvite | null;
  recent_students: BatchInviteRecentStudent[];
}

export interface PublicInvitePreview {
  valid: boolean;
  reason?: "NOT_FOUND" | "REVOKED" | "EXPIRED" | "CAPACITY_REACHED";
  institute_name?: string;
  branch_name?: string;
  batch_name?: string;
  batch_id?: string;
  expires_at?: string;
  remaining_slots?: number | null;
}

export interface InviteRegisterPayload {
  full_name: string;
  password: string;
  confirm_password: string;
  idempotency_key?: string;
}

export interface InstituteSettingsValues {
  vertex_batch_enabled: boolean | null;
  default_evaluation_mode: "REALTIME" | "VERTEX_BATCH";
  default_vertex_batch_model: "gemini-3.8-flash" | "gemini-3-flash-preview";
  submission_retention_days: number;
  byos_google_drive_enabled: boolean;
  mark_ai_enabled: boolean;
  kb_enabled: boolean;
  kb_max_documents: number;
  kb_max_file_size_mb: number;
  parent_portal_enabled: boolean;
  transactional_emails_enabled: boolean;
  mark_ai_default_detail_level: "SCORES_ONLY" | "CRITERIA" | "FULL_RUBRIC";
  mark_ai_lock_during_exam_window: boolean;
  default_window_duration_minutes: number;
  student_replacement_grace_minutes: number;
  revaluation_enabled: boolean;
  revaluation_window_days: number;
  pass_percentage: number;
  distinction_percentage: number;
  student_can_edit_parent_phone: boolean;
  qr_onboarding_enabled: boolean;
}

export interface InstituteSettingsResponse {
  institute: {
    id: string;
    name: string;
    code: string;
  };
  settings: InstituteSettingsValues;
  defaults: InstituteSettingsValues;
  overrides: Partial<InstituteSettingsValues>;
  root_only_keys: string[];
  operational_keys: string[];
  effective_vertex_batch_available: boolean;
  vertex_batch_infra_ready: boolean;
  updated_at?: string | null;
  updated_by?: string | null;
  updated_by_name?: string | null;
}

export interface EffectiveInstituteSettings {
  institute_id: string | null;
  settings: {
    vertex_batch_available: boolean;
    default_evaluation_mode: "REALTIME" | "VERTEX_BATCH";
    default_vertex_batch_model: "gemini-3.8-flash" | "gemini-3-flash-preview";
    submission_retention_days: number;
    byos_google_drive_enabled: boolean;
    mark_ai_enabled: boolean;
    mark_ai_default_detail_level: "SCORES_ONLY" | "CRITERIA" | "FULL_RUBRIC";
    mark_ai_lock_during_exam_window: boolean;
    kb_enabled: boolean;
    kb_max_documents: number;
    kb_max_file_size_mb: number;
    default_window_duration_minutes: number;
    student_replacement_grace_minutes: number;
    revaluation_enabled: boolean;
    revaluation_window_days: number;
    pass_percentage: number;
    distinction_percentage: number;
    parent_portal_enabled: boolean;
    student_can_edit_parent_phone: boolean;
    qr_onboarding_enabled: boolean;
    transactional_emails_enabled: boolean;
  };
}

export type KbDocVisibility = "INSTITUTE" | "LIBRARY" | "GLOBAL";
export type KbDocType = "TEXTBOOK" | "NOTES" | "SYLLABUS" | "FORMULA_SHEET" | "POLICY";
export type KbDocStatus = "PROCESSING" | "READY" | "FAILED";

export interface KbDocumentItem {
  id: string;
  institute_id: string | null;
  branch_id: string | null;
  title: string;
  doc_type: KbDocType | string;
  subject: string | null;
  source_key: string | null;
  visibility: KbDocVisibility;
  status: KbDocStatus;
  error_message: string | null;
  file_name: string | null;
  file_size_bytes: number;
  page_count: number | null;
  has_source_file: boolean;
  chunk_count: number;
  figure_count?: number;
  is_student_visible: boolean;
  enable_embeddings: boolean;
  allow_download: boolean;
  grant_student_visible?: boolean;
  batch_id?: string | null;
  description?: string | null;
  created_at: string;
  updated_at: string | null;
  granted_institute_ids: string[];
  is_granted_to_selected: boolean;
  can_manage: boolean;
}

export interface KbStatusResponse {
  documents: number;
  institute_documents: number;
  granted_library_documents: number;
  global_documents: number;
  chunks: number;
  processing_count: number;
  institute_id: string | null;
  kb_enabled: boolean;
  kb_max_documents: number;
  kb_max_file_size_mb: number;
}

export interface KbSearchPreviewHit {
  document_id?: string | null;
  visibility?: KbDocVisibility | string;
  title: string;
  doc_type: string;
  subject: string | null;
  content: string;
  score: number;
  cos_sim: number;
  page_number: number | null;
}

export interface StudentResourceItem {
  id: string;
  title: string;
  description: string | null;
  doc_type: KbDocType | string;
  subject: string | null;
  visibility: KbDocVisibility | string;
  file_name: string | null;
  file_ext: string;
  file_size_bytes: number;
  page_count: number | null;
  allow_download: boolean;
  batch_id: string | null;
  created_at: string;
}
