# Primary Grading: Batch Inference and Cost Plan

**Status:** Planning only; no implementation or production changes made  
**Scope:** Primary exam answer-sheet grading with Gemini 3.8 Flash  
**Out of scope:** Secondary student revaluation grading, which remains real-time for teacher assistance

## 1. Goal

Move primary grading from one synchronous Gemini call per submission to a durable, provider-managed batch workflow. Preserve grading quality and existing result invariants while reducing paid inference cost and reducing exposure to transient 503s.

The design must preserve these existing operational and grading requirements:

- Keep the student PDF before the rubric in each grading request. This is an intentional grading-quality control; do not reorder the prompt for caching.
- Do not run primary evaluation during the daytime exam/submission window.
- Do not publish results on the same calendar day as the exam. Target next-day publication, with a maximum 48-hour commitment.
- Keep the secondary revaluation grader synchronous and outside the batch pipeline.
- Do not use the production CATCH 25 institute for synthetic tests, canaries, or load tests. Use `TEST INSTITUTE` only.
- An idle worker must not poll Supabase. Scheduling and job completion checks must be event-driven or active-job-only, then return to dormancy.

## 2. Current implementation and production evidence

The current primary grading path:

1. `PersistentQueueWorker` claims an `EvaluationQueue` submission.
2. `GeminiGradingClient.grade_student_submission` reads the PDF bytes.
3. The request sends `contents` in this order: student PDF, then rubric-containing prompt. The system grading instructions are supplied separately as `system_instruction`.
4. The worker validates and saves the response for that submission.

The worker is on-demand today; it is not an 8 PM scheduled batch pipeline. The current Gemini client also has no Batch API submission, status reconciliation, or result-file processing path.

The telemetry snapshot inspected for the recent 25 successful grading results recorded:

- API-key pool successes: 16; input tokens 189,266; output tokens 141,021.
- Vertex successes: 9; input tokens 125,356; output tokens 86,459.
- Combined: 25 successful results; input tokens 314,622; output tokens 227,480.
- No cached input tokens were recorded for those successful calls.
- The same run had transient 503 failures on the API-key path, including submissions that later succeeded through the pool or Vertex.

These are request-level token counts, not a billing export or a job-duration measurement. Use Cloud Billing for production cost reconciliation.

## 3. Provider assessment and decision

### Vertex AI Batch

Vertex AI supports Gemini 3.8 Flash batch inference with JSONL input/output in Cloud Storage. Google documents a 50% discount from standard inference pricing and service-managed parallel processing/retries. This is the preferred production pilot because the existing backend already has a Vertex service-account client and it keeps production grading within the Google Cloud project.

Important limitations:

- Vertex Batch does **not** support explicit context caching.
- Implicit caching is automatic for supported models, and Google documents the Batch and cache discounts stacking for Gemini 3 models. This only helps when requests have a sufficiently large reusable prefix and actually hit the cache.
- Vertex Batch jobs can wait in queue for up to 72 hours; the typical processing target is not a hard end-to-end 24- or 48-hour SLA.
- Batch processing is provider-managed. It must not be assumed that a job submitted at 8 PM stops running before the next daytime exam window.

### Gemini Developer API Batch

Gemini 3.8 Flash is supported by the Gemini Developer API Batch endpoint. It offers 50% pricing, a 24-hour target turnaround, JSONL/File API input for large jobs, and explicit cached-content references in batch requests.

However:

- Batch API and context caching require the paid tier; free-tier API keys cannot be used to obtain this Batch workflow.
- Do not assume Batch and explicit-cache discounts stack. The Batch documentation says cache-hit requests are charged at context-cache rates.
- The free-tier terms state that submitted content can be used to improve Google's products. Do not send production student scripts through that tier.
- This is a separate provider route from Vertex; it should not be mixed into the production pilot without a privacy, billing, and provider-fallback decision.

### Explicit caching and PDF-first order

The existing PDF-first request order is a hard invariant, not an optimization detail. The shared grading system instruction is about 7,529 characters (roughly 1.9K tokens by a simple character estimate); verify its actual token count with Google's token-count API. The documented Vertex Gemini 3.8 implicit-cache minimum is 6,144 tokens, so the shared system instruction alone is unlikely to qualify.

The rubric is included after each unique student PDF. Moving it into reusable cached context risks changing the effective order to rubric-before-PDF, which has previously produced overly charitable grading. Caching each unique PDF separately would not amortize cache creation over multiple submissions. Do not cache the rubric or change request ordering unless a separately approved grading-quality experiment proves equivalent behavior.

**Decision for the first production design:** Batch the existing request as-is, preserving `[student PDF, rubric prompt]`. Do not make explicit rubric caching a prerequisite or claim its savings. If a later API-specific experiment finds a cacheable shared prefix that meets token minimums without changing prompt semantics, evaluate it separately.

## 4. Cost projection for 1,000 answer sheets

The calculation below uses the observed combined average across the 25 successful results, assumes all 1,000 requests are paid Gemini 3.8 Flash requests, and excludes caching, storage, taxes, and FX movement.

| Input | Calculation |
|---|---:|
| Average input tokens per sheet | 314,622 / 25 = 12,584.88 |
| Average output tokens per sheet | 227,480 / 25 = 9,099.20 |
| 1,000-sheet input total | 12.58488 million tokens |
| 1,000-sheet output total | 9.09920 million tokens |

Google's published Gemini 3.8 Flash standard rates become **$1.50 per million input tokens** and **$7.50 per million output tokens** on January 1, 2027. Output pricing includes reasoning tokens.

- Standard inference: `(12.58488 x $1.50) + (9.09920 x $7.50) = $87.12` per 1,000 sheets.
- Batch inference at 50% of standard: approximately **$43.56** per 1,000 sheets.
- At an illustrative ₹89.50/USD, these are about **₹7,797 standard** and **₹3,899 Batch**, or about ₹7.80 and ₹3.90 per sheet respectively.

Sensitivity using only the nine Vertex successes from the sample (a closer proxy if all future sheets follow the paid-Vertex token profile):

- Average per Vertex-success sheet: 13,928.44 input and 9,606.56 output tokens.
- 1,000 sheets at January standard rates: approximately **$92.94**.
- 1,000 sheets at 50% Batch rates: approximately **$46.47**.

These are rate-card estimates, not actual invoices. They do not include cache hits or storage, and should be replaced with actual Cloud Billing data after the pilot.

### Why the reported ~35 paise estimate needs reconciliation

`backend/app/gemini/pricing.py` currently assigns Flash rates of $0.075/M input and $0.300/M output without distinguishing Vertex from API-key calls or standard from Batch. Those rates do not match the published post-December Gemini 3.8 Flash standard rates above. The usage dashboard's `estimated_cost_usd` is therefore not a reliable estimate of Vertex billed cost or the post-January rate-card cost.

For comparison, applying the January rate card to the combined telemetry average gives roughly ₹7.80 per paid standard request and ₹3.90 per paid Batch request at the illustrative exchange rate—not 35 paise. Free-tier calls can have zero token charges, but they cannot be treated as a paid Vertex/Batch cost benchmark. Before setting a cost target, reconcile model, provider, rate period, cached tokens, reasoning tokens, and successful requests against billing exports.

## 5. Target end-to-end workflow

1. **Daytime intake:** Accept and persist student submissions as today. Root Admin may enqueue evaluation, but enqueueing must not start AI work before the permitted window.
2. **Scheduled start:** At the approved overnight start time, a systemd timer or equivalent one-shot scheduler triggers the batch orchestrator. It performs one bounded check and does not create an idle polling loop.
3. **Freeze request inputs:** For each eligible submission, capture submission ID, exam ID, approved rubric version/hash, prompt version, model, and canonical PDF object version. Do not let a later rubric edit silently alter an in-flight batch.
4. **Build requests:** Create one stable request key per submission. Serialize the exact existing request semantics: system instructions unchanged, and user contents ordered PDF first then rubric prompt. Preserve response schema, temperature, thinking budget, and output limits unless separately evaluated.
5. **Stage and submit:** Copy required PDFs to a restricted, short-retention GCS staging location; write JSONL referring to those objects; submit a Vertex Gemini 3.8 Flash Batch job. Avoid embedding PDFs inline in large manifests. Persist the provider job name, manifest URI, output URI, model, creation time, status, and request-key mapping before the worker goes dormant.
6. **Monitor active jobs only:** Use provider job status with bounded backoff while a job is active. Persist status changes and stop status checks when the provider job reaches a terminal state. Do not poll Supabase when there are no active jobs.
7. **Reconcile outputs:** Read every returned record by request key, parse it through `StudentGradingExtractionResult`, run existing grading invariants, and save exactly once under a submission lock/transaction. Treat missing, invalid, or failed rows as per-submission failures; do not replay the entire batch.
8. **Retry/fallback:** Retry only failed items, with a strict attempt and cost budget. Do not run a real-time fallback during a prohibited daytime window. If a batch remains queued or incomplete near the SLA deadline, use the approved fallback only after confirming cancellation/late-output behavior; duplicate late results must be ignored and must not overwrite a completed or manually changed result.
9. **Publish:** Keep results unpublished until the next calendar day and preserve the existing explicit publication controls. Report queued, submitted, running, partially complete, retrying, completed, and failed states to admins.
10. **Cleanup:** Remove temporary manifests and staged PDFs after the approved retention interval and terminal reconciliation. Keep audit metadata and cost telemetry, not duplicated student documents.

## 6. Required persistence and operational controls

Add a durable provider-batch record (new table or an equivalent schema with migration) that tracks:

- Internal batch ID, exam ID, provider, model, prompt version, rubric version/hash, and idempotency key.
- Provider job name, input/output object URIs, status, submitted/started/completed timestamps, deadline, and last error.
- Request-key-to-submission mapping and per-request terminal state.
- Attempt count, fallback state, token usage, cached-token count, estimated cost, and billing rate version.

Database invariants:

- At most one active grading job per submission + approved rubric version.
- A completed grading result is immutable to duplicate/late provider responses.
- Use a unique request key in each provider manifest and keep the provider output key through parsing.
- Do not hold database transactions open during file staging, remote batch submission, polling, or model processing.

Worker lifecycle:

- Startup recovery resumes active provider jobs only if allowed by the time gate.
- The daily trigger is a systemd timer, not a constantly polling thread.
- If an active provider job can continue after the next exam window opens, the strict no-daytime-evaluation invariant is not yet satisfied. Confirm provider cancellation and stop semantics before production use. If the provider cannot guarantee the required stop boundary, Batch is a no-go under the current operating rule unless that rule is explicitly changed.

## 7. Reliability, 503s, and service-level commitment

Batch inference may reduce client-side retry churn and smooth transient service availability issues, but it does not guarantee zero 503s. Track provider-level 503s and per-request terminal errors separately. Do not classify all 503s as exhausted key quota; keep 429/resource-exhausted, unavailable, deadline, invalid request, and schema errors distinct.

Vertex's documented queue window can exceed the 48-hour business commitment. Before rollout, define an operational deadline and a fallback path that:

- Does not start AI processing during the daytime window.
- Does not create duplicate billable work without an explicit decision.
- Reconciles cancellation and late results idempotently.
- Escalates an approaching SLA breach to an admin.

Do not advertise a 24-hour guarantee based only on the provider's typical processing target.

## 8. Implementation phases

### Phase 0 — Correct the baseline

- Add provider-aware pricing for Gemini API, Vertex, Batch, cached input, and rate effective dates.
- Distinguish estimated cost from actual billed cost in telemetry/UI.
- Confirm thinking-token capture and include it in cost calculations where billed.
- Reconcile a closed sample against Google Cloud Billing export.

**Gate:** Cost per request is explainable from provider/model/token counts and matches billing within documented rounding/FX differences.

### Phase 1 — Provider and time-bound feasibility

- Use `TEST INSTITUTE` only.
- Verify Vertex Batch input/output, PDF GCS URI handling, model availability, IAM permissions, cache behavior, cancellation semantics, and terminal statuses.
- Measure queue time separately from provider processing time.
- Prove whether a provider job can be prevented from running during the next daytime window.

**Gate:** No production rollout unless provider timing and cancellation behavior can satisfy the strict evaluation window.

### Phase 2 — Durable batch orchestration

- Add migration/model/service for provider jobs and per-request mapping.
- Add one-shot overnight trigger, active-job monitor, restart recovery, bounded retries, and dormant idle behavior.
- Keep the existing synchronous secondary revaluation path untouched.

### Phase 3 — Test correctness and grading quality

- Unit tests: PDF-first request order, request-key mapping, partial output, malformed JSON, provider failure, cancellation, deadline, duplicate response, restart recovery, and no daytime wake.
- Integration test with a small synthetic `TEST INSTITUTE` exam; never mutate production CATCH 25 data.
- Compare result quality against the existing synchronous path on synthetic/approved ground-truth material.

### Phase 4 — Controlled canary

- Enable for a single Root Admin-selected `TEST INSTITUTE` exam.
- Compare end-to-end job duration, queue time, per-sheet tokens, actual cost, 503 rate, retry count, and rubric/grade quality.
- Verify results do not publish on the exam day.
- Exercise cancellation and cutoff behavior before expanding.

### Phase 5 — Production rollout and rollback

- Enable one production exam at a time only after all gates pass.
- Keep the old result records unchanged; do not recalculate or rewrite existing grading.
- If batch submission/reconciliation fails, stop new batch submissions, retain job metadata, and use only the approved overnight fallback.
- Disable the scheduler/feature flag to roll back; do not delete in-flight records or staged data until provider jobs are terminal and reconciled.

## 9. Acceptance criteria

- The exact PDF-first prompt order is preserved for every provider request.
- Secondary revaluation grading remains real-time and unchanged.
- No grading runs during the daytime window, including after restart or when a provider job is delayed.
- No idle Supabase polling occurs when no work is active.
- All provider outputs map to the right submission; duplicate or late outputs cannot overwrite results.
- Every submitted item reaches a terminal state or triggers an admin-visible SLA alert.
- Actual Cloud Billing reconciliation confirms the Batch cost reduction; dashboard estimates no longer use the wrong provider rate.
- The 24–48-hour result commitment and no-same-day-publication policy are verified end to end.
- Tests and load tests use `TEST INSTITUTE` only.

## 10. References

- [Gemini API Batch](https://ai.google.dev/gemini-api/docs/batch-api)
- [Gemini Developer API pricing](https://ai.google.dev/gemini-api/docs/pricing)
- [Gemini 3.8 Flash model/pricing](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash)
- [Vertex AI Batch inference](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/capabilities/batch-inference)
- [Vertex AI context caching overview](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/context-cache/context-cache-overview)
- [Google Cloud Gemini pricing](https://cloud.google.com/gemini-enterprise-agent-platform/generative-ai/pricing)
