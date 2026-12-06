# PaperGrade AI — Multi-Role Analytics & Cached AI Overview Architecture Plan

> **Version:** 1.0.0 | **Target Platform:** PaperGrade AI v2.6.0-PROD (GigaNodes EPYC VPS: 1.0 vCPU, 2 GB RAM, FastAPI + SQLAlchemy 2.0 + Supabase PostgreSQL 15 + Next.js 14 App Router)
> **Scope:** Unified 3-layer analytics system serving **4 roles** (`STUDENT`, `PARENT`, `BRANCH_MANAGER`, `INSTITUTE_DIRECTOR`) with **₹0 deterministic SQL analytics**, **hash-cached AI Overview briefings**, and **zero-duplication integration with the Multi-Role RAG Assistant**.

---

## 0. Mandatory Operational Invariants & Safety Boundaries

Every implementing agent **MUST** enforce these permanent directives:

1. **Production Tenant Safety (Invariant 4):** `CATCH 25 Institute` (`inst_e1eeda3473c3`, `br_c25_acbdd4d8`) is **100% read-only** for inspection. All synthetic tests, snapshot rebuilds, AI summary tests, and load tests **MUST** target `TEST INSTITUTE` (`inst_test_institute`, `br_test_bvi`, `usr_test_bvi_001`) exclusively.
2. **Permanent-Table Independence (15-Day TTL Safe):** All analytics read strictly from permanent relational tables (`exams`, `submissions`, `answers`, `criterion_scores`, `exam_criterion_skills`, `revaluation_requests`, `audit_logs`, `parent_students`). Analytics **never** break after the 15-day PDF & `answer_regions` purge.
3. **Zero-Cost Layer 1:** Every chart, KPI, distribution, psychometric metric, and at-risk flag is computed deterministically in SQL/Python (**₹0 LLM cost**).
4. **Single Source of Truth:** Layer 1 (Dashboard Charts), Layer 2 (Cached AI Overview Cards), and Layer 3 (RAG Chatbot) all consume the exact same precomputed snapshots and `analytics_service.py` outputs so numbers never disagree across the platform.
5. **VPS Resource Discipline (1 vCPU / 2 GB RAM):** Heavy exam-level aggregations are precomputed **once** at `POST /api/exams/{id}/publish` (and invalidated on override/revaluation) into `exam_analytics_snapshots`. Live dashboard loads execute fast indexed reads ($< 10\text{ ms}$).
6. **Strict RBAC & Privacy:**
   - `STUDENT`: Own published data only. **No** class ranks, **no** batch averages, **no** peer data.
   - `PARENT`: Linked child(ren) via active `parent_students` only. Anonymized batch average shown **only** when batch sample size $n \ge 10$; **no** ranks or peer names.
   - `BRANCH_MANAGER`: Strictly scoped to `user.branch_id`. **Never** exposes official answer keys or locked rubric expected answers.
   - `INSTITUTE_DIRECTOR`: Full Branch Manager dashboards (via Branch Switcher) **plus** Institute-Wide Executive Rollups across all branches under `user.institute_id`.

---

## 1. The 3-Layer Analytics Architecture

```mermaid
flowchart TB
    DB[(Permanent PostgreSQL Tables\nexams, submissions, answers,\ncriterion_scores, exam_criterion_skills,\nrevaluation_requests, audit_logs)]

    subgraph L1["Layer 1: Deterministic SQL Engine (₹0 Cost)"]
        Snap["exam_analytics_snapshots\n(Precomputed on Publish / Invalidate on Override)"]
        Svc["analytics_service.py\n(Student, Parent, Branch, Executive Rollups)"]
    end

    subgraph L2["Layer 2: Cached AI Overview Cards (Separate from RAG)"]
        Cache["analytics_ai_summaries\n(Keyed by scope + exam + lang + data_hash)"]
        Gen["One-Shot Summary Generator\n(Qwen 3.7 Flash / Gemini 3.5 Flash-Lite)"]
    end

    subgraph L3["Layer 3: Multi-Role RAG Chatbot"]
        RAG["ChatOrchestrator & Role Adapters\n(Reads Layer 1 Snapshots for Specific Q&A)"]
    end

    DB --> Snap
    DB --> Svc
    Snap --> Svc
    Svc -->|"JSON Payload + SHA-256 data_hash"| Cache
    Cache -.->|"Cache Miss / Hash Changed"| Gen
    Gen --> Cache
    Svc --> RAG
```

---

## 2. Database Schema & Alembic Migration (`analytics_0001`)

Ship as a reversible Alembic migration in `backend/alembic/versions/` compatible with PostgreSQL 15 and SQLite.

### 2.1 Optional Exam Metadata Extension
- **`exams` table:** Add `chapter_tags TEXT NULL` (JSON array of strings, e.g. `["Rotational Motion", "Gravitation"]`). Enables optional Chapter-Wise Mastery Heatmaps without modifying grading logic.

### 2.2 New Table: `exam_analytics_snapshots`
Stores precomputed, immutable-until-invalidated exam & batch statistics so Director rollups and Parent benchmarks never run heavy live aggregations.

| Column | Type | Constraints | Purpose |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` | `PK` (`eas_...`) | Snapshot identifier |
| `exam_id` | `TEXT` | `FK -> exams.id (CASCADE)`, `NOT NULL` | Target published exam |
| `institute_id` | `TEXT` | `FK -> institutes.id (CASCADE)`, `NOT NULL` | Tenant isolation |
| `branch_id` | `TEXT` | `FK -> branches.id (CASCADE)`, `NOT NULL` | Branch scope |
| `batch_id` | `TEXT` | `FK -> batches.id (SET NULL)`, `NULL` | `NULL` = exam-wide; non-null = per-batch slice |
| `enrolled_count` | `INTEGER` | `NOT NULL` | Total students in scope |
| `submitted_count` | `INTEGER` | `NOT NULL` | Valid `SUBMITTED` + `GRADED_OK` count ($n$) |
| `mean_pct` | `REAL` | `NOT NULL` | Mean percentage |
| `median_pct` | `REAL` | `NOT NULL` | Median percentage |
| `std_dev_pct` | `REAL` | `NOT NULL` | Standard deviation |
| `pass_pct` | `REAL` | `NOT NULL` | % scoring $\ge 40\%$ (configurable) |
| `score_bands_json` | `TEXT` | `NOT NULL` | JSON histogram: `{"lt40": 4, "40_60": 12, "60_80": 18, "80_plus": 7}` |
| `question_stats_json` | `TEXT` | `NOT NULL` | Per-question Difficulty $p$, Discrimination $D$, Skip Rate |
| `criterion_stats_json` | `TEXT` | `NOT NULL` | Per-criterion failure rate & skill mastery % |
| `integrity_stats_json` | `TEXT` | `NOT NULL` | `needs_review` count, override count, revaluation count/uphold rate |
| `data_hash` | `TEXT` | `NOT NULL` | SHA-256 of underlying submission scores + override timestamps |
| `computed_at` | `TEXT` | `NOT NULL` | ISO 8601 UTC timestamp |

- **Unique Constraint:** `uq_exam_snapshot_scope` on `(exam_id, batch_id)` (using partial index or sentinel `'ALL'` for exam-wide).
- **Index:** `idx_eas_inst_branch` on `(institute_id, branch_id, computed_at)`.

### 2.3 New Table: `analytics_ai_summaries`
Stores Layer 2 cached AI Overview briefings. **Never** regenerates if `data_hash` is unchanged.

| Column | Type | Constraints | Purpose |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` | `PK` (`ais_...`) | Summary identifier |
| `institute_id` | `TEXT` | `FK -> institutes.id (CASCADE)`, `NOT NULL` | Tenant isolation |
| `scope_type` | `TEXT` | `NOT NULL` | `STUDENT_EXAM`, `PARENT_EXAM`, `BATCH_EXAM`, `BRANCH_WEEKLY`, `INSTITUTE_WEEKLY` |
| `scope_id` | `TEXT` | `NOT NULL` | `student_id`, `batch_id`, `branch_id`, or `institute_id` |
| `exam_id` | `TEXT` | `FK -> exams.id (CASCADE)`, `NULL` | Specific exam (or `NULL` for weekly rollups) |
| `lang` | `TEXT` | `NOT NULL DEFAULT 'en'` | `en`, `hi`, or `mr` |
| `data_hash` | `TEXT` | `NOT NULL` | Matches Layer 1 payload SHA-256; triggers regen only on change |
| `summary_json` | `TEXT` | `NOT NULL` | Structured JSON: `{ headline, status_badge, bullets: [...], action_items: [...] }` |
| `model_name` | `TEXT` | `NOT NULL` | e.g. `qwen-3.7-flash` or `gemini-3.5-flash-lite` |
| `generated_at` | `TEXT` | `NOT NULL` | ISO 8601 UTC timestamp |

- **Unique Constraint:** `uq_ai_summary_key` on `(scope_type, scope_id, exam_id, lang)`.

### 2.4 Snapshot Invalidation Hooks
Trigger `analytics_service.invalidate_exam_snapshot(db, exam_id)` (marks snapshot stale or recomputes in background thread) on:
1. `POST /api/exams/{id}/publish` (initial generation)
2. `POST /api/grading/answers/{sub_id}/{ans_id}/edit` (manual teacher override)
3. `POST /api/revaluation/{request_id}/resolve` (revaluation resolution)

---

## 3. Exact Mathematical & Psychometric Formulas (Layer 1)

All calculations run in `backend/app/services/analytics_service.py` using permanent SQL data.

1. **Question Difficulty Index ($p_q$):**
   $$p_q = \frac{\sum_{i=1}^{n} \text{awarded}_{i,q}}{n \times \text{max\_marks}_q}$$
   - Interpretation: $p_q < 0.35$ = Hard / Class-wide misconception; $0.35 \le p_q \le 0.80$ = Optimal; $p_q > 0.80$ = Easy.

2. **Question Discrimination Index ($D_q$, Gradescope / Kelley 27% Method):**
   Sort all $n$ graded submissions for the exam by total exam score descending. Let $U$ be the top $27\%$ ($k = \max(1, \lfloor 0.27 n \rfloor)$) and $L$ be the bottom $27\%$. Only compute when $n \ge 10$:
   $$D_q = \frac{\bar{s}_{U,q} - \bar{s}_{L,q}}{\text{max\_marks}_q}$$
   - Interpretation: $D_q \ge 0.30$ = Good discrimination; $D_q < 0.15$ = **Flag as Ambiguous / Flawed Question** (toppers and struggling students performed similarly).

3. **Rubric Criterion Failure Rate ($F_c$):**
   $$F_c = \frac{\text{count}(\text{awarded}_c < 0.5 \times \text{max\_marks}_c)}{n} \times 100\%$$
   - Flags exact rubric steps where $> 50\%$ of the batch lost marks.

4. **Student Attempt Rate, Accuracy & Best-of-N Waste:**
   - **Attempt Rate:** $\frac{\text{max\_marks of attempted non-extra questions}}{\text{exam total\_marks}} \times 100\%$
   - **Accuracy:** $\frac{\text{total\_awarded\_marks}}{\text{max\_marks of attempted non-extra questions}} \times 100\%$
   - **Best-of-N Waste:** Count of `is_extra_attempt = 1` answers where the student simultaneously left mandatory questions unattempted (`is_missing = 1`).

5. **3-Exam Trajectory Slope & Traffic-Light Status:**
   Given the student's last 3 published exams $(p_1, p_2, p_3)$:
   $$\Delta = p_3 - p_1$$
   - **Improving (Green):** $\Delta \ge +5\%$ and missed tests $= 0$.
   - **Needs Attention (Red):** $\Delta \le -5\%$, OR $p_3 < 40\%$, OR missed tests $\ge 1$ in last 30 days.
   - **Steady (Amber/Blue):** Otherwise.

6. **Lost-Marks Autopsy Buckets (Student & Parent):**
   Partition all lost marks ($\text{max} - \text{awarded}$) across non-extra answers into 4 mutually exclusive buckets:
   - **Unattempted / Time Pressure:** `answers.is_missing = 1`
   - **Concept Gaps:** `skill_tag IN ('FORMULA_RECALL', 'CONCEPT_EXPLANATION', 'TERMINOLOGY', 'ASSUMPTIONS_GIVEN_DATA')`
   - **Execution / Calculation Slips:** `skill_tag IN ('SUBSTITUTION_CALC', 'ALGEBRAIC_STEPS', 'UNIT_HANDLING', 'FINAL_ANSWER', 'MCQ_SELECTION')`
   - **Presentation / Diagrams:** `skill_tag IN ('DIAGRAM_LABELING', 'STRUCTURE_PRESENTATION', 'OTHER')`

7. **At-Risk Student Radar (Branch Manager & Director):**
   Flag any enrolled student meeting **any** of:
   - Consecutive drop: $p_{t} - p_{t-1} < -10\%$ AND $p_{t-1} - p_{t-2} < -10\%$
   - Chronic absenteeism: $\ge 2$ missed published exams in the last 30 days
   - Low baseline: rolling 3-exam average $< 40\%$

8. **Longitudinal Value-Add (Director Cohort Improvement Index):**
   For a batch or branch over a term (minimum 3 exams):
   $$\text{Value-Add} = \bar{p}_{\text{last 2 exams}} - \bar{p}_{\text{first 2 exams}}$$

---

## 4. Role-Scoped API Contract (`/api/analytics/...`)

Mount in `backend/app/routers/analytics.py` alongside existing Root Admin telemetry routes.

| Method | Endpoint | Allowed Roles | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/analytics/student` | `STUDENT` | Score trajectory, consistency score, 4-bucket Lost-Marks Autopsy, Attempt vs. Accuracy, Best-of-N waste, Skill Mastery Radar, Top 3 Marks Recovery Opportunities. |
| `GET` | `/api/analytics/parent` | `PARENT` | Query param `?student_id=...` (verified via `parent_students`). Traffic-light pulse, child vs. anonymized batch average ($n \ge 10$ only), missed-test tracker, plain-language 3-bar root cause, 15-day PDF expiry watch. |
| `GET` | `/api/analytics/branch` | `BRANCH_MANAGER`, `INSTITUTE_DIRECTOR`, `ROOT_ADMIN` | Query params `?branch_id=...&batch_id=...&subject=...`. Batch health & score-band histogram, At-Risk Student Radar (with `parent_registered` flag), Operational & Grading Integrity KPIs, Parent Portal adoption %. |
| `GET` | `/api/analytics/exam/{exam_id}/item-analysis` | `BRANCH_MANAGER`, `INSTITUTE_DIRECTOR`, `ROOT_ADMIN` | Gradescope-style per-question Difficulty ($p_q$), Discrimination ($D_q$), High-Skip list, and Rubric Criterion Failure Heatmap (read directly from `exam_analytics_snapshots`). |
| `GET` | `/api/analytics/executive` | `INSTITUTE_DIRECTOR`, `ROOT_ADMIN` | **All-Branches Executive Rollup:** Cross-branch performance matrix, Institute-wide vs. Branch-isolated skill gap comparison, Longitudinal Value-Add (Cohort Improvement Index), Branch SLA & test cadence compliance. |
| `GET` | `/api/analytics/ai-overview` | All 4 Roles | Query params `?scope_type=...&scope_id=...&exam_id=...&lang=en`. Checks `analytics_ai_summaries` by `data_hash`. Returns cached JSON immediately (**₹0**); on miss, generates once via `ChatLLMClient` (Qwen 3.7 Flash / Gemini 3.5 Flash-Lite), validates numeric grounding, stores, and returns. |

---

## 5. Layer 2 AI Overview Generation Rules

- **Strict Grounding:** The prompt receives only the Layer 1 JSON snapshot (no PII for students/parents). Output is validated against the same numeric grounding whitelist as the RAG chatbot.
- **Multilingual Parent Caching:** Parents can toggle `English / हिन्दी / मराठी` on their AI Overview card. Each language is cached independently in `analytics_ai_summaries` so subsequent views cost ₹0.
- **Telemetry Isolation:** All Layer 2 calls log to `api_usage_events` with `request_purpose = 'ANALYTICS_OVERVIEW'` and `exam_id = NULL`, `batch_id = NULL`, `submission_id = NULL`.
- **Graceful Degradation:** If `PersistentQueueWorker` is active (`ACTIVE`/`DRAINING`) or LLM keys are cooling, `/api/analytics/ai-overview` returns any existing cached summary (even if slightly stale) or a deterministic template summary—never an error.

---

## 6. Layer 3 Integration with the Multi-Role RAG Chatbot

Update `backend/app/chat/context/` adapters to consume `analytics_service.py` directly:
- **`student_adapter.py`:** Injects Lost-Marks Autopsy buckets and Top 3 Marks Recovery Opportunities into `<student_context>`.
- **`parent_adapter.py`:** Injects Traffic-Light Pulse, Missed-Test count, and Anonymized Batch Average (when $n \ge 10$) into `<parent_context>`.
- **`staff_adapter.py` (`BRANCH_MANAGER` & `INSTITUTE_DIRECTOR`):** Reads `exam_analytics_snapshots`, At-Risk Student Radar, and Executive Cross-Branch Matrix—enabling instant natural-language queries like *"Which branch dropped in Physics this month?"* or *"Which questions in Midterm Physics had poor discrimination?"* in under 50 ms of SQL time.

---

## 7. Frontend Surfaces (Next.js 14 App Router)

Follow the Notion-grade Warm Paper (`#f6f5f4`) / Obsidian Paper (`#191919`) design system with dynamically imported lightweight charting (`recharts` or SVG micro-charts).

1. **`/student/analytics`:** Layer 2 AI Action Plan card at top $\to$ Trajectory chart $\to$ 4-bucket Lost-Marks Autopsy $\to$ Attempt vs. Accuracy & Best-of-N Waste $\to$ Skill Mastery Radar $\to$ *"Ask Assistant about this"* deep-link button.
2. **`/parent/portal` (Analytics Tab):** Traffic-Light Pulse + Multilingual Cached AI Briefing (`EN / हिं / मरा`) $\to$ Child vs. Batch Average chart $\to$ Missed-Test Tracker $\to$ Plain-Language Root-Cause bars $\to$ 15-Day PDF Watch.
3. **`/analytics` (Branch Manager & Director Shared Workspace):**
   - **Branch View (Default for Manager; Switchable for Director):** Cached Batch Debrief card $\to$ Score-Band Histogram $\to$ At-Risk Student Radar (with 1-click *"Generate PTM Brief"* RAG shortcut) $\to$ Exam Item Analysis (Difficulty $p$, Discrimination $D$, Criterion Failure Heatmap) $\to$ Integrity & Parent Adoption KPIs.
   - **Executive View (Director-Only Tab — `"All Branches"`):** Cached Weekly Executive Briefing $\to$ Cross-Branch Performance Matrix $\to$ Institute vs. Branch Skill Gap comparison $\to$ Cohort Value-Add Index $\to$ Branch SLA Compliance table.

---

## 8. Double-Verification Checklist (Execute on `TEST INSTITUTE` Only)

- [ ] **Alembic Cleanliness:** `alembic upgrade head` and `alembic downgrade -1` succeed on both SQLite and PostgreSQL 15.
- [ ] **Snapshot Accuracy:** Publish a test exam in `inst_test_institute`; verify `exam_analytics_snapshots` populates automatically and recomputes when a manual override or revaluation resolution occurs.
- [ ] **Psychometric Bounds:** Verify $p_q \in [0, 1]$, $D_q \in [-1, 1]$, and that $D_q$ + Parent Batch Average are suppressed when $n < 10$.
- [ ] **AI Overview Caching:** Call `GET /api/analytics/ai-overview` twice; verify the second call hits `analytics_ai_summaries` with 0 LLM tokens consumed and `< 15 ms` latency.
- [ ] **RBAC Isolation (BOLA):**
  - `STUDENT` receives `403` on `/api/analytics/parent`, `/api/analytics/branch`, `/api/analytics/executive`.
  - `PARENT` receives `403` on unlinked `student_id` and on `/api/analytics/branch` or `/api/analytics/executive`.
  - `BRANCH_MANAGER` receives `403` on `/api/analytics/executive` and on another branch's `branch_id`.
  - `INSTITUTE_DIRECTOR` sees only branches belonging to `user.institute_id`.
- [ ] **Production Safety:** Zero writes or test runs against `CATCH 25` (`inst_e1eeda3473c3`).