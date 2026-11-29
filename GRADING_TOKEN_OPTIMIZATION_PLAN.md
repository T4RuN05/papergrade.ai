# Primary Grading Token Optimization Plan

**Status:** Compact response handling and the matched local 3.5 Flash Lite comparison are complete; the Flash Lite reliability/quality gate did not pass  
**Branch:** `grading-token-optimization`  
**Scope:** Reduce primary answer-sheet grading token usage and cost without degrading grading quality or changing downstream API behavior  
**Out of scope:** Secondary revaluation grading, rubric generation, and production rollout authorization

## 1. Objectives and invariants

- Measure and reduce billable input and output tokens per completed student submission.
- Preserve the PDF-first request order: student PDF first, rubric prompt second. Keep system instructions separate.
- Preserve literal transcription and evidence grounding unless a replacement validation method is proven equivalent.
- Preserve bounding-box navigation, review flags, and existing student/teacher grading views.
- Keep the public/database grading result contract stable; map any compact model response into the existing canonical schema.
- Do not use CATCH 25 production data for synthetic tests, comparisons, canaries, or load tests. Use `TEST INSTITUTE` only.
- Do not run primary grading during the daytime exam/submission window. Overnight scheduling is an operational requirement, not an existing pipeline; any later batch-worker work must enforce the 8 PM IST gate and prove provider jobs cannot continue into the daytime window.
- Keep secondary revaluation grading real-time and unchanged.

## 2. Verified current behavior

### Input path

`PersistentQueueWorker` resolves the canonical PDF locally (downloading it if necessary) and calls `GeminiGradingClient.grade_student_submission`. The client reads the PDF bytes and sends one Gemini request with:

1. The original bytes as an `application/pdf` part.
2. The prompt containing the approved rubric.
3. System grading instructions in the generation config.

There is no server-side page rasterization or OCR stage in this first-pass grading path. `PDFService.render_pdf_pages_to_images` is used on demand for the page viewer, answer-region crops, and review workflows. Secondary revaluation sends a cropped image, not the full first-pass PDF.

Google's current document-processing documentation says a PDF page is counted as 258 tokens. This is a provider-side accounting rule; converting a PDF to server-rendered images is not automatically cheaper. Retain the original PDF path unless a controlled comparison demonstrates a reduction with equivalent handwriting, diagram, and layout fidelity.

### Output path

The legacy request uses `response_mime_type="application/json"` and the `StudentGradingExtractionResult` response schema. With compact output enabled, the provider returns `CompactStudentGradingResult`; the backend validates and expands it into the canonical `StudentGradingExtractionResult` before `GradingService` enforces marks and evidence invariants.

The current result includes per-answer transcription, criterion scores and evidence, rationale, page/region coordinates, uncertainty/review flags, and some values also present in the rubric. These fields have different downstream dependencies:

- The exact student transcription is used to verify that evidence quotes are present in the answer.
- Criterion evidence and marks feed deterministic score checks and the criterion breakdown UI.
- Regions support PDF highlighting, answer crops, and teacher edits/re-evaluation.
- Rationale and review indicators are shown in student/teacher views and affect review workflows.
- Some rubric-derived data, such as criterion descriptions and maximum marks, may be reconstructible server-side, but must be verified against rubric versioning and existing persistence behavior before omitting it from model output.

`max_output_tokens=65536` is a ceiling, not a reservation or charge. Actual generated tokens, including billable thinking tokens, must be measured.

## 3. Design principle

Optimize **what the model must generate**, not merely JSON whitespace or property spelling. Short keys can be evaluated, but the likely larger savings come from eliminating repeated rubric-derived output and controlling free-text lengths. Do not remove information required for deterministic evidence validation or user-facing review without replacing its function.

Use a compact provider-facing response model and a server-side adapter to reconstruct the existing canonical `StudentGradingExtractionResult`. Do not change API/database response shapes as part of the initial experiment.

## 4. Work plan

### Phase 0 — Establish a trustworthy baseline

- Capture per-attempt and per-submission usage separately: provider/model, input, output, thinking, cached tokens, PDF pages/bytes, rubric size, completion status, retries, and estimated/actual cost.
- Group attempts by distinct submission ID. Do not divide successful API-call totals by call count and label the result “per sheet”; fallbacks can produce multiple billable attempts for one sheet.
- Distinguish the final successful result from failed/retried calls, and include all billable attempts in cost per completed sheet.
- Reconcile the sample against provider billing data where available. Record rate source, provider, effective date, and Batch/cache pricing separately.
- Fix provider/model/rate awareness in cost estimation before using dashboard estimates to judge savings. Ensure separately recorded thinking tokens are included exactly once.
- Record a quality baseline on synthetic `TEST INSTITUTE` submissions: marks, criterion outcomes, quote-validation results, missing-question handling, regions, review flags, latency, and token use.

**Gate:** Baseline metrics are reproducible by distinct submission and match the provider's usage/billing records within known rounding and rate-period differences.

### Phase 1 — Test PDF representations; do not assume a conversion win

On matched synthetic scans, compare the current native-PDF request with only well-defined alternatives:

- Current original PDF.
- Server-rendered page images at the current 120 DPI, plus any separately justified resolution setting.
- Text/OCR extraction only as a limited feasibility experiment; it is not the default for handwriting or diagrams.

Keep the same PDF-first semantic order and rubric, and measure provider-reported input/modality tokens, image quality, transcription fidelity, diagram interpretation, marks, evidence grounding, latency, payload size, and failures.

**Gate:** Change the input representation only if it reduces measured billable cost on the actual workload and passes blinded grading-quality checks. If no representation wins reliably, keep native PDF and make no input-path change.

### Phase 2 — Define a compact response contract

Create a versioned compact response model and an adapter to the current canonical result. Start by evaluating:

- Keep question and criterion IDs; keep awarded marks and the minimum criterion evidence needed for existing grounding checks.
- Keep verbatim transcription while the current quote-substring validator depends on it.
- Resolve rubric-owned descriptions, section IDs, and maximum marks from the frozen approved rubric where possible, rather than asking the model to repeat them.
- Bound free-text rationale and evidence to concise, auditable content. Do not ask for duplicate prose that can be derived deterministically.
- Preserve page/region coordinates and review state if the existing viewer, annotation, and review workflows need them.
- Evaluate compact field aliases or positional arrays only after testing provider structured-output support; key-name savings are expected to be secondary to prose savings.
- Keep any response-schema/config content within the measurement so input-side schema overhead is not overlooked.

The adapter must reject unknown rubric IDs, clamp/reconcile marks using existing server invariants, and produce canonical defaults only where those defaults preserve current meaning. It must not turn malformed or incomplete output into a success-shaped result.

**Gate:** The compact model response maps losslessly to all fields required by the existing persistence and UI contract, or any intentional UX change is explicitly approved before enabling it beyond tests.

**Current implementation slice:** The provider-facing response uses compact keys and omits rubric-derived criterion descriptions/maximum marks. A server-side adapter rebuilds the existing canonical schema from the approved rubric before persistence. Native PDF input, grading evidence, regions, rationale, uncertainty, and review fields remain in place. The `GEMINI_COMPACT_GRADING_OUTPUT` flag and `GEMINI_GRADING_MODEL_OVERRIDE` both default off/empty. The explicit model override constrains primary grading to one candidate model and is rejected in production; provider failover uses that same model.

### First live TEST INSTITUTE run — 2026-11-29

The evaluation ran against the isolated local copy of the TEST INSTITUTE exam, using the same 25 student-to-PDF mappings. No CATCH 25 production data was used.

- **Completion:** 25/25 submissions completed; 600 answer records were persisted; no manual score overrides were recorded. The mean awarded score was 11.9/40 (29.75%).
- **Recorded calls:** 44 total STUDENT_GRADING events: 25 successful and 19 failed attempts. Failed events did not record token counts; their billability is unknown and must not be assumed to be zero.
- **Successful token usage:** 302,005 input and 95,445 output tokens across 25 submissions, averaging 12,080 input and 3,818 output tokens per completed submission. Thinking tokens were recorded as zero; cached-token counts were absent.
- **Successful model mix:** 24 calls completed with Gemini 3.8 Flash (21 API-key-pool and 3 Vertex) and 1 completed with Gemini 3.6 Flash on Vertex. Therefore, “3.8 Flash” describes the intended run, not every successful model invocation.
- **Quality:** The user reported approximately 99% agreement with official marks. This is not independently reproducible from the local database: it contains no ground-truth benchmark rows. Record the reported figure as provisional until official marks and the comparison method are stored and recalculated.
- **Token-savings caveat:** No matched pre-compact baseline for these same 25 scripts is present in the local database, so this run establishes observed compact-output usage, not a defensible percentage reduction against the previous output contract.

### Matched Gemini 3.5 Flash Lite run — 2026-11-29

The completed baseline was renamed **3.8 Flash**. A local duplicate, `exam_43961a480762` (**3.5 Flash Lite**), retained the exact 25 student-to-PDF mappings, question paper, answer key, approved rubric versions, and closed window. It started with fresh `UPLOADED` submissions; prior answers, marks, queues, telemetry, and benchmark rows were not copied. The run used `GEMINI_GRADING_MODEL_OVERRIDE=gemini-3.5-flash-lite`. All 58 recorded events used that exact model; no 3.8/3.6 fallback occurred.

- **Completion:** 6/25 completed (24%), 9/25 ended `NEEDS_REVIEW` (36%), and 10/25 failed (40%). All 10 failed submissions hit the grading invariant for omitting more than 40% of the 24 rubric questions, with observed omissions of 10–19 questions. Seven API-usage events were unsuccessful (six `ServerError`, one `ValidationError`); the remaining retries included successful provider responses that still failed application-level completeness validation.
- **Successful-call usage:** All 58 events were on the API-key pool; no paid Vertex attempt was recorded. The 51 provider-success events recorded 592,617 input and 152,976 output tokens, averaging 11,619.9 input and 2,999.5 output per successful call. The per-call output average was about 21.4% below the 3.8 run's 3,817.8.
- **Retry-inclusive cohort usage:** Recorded successful-response usage across the 25-script cohort was 152,976 output tokens, or 6,119 per script, versus 3,818 for the 3.8 run—about 60.3% higher overall. Recorded input was 592,617 tokens, or 23,705 per script, versus 12,080 for 3.8—about 96.2% higher. Repeated attempts erased the per-call output-token saving. Failed calls with missing token counts may still be billable; no actual billing export was reconciled.
- **Paired marks:** The 15 Lite submissions with saved scores (completed or needs-review) averaged 17.27/40 versus 17.17/40 for the same students under 3.8. Only 4/15 total marks matched exactly; mean absolute difference was 1.17 marks (2.92% of 40). This is agreement with the 3.8 model, not ground-truth accuracy.
- **Quality evidence caveat:** The user-reported approximately 99% agreement with official marks remains unverified because the local database contains no official-mark benchmark records. No manual mark or criterion overrides were recorded in the Lite run; five answer-region records were manually edited during the run, so region usability cannot be evaluated blindly from this sample.

**Decision:** The Lite model reduced output per successful provider response, but the current compact-grading setup failed the completeness/reliability gate and had higher retry-inclusive tokens per script. Do not use this result to justify production activation. Any follow-up should first diagnose the omissions, define a ground-truth comparison set, and budget for retry costs before another model-quality claim.

### Phase 3 — Validate correctness and grading quality

Add focused tests for:

- Compact JSON parsing, schema validation, and canonical mapping.
- Missing, extra, duplicate, or unknown question/criterion IDs.
- Exact quote grounding against the verbatim transcription.
- Mark bounds, criterion sums, missing answers, and partial rubric omissions.
- Truncated/malformed JSON and model retry behavior.
- Region coordinates, review flags, and compatibility with persisted grading details.
- Student and teacher views still receiving the canonical result shape.
- PDF-first input ordering remains unchanged.

Run paired evaluations on synthetic `TEST INSTITUTE` papers covering handwriting quality, diagrams, multi-page answers, omitted questions, extra attempts, and ambiguous evidence. Compare marks and evidence against the current path with reviewer-blinded results.

**Gate:** No material regression in grading accuracy, quote grounding, question coverage, region usability, or review detection; all existing deterministic invariants pass.

### Phase 4 — Controlled test-institute pilot

- Put the compact response path behind a backend feature flag or versioned strategy.
- Enable only for a Root Admin-selected synthetic exam at `TEST INSTITUTE`.
- Keep the current response path immediately available for rollback.
- Track tokens and cost per completed submission, all retry attempts, malformed/truncated responses, correction/review rates, and grading-quality deltas.
- Do not use production CATCH 25 submissions for comparison or canary traffic.

**Gate:** Demonstrable cost reduction after including retries and thinking tokens, with quality and operational metrics within the agreed limits.

### Phase 5 — Production readiness and rollout decision

- Review the pilot evidence, updated pricing calculations, student/teacher UX, and rollback procedure.
- Roll out only after a separate approval; this plan does not authorize production activation.
- Keep the feature switch reversible and preserve already-completed grading results.
- If Batch inference is pursued, apply the separate Vertex Batch plan in Section 5 below. Token compaction does not itself provide overnight scheduling or guarantee the no-daytime-evaluation invariant.

## 5. Vertex Batch pilot and Root Admin mode toggle

**Status:** Design only. No Batch job, exam duplicate, UI toggle, cloud bucket, or production change has been created as part of this plan.

### 5.1 Goal and hard constraints

Add a per-exam execution-mode selector for Root Admins:

- **Real-time (current pipeline):** preserve the existing queue worker and provider cascade unchanged.
- **Vertex Batch (paid, asynchronous):** send every grading request in that run to the Vertex AI Batch API using Gemini 3.8 Flash. Do not call the Gemini Developer API, API-key pool, synchronous Vertex generation, or another model/provider as a fallback.

Both modes must retain the current compact response contract and server-side adapter, approved rubric version, grading prompt/system instructions, PDF-first user-content order, evidence checks, marks validation, and canonical persisted result shape. The mode is frozen for each evaluation run. A retry or resume for a Vertex Batch run must remain Vertex Batch; switching providers mid-run is forbidden.

The existing production invariants remain rollout gates: Root Admin authorization, the 8 PM IST evaluation gate, no grading during the student exam/submission window, no same-day result publication, next-day/next-to-next-day target, TEST INSTITUTE-only synthetic tests, and an on-demand worker that is dormant when no jobs exist. A Root Admin UI control does not override these server-side controls.

### 5.2 Verified Vertex Batch behavior and open compatibility checks

Google's current [Gemini Batch inference guide](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/capabilities/batch-inference) documents:

- Gemini 3.8 Flash is a supported batch model. Batch inference is priced at a 50% discount to standard inference; cached-input discounts may stack for supported Gemini 3 models, but this test must assume **no cache savings** until cache-hit usage is actually recorded.
- JSONL input in Cloud Storage, with one request per line; multimodal request parts can reference GCS objects using `fileData.fileUri` and a MIME type. The [GCS submission guide](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/capabilities/batch-inference/new-job-from-cloud-storage) demonstrates multimodal `fileData`, documents output JSONL, and shows successful rows with `response`, failed rows with `status`, and an echoed `request`.
- The Vertex service agent needs read access to the input objects. Output is written to a GCS prefix and may be exported while a job runs. Do not assume one output file or output ordering.
- Jobs may queue for up to 72 hours; most complete within 24 hours **after processing starts**, not including queue time. Batch inference is not covered by the Vertex AI SLA. Jobs can be canceled; Google documents that remaining work is canceled and completed rows are returned/billable.
- Google documents resuming a failed, canceled, or expired job by creating a new job with the Cloud Storage input; incomplete requests are reprocessed and completed results are merged. Verify the exact input/output URI behavior in the chosen API/SDK before relying on resume in production.
- The guide recommends avoiding jobs with fewer than 1,000 requests because fixed overhead can dominate. A 25-paper experiment can test integration and grading behavior, but cannot establish production throughput or representative cost savings.

**Open compatibility gate:** The current official Batch example demonstrates `fileData` for image/video, but not explicitly `application/pdf`. Before creating the test exam or submitting a job, verify that Gemini 3.8 Flash Batch accepts each student PDF as a GCS `fileData` part with `mimeType: application/pdf` and preserves the existing request semantics. If unsupported, stop and revise the design; do not silently rasterize PDFs, use synchronous Vertex, or switch providers.

### 5.3 Proposed end-to-end architecture

1. **Select and freeze mode.** A Root Admin selects the mode on the exam before starting evaluation. The server verifies the exam is eligible, its window is closed, the approved rubric is present, and no active evaluation run exists. `evaluation_mode` on the exam defaults to `REALTIME`; the immutable evaluation-run record snapshots the selected mode and rubric/prompt versions.
2. **Create durable run and item records.** In one database transaction, create an evaluation run and one item per eligible submission, recording the submission ID, rubric version/hash, prompt/schema version, PDF identity/hash, attempt number, and stable private GCS object path. Enforce one active run per exam and one active item per submission/run.
3. **Stage files privately.** Copy each canonical PDF to a private, least-privilege GCS bucket in an approved region. Use a unique object path per submission so Vertex's echoed request can be correlated to its item even if two students have identical PDF bytes. Do not expose public objects or long-lived public/signed URLs. Record upload checksums and transfer/storage costs; do not alter the source files.
4. **Build immutable JSONL.** Serialize the same Gemini request content used by the real-time client: system instruction and generation settings unchanged; user content retains the student PDF first and the rubric-bearing prompt second; compact response MIME/schema and token limits are identical. Each JSONL line contains the Vertex Batch request and the PDF's GCS `fileData` URI. Validate line count, JSON/schema, PDF MIME, model name, request hashes, and total file size before submission.
5. **Submit one Vertex job.** Submit through the documented Vertex `batchPredictionJobs.create` API (or a single selected, pinned SDK wrapper) using `publishers/google/models/gemini-3.8-flash`, JSONL input, and a unique per-run output prefix. Persist the returned Vertex job resource name and request metadata. Handle a lost response/restart by reconciling the deterministic display name and job record before any resubmission; never blindly create a duplicate job.
6. **Monitor only active work.** Run a low-frequency, backoff-based monitor only while a provider job is active. Persist provider states, completion counts, timestamps, and errors. No periodic Supabase polling or worker/watchdog heartbeat while idle. The process must recover active jobs from durable database state after a VPS restart.
7. **Reconcile every output row.** After provider progress/final state, list all output objects under the run's output prefix and parse JSONL records. Correlate by the echoed `request`/unique GCS URI, not output line order. Verify exactly one item match, request/PDF/rubric hashes, provider/model, response status, and compact schema. Parse successful content using the existing adapter and `GradingService` validation/persistence path. Record per-item errors explicitly; never turn missing, malformed, duplicate, or unmatched rows into successful grades.
8. **Commit idempotently.** Persist a submission result at most once for the current evaluation attempt. Use database uniqueness/transactional guards and an output checksum so a monitor restart or duplicate output listing cannot double-write marks or usage events. Do not overwrite teacher edits or a later evaluation attempt.
9. **Complete, cancel, or resume.** Mark the run terminal only after provider terminal state and output reconciliation. A Root Admin cancellation requests provider cancellation, then waits for provider confirmation and reconciles all completed rows before updating local final state. A retry/resume creates a new Vertex Batch job for only provider/application-failed or still-incomplete items, while retaining already completed grades and audit linkage; never route incomplete work through real-time grading.
10. **Publish separately.** Batch completion must not publish grades or notify students automatically. Preserve the existing review/publication workflow and the next-day/next-to-next-day commitment.

### 5.4 Data model, audit, IAM, and cost attribution

The implementation should add durable records/migrations rather than encode remote job state only in process memory:

- **Exam setting:** `evaluation_mode` enum/string with a backwards-compatible `REALTIME` default.
- **Evaluation run:** exam, immutable mode, initiating Root Admin, start/terminal times, approved rubric and prompt/schema versions, schedule/cutoff, aggregate counts, and run status.
- **Provider batch job:** evaluation run, provider fixed to `VERTEX_BATCH`, model fixed to Gemini 3.8 Flash, Vertex project/location/resource name, input/output GCS URIs, job status, submit/cancel/resume linkage, timestamps, provider completion statistics, and reconciliation status.
- **Batch item:** submission ID, unique request key/object URI, attempt and status, PDF/rubric/prompt hashes, output reference, response/error, per-item usage, and result-commit marker. Use database uniqueness constraints for remote job identity and item/attempt identity.
- **Audit events:** mode changes, run start, provider job creation, cancellation, resume/retry, reconciliation failure, and grade publication, with the Root Admin actor and timestamp.

Use a private bucket with public access prevention and narrowly scoped IAM. Grant the Vertex AI service agent only the required input read and output write access; the backend service account gets only the permissions required to upload, submit/get/cancel jobs, and read outputs. Keep buckets and the Vertex job in a compatible approved region; confirm residency, DPA, retention, and backup requirements before staging student work. GCS soft-delete/retention can preserve deleted objects and incur cost, so set and document the bucket lifecycle/retention deliberately rather than assuming delete means immediate erasure.

Track per-item provider/model, job and attempt IDs, input/output/thinking/cached tokens where returned, provider completion/error state, and pricing version. Distinguish token estimates from billed cost. Reconcile actual Vertex charges, GCS storage/operations, and source-storage egress against Cloud Billing before making a savings claim. Do not apply API-key-pool rate assumptions to Vertex Batch.

### 5.5 Overnight cutoff and failure containment

Vertex Batch is remote work and cannot be made safe merely by stopping a local worker. The scheduler must enforce the operating window server-side:

- Permit new primary Batch runs only after the configured 8 PM IST gate and only for eligible closed exams.
- Set a configurable provider-cancel cutoff before the next student exam/submission period begins. At cutoff, request cancellation for any queued/running provider job, then fetch the terminal provider state and reconcile completed outputs. Keep the local run in `CANCEL_PENDING` until Vertex confirms termination.
- If cancellation cannot be confirmed by the daytime boundary, alert Root Admin and fail the production-readiness gate; do not claim the no-daytime-evaluation invariant is satisfied. Verify with a controlled TEST INSTITUTE job that cancellation prevents remaining inferences and returns completed rows before enabling production use.
- Leave incomplete submissions queued for a later permitted Batch window. Google documents resuming incomplete work; validate resume semantics, idempotency, billing, and output merging during the pilot. Do not use a real-time fallback to meet a deadline.
- The provider may queue for up to 72 hours and has no SLA. Therefore the next-day/next-to-next-day target is not guaranteed by the provider contract. Production use requires measured queue/processing times and an agreed operational response when the target is at risk; the UI and client communications must not promise a hard Vertex turnaround.

### 5.6 Root Admin UI and API behavior

- Add a per-exam segmented selector in the existing exam evaluation action area (`ExamActionHeader`/exam page): **Real-time (current pipeline)** and **Vertex Batch (paid, async)**. Display the currently saved mode; do not use a browser-only toggle.
- Persist changes through an authenticated Root Admin endpoint. The evaluation-start endpoint reads the persisted mode and independently validates authorization, eligibility, time gate, and active-run state. The browser cannot select a provider by manipulating the start request.
- Default existing exams to Real-time. Allow mode changes only before a run starts. Freeze the mode once a run is created; changing it requires the current run to become terminal and an explicit new attempt, with audit history.
- Before starting Vertex Batch, show a confirmation that this submits paid work to Vertex, stages student PDFs in GCS, has variable queue/processing time (up to 72 hours queued and typically up to 24 hours once running), is not SLA-backed, may be canceled at cutoff, and does not publish results automatically.
- Return a durable run/job ID from start. Show provider state, run state, completed/failed/remaining counts, last update, and cancellation/reconciliation status. Provide Root Admin cancel/resume actions only where server-side state allows them; display actionable errors if GCS/IAM/provider submission or output validation fails.
- Disable duplicate starts and mode changes during active runs. Keep Real-time behavior and its existing UX unchanged. Never expose the mode control, batch identifiers, or student result changes to non-admin users.

Suggested API shape (final routes should follow the repository's existing conventions): authenticated `PATCH` for mode selection; existing `POST /api/exams/{id}/start-evaluation` branches on persisted mode; a status read endpoint returns durable run/job state; and a Root Admin cancel action requests provider cancellation. Validate every state transition on the backend, return conflict responses for duplicate/illegal transitions, and retain the current real-time response behavior for callers using the default mode.

### 5.7 TEST INSTITUTE experiment

After the compatibility, GCS/IAM, cancellation, and time-window design gates are resolved:

1. Duplicate the local TEST INSTITUTE baseline exam **3.8 Flash** (`exam_a95858a5af10`) as **3.8 Flash Batch**. Preserve all 25 student-to-PDF mappings, the question paper, answer key, approved rubric/version, and closed exam window. Start with fresh `UPLOADED` submissions and copy no answers, scores, queue rows, API usage, evaluation jobs, overrides, or benchmark results. Do not access or modify production CATCH 25 data.
2. Validate the 25-row JSONL and all 25 staged PDF URIs locally without making synchronous model calls. Submit the full cohort as one Vertex Batch job, not 25 independent jobs. This run tests the Batch path; the existing real-time mode remains available for separate comparisons.
3. Confirm exact model/provider from the Vertex job and response metadata; verify every result maps to the original intended student/PDF, rubric, and question. Reconcile all 25 items, including failures, and confirm zero accidental API-key, Developer API, or synchronous Vertex calls.
4. Keep publication and notifications disabled during the experiment. Inspect completed results in the local isolated database only. Capture official marks and a predeclared comparison method before claiming accuracy; the existing local database has no official-mark benchmark records, so agreement with the 3.8 run alone is not ground-truth accuracy.
5. Record time to queue/start/completion, cancellation behavior at the configured cutoff, resume behavior if any rows are incomplete, all token/usage metadata, Cloud Billing cost, GCS transfer/storage/cleanup, application failures, and per-question paired quality differences. A 25-request job is a correctness/compatibility pilot, not a representative cost or throughput benchmark.

### 5.8 Required implementation and rollout gates

Do not implement/enable the mode until these are resolved:

- PDF `fileData` compatibility and exact Vertex request/response schema validated for Gemini 3.8 Flash.
- Correct Vertex IAM roles, region/data-residency decision, private GCS lifecycle, and total staging/egress cost understood.
- Output correlation by echoed request URI, exactly-once persistence, worker restart recovery, duplicate submission protection, and error/resume handling covered by tests.
- Provider cancellation and terminal-state confirmation demonstrated before the next daytime window; otherwise Vertex Batch is not production-compatible with the operating invariant.
- Tests cover default Real-time compatibility, Root Admin authorization, mode immutability, server-side time gate, no provider fallback, JSONL order/schema, request mapping, partial success, malformed output, duplicates, cancel/resume, billing telemetry, and dormant-idle behavior.
- TEST INSTITUTE pilot reconciles every submitted item and has no unaccounted grading/API calls. Ground-truth quality claims require official marks, not only agreement with the 3.8 model.
- Production rollout receives separate approval. This plan is not authorization to create a cloud bucket, submit paid production work, or change production behavior.

## 6. Acceptance criteria

- Token counts and cost are attributable to provider, model, attempt, and distinct completed submission.
- Native PDF remains the default unless measured alternatives pass the Phase 1 gate.
- PDF-first order and existing grading-system instructions are unchanged.
- Compact output maps to the existing result contract without losing evidence validation, marks, regions, or review behavior.
- No production institute data is used for testing.
- No secondary revaluation behavior changes.
- Any production rollout remains disabled until separately approved, compatible with the strict overnight evaluation window, and meets the Vertex Batch gates in Section 5 if that mode is enabled.

## 7. Primary code and test locations

- `backend/app/gemini/client.py` — PDF request construction, output schema, usage telemetry.
- `backend/app/gemini/prompts.py` — grading prompt and output instructions.
- `backend/app/schemas.py` — canonical response schema.
- `backend/app/services/grading_service.py` — evidence/marks invariants and persistence mapping.
- `backend/app/services/pdf_service.py` — PDF canonicalization, viewer rendering, and answer-region crops.
- `backend/tests/test_gemini_resilience.py`, `backend/tests/test_schemas.py`, `backend/tests/test_pdf_service.py` — likely focused test homes; confirm before adding cases.
- `backend/app/routers/exams.py` and the exam models/migrations — Root Admin mode persistence, evaluation dispatch, and durable run/job state.
- `backend/app/worker/queue_worker.py` — preserve current Real-time path and idle dormancy; Batch monitoring must be active-job-only and restart-safe.
- `frontend/src/components/exams/ExamActionHeader.tsx`, `frontend/src/app/exams/[id]/page.tsx`, `frontend/src/lib/api.ts` — per-exam mode selector, confirmation, and run status/cancel controls.

## 8. References

- [Gemini document processing and PDF token accounting](https://ai.google.dev/gemini-api/docs/document-processing)
- [Gemini structured output](https://ai.google.dev/gemini-api/docs/structured-output)
- [Gemini Developer API pricing](https://ai.google.dev/gemini-api/docs/pricing)
- [Vertex Gemini Batch inference: supported models, pricing, queue/processing limits, cancellation](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/capabilities/batch-inference)
- [Vertex Gemini Batch from Cloud Storage: JSONL submission, monitoring, output and resume](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/capabilities/batch-inference/new-job-from-cloud-storage)
- [Vertex Gemini Enterprise Agent Platform pricing](https://cloud.google.com/gemini-enterprise-agent-platform/generative-ai/pricing)
- [Batch grading and cost-reduction plan](BATCH_GRADING_AND_COST_REDUCTION_PLAN.md)
