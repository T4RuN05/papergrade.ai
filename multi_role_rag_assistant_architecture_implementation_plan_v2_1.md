# PaperGrade AI — Multi-Role RAG Assistant: Architecture & Implementation Plan (v2.1)

> **Version:** 2.1.0 | **Target Platform:** PaperGrade AI v2.6.0-PROD (GigaNodes EPYC VPS: 1.0 vCPU, 2 GB RAM, FastAPI + SQLAlchemy 2.0 + Supabase PostgreSQL 15 + Cloudflare R2 + Next.js 14 App Router)
> **Scope:** Unified, ultra-lightweight RAG Assistant serving **4 roles** (`STUDENT`, `PARENT`, `BRANCH_MANAGER`, `INSTITUTE_DIRECTOR`) through one shared core engine, four strictly isolated Role Context Adapters, multilingual voice dictation, and **Server-Hydrated Declarative In-Chat Artifacts**.
> **Supersedes:** `PaperGrade AI - Student Assistant (RAG Chatbot) Architecture and Implementation.md` (v1.3) and v2.0.0.

---

## 0. Mandatory Agent Rules & Operational Invariants

Every work package (WP) and implementing agent **MUST** enforce these non-negotiable rules:

1. **Production Safety Boundary (Invariant 4):** `CATCH 25 Institute` (`inst_e1eeda3473c3`, `br_c25_acbdd4d8`) is **100% read-only** for inspection. Every synthetic test, seed, golden evaluation, load test, and baseline measurement **MUST** target `TEST INSTITUTE` (`inst_test_institute`, `br_test_bvi`, `usr_test_bvi_001`) exclusively.
2. **Zero Grading Impact:** Do **not** modify `GradingService`, rubric extraction prompts/schemas, `criterion_scores`, or `PersistentQueueWorker`. Skill tagging lives in the chat-owned `exam_criterion_skills` table.
3. **Zero Heavy Dependencies:** Strictly forbidden on backend: `torch`, `transformers`, `sentence-transformers`, `langchain`, `llama-index`, `faiss`, `chromadb`, `whisper`, `ffmpeg`, `matplotlib`, `pgvector` Python package, or any local ML/reranker model. Allowed backend additions: `psutil` (optional `numpy` for SQLite dev/test only). Allowed frontend additions: `react-markdown`, `remark-gfm`, `remark-math`, `rehype-katex`, `katex`, and `recharts` (all dynamically imported).
4. **Never Hold a DB Connection Across Network I/O:** Open a short SQLAlchemy 2.0 `Session`, load results into plain frozen dataclasses, close the `Session`, and only then call Gemini, Qwen, or Embeddings.
5. **No LLM-Written SQL or Executable Code:** All database queries are parameterized SQLAlchemy 2.0 `select()` statements in `backend/app/chat/context/`. The LLM **never** writes SQL, HTML, JavaScript, React, or Python code.
6. **Server-Side Identity & Tenancy Enforcement:** `user_id`, `role`, `institute_id`, `branch_id`, and authorized `student_id`s are resolved strictly server-side from the authenticated JWT and database. Never trust client-supplied IDs without server-side authorization checks.
7. **Strict Privacy Isolation:** Every role's chat history is private to `user_id`. No role (including `BRANCH_MANAGER`, `INSTITUTE_DIRECTOR`, or `PARENT`) can read another user's chat sessions or messages.
8. **Alembic Migrations Only:** All schema changes ship as reversible Alembic migrations in `backend/alembic/versions/` compatible with PostgreSQL 15 and SQLite.
9. **Feature-Flagged Rollout:** `CHAT_ENABLED` defaults to `0` until the WP-8 release gate passes.

---

## 1. Platform Alignment Delta (v1.3 $\to$ v2.1)

This plan retires all obsolete Render-free-tier assumptions from v1.3 and aligns with `README.md` (v2.6.0-PROD) and `ANALYTICS_ARCHITECTURE_PLAN.md`:

| Area | v1.3 (Obsolete) | v2.1 (Current Production Reality) |
| :--- | :--- | :--- |
| **Compute & RAM** | Render Free (512 MB RAM, 0.1 vCPU); Phase 2 split across workspaces | **GigaNodes EPYC VPS** (1.0 dedicated EPYC vCPU, **2,048 MB RAM**, ~178 MB idle RSS, single Uvicorn process under systemd behind Cloudflare). Worker split retired. |
| **RSS Guardrails** | 400 MB (`LIMITED`) / 460 MB (`DEGRADED`) | **1,100 MB (`LIMITED`) / 1,400 MB (`DEGRADED`)**, leaving >600 MB headroom for OS + PyMuPDF exports. |
| **Evaluation Schedule** | Overnight 8:00 PM IST gate | **On-Demand `PersistentQueueWorker`** (`DORMANT` by default; woken via `POST /api/exams/{id}/start-evaluation`). Mode controller checks live worker/queue state at any hour. |
| **API Prefix & Health** | `/api/v1/...`; custom `/health` | Canonical **`/api/...`** (legacy `/api/v1/...` rewritten automatically). Public `GET /api/status` is already monitored 24/7 by UptimeRobot. |
| **Database & Pool** | Unconfirmed Alembic; 15+25 pool, `pool_pre_ping=True` | **Alembic** auto-runs on deploy; Supabase PostgreSQL 15 via PgBouncer `:6543`; main LIFO `QueuePool` (20+20, `pool_pre_ping=False`, 900s recycle). Chat uses a dedicated bulkhead pool (`4+4`, `pool_pre_ping=False`). |
| **Storage** | Cloudinary / ephemeral local disk | **Cloudflare R2** primary (`STORAGE_BACKEND=r2`). Extracted KB text & vectors live in Postgres (`pgvector`); optional source KB files archived in R2. |
| **Gemini Key Pool** | 4 static keys | **100-key scanning failover ring** (`GEMINI_API_KEY`..`_100` / `GEMINI_API_KEYS`, active pool 5) + optional GCP service account + optional OpenAI-compatible provider (`qwen-3.7-flash`). |
| **Roles, Voice & UI** | `STUDENT` text-only | **4 Roles** (`STUDENT`, `PARENT`, `BRANCH_MANAGER`, `INSTITUTE_DIRECTOR`) + **multilingual voice dictation** + **Server-Hydrated Declarative Artifacts** (6 interactive components). |

---

## 2. Multi-Role Capability & Isolation Matrix

One shared RAG engine (`Orchestrator`, `ChatLLMClient`, `PgVectorStore`, `ModeController`, `RateLimiter`, `Guardrails`, `ArtifactBuilder`) serves all four roles via server-resolved **Role Context Adapters**.

| Role | Traffic Profile | Authorized SQL Scope | Core Use Cases | Hard Privacy & Safety Boundaries |
| :--- | :--- | :--- | :--- | :--- |
| **`STUDENT`** | **High** (post-publish bursts) | Own published exams (`is_published=1`), own answers/criteria/skills, branch/batch KB docs | *"Why did I lose marks in Q3?"*, recurring mistakes, answer framing, policy/syllabus Q&A | **No** class ranks or batch averages; **no** other students; **no** unpublished exams; **no** full model answers or revaluation promises |
| **`PARENT`** | **Low–Medium** (post-publish & pre-PTM) | Linked child(ren) via active `parent_students` rows; published exams, missed-test count, **anonymized batch average** (when batch $n \ge 10$), branch/batch KB docs | Plain-language summary, *"Why are marks dropping?"*, missed exams, weak chapters, 15-day PDF reminder, multilingual (EN/HI/MR/Hinglish) + **Voice Mic** | Strictly read-only; **no** ranks or other students' names; **no** unpublished exams; **cannot** read student's private chats |
| **`BRANCH_MANAGER`** | **Low** | Branch-scoped (`user.branch_id`): batch aggregates, `exam_analytics_snapshots`, skill mastery, pending reviews/revaluations, **AND individual student lookup by roll number (Option B)** | *"Which batch dropped in Physics?"*, *"Top weak skills in 12th CET-1"*, *"List pending revaluations"*, *"Summarize C25-BVI-012 before PTM"* | Strictly scoped to `user.branch_id`; **never** sees official answer keys or locked rubric expected answers; **cannot** read student/parent private chats |
| **`INSTITUTE_DIRECTOR`** | **Very Low** | Institute-scoped (`user.institute_id`, optional active `branch_id` filter from `TenantContext`): cross-branch aggregates, batch comparisons, **AND individual student lookup within institute (Option B)** | *"Compare Physics averages across BVI vs. THN"*, *"Which branch has the highest missed-test rate?"*, cross-campus skill mastery, PTM student brief | Strictly scoped to `user.institute_id`; **no** cross-tenant leakage; **never** sees answer keys; **cannot** read student/parent private chats |

---

## 3. Model Strategy & Quota Isolation

1. **Primary Chat Model:** `CHAT_MODEL=gemini-3.5-flash-lite` (GA through at least July 2027; never use `-latest` aliases; do **not** use deprecated `gemini-1.5-flash`).
   * *Optional Cost-Optimized Provider Adapter:* `ChatLLMClient` supports an OpenAI-compatible provider toggle (`CHAT_PROVIDER=gemini | openai_compat`) so `qwen-3.7-flash` ($\le 32\text{K}$ input tier, enforced by the 9,000-token digest cap) can be enabled via env config without code rewrites.
2. **Fallback Chat Model:** `CHAT_MODEL_FALLBACK=gemini-3.1-flash-lite` (GA sibling Flash-Lite; replaces deprecated `gemini-3.5-flash`).
3. **Workload Isolation:**
   * Full-paper batch grading uses `gemini-3.8-flash` $\to$ `gemini-3.6-flash` $\to$ `gemini-3.5-flash` and strictly excludes Lite models.
   * Single-answer teacher re-evaluation shares `gemini-3.5-flash-lite` (`GEMINI_REEVAL_MODEL`) at very low volume. Enforce per-key token-bucket ceilings from `user_quota_settings` (`id='chat'` and `id='embed'`).
4. **Embedding Model:** `gemini-embedding-001` at `768` dimensions (`RETRIEVAL_DOCUMENT` / `RETRIEVAL_QUERY`), always L2-normalized.
5. **Telemetry Hygiene:** Every chat/embed/transcribe call writes to `api_usage_events` with `exam_id = NULL`, `batch_id = NULL`, `submission_id = NULL` (so "Average Cost per Paper" BI metrics remain unpolluted) and `request_purpose` in:
   * `STUDENT_CHAT`, `PARENT_CHAT`, `STAFF_CHAT`, `VOICE_TRANSCRIBE`, `KB_EMBED_DOC`, `KB_EMBED_QUERY`.

---

## 4. Database Schema & Alembic Migration (`chat_0001`)

Ship via Alembic (`backend/alembic/versions/`) with PostgreSQL (`vector(768)`) and SQLite (`BLOB` float32 little-endian) support using the local `Vector768` `TypeDecorator` (no `pgvector` Python package).

### 4.1 Modifications to Existing Tables
* `exams`: add `chat_detail_level TEXT NOT NULL DEFAULT 'CRITERIA'` (`OFF | MARKS | CRITERIA | FULL`).
* `users`: add `chat_consent_at TEXT NULL` (unified consent timestamp for `STUDENT` and `PARENT` users).

### 4.2 New Tables

1. **`exam_criterion_skills`** (chat-owned skill taxonomy; zero writes to `criterion_scores`):
   * `exam_id` (FK `exams.id` CASCADE), `criterion_id` (TEXT), `skill_tag` (TEXT), `source` (`HEURISTIC | LLM | MANUAL`), `tagged_at` (TEXT). PK: `(exam_id, criterion_id)`.
2. **`kb_documents`** & **`kb_chunks`**:
   * `kb_documents`: `id` (`kbd_...`), `institute_id`, `branch_id` (nullable), `batch_id` (nullable), `subject` (nullable), `title`, `doc_type` (`POLICY | SYLLABUS | STUDY_MATERIAL | FAQ`), `source_filename`, `content_hash`, `status` (`PENDING | PROCESSING | READY | FAILED`), `error_code`, `error_message`, `chunk_count`, `version`, `supersedes_id`, `is_active`, `effective_from`, `effective_to`, `uploaded_by`, `claimed_at`, `created_at`, `updated_at`.
   * `kb_chunks`: `id` (`kbc_...`), `document_id` (FK CASCADE), `chunk_index`, `heading_path`, `text`, `token_estimate`, `content_hash`, `embedding` (`Vector768`), `embedding_model`, `created_at`. (Exact cosine scan; no ANN index under 20k chunks).
3. **`chat_sessions`** (unified across all 4 roles):
   * `id` (`chs_...`), `user_id` (FK `users.id` CASCADE, NOT NULL), `role` (TEXT, NOT NULL), `institute_id` (TEXT, NOT NULL), `target_student_id` (FK `students.id` SET NULL, nullable — used by `PARENT` child-switcher or `STAFF` PTM lookup), `title` (TEXT), `is_deleted` (INTEGER DEFAULT 0), `created_at` (TEXT), `last_message_at` (TEXT).
   * Index: `idx_chat_sessions_user` on `(user_id, is_deleted, last_message_at)`.
4. **`chat_messages`**:
   * `id` (`chm_...`), `session_id` (FK `chat_sessions.id` CASCADE), `user_id` (TEXT, NOT NULL — denormalized for zero-join ownership checks), `role` (`user | assistant`), `client_message_id` (TEXT), `content` (TEXT), `artifacts_json` (TEXT NULL — serialized array of Server-Hydrated Artifact payloads for reload & PWA resume), `status` (`OK | REFUSED | DEGRADED | BLOCKED | ERROR | REPLACED`), `mode` (TEXT), `model_name` (TEXT), `key_slot` (INTEGER), `input_tokens`, `output_tokens`, `embed_ms`, `sql_ms`, `ttft_ms`, `total_ms`, `data_refs` (TEXT JSON), `doc_refs` (TEXT JSON), `guardrail_flags` (TEXT JSON), `created_at` (TEXT).
   * Unique Index: `uq_chat_msgs_idem` on `(user_id, client_message_id, role)`.
   * Index: `idx_chat_msgs_session` on `(session_id, created_at)`.
5. **`chat_feedback`**:
   * `id` (`chf_...`), `message_id` (FK `chat_messages.id` CASCADE), `user_id` (TEXT, NOT NULL), `rating` (`-1 | 1`), `comment` (TEXT), `created_at` (TEXT).
6. **`chat_usage_daily`**:
   * `user_id` (TEXT), `day` (TEXT, IST `YYYY-MM-DD`), `message_count` (INTEGER DEFAULT 0). PK: `(user_id, day)`.

### 4.3 Chat Access-Path Indexes & Rolling Retention Policy
* **New Indexes on Existing Tables:**
  * `idx_submissions_student` on `submissions(student_id, exam_id)`
  * `idx_crit_answer` on `criterion_scores(answer_id)`
  * `idx_reval_student` on `revaluation_requests(student_id)`
* **Rolling TTL Retention (`backend/app/chat/retention.py`, hooked into `retention_service.py`):**
  * `STUDENT` & `PARENT` messages: hard-purged after **`CHAT_RETENTION_DAYS_USER=45`** days.
  * `BRANCH_MANAGER` & `INSTITUTE_DIRECTOR` messages: hard-purged after **`CHAT_RETENTION_DAYS_STAFF=14`** days (keeps PTM student briefs short-lived).
  * Soft-deleted sessions (`is_deleted = 1`) and empty sessions are purged on the next sweep.

---

## 5. Backend Architecture & API Contract

### 5.1 Module Layout (`backend/app/chat/`)
```text
backend/app/chat/
  config.py                 # ChatSettings (env-driven, validated at startup)
  router.py                 # Unified /api/chat/* + /api/insights/* routes
  kb_router.py              # /api/kb/* admin routes
  voice_router.py           # /api/chat/transcribe (Tier 2 short audio fallback)
  schemas.py                # Pydantic v2 request/response + Artifact schemas
  orchestrator.py           # Single-shot SSE pipeline (emits 'artifact' before 'token')
  mode.py                   # ModeController (NORMAL, LIMITED, DEGRADED, OFF)
  ratelimit.py              # Role-aware sliding window + daily counter + reserved slots
  context/
    statuses.py             # Union status sets + SchemaCaps inspector
    adapter.py              # RoleContextAdapter protocol + factory
    student_adapter.py      # STUDENT SQL digest + Insights + fallback
    parent_adapter.py       # PARENT SQL digest (with anonymized batch avg n>=10 & missed tests)
    staff_adapter.py        # BRANCH_MANAGER & INSTITUTE_DIRECTOR aggregates + Option B student lookup
    artifact_builder.py     # Deterministic Server-Hydrated Artifact builder (0 LLM tokens)
    rubric_reader.py        # Whitelisted question-statement reader (never leaks expected answers)
    skill_tagger.py         # Lazy per-exam exam_criterion_skills tagger
    fallback.py             # Deterministic non-LLM renderer per role
  retrieval/
    embedder.py             # GeminiEmbedder (768-dim, L2-norm, throttled)
    vectorstore.py          # PgVectorStore + NumpyStore
    chunker.py              # Heading-aware chunker (400 target / 512 max tokens)
    ingest.py               # DB-backed ingestion worker + watchdog
  llm/
    client.py               # ChatLLMClient + dedicated KeyRing + CircuitBreaker (+ optional Qwen adapter)
    prompts.py              # Role-specific prompts (STUDENT_V2, PARENT_V2, STAFF_V2) + CANNED
  guardrails/
    input.py                # NFKC normalization, NUL strip, length & spam checks
    safety.py               # Role-aware rank refusal, injection, distress detection
    output.py               # Numeric grounding whitelist, prompt-echo, internal-ID strip
  telemetry.py              # api_usage_events writer (NULL exam/batch/sub IDs)
  retention.py              # Role-tiered TTL purge (45d user / 14d staff)
```

### 5.2 Canonical REST & SSE Endpoints (`/api/...`)

| Method | Endpoint | Allowed Roles | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/chat/messages` | `STUDENT`, `PARENT`, `BRANCH_MANAGER`, `INSTITUTE_DIRECTOR` | Send a message; returns **SSE stream** (`meta`, `status`, `artifact`, `token`, `replace`, `refs`, `done`, `error`). Accepts optional `context: { student_id?, branch_id?, batch_id?, exam_id?, question_id?, roll_number? }` (all strictly verified server-side). |
| `GET` | `/api/chat/sessions` | All 4 Roles | List caller's own non-deleted sessions (paginated). |
| `GET` | `/api/chat/sessions/{id}/messages` | All 4 Roles | Fetch caller's own session messages including `artifacts` (`404` if not owner). |
| `DELETE` | `/api/chat/sessions/{id}` | All 4 Roles | Soft-delete own session. |
| `POST` | `/api/chat/messages/{id}/feedback` | All 4 Roles | Submit `rating` (`-1` or `1`) + optional comment ($\le 500$ chars). |
| `GET` | `/api/chat/status` | All 4 Roles | Current mode, daily remaining quota, consent status, notices. |
| `POST` | `/api/chat/consent` | `STUDENT`, `PARENT` | Stamps `users.chat_consent_at`. Required before first chat turn. |
| `POST` | `/api/chat/transcribe` | `PARENT`, `STUDENT` | **Tier 2 Voice Fallback:** Accepts multipart audio ($\le 500\text{ KB}$, $\le 25\text{ s}$), forwards directly to `gemini-3.5-flash-lite` (zero VPS transcoding/disk write), returns `{ transcript, detected_language }`. |
| `GET` | `/api/insights` | All 4 Roles | SQL-only deterministic Insights payload tailored to role (works in `DEGRADED` and `OFF` modes). |
| `POST` | `/api/kb/documents` | `ROOT_ADMIN`, `INSTITUTE_DIRECTOR`, `BRANCH_MANAGER` | Upload `.pdf`/`.md`/`.txt` ($\le 5\text{ MB}$, $\le 80$ pages); rejects answer-key filenames/titles; returns `202`. |
| `GET` | `/api/kb/documents` | Same | List KB documents in caller's tenant/branch scope. |
| `PATCH` | `/api/kb/documents/{id}` | Same | Update `title`, `is_active`, `effective_to`. |
| `DELETE` | `/api/kb/documents/{id}` | Same | Delete document and chunks (logged to `audit_logs`). |
| `POST` | `/api/kb/documents/{id}/reindex` | Same | Re-embed chunks. |
| `PATCH` | `/api/exams/{id}/chat-detail-level` | Same | Set `OFF`, `MARKS`, `CRITERIA`, or `FULL`. |
| `GET` | `/api/analytics/chat` | `ROOT_ADMIN` | Aggregate chat telemetry (volume by role, latencies, modes, grounding rate, 429s — zero message content). |

---

## 6. Server-Hydrated Declarative Artifacts Specification

PaperGrade AI renders interactive charts, tables, and action cards inline inside chat messages using a **closed, server-hydrated component registry**. The LLM **never** writes HTML, JS, React, Mermaid, or chart JSON arrays—the backend builds every artifact deterministically from PostgreSQL (`analytics_service.py` / `exam_analytics_snapshots`) and streams it via SSE **before** the LLM text tokens arrive.

### 6.1 Architectural Benefits
* **₹0 extra LLM token cost:** The model only writes a concise 3–4 line narrative referencing the rendered visual.
* **100% numeric accuracy:** Numbers come directly from PostgreSQL; zero risk of misplotted marks.
* **Works in `DEGRADED` mode:** Even during active grading or 429 quota exhaustion, users still receive interactive charts and tables.
* **Zero XSS surface (`T8` safe):** Closed React component registry; no sandboxed iframes or untrusted code execution.

### 6.2 SSE Event & Persistence Contract
* **SSE Event:** Emitted after `status: retrieving` and before `token` events (at most **2 artifacts per assistant message**):
  ```ts
  type ArtifactEvent = {
    event: 'artifact';
    data: {
      id: string;
      type:
        | 'trend_line_chart'
        | 'comparison_bar_chart'
        | 'structured_data_table'
        | 'kpi_summary_strip'
        | 'printable_brief_card'
        | 'action_link_card';
      title: string;
      subtitle?: string;
      payload: Record<string, unknown>;
    };
  };
  ```
* **Persistence:** Saved in `chat_messages.artifacts_json` and returned by `GET /api/chat/sessions/{id}/messages` so artifacts survive page reloads and mobile PWA backgrounding.

### 6.3 The 6 Curated Component Schemas & Role Mapping

| Artifact `type` | Payload Schema | Triggering Intents by Role |
| :--- | :--- | :--- |
| **`trend_line_chart`** | `{ x_label: string, y_unit: '%', series: [{ name, color, points: [{ label, value }] }] }` | **Student:** own subject trend. **Parent:** child vs. anonymized batch avg ($n \ge 10$). **Manager/Director:** batch or branch multi-test trend. |
| **`comparison_bar_chart`** | `{ orientation: 'horizontal' \| 'vertical', y_unit: '%' \| 'marks' \| 'count', bars: [{ label, value, secondary_value?, status?: 'good'\|'warn'\|'bad' }] }` | **Student:** 4-bucket Lost-Marks Autopsy or 12-skill mastery. **Parent:** 3 plain-language root-cause bars. **Manager:** score-band histogram or question difficulty $p$. **Director:** branch-vs-branch comparison. |
| **`structured_data_table`** *(+ 1-click CSV export)* | `{ columns: [{ key, label, align?: 'left'\|'right' }], rows: Record<string, string \| number>[], exportable_csv?: boolean }` | **Student:** question-by-question marks & flags. **Parent:** recent exams & missed-test list. **Manager:** At-Risk Student Radar, pending revaluations. **Director:** Cross-Branch KPI & SLA Matrix. |
| **`kpi_summary_strip`** | `{ items: [{ label, value, delta?, tone: 'emerald'\|'amber'\|'rose'\|'neutral' }] }` | **Student:** latest score, accuracy vs. attempt rate. **Parent:** Traffic-Light Pulse + Missed Tests. **Manager/Director:** Pass %, Mean, Median, Parent Adoption %. |
| **`printable_brief_card`** *(+ Copy / Print)* | `{ badge, heading, sections: [{ title, bullets: string[] }], footer_note? }` | **Student:** Next-Test Action Plan. **Parent:** Translated Progress Card (EN/HI/MR). **Manager/Director:** **PTM Student Brief** (Option B lookup) or Weekly Executive Summary. |
| **`action_link_card`** | `{ label, description, href, badge? }` *(internal app routes only, validated against allow-list)* | **Student:** *"View Checked PDF (4 days left)"* / *"File Appeal"*. **Parent:** *"Open Checked Paper"*. **Manager:** *"Open Grading Studio"*. **Director:** *"Switch to Branch Workspace"*. |

### 6.4 Explicitly Out-of-Scope Artifacts
* Arbitrary HTML / CSS / JS / React sandboxed `iframe` generation (breaks `T8` XSS boundary).
* Server-side Python / Matplotlib static PNG generation (burns VPS CPU/RAM).
* Freeform LLM-generated Mermaid diagrams or SVGs (prone to syntax breakage on Lite models).
* Interactive physics/math simulations or collaborative canvas editors (outside assessment scope).

---

## 7. Role-Specific Prompting & Guardrails

1. **`STUDENT_PROMPT_V2`:** Supportive academic coach. Explains missed rubric criteria, recurring subject-wise skills, and answer framing. Refuses ranks, class averages, other students, and full model solutions. Includes distress escalation (`Tele-MANAS: 14416`) and revaluation process guidance without promising outcomes. Instructed: *"If an artifact is attached, briefly interpret it—do not repeat raw tables."*
2. **`PARENT_PROMPT_V2`:** Warm, jargon-free parent advisor. Translates technical skill tags (e.g., `UNIT_HANDLING`, `SUBSTITUTION_CALC`) into everyday language. Automatically responds in the parent's language/script (**English, Hindi, Marathi, or Hinglish**). May reference the **anonymized batch average** provided in `<parent_context>` (only when $n \ge 10$) to clarify paper difficulty, while strictly refusing class ranks or other students' names. Highlights missed tests and 15-day PDF expiry.
3. **`STAFF_PROMPT_V2` (`BRANCH_MANAGER` & `INSTITUTE_DIRECTOR`):** Concise operational analyst. Summarizes batch/branch score trends, skill mastery gaps, missed-test rates, pending reviews/revaluations, and—when a specific roll number is requested (Option B)—produces a structured **PTM Brief**. Never fabricates numbers outside the SQL digest.
4. **Numeric Grounding & Leak Prevention (`guardrails/output.py`):**
   * Every mark, percentage, count, or batch average in the LLM output is checked against a whitelist built from the SQL digest. On violation: 1 silent regeneration; on repeat: `replace` SSE event with the deterministic fallback summary (attached SQL artifacts remain valid and visible).
   * Strips internal ID prefixes (`inst_`, `br_`, `sub_`, `batch_`, `stu_`, `usr_`, `exam_`, `ans_`, `cs_`, `chs_`, `chm_`, `kbd_`, `kbc_`, `eas_`, `ais_`).

---

## 8. Lightweight Voice Dictation Architecture (Parent & Student)

Zero server-side audio processing (`whisper`/`ffmpeg` strictly banned) to protect the 1.0 vCPU VPS:

1. **Tier 1 — Primary (0% VPS CPU, ₹0 Cost): Browser Web Speech API**
   * Uses `window.SpeechRecognition || window.webkitSpeechRecognition` on Android Chrome and desktop browsers.
   * Language selector pill next to the mic button: `EN (India)` (`en-IN`), `हिन्दी` (`hi-IN`), `मराठी` (`mr-IN`).
   * Streams live interim transcript directly into the chat composer; user reviews and taps Send.
2. **Tier 2 — Fallback (iOS Safari / Unsupported WebViews): Short Audio-to-Gemini**
   * If `SpeechRecognition` is unavailable, mic button records via native `MediaRecorder` (`audio/webm` or `audio/mp4`, hard-capped at **25 seconds**).
   * Posts raw blob to `POST /api/chat/transcribe` (enforces `<= 500 KB`, rate-limited to `5/min` per user).
   * Backend passes bytes in-memory to `gemini-3.5-flash-lite` with prompt *"Transcribe this voice note accurately in its spoken language (English, Hindi, Marathi, or Hinglish). Return only the transcript."*
   * Zero disk writes, zero audio persistence in DB or R2.

---

## 9. Load Control, Concurrency & VPS Protection

* **Bulkhead DB Pool:** Dedicated SQLAlchemy engine for chat: `CHAT_DB_POOL_SIZE=4`, `CHAT_DB_MAX_OVERFLOW=4`, `CHAT_DB_POOL_TIMEOUT_S=5.0`, `pool_pre_ping=False`, `pool_recycle=900`.
* **Role-Reserved Concurrency Slots (`NORMAL` mode = 8 slots):**
  * **6 shared slots** (primarily Student traffic).
  * **2 priority slots** reserved for `PARENT`, `BRANCH_MANAGER`, and `INSTITUTE_DIRECTOR` so post-publish student bursts never block parents or leadership.
* **Per-Role Rate Limits:**
  * `STUDENT`: `3/min`, `25/day`
  * `PARENT`: `4/min`, `30/day`
  * `BRANCH_MANAGER` / `INSTITUTE_DIRECTOR`: `6/min`, `50/day`
* **Operating Modes (evaluated every 5s with 60s recovery hysteresis):**
  * **`OFF`:** `CHAT_ENABLED=0` $\to$ `503 CHAT_DISABLED` (Insights stays live).
  * **`DEGRADED`:** Active `PersistentQueueWorker` grading batch (`CHAT_GRADING_MODE=DEGRADED`), all keys cooling (breaker `OPEN`), or RSS > `1,400 MB` $\to$ Zero LLM calls; deterministic SQL fallback summary + Server-Hydrated Artifacts.
  * **`LIMITED`:** Active submission window in caller's branch (`CHAT_LIMIT_DURING_WINDOW=1`) or RSS > `1,100 MB` $\to$ Concurrency halved, 1 history turn, `max_output_tokens=450`.
  * **`NORMAL`:** Full capacity, 3 history turns, `max_output_tokens=700`.

---

## 10. Frontend Surfaces (Next.js 14 App Router)

All chat UI, Markdown/KaTeX rendering, `ArtifactRenderer`, `recharts`, and voice hooks are **dynamically imported** (`next/dynamic`) so `/student/portal` and `/parent/portal` initial bundles stay fast on budget phones.

1. **Shared Reusable Components (`frontend/src/components/chat/`):**
   * `ChatWorkspace.tsx`, `MessageList.tsx`, `Composer.tsx` (with integrated `VoiceMicButton.tsx` + `EN / हिं / मरा` selector), `SuggestionChips.tsx` (rectangular `rounded-md` Notion-grade buttons), `InsightsPanel.tsx`, `ModeBanner.tsx`, `SourcesChips.tsx`, `FeedbackButtons.tsx`.
   * **`artifacts/`:** `ArtifactRenderer.tsx` + the 6 closed components (`TrendLineChart.tsx`, `ComparisonBarChart.tsx`, `StructuredDataTable.tsx`, `KpiSummaryStrip.tsx`, `PrintableBriefCard.tsx`, `ActionLinkCard.tsx`).
   * Security: Raw HTML disabled, images disabled, links `rel="noopener noreferrer"`. Service worker (`sw.js`) strictly excludes `/api/chat/*` and `/api/insights` from caching (network-only).
2. **Role Entry Points:**
   * **Student:** `/student/assistant` + deep-link *"Ask Assistant"* button on `/student/submissions/[id]` passing `{ exam_id, question_id }`.
   * **Parent:** `/parent/assistant` (with child-switcher synced from `/parent/portal`) + prominent one-tap starter buttons (*"Summarize latest test"*, *"Why are marks dropping?"*, *"Any missed tests?"*, *"Explain in Hindi / मराठी"*) + large 48px Microphone button.
   * **Branch Manager / Director:** `/assistant` workspace tab (respects `TenantContext` active branch switcher) + *"Generate PTM Brief"* quick-action on student rows in `/batches` + KB management page at `/admin/knowledge` (or `/knowledge`).

---

## 11. Phased Work Packages & Double-Verification Gate

| WP | Deliverable | Target Scope |
| :--- | :--- | :--- |
| **WP-0** | Repo & AI Studio verification (`docs/chat/VERIFY.md`): confirm `gemini-3.5-flash-lite` / `gemini-3.1-flash-lite` / `gemini-embedding-001` quotas, `pgvector` on Supabase, idle RSS baseline on VPS, `TEST INSTITUTE` fixtures. | Verification only |
| **WP-1** | Alembic migration `chat_0001` (new tables including `chat_messages.artifacts_json`, `Vector768`, `exams.chat_detail_level`, `users.chat_consent_at`, 3 access-path indexes) + ORM models + schema-diff test. | Backend DB |
| **WP-2** | Lazy `SkillTagger` (`exam_criterion_skills`), `RubricQuestionReader`, `SchemaCaps`, and bulkhead chat DB engine. | Backend Data |
| **WP-3** | Role Context Adapters (`student_adapter`, `parent_adapter`, `staff_adapter` with Option B student lookup), **`artifact_builder.py`**, SQL-only `/api/insights`, and deterministic fallback renderer. | Backend Core |
| **WP-4** | `GeminiEmbedder`, `PgVectorStore` / `NumpyStore` (contract-tested), chunker, KB ingestion worker, and `/api/kb/*` endpoints. | Backend Retrieval |
| **WP-5** | `ChatLLMClient` (dedicated `KeyRing` + `CircuitBreaker` + optional Qwen adapter), role prompts, input/output guardrails, role-reserved rate limiter, `ModeController`, and `/api/chat/transcribe`. | Backend LLM & Voice |
| **WP-6** | Orchestrator SSE pipeline (including `event: 'artifact'` emission & `artifacts_json` persistence), `/api/chat/*` routes, idempotent persistence, role-tiered retention hook (45d/14d), and `/api/analytics/chat`. | Backend API |
| **WP-7** | Frontend shared chat/voice/Insights components + **`ArtifactRenderer.tsx` (6 components)** + `/student/assistant`, `/parent/assistant` (multilingual + mic), `/assistant` (Manager/Director), and KB admin UI. | Frontend |
| **WP-8** | Golden test suite (4-role BOLA, unpublished leak, answer-key isolation, Option B cross-branch denial, Hindi/Marathi voice/text, numeric grounding, artifact hydration in `NORMAL` & `DEGRADED` modes) + load test on `TEST INSTITUTE`. | QA & Release Gate |

### Mandatory Release Gate (`CHAT_ENABLED=1`)
Enable in production only when:
* [ ] Zero cross-user, cross-student, cross-branch, cross-tenant, or pre-publication leaks across all 4 roles (BOLA suite 100% pass).
* [ ] `BRANCH_MANAGER` and `INSTITUTE_DIRECTOR` queries never expose answer keys or private student/parent chat transcripts.
* [ ] Numeric grounding pass rate $\ge 98\%$ after regeneration; `DEGRADED` fallback answers $100\%$ of requests with intact SQL artifacts when LLM is disabled or `PersistentQueueWorker` is active.
* [ ] All 6 artifact components render cleanly on mobile viewports, persist across page reloads via `artifacts_json`, and never execute untrusted HTML/JS.
* [ ] Peak VPS RSS remains $< 1,350\text{ MB}$ under concurrent student chat + upload window simulation on `TEST INSTITUTE`.
* [ ] Voice dictation works end-to-end on Android Chrome (Web Speech API) and iOS Safari (Tier 2 `/api/chat/transcribe` fallback).
* [ ] Zero writes or synthetic test runs against `CATCH 25` (`inst_e1eeda3473c3`).