# PaperGrade AI — Enterprise Autonomous Evaluation & Assessment Integrity Platform

> **The Definitive Technical Bible & Comprehensive Architectural Specification**  
> *Version 2.6.0-PROD | Revision 2026.12.21 | Engineering Reference Manual*
> PaperGrade AI is an enterprise-grade, multi-tenant examination evaluation platform for coaching institutes, universities, and academic boards. It uses Google Gemini multimodal processing for handwriting transcription, question-to-answer mapping, spatial localization, rubric-based grading, and evidence extraction. The platform combines backend scoring invariants, vector-annotated PDF exports, client-side canvas streaming, signed direct-to-storage uploads, a configurable API-key pool, and an on-demand evaluation worker that stays dormant between batches.

---

## 📑 Master Table of Contents

1. [Permanent Operational Directives & Core Invariants](#1-permanent-operational-directives--core-invariants)
   - 1.1 Invariant 1: On-Demand Decoupled Evaluation (Dormant by Default)
   - 1.2 Invariant 2: 24/7 External Keep-Alive & Health Monitoring
   - 1.3 Invariant 3: Pre-Authenticated Conduction Protocol
   - 1.4 Invariant 4: Tenancy & Production Safety Boundaries
2. [Global System Architecture & Distributed Block Diagram](#2-global-system-architecture--distributed-block-diagram)
   - 2.1 Macro Topology Overview
   - 2.2 Distributed Block Diagram
   - 2.3 System Component Matrix
3. [Multi-Tenant Hierarchy & Strict RBAC Security Matrix](#3-multi-tenant-hierarchy--strict-rbac-security-matrix)
   - 3.1 Four-Tier Tenancy Scoping (`Institute` $\to$ `Branch` $\to$ `Batch` $\to$ `Student`)
   - 3.2 Role Separation Matrix & Responsibilities
   - 3.3 Institute Director & Multi-Branch Campus Switching
   - 3.4 Exhaustive Access Control Matrix
4. [Client-Side Ingestion & Direct Cloud CDN Signed Upload Pipeline](#4-client-side-ingestion--direct-cloud-cdn-signed-upload-pipeline)
   - 4.1 Mobile Photo Capture & Web Worker Document Pipeline
   - 4.2 Adaptive 1920px Canvas Downscaling & Explicit GPU Texture Reclamation
   - 4.3 Canonical PDF Assembly via `pdf-lib` (Zero-Copy Buffer Transfers)
   - 4.4 The 3-Step Direct Cloud CDN Signed Upload Protocol (HMAC-SHA Handshake)
   - 4.5 Server OOM Elimination & Mathematical Memory Proofs
   - 4.6 Fallback Multipart Ingestion Path
5. [Pattern B: Client-Side PDF.js Canvas Streaming & Dynamic CSS Clipping](#5-pattern-b-client-side-pdfjs-canvas-streaming--dynamic-css-clipping)
   - 5.1 Zero-RAM PDF Delivery via Pre-Signed URL
   - 5.2 High-DPI Canvas Rendering Pipeline & Retina Display Scaling
   - 5.3 Bounded LRU Document & Page Canvas Cache (`pdfCache.ts`)
   - 5.4 Client-Side Question Crop Rendering (`ClippedAnswerCrop.tsx`)
6. [Sub-Millisecond ETag 304 Fast-Path & Realtime Architecture](#6-sub-millisecond-etag-304-fast-path--realtime-architecture)
   - 6.1 The Polling Load Challenge & Connection Starvation
   - 6.2 `PortalStateEpochManager` RAM Version Vectors & Weak ETags
   - 6.3 Sub-0.2ms Conditional Evaluation Flow
   - 6.4 Supabase Realtime Logical Replication WebSockets
   - 6.5 Page Visibility Adaptive Polling & W3C WebPush Integration
7. [On-Demand Evaluation Worker Engine](#7-on-demand-evaluation-worker-engine)
   - 7.1 Dormant/Active State Machine (`PersistentQueueWorker`)
   - 7.2 Atomic Row Locking via PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED`
   - 7.3 Watchdog & 30-Minute Safety Heartbeat (15-Minute Stale Recovery)
   - 7.4 429 Quota Exhaustion Circuit Breaker & Exponential Backoff
   - 7.5 Lifespan Management & Memory Bounds (VPS Sizing)
   - 7.6 Asynchronous Background Notification & Audit Pruning
8. [The AI Engine & Google Gemini Multimodal Pipeline](#8-the-ai-engine--google-gemini-multimodal-pipeline)
   - 8.1 Zero-OCR Multimodal Vision Paradigm
   - 8.2 The 100-Key Scanning Failover Ring & Active Pool Rotation
   - 8.3 3-Tier Full-Flash Model Cascade (3.8 $\to$ 3.6 $\to$ 3.5)
   - 8.4 The 65,536 Output Token Ceiling & Thinking Budget Allocation
   - 8.5 The Self-Healing JSON Stream Buffer (`_repair_truncated_json`)
   - 8.6 Anti-Parametric Invariant & Prompt Engineering Standards
   - 8.7 Deterministic Evidence Kill-Switch & Discrete 0.5-Mark Allocation Rule
9. [Deterministic Grading & Invariants Engine](#9-deterministic-grading--invariants-engine)
   - 9.1 Score Clamping & Bottom-Up Criterion Summation
   - 9.2 The "Best-of-N" Section Option Limit Algorithm
   - 9.3 PyMuPDF Vector Annotation Overlay Engine
   - 9.4 Immutable Teacher Audit Trail Engine
   - 9.5 7-Day Revaluation Dispute Lifecycle (100% Zero-AI Human Resolution)
10. [Unified Hybrid Storage Tier & 15-Day TTL Lifecycle](#10-unified-hybrid-storage-tier--15-day-ttl-lifecycle)
    - 10.1 Storage Abstraction Hierarchy (`LocalStorage`, `Cloudinary`, `Cloudflare R2`)
    - 10.2 15-Day Retention Policy (TTL) Architecture & FERPA/GDPR Compliance
    - 10.3 Scheduled Storage Purge Daemon Mechanics
    - 10.4 Permanent Academic Grade & Longitudinal BI Archiving
    - 10.5 Google Drive BYOS: Flat Subject Layout & On-Demand Sync
11. [Database Architecture & Schema Specification](#11-database-architecture--schema-specification)
    - 11.1 Supabase PostgreSQL 15 & PgBouncer Transaction Mode (`:6543`)
    - 11.2 SQLAlchemy 2.0 ORM Configuration & Health Verification
    - 11.3 Atomic Sequence Roll Number Generation (`C25-BVI-001`)
    - 11.4 Complete Schema Inventory (28 Verified Database Tables) & Master ER Diagram
    - 11.5 Performance Index Inventory & N+1 Query Elimination
12. [Backend API Router Catalog](#12-backend-api-router-catalog)
    - Representative Contracts Across 24 Routers
13. [Frontend Architecture & Next.js 14 App Router](#13-frontend-architecture--nextjs-14-app-router)
    - 13.1 Directory Topology & Layout Hierarchy
    - 13.2 Client-Side Context Mesh
    - 13.3 Notion-Grade Design System & Apple Micro-Tactility
    - 13.4 Spatial Document Canvas (`DocumentViewer.tsx`) & Verification Studio
    - 13.5 Student Mobile PWA & iOS Safari Banner Integration
    - 13.6 Academic Grace-Mark 404 Experience
    - 13.7 Public Site, Structured Data & Crawl Surface
14. [Observability, Telemetry & Quota Feasibility](#14-observability-telemetry--quota-feasibility)
    - 14.1 Real-Time Token Telemetry & Paid-Equivalent Cost Tracking
    - 14.2 Latency Percentiles ($P_{50}, P_{95}$)
    - 14.3 Mathematical Batch Concurrency & Capacity Modeling
15. [DevOps, Deployment & Operations Runbook](#15-devops-deployment--operations-runbook)
    - 15.1 Environment Configuration Reference
    - 15.2 Production Deployment Setup (GigaNodes VPS + Vercel + Supabase)
    - 15.3 Emergency Troubleshooting Playbooks
16. [Appendix A: Architecture Delta Since 2026-11-17](#appendix-a-architecture-delta-since-2026-11-17)
17. [Appendix B: Architecture Delta Since 2026-11-30](#appendix-b-architecture-delta-since-2026-11-30)

---

## 1. Permanent Operational Directives & Core Invariants

The following operational directives are permanently codified into the PaperGrade AI architecture. They govern all runtime execution, infrastructure configuration, and testing boundaries.

### 1.1 Invariant 1: On-Demand Decoupled Evaluation (Dormant by Default)
PaperGrade AI separates student ingestion from computationally intensive AI grading. The former wall-clock gate (**8:00 PM IST**) has been retired. Evaluation is explicitly triggered and the worker is dormant between batches:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                        ON-DEMAND EVALUATION LIFECYCLE                                  │
├──────────────────────────────────────────┬─────────────────────────────────────────────┤
│   INGESTION (ALWAYS AVAILABLE)           │   EVALUATION (EXPLICITLY TRIGGERED)         │
│   EXAMS, UPLOADS & PORTAL BROWSING       │   BATCH AI GRADING ONLY                     │
├──────────────────────────────────────────┼─────────────────────────────────────────────┤
│ • Classes, tests, and student uploads.   │ • Root Admin presses "Start Evaluation".    │
│ • Cloud CDN direct PDF uploads.          │ • Worker transitions DORMANT → ACTIVE.      │
│ • No continuous queue polling while idle.│ • Queued scripts are graded FIFO.           │
│ • API serves requests while worker sleeps.│ • Worker drains to DORMANT when queue empties│
└──────────────────────────────────────────┴─────────────────────────────────────────────┘
```

- **Dormant Baseline:** `PersistentQueueWorker` starts in `DORMANT` with zero evaluation worker threads and no continuous queue polling. A low-frequency 30-minute safety heartbeat checks for orphaned work.
- **Explicit Trigger:** `POST /api/exams/{exam_id}/start-evaluation` (Root Admin only) verifies four prerequisites — the submission window is closed, the answer key is uploaded, an approved rubric exists, and the caller is authorized — then enqueues submissions and calls `queue_worker.wake_up()`.
- **Automatic Drain:** The worker moves through `STARTING → ACTIVE → DRAINING → DORMANT`. It performs no grading when no `QUEUED` jobs remain.
- **Publication Control:** Worker completion does not publish results automatically. Institute staff review and publish results through the application; the worker does not enforce a clock-based publication schedule.

### 1.2 Invariant 2: 24/7 External Keep-Alive & Health Monitoring
- **Continuous External Monitoring:** The production API at `https://api.papergradeai.in` is checked 24/7 by external uptime monitoring (UptimeRobot) at 5-minute intervals against `GET /api/status`.
- **Resident API Process:** The GigaNodes VPS runs FastAPI under systemd behind Cloudflare, avoiding per-request serverless cold starts. Restarts and infrastructure incidents can still interrupt service.
- **Dormant Is Healthy:** The evaluation worker is intentionally **not** kept hot. `GET /api/status` reports queue depth, and a 30-minute safety heartbeat re-wakes the worker only if orphaned `QUEUED` jobs are detected.
- **Deploy Verification:** GitHub Actions polls `http://127.0.0.1:8000/api/status` for up to 60 seconds after every backend deploy and fails the run if the service does not recover.

### 1.3 Invariant 3: Pre-Authenticated Conduction Protocol
- **14-Day Sliding Persistent Sessions:** Authentication tokens utilize 14-day expiration windows (`ACCESS_TOKEN_EXPIRE_MINUTES = 20160`) persisted in client browser `localStorage`, with silent background renewal when remaining TTL drops below 10 days (`POST /api/auth/refresh`). Signed-in users visiting `/` redirect directly to their role dashboard.
- **Pre-Exam Login Policy:** Students log in prior to arriving at the examination hall or upon entering the classroom.
- **Bcrypt Storm Elimination:** By enforcing pre-authentication, concurrent 12-round bcrypt password hashing operations are eliminated when the submission window opens. Incoming requests only perform microsecond JWT cryptographic signature verifications, preventing CPU throttling during burst uploads.

### 1.4 Invariant 4: Tenancy & Production Safety Boundaries
- **CATCH 25 Institute (`inst_e1eeda3473c3`, `br_c25_acbdd4d8`):** Real-world coaching institute production data is strictly read-only for system inspection. It is **100% excluded** from synthetic tests, mock scripts, automated end-to-end runs, or load testing pipelines.
- **Synthetic Test Boundary:** All synthetic tests, automated stress runs, mock student submissions, and load simulations must target `TEST INSTITUTE` (`inst_test_institute`, `br_test_bvi`, `usr_test_bvi_001`) exclusively.

---

## 2. Global System Architecture & Distributed Block Diagram

### 2.1 Macro Topology Overview
PaperGrade AI separates concerns across three primary network tiers:
1. **Client Tier (Vercel Edge):** Next.js 14 App Router, Web Workers for client-side PDF downscaling and assembly, PDF.js HTML5 Canvas streaming, Supabase Realtime WebSocket listeners, and Google Identity Services sign-in.
2. **Application & Ingestion Tier (GigaNodes EPYC VPS):** FastAPI running on Python 3.11 behind Cloudflare at `api.papergradeai.in`, deployed by GitHub Actions over SSH and supervised by systemd. It orchestrates HMAC pre-signed direct upload handshakes, sub-millisecond ETag conditional caching, PyMuPDF structural bounds validation, and on-demand worker threads.
3. **Data & Storage Tier (Supabase, Cloudflare R2 / Cloudinary, Google Drive):** PostgreSQL 15 accessed via PgBouncer transaction pooling (`:6543`) for relational state; Cloudflare R2 (or Cloudinary) for zero-RAM binary PDF and vector asset delivery; optional student-owned Google Drive for flat-folder graded-PDF archives.

### 2.2 Distributed Block Diagram

```mermaid
flowchart TB
    subgraph ClientTier["Client Tier (Next.js 14 App Router / Vercel Edge)"]
        direction TB
        AdminApp["Root Admin Dashboard\n(/admin/tenancy, /admin/reports)"]
        ManagerApp["Branch Workspace & Studio\n(/exams, /batches, /grading)"]
        StudentApp["Student PWA Mobile Portal\n(/student/portal, /student/exams)"]
        CanvasApp["Spatial Document Canvas\n(Pattern B Canvas Streaming & CSS Clipping)"]
        WebWorker["Web Worker PDF Pipeline\n(Adaptive 1920px Canvas Downscaling)"]
    end

    subgraph EdgeCDN["Edge & Direct-to-Cloud Storage Tier"]
        Cloudinary["Cloudflare R2 (Primary) / Cloudinary\n(Direct HMAC-SHA Ingestion & Signed Streaming)"]
        SupabaseRT["Supabase Realtime Cluster\n(Logical Replication WebSockets :443)"]
        VAPID["W3C Web Push Gateway\n(Google FCM / Apple APNs / Mozilla)"]
        GoogleDrive["Student Google Drive BYOS\n(drive.file, flat PaperGrade AI/<Subject> folders)"]
    end

    subgraph APITier["FastAPI Application Cluster (:8000)"]
        direction TB
        MW_CORS["CORS & Request Profiling Middleware"]
        MW_Auth["JWT & Role Authorization Guard (7-Day Sessions)"]
        
        subgraph Routers["FastAPI Routers (15 Dedicated Domains)"]
            R_Auth["auth.py (JWT, OTP Recovery, Session Ledger)"]
            R_OAuth["oauth.py (Google Identity & Drive BYOS)"]
            R_Tenancy["tenancy.py (Institutes, Branches, Subjects, Batches)"]
            R_Exams["exams.py (Exams, Key Upload, Rubric Approval, Publishing)"]
            R_Subs["submissions.py (Direct CDN Upload, Validation, Purge)"]
            R_Grading["grading.py (Overrides, Bbox Edits, Re-evaluations)"]
            R_Reval["revaluation.py (7-Day Disputes & Zero-AI Resolution)"]
            R_Windows["windows.py (Timed Windows, Hard-Close, Grace)"]
            R_Reports["reports.py (Issue Tickets & Screenshots)"]
            R_Exports["exports.py (CSV, Vector Graded PDF, Batch ZIP)"]
            R_Notifs["notifications.py (Push & In-App Center)"]
            R_Students["students.py (Unified ETag 304 Portal State)"]
            R_Analytics["analytics.py (Telemetry, Quotas, Feasibility)"]
            R_Storage["storage.py (Pre-Signed GET/PUT URLs)"]
            R_Contact["contact.py (Public Pilot Inquiries)"]
        end
    end

    subgraph ServiceTier["Core Business Logic Domain"]
        direction TB
        S_Grading["GradingService (Invariants, Best-of-N, Audit Trail)"]
        S_Exam["ExamService (Lifecycle State Machine & Cascade Delete)"]
        S_PDF["PDFService (PyMuPDF Vector Overlays, Bounds Check)"]
        S_Storage["StorageService (Cloudinary, Cloudflare R2, Local)"]
        S_Retention["RetentionService (15-Day TTL Post-Grading Purge Engine)"]
        S_Notif["NotificationService (WebPush, In-App Drawer, Daemon Pruning)"]
        S_Portal["PortalStateEpochManager (Sub-0.2ms RAM Version Vectors)"]
    end

    subgraph WorkerPool["On-Demand Evaluation Worker (Dormant by Default)"]
        direction TB
        PW_Master["PersistentQueueWorker\n(DORMANT / STARTING / ACTIVE / DRAINING)"]
        PW_Lock["Atomic DB Row-Level Claiming (SKIP LOCKED)"]
        PW_Heartbeat["30-Minute Safety Heartbeat\n(Detects Orphaned QUEUED Jobs)"]
        PW_Watchdog["60s Watchdog Thread\n(15-Minute Stale Job Recovery)"]
        PW_Cooldown["Quota Backoff Manager (30s Cooldown on 429)"]
    end

    subgraph AIEngine["AI Inference Cluster (Google GenAI Python SDK)"]
        direction TB
        GeminiClient["GeminiGradingClient (100-Key Scanning Failover Ring)"]
        PrimaryModel["gemini-3.8-flash (Primary, max output configured in grading client)"]
        Fallback1["gemini-3.6-flash (Tier 1 Fallback)"]
        Fallback2["gemini-3.5-flash (Tier 2 Fallback)"]
        ReevalModel["gemini-3.5-flash-lite (Targeted Single-Answer Re-eval)"]
        StreamHealer["_repair_truncated_json (Structural Buffer Repair)"]
    end

    subgraph DataTier["Database Tier (Supabase PostgreSQL 15)"]
        PG_Pooler["Supavisor / PgBouncer Transaction Pooler (:6543)\n(QueuePool: 20 base + 20 overflow, 5s checkout, 900s recycle)"]
        Tables["27 Normalized Relational Tables Across 6 Domains"]
    end

    %% Client Interactions
    ClientTier <-->|"REST API / HTTPS / Bearer JWT"| APITier
    StudentApp -->|"Direct Pre-Signed Multipart POST (0 Server RAM)"| Cloudinary
    CanvasApp <-->|"HTTP 307 or JSON Pre-Signed CDN URLs"| Cloudinary
    ClientTier <-->|"WebSocket Realtime Events"| SupabaseRT
    ServiceTier -.->|"Optional graded-PDF archive (drive.file)"| GoogleDrive
    
    %% API & Services
    APITier --> ServiceTier
    ServiceTier --> DataTier
    ServiceTier <--> EdgeCDN
    
    %% Workers & AI Engine
    WorkerPool --> ServiceTier
    WorkerPool --> GeminiClient
    GeminiClient --> PrimaryModel
    PrimaryModel -.->|"429 Resource Exhausted"| Fallback1
    Fallback1 -.-> Fallback2
    GeminiClient --> StreamHealer

    %% Database Connections
    PG_Pooler --> Tables
    ServiceTier --> PG_Pooler
```

### 2.3 System Component Matrix

| Subsystem | Primary Technologies | Operational Mandate |
| :--- | :--- | :--- |
| **Frontend UI** | Next.js 14 (App Router), React 18, Tailwind CSS, Lucide Icons, NumberFlow | Responsive spatial inspection canvas, mobile PWA student portal, Notion-grade warm/obsidian theme context, animated KPI counters. |
| **Document Engine** | Web Worker, `OffscreenCanvas`, `pdf-lib`, PDF.js, PyMuPDF (`fitz`) | Client-side 1920px image downscaling, upright PDF compilation, client-side canvas streaming, vector annotations. |
| **Backend API** | Python 3.11, FastAPI, Pydantic v2, Uvicorn, systemd | High-throughput REST endpoints, HMAC-SHA upload signing, role authorization, ETag 304 fast paths. |
| **Database** | PostgreSQL 15 (Supabase), PgBouncer (`:6543`), SQLAlchemy 2.0 | LIFO `QueuePool` (20 + 20 overflow), composite B-tree indexing, Alembic migrations, 28 normalized tables across 6 domains. |
| **Background Daemons**| Python `threading.Thread`, on-demand state machine, watchdog timer | No continuous queue polling while dormant; explicit wake via `start-evaluation`; 30-minute safety heartbeat; 15-minute stale-job recovery. |
| **AI Inference** | Google GenAI SDK (`google-genai`), Gemini Flash model tiers | Single-pass multimodal grading, configurable API-key pool (up to 100 keys supported; active pool defaults to 5), configured output-token limit, anti-parametric verification. |
| **Storage Tier** | Cloudflare R2 (primary), Cloudinary, Local SSD buffer, Google Drive BYOS | Pre-signed upload/download streaming, zero-server-RAM delivery, 15-day TTL purge, flat student-owned Drive archives. |
| **Identity & Email** | JWT, Google Identity Services, OAuth 2.0, Brevo | 14-day sliding sessions with silent refresh and server-side session ledger, email-first OTP recovery (synthetic/test domains blocked), Google sign-in, Drive consent and upstream revocation. |

---

## 3. Multi-Tenant Hierarchy & Strict RBAC Security Matrix

### 3.1 Four-Tier Tenancy Scoping
PaperGrade AI enforces strict logical data isolation across an enterprise educational hierarchy:
$$\text{Institutes} \longrightarrow \text{Branches} \longrightarrow \text{Batches} \longrightarrow \text{Students}$$

```mermaid
graph TD
    Inst["Institute (Root Tenant)\ne.g. Apex Coaching Institute"]
    Inst --> BranchA["Branch: North Campus (BVI)"]
    Inst --> BranchB["Branch: South Campus (THN)"]
    BranchA --> BatchA1["Batch: 12th CET - Engineering"]
    BranchA --> BatchA2["Batch: 12th JEE - Advanced"]
    BranchB --> BatchB1["Batch: 11th Foundation"]
    BatchA1 --> Student1["Student: C25-BVI-001"]
    BatchA1 --> Student2["Student: C25-BVI-002"]
```

1. **Institutes (`institutes`):** The top-level institutional customer entity (e.g. *"CATCH 25"*). Scopes all branches, curricula, staff, and student accounts.
2. **Branches (`branches`):** Physical campuses or regional centers. Each campus maintains isolated classrooms, physical roll sequence numbers, and localized manager accounts.
3. **Batches (`batches`):** Academic cohorts grouped by year and target examination (e.g. *"12th CET-1"*).
4. **Students (`students`):** Enrolled learners with system-generated atomic roll numbers, unique 6-digit claim IDs, and individual submission histories.

### 3.2 Role Separation Matrix & Responsibilities

| Role Key | Real-World Identity | Operational Scope | Core Responsibilities |
| :--- | :--- | :--- | :--- |
| **`ROOT_ADMIN`** | System Architect / Board Director | Global (All Tenants) | Provisions institutes, uploads official answer keys, approves immutable rubrics, manages global Gemini API keys, triggers cascade purges. |
| **`INSTITUTE_DIRECTOR`** | Academic Managing Director | Institute-Wide | Exercises administrative oversight across all branches under their institute. Uses the dynamic Branch Switcher to inspect campus performance without cross-tenant leakage. |
| **`BRANCH_MANAGER`** | Campus Principal / Head Proctor | Branch-Scoped | Schedules local exams, opens timed submission windows, monitors batch queues, reviews flagged papers, performs manual score overrides, resolves revaluation appeals. **Strictly forbidden from viewing or uploading official answer keys.** |
| **`STUDENT`** | Enrolled Learner | Personal Records Only | Tracks exam windows via real-time PWA countdown timers, captures and submits answer sheets directly to CDN, views vector-annotated graded PDFs post-publication, files 7-day revaluation appeals. |

### 3.3 Institute Director & Multi-Branch Campus Switching
In enterprise coaching networks, educational directors oversee multiple physical branches. 
- **Compound Scoping:** In `backend/app/routers/tenancy.py` and `backend/app/routers/exams.py`, user authentication tokens verify both `institute_id` and `branch_id`.
- **Dynamic Context Switching:** An `INSTITUTE_DIRECTOR` possesses an explicit `institute_id` with an optional `branch_id`. The frontend header renders a high-speed branch switcher (`TenantContext.tsx`). Directors can switch between campuses seamlessly; the backend verifies that the requested campus belongs to their authorized `institute_id` before yielding data.

### 3.4 Exhaustive Access Control Matrix

| System Domain / Action | Root Admin | Institute Director | Branch Manager | Student | Backend Enforcement Dependency |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Provision Institutes & Branches** |  | ❌ | ❌ | ❌ | `require_root_admin` |
| **Switch Active Branch Context** |  |  | ❌ | ❌ | Validates `branch.institute_id == user.institute_id` |
| **Upload Question Papers** |  |  |  | ❌ | Branch-scoped query validation |
| **Upload Official Answer Keys** |  | ❌ | ❌ | ❌ | Restricted endpoint (`require_root_admin`) |
| **Approve / Unlock Rubrics** |  | ❌ | ❌ | ❌ | Immutable evaluation lock (`require_root_admin`) |
| **Open / Close Submission Windows** |  |  |  | ❌ | `require_branch_manager` |
| **Direct CDN Student Ingestion** | ❌ | ❌ | ❌ |  | Timed check against active window & BOLA roll validation |
| **Trigger Batch AI Grading** |  |  |  | ❌ | Requires approved rubric (`is_approved = 1`) |
| **Execute Manual Teacher Override** |  |  |  | ❌ | Mandatory immutable entry in `audit_logs` |
| **Publish Exam Results** |  |  |  | ❌ | Toggles `is_published = 1`, triggers notifications |
| **View Graded Vector PDF** |  |  |  |  | Blocked for students until `is_published == 1` |
| **File 7-Day Revaluation Appeal** | ❌ | ❌ | ❌ |  | Validates `now <= published_at + 7 days` |
| **Resolve Revaluation Dispute** |  |  |  | ❌ | Zero-AI human teacher review requirement |
| **Trigger 15-Day Storage Purge** |  | ❌ | ❌ | ❌ | Automated background service (`retention_service.py`) |
| **Cascade Tenant Deletion** |  | ❌ | ❌ | ❌ | Multi-table cascade scrub with 7-day recovery grace |

---

## 4. Client-Side Ingestion & Direct Cloud CDN Signed Upload Pipeline

### 4.1 Mobile Photo Capture & Web Worker Document Pipeline
Students frequently capture handwritten answer scripts using mobile cameras under poor lighting or varying angles. In `frontend/src/app/student/portal/page.tsx`:
- **Fast Path:** If a student selects a single pre-existing PDF, compilation is bypassed entirely, and the document is prepared for immediate upload.
- **Multi-Page Image Path:** When students capture 2 to 15 camera photos, processing is offloaded to a dedicated background Web Worker (`frontend/src/workers/pdfWorker.ts`) via `assembleFilesToCanonicalPdf()`.
- **Zero-Copy Memory Transfer:** Files are converted into `ArrayBuffer` objects and passed via the postMessage transfer list:
  ```typescript
  const transferables = files.map((f) => f.buffer);
  worker.postMessage({ type: "ASSEMBLE", payload: { files, options } }, transferables);
  ```
  Transferring buffer ownership guarantees zero memory duplication on the main JavaScript thread, keeping the UI at 60 FPS and preventing timer freezes.

### 4.2 Adaptive 1920px Canvas Downscaling & Explicit GPU Texture Reclamation
Raw smartphone camera photos range from 12MP to 48MP (6MB–12MB each). Uploading 5 uncompressed photos requires 30MB–60MB of mobile data.
In `pdfWorker.ts` (`compressImageInWorker`):
1. **Asynchronous Decoding:** `createImageBitmap(blob)` rapidly decodes raw image bytes off the main thread.
2. **Proportional Resizing:** Constrains dimensions so that neither width nor height exceeds `maxDimension = 1920px`:
   $$\text{scale} = \min\left(1.0, \; \frac{1920}{\max(\text{width}, \text{height})}\right)$$
   *Pedagogical Rationale:* A 1920px vertical height corresponds to ~200 DPI for standard A4 answer sheets—sufficient for intricate handwriting strokes, subscript/superscript recognition, and diagram grading, while shrinking raw file size by 85–95%.
3. **OffscreenCanvas JPEG Blit:** An `OffscreenCanvas` is filled with pure white (`#ffffff`) to prevent black alpha-channel artifacts, and the bitmap is drawn scaled. Encoded via `canvas.convertToBlob({ type: "image/jpeg", quality: 0.80 })`.
4. **Explicit GPU Buffer Reclamation:** Unmanaged textures are freed immediately:
   ```typescript
   canvas.width = 0;
   canvas.height = 0;
   bitmap.close();
   ```
   This prevents mobile Safari and Android WebViews from exceeding browser tab memory allocations.

### 4.3 Canonical PDF Assembly via `pdf-lib`
In `pdfWorker.ts`:
- A new document is initialized via `PDFDocument.create()`.
- Downscaled JPEG byte streams are embedded via `pdfDoc.embedJpg(jpegBytes)` and attached to pages matching the exact image aspect ratio.
- Object streams are packed via `pdfDoc.save({ useObjectStreams: true })`, producing a canonical PDF between 1.1MB and 1.6MB for a typical 5-page submission.
- The compiled buffer is transferred back to the main thread via zero-copy transfer.

### 4.4 The 3-Step Direct Cloud CDN Signed Upload Protocol

```
+---------------+              +--------------------+              +------------------------+
| Student Client|              |  FastAPI Backend   |              | Cloudinary CDN / R2    |
+---------------+              +--------------------+              +------------------------+
        |                                |                                     |
        | 1. POST /request-upload        |                                     |
        |------------------------------->| (Validate window, BOLA, batch)      |
        |                                | (Generate HMAC-SHA signature)       |
        | 2. Signed upload ticket        |                                     |
        |<-------------------------------|                                     |
        |                                                                      |
        | 3. Direct Multipart POST (File binary + HMAC parameters)             |
        |--------------------------------------------------------------------->|
        | 4. 200 OK Response (Public ID, ETag, Asset URL)                      |
        |<---------------------------------------------------------------------|
        |                                |                                     |
        | 5. POST /confirm-upload        |                                     |
        |------------------------------->| (Verify asset via HEAD request)     |
        |                                | (PyMuPDF bounds: <=15p, <=7MB)      |
        |                                | (Atomic supersede & bump epoch)     |
        | 6. Confirmation & 200 OK       |                                     |
        |<-------------------------------|                                     |
```

#### Step 1: Pre-Authorization & HMAC Signature Handshake
- **Route:** `POST /api/submissions/{exam_id}/request-upload` (`backend/app/routers/submissions.py`).
- **Enforcements:**
  1. **BOLA Check:** Verifies student role ownership (`clean_roll == current_user.roll_number`).
  2. **Active Window Check:** Verifies submission window is currently `OPEN` and not expired.
  3. **Batch Restriction:** Confirms student enrollment in assigned batches when `batch_scope != 'ALL'`.
- **HMAC Signature Generation (`storage.py`):**
  Generates an authorization payload signed with the cloud storage API secret:
  ```python
  params_to_sign = {"public_id": destination_key, "timestamp": timestamp}
  signature = cloudinary.utils.api_sign_request(params_to_sign, api_secret)
  ```
  Returns the signed endpoint URL, public ID, API key, and HMAC signature (`is_direct_cloud: True`).

#### Step 2: Direct Client POST to Cloud CDN (Zero Server RAM)
- The browser constructs a `FormData` object containing the HMAC parameters and the compiled canonical PDF.
- The browser dispatches the binary payload directly to `https://api.cloudinary.com/v1_1/{cloud_name}/raw/upload` (or directly via S3v4 signed PUT to Cloudflare R2).
- **RAM Impact:** **0 bytes** of binary stream pass through the FastAPI backend process.

#### Step 3: Registration & PyMuPDF Structural Validation
- **Route:** `POST /api/submissions/{exam_id}/confirm-upload` (`backend/app/routers/submissions.py`).
- **Validation Pipeline:**
  1. Probes cloud storage via an HTTP `HEAD` request (`storage.file_exists(storage_key)`).
  2. Downloads the file header to verify size ($\le 7\text{ MB}$).
  3. Validates document integrity via PyMuPDF (`fitz.open()`) and verifies page count ($\le 15\text{ pages}$).
  4. **Atomic Replacement (`_purge_and_replace_previous_submissions`):** If a student re-submits within the window, previous raw and annotated PDFs are deleted from cloud storage, older database records are superseded, and the new record is marked `UPLOADED`.
  5. Bumps user epoch via `PortalStateEpochManager.bump_user(student_id)`.

### 4.5 Server OOM Elimination & Mathematical Memory Proofs

```
TRADITIONAL PROXY ARCHITECTURE (Catastrophic Server OOM Crash):
250 concurrent uploads * 12 MB raw photos = 3,000 MB buffer in FastAPI RAM
Result: Linux kernel OOM killer terminates backend process (SIGKILL 137).

PAPERGRADE AI DIRECT CDN ARCHITECTURE (Guaranteed Stability):
250 concurrent uploads * 0 bytes in server RAM = 0 MB buffer in FastAPI RAM
Result: Backend processes only two 1 KB JSON handshake tickets. RAM remains flat (< 180 MB).
```

$$\text{Traditional Memory Consumption} = N \times S_{\text{upload}} \times M_{\text{buffer}}$$
- With $N = 250$ students uploading 12MB scans with multipart chunk buffering ($M = 2$), required server memory is:
  $$250 \times 12\text{ MB} \times 2 = 6,000\text{ MB (6 GB RAM)}$$
  On a 512MB–1GB cloud container, this causes an immediate OS Out-Of-Memory kill (`SIGKILL 137`).
- **PaperGrade AI Architecture:**
  $$250 \times 0\text{ bytes} = 0\text{ MB}$$
  The backend handles only lightweight JSON metadata requests ($< 1\text{ KB}$ each). Server memory stays constant at steady-state baseline (~178MB), completely eliminating OOM risks.

### 4.6 Fallback Multipart Ingestion Path
If an adblocker, strict firewall, or network proxy blocks direct CDN uploads, the client automatically falls back to `POST /api/submissions/{exam_id}/upload-single`. The backend validates that the payload is a pre-compiled canonical PDF ($\le 15$ pages, $\le 7$MB) and processes it safely through the local SSD buffer.

---

## 5. Pattern B: Client-Side PDF.js Canvas Streaming & Dynamic CSS Clipping

### 5.1 Zero-RAM PDF Delivery via Pre-Signed URL
When viewing graded scripts or answer sheets in the spatial document viewer:
- The client requests `GET /api/submissions/{id}/pdf`.
- The backend verifies role permissions and document retention status.
- Instead of downloading the PDF into backend RAM and streaming bytes to the client, the backend resolves a pre-signed storage URL and either:
  1. Returns an **HTTP 307 Temporary Redirect** to that URL (default), or
  2. Returns `{"url": "...", "direct": true}` when `?format=json` is requested. The frontend uses JSON mode for cross-origin PDF.js fetches to avoid the redirect changing the request origin to `null`.
  ```python
  if format == "json":
      return {"url": download_url, "direct": True}
  return RedirectResponse(url=download_url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
  ```
- If storage cannot issue a signed URL, the endpoint degrades to a local `FileResponse` (or `{"url": None, "direct": False}` in JSON mode).
- In every path, zero PDF bytes buffer in the FastAPI process.

### 5.2 High-DPI Canvas Rendering Pipeline
In `frontend/src/components/PdfPageView.tsx`:
1. **Document Loading:** `pdfCache.getDocument(key, url)` loads the document using PDF.js.
2. **Device Pixel Ratio Scaling:** Calculates high-resolution dimensions for crisp retina text:
   ```typescript
   const pixelRatio = window.devicePixelRatio || 1;
   const renderWidth = Math.max(800, targetWidth) * Math.min(2, pixelRatio);
   const scale = renderWidth / unscaledViewport.width;
   const viewport = page.getViewport({ scale });
   ```
   Internal canvas pixels match the physical screen display, while CSS styles scale responsively (`w-full h-full`), ensuring crystal-clear cursive handwriting rendering.
3. **Cancellation Safety:** Rapid page flipping cancels active render tasks via `currentRenderTask.cancel()`, cleanly suppressing `RenderingCancelledException` to avoid GPU memory leaks.

### 5.3 Bounded LRU Document & Page Canvas Cache (`pdfCache.ts`)
- **Document Cache Limit:** Caches a maximum of 2 documents (`MAX_DOCS = 2`). Opening a third evicts the oldest via `doc.destroy()`.
- **Page Canvas Cache Limit:** Caches a maximum of 6 rendered canvases (`MAX_PAGE_CANVASES = 6`).
- **Explicit Memory Zeroing:** Evicted canvases have their dimensions set to 0 (`canvas.width = 0; canvas.height = 0;`), forcing browser rendering engines (WebKit/Blink) to immediately drop backing GPU raster buffers.

### 5.4 Client-Side Question Crop Rendering (`ClippedAnswerCrop.tsx`)
Rather than slicing answer bounding boxes on the server with PyMuPDF, saving PNG crops to disk, and uploading thousands of crop files to Cloudinary (which caused the Nov 15 OOM crash):
- **Pattern B Execution:** Zero crop files are generated on the server.
- **Client Canvas Blit:** For any evaluated question with normalized bounding box $\{x, y, w, h\} \in [0.0, 1.0]$:
  ```typescript
  const s_x = Math.floor(x * pageCanvas.width);
  const s_y = Math.floor(y * pageCanvas.height);
  const s_w = Math.floor(w * pageCanvas.width);
  const s_h = Math.floor(h * pageCanvas.height);
  destCanvas.width = s_w;
  destCanvas.height = s_h;
  ctx.drawImage(pageCanvas, s_x, s_y, s_w, s_h, 0, 0, s_w, s_h);
  ```
- **Performance:** **0 ms network latency**, 0 bytes cloud storage, 0 server CPU.
- **CSS Clipping Fallback:** If canvas extraction is unsupported, the component renders the parent page inside an overflow-hidden container with negative CSS margins, letting the browser GPU clip to the exact bounding box.

---

## 6. Sub-Millisecond ETag 304 Fast-Path & Realtime Architecture

### 6.1 The Polling Load Challenge & Connection Starvation
During live exams, 300+ students on the portal poll for window status updates every 20 seconds. In standard architectures, 900 queries per minute executing multi-table joins quickly exhaust database connection pools.

### 6.2 `PortalStateEpochManager` RAM Version Vectors & Weak ETags
In `backend/app/services/portal_cache.py`, the backend maintains thread-safe in-memory version vectors:
- `_global_epoch`: Incremented on system-wide updates.
- `_branch_epochs: Dict[str, int]`: Incremented whenever an exam is created, published, or a window opens/closes in a specific branch.
- `_user_epochs: Dict[str, int]`: Incremented when an individual student submits or appeals.
- **Weak ETag Format:**
  $$\text{ETag} = W/"\{global\}-\{branch\}-\{user\}"$$

### 6.3 Sub-0.2ms Conditional Evaluation Flow
1. Client polls `GET /api/student/portal-state` with `If-None-Match: W/"..."`.
2. In `backend/app/routers/students.py`:
   ```python
   current_etag = PortalStateEpochManager.get_etag(branch_id=branch_id, user_id=user_id)
   if if_none_match and if_none_match.strip() == current_etag:
       return Response(status_code=status.HTTP_304_NOT_MODIFIED)
   ```
3. **Performance:** Returns HTTP 304 in **$< 0.2\text{ ms}$** without querying the database or checking out a connection pool slot.
4. **Client Zero-Parse Return:** When receiving HTTP 304, `frontend/src/lib/api.ts` immediately returns its in-memory cached state object, bypassing JSON parsing and redundant React re-renders.

### 6.4 Supabase Realtime Logical Replication WebSockets
For instantaneous alert delivery without polling latency:
- In `supabase_schema.sql`, the `notifications` table is registered in the Supabase logical replication publication:
  ```sql
  ALTER PUBLICATION supabase_realtime ADD TABLE notifications;
  ALTER TABLE notifications REPLICA IDENTITY FULL;
  ```
- The frontend client (`NotificationContext.tsx`) establishes a persistent WebSocket connection to `@supabase/supabase-js`, listening on channel `notifs_{userId}`.
- Alerts (window openings, grade releases) arrive over WebSockets in **$< 50\text{ ms}$**.

### 6.5 Page Visibility Adaptive Polling & W3C WebPush Integration
- **Adaptive Heartbeat:** When the WebSocket is active, HTTP polling interval relaxes to a 60-second gentle heartbeat. If the WebSocket drops, it adapts to 30 seconds.
- **Page Visibility API:** If the user minimizes the browser tab or locks their phone screen (`document.visibilityState === 'hidden'`), polling pauses completely, reducing background server requests by ~84%.
- **W3C Web Push (Closed-App Alerts):** Dispatches VAPID-encrypted push packets via `pywebpush` directly to Google FCM, Apple APNs, or Mozilla gateways, waking mobile PWA devices even when the browser is completely closed.

---

## 7. On-Demand Evaluation Worker Engine

### 7.1 Dormant/Active State Machine (`PersistentQueueWorker`)
The grading engine is an on-demand thread pool in `backend/app/worker/queue_worker.py`, not an always-running daemon:
- **`DORMANT`:** Zero evaluation worker threads and no continuous queue polling. This is the default state at boot and after a queue drain; a separate low-frequency safety heartbeat checks for orphaned work.
- **`STARTING`:** Threads spin up and stale jobs older than 15 minutes are recovered.
- **`ACTIVE`:** Up to `MAX_EVALUATION_WORKERS` threads (default `1`) claim and grade `QUEUED` jobs.
- **`DRAINING`:** No `QUEUED` work remains; in-flight jobs finish, then the pool returns to `DORMANT` and joins its threads.
- **Wake Sources:** `POST /api/exams/{id}/start-evaluation` calls `wake_up()` after enqueuing papers; FastAPI lifespan also wakes the worker at startup **only if** `has_pending_jobs()` finds unfinished work.
- **Spacing:** A guaranteed **4.12-second inter-request delay** keeps the free-tier 15 RPM ceiling intact.

### 7.2 Atomic Row Locking via PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED`
To prevent race conditions where multiple worker threads claim the same student paper:
```sql
SELECT id, submission_id, exam_id 
FROM evaluation_queue 
WHERE status = 'QUEUED' 
ORDER BY priority ASC, created_at ASC 
LIMIT 1 
FOR UPDATE SKIP LOCKED;
```
Concurrent worker threads immediately skip rows locked by sibling workers, guaranteeing zero lock contention and strict FIFO order.

### 7.3 Watchdog & 30-Minute Safety Heartbeat (15-Minute Stale Recovery)
If a container restarts, crashes, or deploys while an evaluation is in progress:
- **Active Watchdog:** While `ACTIVE` or `DRAINING`, a watchdog wakes every 60 seconds and scans for jobs stuck in `PROCESSING` whose `updated_at` is older than **15 minutes**:
  ```sql
  SELECT submission_id FROM evaluation_queue 
  WHERE status = 'PROCESSING' AND updated_at < NOW() - INTERVAL '15 minutes';
  ```
- **Safety Heartbeat:** A separate thread runs every **30 minutes** even while `DORMANT`. If it finds orphaned `QUEUED` jobs, it self-heals by calling `wake_up()`. If there is no work, it performs a single lightweight query and returns to sleep.
- Recovered jobs return to `QUEUED`, `retry_count` is incremented, and an administrative alert is logged.

### 7.4 429 Quota Exhaustion Circuit Breaker & Exponential Backoff
When Google Gemini returns HTTP 429 across all configured API keys:
- The worker does **not** fail the job.
- Resets submission status to `QUEUED` with `retry_count = 0`.
- Enforces a mandatory **30-second cooldown period** before resuming polling, allowing remote API rate-limit windows to reset without burning retry allowances.

### 7.5 Lifespan Management & Memory Bounds (VPS Sizing)

| Deployment Environment | RAM Allocation | CPU Allocation | Max Worker Threads | Concurrency Ceiling | Operational Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **GigaNodes EPYC VPS (Production)** | 2,048 MB (2 GB) | 1.0 Dedicated EPYC | **1 (default)** | 100+ Concurrent Students | Base memory ~178MB. Dormant worker costs 0 polling bytes; raise `MAX_EVALUATION_WORKERS` only after measuring headroom. |
| **Dedicated Node** | 4,096 MB (4 GB) | 2.0 Dedicated EPYC | **4–6** | 250+ Concurrent Students | Enterprise campus capacity. Simultaneous batch evaluation across multiple exams. |
| **Local Development** | Host RAM | Shared | **1** | Functional testing | SQLite fallback at `backend/data/papergrade.db`; no production throughput guarantees. |

### 7.6 Asynchronous Background Notification & Audit Pruning
- **Table Size Maintenance:** Whenever notifications are generated, an asynchronous background thread runs `prune_all_notifications(keep_limit=50)`.
- Using SQL window functions, it deletes notifications older than the top 50 per user, preventing bloated auth tables.
- Expired password reset tokens and 7-day soft-deleted institutes past recovery windows are swept and purged automatically.

---

## 8. The AI Engine & Google Gemini Multimodal Pipeline

### 8.1 Zero-OCR Multimodal Vision Paradigm
Traditional evaluation architectures run images through OCR engines (Tesseract, cloud vision APIs) and send extracted raw text to an LLM. This leads to severe errors: cursive handwriting is garbled, mathematical formulas ($x^2, \int, \frac{a}{b}$) lose formatting, diagrams are lost, and crossed-out work is treated as valid text.
- **PaperGrade AI Paradigm:** The raw multi-page scanned PDF is passed directly to Google Gemini's multimodal vision encoder alongside the official Question Paper and Approved Rubric.
- The model evaluates handwriting, crossed-out attempts, margin calculations, and circuit/geometry diagrams simultaneously with full visual context.

### 8.2 The 100-Key Scanning Failover Ring & Active Pool Rotation
Google AI Studio free and Tier-1 developer tiers enforce strict RPM and RPD limits. To ensure uninterrupted batch grading:
- **100-Key Scanning:** At startup, `backend/app/gemini/client.py` scans environment variables for up to 100 API keys:
  `GEMINI_API_KEY`, `GEMINI_API_KEY_2`, ..., `GEMINI_API_KEY_100`, plus comma-separated `GEMINI_API_KEYS`.
- **5-Key Active Pool:** Populates an active pool of up to 5 concurrent keys.
- **Pacing Delay:** Enforces a minimum **4.12-second inter-request delay** between calls on the same key to respect per-minute quotas.
- **Two-Tier Cooldown Tracking:**
  1. *Key-Model Cooldown (120 seconds):* If Key A hits 429 on `gemini-3.8-flash`, it enters a 120s cooldown for that specific model while remaining eligible for fallback models.
  2. *Global Model Cooldown (180 seconds):* If all active keys hit 429 on a model, that model enters a 180s global backoff.
- **GCP Paid Service Account Cascade:** If configured, enterprise service account credentials (`GOOGLE_APPLICATION_CREDENTIALS`) act as the final failover tier.

### 8.3 3-Tier Full-Flash Model Cascade (3.8 $\to$ 3.6 $\to$ 3.5)
If the primary model exhausts quota across all keys, evaluation cascades down a strict 3-tier full-Flash hierarchy:
$$\text{gemini-3.8-flash (Primary)} \longrightarrow \text{gemini-3.6-flash (Tier 1 Fallback)} \longrightarrow \text{gemini-3.5-flash (Tier 2 Fallback)}$$

- **Strict Exclusion of Lite/1.5 Models for Primary Grading:** Lightweight models (`gemini-3.5-flash-lite`, `gemini-1.5-flash`) are **strictly prohibited** from full paper evaluation. Empirical tests proved they suffer from hallucinated arithmetic, missed cursive derivations, and 8,192 token truncation.
- **Targeted Single-Answer Re-eval:** For isolated question re-evaluations (`POST /api/grading/answers/{sub_id}/{ans_id}/reevaluate`), where the payload is small, the client uses `gemini-3.5-flash-lite` (falling back to `gemini-3.5-flash`) with `max_output_tokens = 8192`.

### 8.4 The 65,536 Output Token Ceiling & Thinking Budget Allocation
- **Thinking Budget:** Configured with `thinking_budget = 2048` tokens (`GEMINI_THINKING_BUDGET`), providing sufficient reasoning capacity for multi-step physics and mathematics derivations without exhausting token windows.
- **The 65,536 Token Ceiling:** Full-paper multimodal evaluations evaluating 15–20 questions across 8–10 pages require 9,000 to 14,000 output tokens. Standard 8,192 token ceilings cause silent mid-JSON truncation. The grading engine enforces `max_output_tokens = 65536` with `temperature = 0.0`.

### 8.5 The Self-Healing JSON Stream Buffer (`_repair_truncated_json`)
If a network interruption truncates a JSON response stream, the client repairs it before Pydantic parsing:
```python
def _repair_truncated_json(json_str: str) -> str:
    # Tracks quotation marks, ignores escaped quotes, auto-closes unclosed brackets and braces
```
This self-healing buffer prevents discarding already-evaluated questions if a network drop clips trailing closing braces.

### 8.6 Anti-Parametric Invariant & Prompt Engineering Standards
In `backend/app/gemini/prompts.py`:
- **Anti-Parametric Rule:** The AI is strictly forbidden from completing equations, balancing chemical reactions, or quoting literature from its pre-trained parametric memory. Every mark awarded must be explicitly grounded in the student's physical handwriting.
- **Diagram Serialization:** Diagrams are transcribed into structured semantic tags:
  `[DIAGRAM: TITLE | SKETCH_QUALITY | COMPONENTS_DRAWN | LABELS_PRESENT]`
- **Cursive Disambiguation:** Ambiguous characters (e.g. $v$ vs. $\nu$, $u$ vs. $\mu$, $5$ vs. $S$) are resolved using surrounding dimensional analysis and context.

### 8.7 Deterministic Evidence Kill-Switch & Discrete 0.5-Mark Allocation Rule
- **Deterministic Evidence Kill-Switch:** If the model outputs an ungrounded evidence quote or prefixes an evaluation with `FAIL:`, the backend invariants engine automatically overrides awarded marks to **0.0**, regardless of LLM rationale.
- **Discrete 0.5-Mark Step Rule:** Criteria marks must strictly follow clean 0.5 increments:
  $$\text{Criterion Marks} \in \{0.5, \; 1.0, \; 1.5, \; 2.0, \; 2.5, \; \dots\}$$
  Arbitrary decimals ($0.33, 0.75$) are prohibited.
- **MCQ Single-Criterion Rule:** Multiple Choice Questions evaluate exactly ONE criterion worth full marks: *"Correct option selection"*. Intermediate solving steps are never graded for MCQs, protecting students who solve mentally.

---

## 9. Deterministic Grading & Invariants Engine

### 9.1 Score Clamping & Bottom-Up Criterion Summation
Large language models must never be trusted to calculate arithmetic totals. The `GradingService` (`backend/app/services/grading_service.py`) enforces absolute mathematical determinism:
1. Every individual criterion score is clamped:
   $$\text{awarded\_crit}_i = \max(0.0, \; \min(\text{crit}_i.\text{awarded}, \; \text{crit}_i.\text{max}))$$
2. The question score is summed bottom-up from validated criteria:
   $$\text{raw\_question\_score} = \sum_{i=1}^{M} \text{awarded\_crit}_i$$
3. The question score is clamped against question maximum marks:
   $$\text{final\_question\_score} = \min(\text{raw\_question\_score}, \; \text{question}.\text{max\_marks})$$
4. The exam total is computed strictly by summing validated, non-extra question scores.

### 9.2 The "Best-of-N" Section Option Limit Algorithm
When exams offer optional questions (e.g. *"Section B: Attempt any 4 out of 6 questions"*):

```mermaid
flowchart TD
    Start(["Section B: Attempt Any 4 of 6 Questions"]) --> GradeAll["Evaluate All 6 Attempted Questions"]
    GradeAll --> SortDesc["Sort Answers Descending by Score: score DESC, confidence DESC"]
    SortDesc --> SplitTop{"Rank <= 4"}
    SplitTop -->|"Yes (Top 4 Scores)"| KeepValid["Set is_extra_attempt = 0<br/>Count toward Total Exam Marks"]
    SplitTop -->|"No (Excess 2 Lower Scores)"| FlagExtra["Set is_extra_attempt = 1<br/>Exclude from Total Exam Marks<br/>Tag: 'Optional choice: Best-of-N selected top score'"]
    KeepValid --> SumTotals["Deterministically Recompute Exam Total"]
    FlagExtra --> SumTotals
```

1. All attempted questions in the section are graded independently.
2. Answers are sorted descending by awarded score, then by grading confidence.
3. The top $K$ questions ($K = \text{section.attempt\_limit}$) are flagged `is_extra_attempt = 0` and included in the total.
4. Excess lower-scoring attempts are flagged `is_extra_attempt = 1` and excluded from the total, with explanatory notes displayed on the student report card.

### 9.3 PyMuPDF Vector Annotation Overlay Engine
Rather than rasterizing PDF pages into images and drawing pixels (which balloons file sizes and blurs text), PaperGrade AI applies native **vector annotations**:
- Coordinates $[0, 1]$ are scaled to PDF 72 DPI point dimensions:
  $$\text{rect} = \text{fitz.Rect}(x \cdot W, \; y \cdot H, \; (x + w) \cdot W, \; (y + h) \cdot H)$$
- Vector bounding rectangles are drawn with semantic color coding:
  - 🟢 **Full Marks:** Emerald (`#10B981`)
  - 🟡 **Partial Marks:** Amber (`#F59E0B`)
  - 🔴 **Zero Marks:** Rose (`#EF4444`)
  - 🟣 **Needs Review:** Violet (`#8B5CF6`)
- Vector score badges (e.g. `[Q3: 4.5/5.0]`) and verification stamps are injected directly into the PDF vector layer.

### 9.4 Immutable Teacher Audit Trail Engine
Whenever a teacher modifies marks or adjusts bounding box coordinates:
- The backend writes an immutable entry into `audit_logs` recording:
  $$\{\text{user\_id}, \; \text{submission\_id}, \; \text{question\_id}, \; \text{old\_value}, \; \text{new\_value}, \; \text{reason}, \; \text{timestamp}\}$$
- Sets `submissions.is_manual_override = 1`.
- Total marks and percentages are recomputed deterministically.

### 9.5 7-Day Revaluation Dispute Lifecycle (100% Zero-AI Human Resolution)
- **7-Day Window:** Students can file revaluation disputes on specific questions within 7 calendar days of results publication (`now <= published_at + 7 days`).
- **100% Zero-AI Human Resolution:** Revaluation appeals are resolved exclusively by human teachers and branch managers. AI models are strictly prohibited from resolving student disputes, ensuring pedagogical fairness and accountability.

---

## 10. Unified Hybrid Storage Tier & 15-Day TTL Lifecycle

### 10.1 Storage Abstraction Hierarchy (`storage.py`)
Exposes an abstract interface `StorageService` with runtime implementations:
- **`LocalStorageService`:** Saves assets to `backend/data/` for local development and offline environments.
- **`CloudinaryStorageService`:** CDN for direct HMAC signed uploads, asset storage, and pre-signed download streaming.
- **`CloudflareR2StorageService`:** High-throughput S3-compatible object storage via Cloudflare R2 credentials. Production reports `storage_backend: "r2"`.
- **Google Drive (BYOS):** Not a primary `StorageService` backend. `google_drive_service.py` mirrors published graded PDFs into a student's own Drive after explicit connection (see 10.5).

### 10.2 15-Day Retention Policy (TTL) Architecture & FERPA/GDPR Compliance
To comply with student privacy policies (FERPA/GDPR) and keep cloud storage expenditure near zero:
- **Retention Clock:** `retention_expires_at = graded_at + 15 days`. Unassessed submissions in queue do not decay.
- **Purge Scope:** After 15 days post-grading, raw scanned PDFs, canonical PDFs, and vector-annotated PDFs are unlinked from disk and permanently destroyed in Cloudinary / R2 via Admin APIs.
- **Database Space Recovery:** Bounding box coordinates in `answer_regions` are deleted.
- **Tombstone Flag:** `submissions.is_document_purged` is set to `1`, and path columns are nulled.

### 10.3 Scheduled Storage Purge Daemon Mechanics

```mermaid
sequenceDiagram
    autonumber
    participant Daemon as Scheduled Purge Daemon
    participant API as Submissions Purge API
    participant DB as Supabase PostgreSQL
    participant CDN as Cloud Object Storage (CDN)
    participant Disk as Local SSD Buffer

    Daemon->>API: Trigger Expired Purge Sweep
    API->>DB: Scan for expired submissions (retention_expires_at <= NOW)
    DB-->>API: Return Expired Submissions List
    loop For Each Expired Submission
        API->>Disk: Unlink cached PDF binary
        API->>CDN: Delete raw and annotated PDFs via Admin API
        API->>DB: Delete answer bounding box regions
        API->>DB: Set is_document_purged = 1 and clear storage paths
    end
    API-->>Daemon: Return Purge Summary (Purged Submissions, Reclaimed Bytes)
```

### 10.4 Permanent Academic Grade & Longitudinal BI Archiving
Document purge does **not** equal data loss. Numerical scores, criteria breakdowns, and audit trails remain permanently archived:

| Data Entity | Storage Tier | Retention Lifespan | Academic & BI Purpose |
| :--- | :--- | :--- | :--- |
| **Raw Scanned PDF** | Cloudinary / Local Disk | **15 Days (TTL)** | Temporary grading evidence & student review. |
| **Annotated Graded PDF** | Cloudinary / Local Disk | **15 Days (TTL)** | Downloadable vector report card during verification window. |
| **Numerical Marks & Totals** | PostgreSQL (`submissions`) | **Permanent ($\infty$)** | Official student academic records, GPA calculation, transcripts. |
| **Question-by-Question Breakdown**| PostgreSQL (`answers`) | **Permanent ($\infty$)** | Item difficulty analysis, curriculum defect identification. |
| **Criteria Breakdown & Rubrics** | PostgreSQL (`criterion_scores`)| **Permanent ($\infty$)** | Pedagogical scoring distribution, rubric fairness auditing. |
| **Teacher Override Trail** | PostgreSQL (`audit_logs`) | **Permanent ($\infty$)** | Immutable accountability audit logs for institutional compliance. |
| **LLM Inference Telemetry** | PostgreSQL (`api_usage_events`)| **Permanent ($\infty$)** | Historical cost tracking, latency percentiles, quota planning. |
| **Google Drive Archive** | Student Drive (`drive.file`) | **Until student deletes it** | Optional student-owned copy of the graded PDF; not a system backup. |

### 10.5 Google Drive BYOS: Flat Subject Layout & On-Demand Sync
Students may connect their own Google Drive as a personal archive. This is **Bring Your Own Storage (BYOS)**, not the primary document store:
- **Scope:** `drive.file` only. PaperGrade AI can see and manage only files it created or the student explicitly opened with it; it cannot enumerate the rest of the Drive.
- **Consent & Tokens:** OAuth refresh tokens are encrypted at rest with `GOOGLE_STORAGE_ENCRYPTION_KEY` in `google_storage_connections`. Disconnecting revokes the token upstream with Google before clearing local state, without signing the user out of PaperGrade AI.
- **Flat Folder Contract:** Files are written to `PaperGrade AI/<Subject>/` with **no year, month, exam, or date subfolders**. Subject names are sanitized to alphanumerics, spaces, `-`, and `_`.
- **Deterministic Filenames:** `<roll_number>_<exam_title>_<exam_id_suffix>_Graded.pdf`. Before upload, the service looks up the same filename in the same subject folder, so re-sync updates rather than duplicates.
- **On-Demand Sync:** Archival is triggered per submission (`POST /api/oauth/google/sync-submission/{submission_id}`), not by a background Drive crawler. `published_document_archives` tracks `PENDING / EXPORTED / FAILED / NOT_LINKED`, version number, SHA-256, and the Drive file ID.
- **Quota Telemetry:** `GET /api/oauth/google/storage-quota` reports total Drive usage, the PaperGrade AI footprint, and a low-space warning. The settings UI renders this as a partitioned quota bar.
- **Migration:** `scripts/migrate_gdrive_flat_layout.py` is an idempotent dry-run/apply tool that flattens legacy year/month/exam trees into the subject-folder contract.

---

## 11. Database Architecture & Schema Specification

### 11.1 Supabase PostgreSQL 15 & PgBouncer Transaction Mode (`:6543`)
PaperGrade AI runs on Supabase PostgreSQL 15 accessed via PgBouncer / Supavisor connection pooling in **Transaction Mode (:6543)**:
- **Port Rewriting:** Connection strings pointing to port `:5432` are automatically rewritten to `:6543` in `config.py` and `session.py`.
- **Transaction Mode Rationale:** Physical database connections are held only for the microsecond duration of an active transaction, preventing connection pool exhaustion during concurrent student traffic bursts.

### 11.2 SQLAlchemy 2.0 ORM Configuration & Health Verification
In `backend/app/db/session.py`, PostgreSQL uses a LIFO `QueuePool` to reuse warm TLS connections and avoid repeated WAN handshakes:
```python
engine_kwargs = {
    "poolclass": QueuePool,
    "pool_size": 20,              # DB_POOL_SIZE default
    "max_overflow": 20,           # DB_POOL_MAX_OVERFLOW default → 40 max
    "pool_timeout": 5.0,          # Fail fast instead of queueing indefinitely
    "pool_recycle": 900,          # 15-minute recycle for pooler-side idle drops
    "pool_use_lifo": True,        # Reuse hottest connection first
    "pool_pre_ping": False,       # Pre-ping disabled for transaction-pooler compatibility
}
```
- SQLite uses `check_same_thread=False` and `pool_pre_ping=True`.
- `DB_POOL_TYPE=null` switches to `NullPool` as an escape hatch for pooler compatibility incidents.
- TCP keepalives (`keepalives_idle=30`, `keepalives_interval=10`, `keepalives_count=5`) prevent silent Supabase-side connection drops.
- Schema changes ship as **Alembic migrations** (`backend/alembic/versions`), applied automatically by the VPS deploy workflow before the service restarts.

### 11.3 Atomic Sequence Roll Number Generation (`C25-BVI-001`)
Roll numbers follow an immutable institutional format:
$$\text{Roll Number} = \{\text{INSTITUTE\_CODE}\}-\{\text{BRANCH\_CODE}\}-\{\text{SEQUENCE:03d}\}$$
- **Row-Lock Allocation:** In `backend/app/routers/tenancy.py`, sequences are allocated using PostgreSQL row locks (`SELECT ... FOR UPDATE` on `branches`).
- **Batch Code Deprecation:** The redundant manual `code` column was removed from `batches` via migration, eliminating human entry errors.

### 11.4 Complete Schema Inventory (28 Verified Database Tables) & Master ER Diagram

The 28 tables are grouped into six domains: **tenancy** (institutes, branches, subjects, batches, students), **auth** (users, password reset requests, user sessions), **academic** (exams, exam batches, submission windows, rubric versions), **grading** (submissions, answers, answer regions, criterion scores, evaluation queue, vertex batch runs, revaluation requests), **telemetry** (notifications, push subscriptions, technical reports, audit logs, API usage events, quota settings, experiment benchmarks), and **BYOS** (Google storage connections, published document archives).

```mermaid
erDiagram
    institutes ||--o{ branches : "operates"
    institutes ||--o{ subjects : "defines"
    branches ||--o{ batches : "manages"
    branches ||--o{ users : "employs"
    batches ||--o{ students : "enrolls"
    users ||--o| students : "claims identity"
    users ||--o{ user_sessions : "authenticates"
    users ||--o| google_storage_connections : "connects Drive"
    branches ||--o{ exams : "schedules"
    exams ||--o{ exam_batches : "scopes"
    batches ||--o{ exam_batches : "assigned"
    exams ||--o{ submission_windows : "opens"
    exams ||--o{ rubric_versions : "revises"
    exams ||--o{ submissions : "receives"
    submissions ||--o{ answers : "contains"
    answers ||--o{ criterion_scores : "evaluates"
    answers ||--o{ answer_regions : "localizes"
    submissions ||--o{ evaluation_queue : "enqueues"
    submissions ||--o{ revaluation_requests : "appeals"
    submissions ||--o{ published_document_archives : "archives"
    users ||--o{ notifications : "receives"
    users ||--o{ push_subscriptions : "registers"
    users ||--o{ password_reset_requests : "submits"
    users ||--o{ technical_reports : "files"
    users ||--o{ audit_logs : "records"
    exams ||--o{ api_usage_events : "tracks"
    users ||--o| user_quota_settings : "configures"
    exams ||--o{ experiment_benchmarks : "benchmarks"

    institutes {
        string id PK
        string name
        string code UK
        json subjects
        int is_deleted
    }
    branches {
        string id PK
        string institute_id FK
        string name
        string code
        int last_roll_sequence
    }
    users {
        string id PK
        string institute_id FK
        string branch_id FK
        string email UK
        string role
        string password_hash
    }
    students {
        string id PK
        string batch_id FK
        string user_id FK
        string student_id_num UK
        string roll_number UK
        int account_claimed
    }
    exams {
        string id PK
        string institute_id FK
        string branch_id FK
        string title
        string subject
        float total_marks
        string lifecycle_status
        int is_published
        timestamp retention_expires_at
    }
    submissions {
        string id PK
        string exam_id FK
        string student_id FK
        string roll_number
        string status
        float total_awarded_marks
        int is_document_purged
        timestamp retention_expires_at
    }
    answers {
        string id PK
        string submission_id FK
        string question_id
        float awarded_marks
        float max_marks
        int is_extra_attempt
    }
    criterion_scores {
        string id PK
        string answer_id FK
        string criterion_id
        float awarded_marks
        string evidence
    }
    answer_regions {
        string id PK
        string answer_id FK
        int page_number
        float x
        float y
        float width
        float height
    }
```

### 11.5 Performance Index Inventory & N+1 Query Elimination

#### Index Master Reference Table

| Index Identifier | Target Table | Target Columns | Optimized Query Pattern |
| :--- | :--- | :--- | :--- |
| `idx_notif_user_unread` | `notifications` | `user_id, is_read` | Realtime unread badge counts (`WHERE user_id = :u AND is_read = 0`) |
| `idx_notif_user_created` | `notifications` | `user_id, created_at` | Notification drawer chronological sorting (`ORDER BY created_at DESC`) |
| `idx_audit_resource` | `audit_logs` | `resource_type, resource_id` | Audit trail lookup on human grading overrides |
| `idx_submissions_retention`| `submissions` | `is_document_purged, retention_expires_at` | Retention daemon scans for expired submissions |
| `idx_exams_retention` | `exams` | `is_document_purged, retention_expires_at` | Retention daemon scans for expired exam papers |
| `idx_queue_status` | `evaluation_queue` | `status` | Worker FIFO claim query (`WHERE status = 'QUEUED'`) |
| `idx_submissions_exam` | `submissions` | `exam_id` | Marks Ledger batch retrieval (`WHERE exam_id = :e`) |
| `idx_answers_sub` | `answers` | `submission_id` | Fetching all evaluated questions for a paper |
| `idx_regions_ans` | `answer_regions` | `answer_id` | Fetching page coordinate bounding boxes |
| `idx_students_roll_unique`| `students` | `roll_number` (UNIQUE) | Roll number lookup and claim verification |
| `idx_students_batch` | `students` | `batch_id` | Roster queries within a specific batch |
| `idx_pwd_reset_status` | `password_reset_requests` | `status` | Branch Manager pending reset requests |
| `idx_pwd_reset_branch` | `password_reset_requests` | `branch_id` | Filtering resets by campus |
| `idx_tech_rep_status` | `technical_reports` | `status` | Open bug reports dashboard |
| `idx_gconn_user` | `google_storage_connections` | `user_id` | BYOS connection lookup for a signed-in user |
| `idx_pdoc_submission` | `published_document_archives` | `submission_id` | Drive archive version and status lookup |
| `idx_pdoc_status` | `published_document_archives` | `archive_status` | Retrying `PENDING` / `FAILED` Drive exports |

#### N+1 Query Elimination in Marks Ledger
In `backend/app/routers/submissions.py` and `backend/app/routers/exams.py`, N+1 queries were replaced with batch array lookups:
```python
sub_ids = [s.id for s in submissions]
if include_answers and sub_ids:
    answers = db.scalars(
        select(Answer).where(Answer.submission_id.in_(sub_ids)).order_by(Answer.question_id.asc())
    ).all()
```
Reduces database round-trips from $N + 1$ queries down to **2 queries for $N$ submissions**.

---

## 12. Backend API Router Catalog

The backend mounts **24 dedicated routers** plus health, status, and compatibility routes (`banners.py`, `campaigns.py`, `campaign_media.py`, `chat.py`, `email_logs.py`, `kb.py`, `parents.py`, `parent_auth.py`, and `parent_invites.py` were added after `c3b338a` — see Appendix B). The table below documents representative public and role-protected contracts; it is not a complete OpenAPI listing. Canonical paths use `/api/...`; legacy `/api/v1/...` requests are rewritten to the same handlers for compatibility.

| Router | Method | Endpoint Path | Access Level | Description & Architectural Rationale |
| :--- | :--- | :--- | :--- | :--- |
| **Auth** | `POST` | `/api/auth/login` | Public | Authenticates root admins, directors, managers, students; returns signed 7-day JWT. |
| | `POST` | `/api/auth/claim-account` | Public | Student claims roster account using roll-number and PIN. |
| | `GET` | `/api/auth/me` | Authenticated | Fetches user profile, branch affiliation, and role permissions. |
| | `POST` | `/api/auth/forgot-password/request`| Public | Initiates email-first OTP recovery and returns an obfuscated status handle. |
| | `POST` | `/api/auth/forgot-password/verify-otp` | Public | Verifies the 6-digit OTP and issues a short-lived reset grant. |
| | `POST` | `/api/auth/forgot-password/reset` | Public | Completes the password reset after OTP verification. |
| | `POST` | `/api/auth/change-password` | Authenticated | Changes the caller's password and rotates the session ledger. |
| | `GET` | `/api/auth/sessions` | Authenticated | Lists active devices/sessions with timestamps and client metadata. |
| | `DELETE`| `/api/auth/sessions/{id}` | Authenticated | Revokes one active session by ID. |
| | `DELETE`| `/api/auth/sessions` | Authenticated | Revokes all other sessions while keeping the current one. |
| | `GET` | `/api/auth/password-resets` | Manager/Director| Lists pending student password reset requests within branch. |
| | `POST` | `/api/auth/password-resets/{id}/approve` | Manager/Director| Approves reset request and generates one-time cryptographic token. |
| | `POST` | `/api/auth/password-resets/{id}/reject` | Manager/Director| Rejects reset request with audit comment. |
| | `POST` | `/api/auth/create-user` | Root Admin | Provisions staff or director account. |
| | `GET` | `/api/auth/users` | Admin/Director | Lists registered users filtered by branch and role. |
| **Tenancy** | `GET` | `/api/tenancy/institutes` | Root Admin | Lists all enrolled educational institutions. |
| | `POST` | `/api/tenancy/institutes` | Root Admin | Provisions a new institutional tenant. |
| | `DELETE`| `/api/tenancy/institutes/{id}` | Root Admin | Soft-deletes institute with 7-day recovery grace period. |
| | `POST` | `/api/tenancy/institutes/{id}/restore` | Root Admin | Restores soft-deleted institute within 7-day grace window. |
| | `GET` | `/api/tenancy/branches` | Authenticated | Lists campuses (scoped by institute or user permissions). |
| | `POST` | `/api/tenancy/branches` | Root Admin | Provisions a new campus with unique code and geographical city. |
| | `GET` | `/api/tenancy/subjects` | Authenticated | Lists academic courses and subjects scoped to branch. |
| | `POST` | `/api/tenancy/institutes/{id}/subjects` | Root Admin | Adds an official course/subject definition. |
| | `GET` | `/api/tenancy/batches` | Manager/Director| Lists academic student cohorts within branch. |
| | `POST` | `/api/tenancy/batches` | Branch Manager | Provisions an academic cohort/batch within a branch. |
| | `DELETE`| `/api/tenancy/batches/{id}` | Branch Manager | Deletes academic batch. |
| | `GET` | `/api/tenancy/batches/{id}/students` | Manager/Director| Roster lookup of enrolled students in a cohort. |
| | `POST` | `/api/tenancy/batches/{id}/students` | Branch Manager | Enrolls a student with atomic roll sequence. |
| | `POST` | `/api/tenancy/batches/{id}/import-students`| Branch Manager | Bulk Excel roster ingestion with atomic row-locked sequence allocation. |
| **Exams** | `GET` | `/api/exams` | Manager/Director| Lists exams scoped to user branch; batch-loads window status. |
| | `POST` | `/api/exams` | Manager/Director| Creates exam record; uploads question paper. |
| | `GET` | `/api/exams/{id}` | Manager/Director| Fetches exam details, rubric versions, and evaluation stats. |
| | `DELETE`| `/api/exams/{id}` | Root Admin | **Cascade Deletion:** Permanently purges exam, rubrics, submissions, and CDN assets. |
| | `POST` | `/api/exams/{id}/answer-key` | Root Admin | Uploads official answer key PDF. |
| | `POST` | `/api/exams/{id}/question-paper` | Manager/Director| Replaces master question paper PDF. |
| | `POST` | `/api/exams/{id}/generate-rubric` | Root Admin | Executes agentic Gemini multimodal rubric extraction. |
| | `POST` | `/api/exams/{id}/rubric/approve` | Root Admin | Locks approved rubric version as immutable evaluation contract. |
| | `POST` | `/api/exams/{id}/rubric/unlock` | Root Admin | Unlocks rubric back to draft state for modifications. |
| | `POST` | `/api/exams/{id}/start-evaluation` | Root Admin | Enqueues submissions and wakes the dormant worker after verifying closed window, answer key, and approved rubric. |
| | `POST` | `/api/exams/{id}/publish` | Manager/Director| Publishes finalized results to student portal. |
| | `GET` | `/api/exams/{id}/evaluation-status` | Manager/Director| High-speed (<5ms) polling endpoint for real-time progress bar. |
| | `GET` | `/api/exams/{id}/rankings` | Manager/Director| Calculates and returns class rankings and score distribution. |
| **Submissions** | `GET` | `/api/submissions` | Authenticated | Lists submissions with role-based filtering. |
| | `POST` | `/api/submissions/{exam_id}/request-upload` | Student | Step 1 of direct upload: verifies window, returns HMAC signed CDN ticket. |
| | `POST` | `/api/submissions/{exam_id}/confirm-upload` | Student | Step 3 of direct upload: validates PDF bounds via PyMuPDF, registers submission. |
| | `POST` | `/api/submissions/{exam_id}/upload-single` | Authenticated | Fallback multipart upload path for restricted firewalls. |
| | `GET` | `/api/submissions/{id}` | Authenticated | Returns detailed evaluation breakdown with criteria, bboxes, and transcripts. |
| | `GET` | `/api/submissions/{id}/pdf` | Authenticated | Returns a pre-signed storage URL; JSON mode supports direct cross-origin PDF.js fetches, while ordinary navigation redirects (0 server RAM). |
| | `GET` | `/api/submissions/exam/{exam_id}` | Manager/Director| Lists all student submissions enrolled under an exam. |
| | `POST` | `/api/submissions/purge-expired` | Root Admin | Triggers scheduled sweep of the 15-day storage retention purge engine. |
| **Grading** | `POST` | `/api/grading/answers/{sub_id}/{ans_id}/edit` | Teacher/Manager | Records manual override, updates scores, and logs immutable audit trail. |
| | `POST` | `/api/grading/answers/{sub_id}/{ans_id}/reevaluate` | Teacher/Manager | Targeted second-opinion re-evaluation of answer crop via Gemini Flash-Lite. |
| | `POST` | `/api/grading/regions/{sub_id}/{reg_id}/edit` | Teacher/Manager | Updates bounding box coordinates after dragging handles on canvas. |
| | `POST` | `/api/grading/regions/{sub_id}/add` | Teacher/Manager | Manually registers a new answer bounding box. |
| | `DELETE`| `/api/grading/regions/{sub_id}/{reg_id}` | Teacher/Manager | Deletes an invalid bounding box region. |
| | `GET` | `/api/grading/page-image/{sub_id}/{page_num}`| Authenticated | Serves full 150 DPI raster image of a student answer page. |
| **Windows** | `POST` | `/api/windows/{exam_id}/open` | Branch Manager | Opens timed submission window with defined duration and grace period. |
| | `GET` | `/api/windows/{exam_id}/status` | Authenticated | Returns exact seconds remaining for real-time PWA countdown timers. |
| | `POST` | `/api/windows/{exam_id}/close` | Branch Manager | Administratively hard-closes window, cutting off student uploads. |
| | `POST` | `/api/windows/{exam_id}/reopen` | Branch Manager | Reopens window for unsubmitted students with audit justification. |
| **Revaluation** | `POST` | `/api/revaluation/{sub_id}/request` | Student | Files 7-day student revaluation dispute on specific questions. |
| | `GET` | `/api/revaluation/my-requests` | Student | Lists student's own filed revaluation disputes and statuses. |
| | `GET` | `/api/revaluation/requests` | Manager/Director| Lists pending revaluation requests across campus. |
| | `POST` | `/api/revaluation/{request_id}/resolve` | Manager/Director| Resolves dispute (100% Zero-AI human decision). |
| **Exports** | `GET` | `/api/exports/pdf/{sub_id}` | Authenticated | Streams PyMuPDF vector-annotated PDF (blocked for students until published). |
| | `GET` | `/api/exports/marks-csv/{exam_id}` | Manager/Director| Generates complete class scorecard in CSV format. |
| | `GET` | `/api/exports/batch-zip/{batch_id}` | Manager/Director| Compiles all graded PDFs for an entire batch into a downloadable ZIP archive. |
| **Notifications**| `GET` | `/api/notifications` | Authenticated | Fetches user in-app notifications. |
| | `POST` | `/api/notifications/push-subscription` | Authenticated | Registers client device VAPID push token for browser push delivery. |
| | `POST` | `/api/notifications/push-unsubscribe` | Authenticated | Revokes registered browser push subscription. |
| | `GET` | `/api/notifications/vapid-public-key` | Authenticated | Returns VAPID public key for browser push registration. |
| | `POST` | `/api/notifications/{id}/read` | Authenticated | Marks a single notification as read. |
| | `POST` | `/api/notifications/read-all` | Authenticated | Marks all user notifications as read in one batch. |
| **Reports** | `POST` | `/api/reports` | Authenticated | Submits technical issue report with up to 3 screenshots. |
| | `GET` | `/api/reports/my` | Authenticated | Lists issues submitted by current user. |
| | `GET` | `/api/reports` | Root Admin | Administrative ticket triage queue across all tenants. |
| | `PATCH` | `/api/reports/{report_id}` | Root Admin | Updates ticket status (`IN_PROGRESS`, `RESOLVED`) with admin notes. |
| **Students** | `GET` | `/api/student/portal-state` | Student | Unified high-performance endpoint with sub-0.2ms ETag 304 fast path. |
| | `GET` | `/api/student/past-submissions` | Student | Paginated past exams endpoint for student portal infinite scrolling. |
| **Analytics** | `GET` | `/api/analytics/telemetry` | Root Admin | Real-time token consumption, latency percentiles ($P_{50}, P_{95}$), and costs. |
| | `POST` | `/api/analytics/quota-settings` | Root Admin | Updates custom RPM, TPM, and RPD limits per user. |
| | `POST` | `/api/analytics/benchmark` | Root Admin | Triggers model benchmarking run on test exams. |
| **Storage** | `GET` | `/api/storage/download` | Authenticated | Generates pre-signed GET URL for direct-from-storage asset retrieval. |
| | `PUT` | `/api/storage/upload` | Authenticated | Authenticated upload proxy for large binary objects when direct CDN PUT is unavailable. |
| **Google OAuth & BYOS** | `GET` | `/api/oauth/google/config` | Public | Returns the public Google client ID and supported scopes for GIS. |
| | `POST` | `/api/oauth/google/verify-id-token` | Public | Verifies a Google ID token, links the identity, and issues a PaperGrade JWT. |
| | `GET` | `/api/oauth/google/authorize` | Authenticated | Builds the Drive consent URL (`drive.file`) with a state nonce. |
| | `GET` | `/api/oauth/google/callback` | Public | Exchanges the authorization code, encrypts the refresh token, and links Drive. |
| | `GET` | `/api/oauth/google/status` | Authenticated | Returns connection state, Google email, and last sync timestamp. |
| | `POST` | `/api/oauth/google/disconnect` | Authenticated | Revokes the Google token upstream and clears the local connection. |
| | `GET` | `/api/oauth/google/storage-quota` | Authenticated | Returns total Drive usage, PaperGrade footprint, and low-space warning. |
| | `POST` | `/api/oauth/google/sync-submission/{id}` | Authenticated | On-demand archival of one graded PDF into the flat subject folder. |
| **Contact** | `POST` | `/api/contact/pilot` | Public | Receives public pilot/contact inquiries with spam throttling. |

---

## 13. Frontend Architecture & Next.js 14 App Router

### 13.1 Directory Topology & Layout Hierarchy
```
frontend/src/
├── app/
│   ├── layout.tsx                 # Root layout with font, theme & global context mesh
│   ├── not-found.tsx              # Custom Grace-Mark 404 experience ("No Negative Marking Here")
│   ├── page.tsx                   # Interactive landing page with role-based auto-redirect
│   ├── admin/
│   │   ├── tenancy/               # Tenancy infrastructure manager (institutes, branches, subjects)
│   │   └── reports/               # Technical issue reports and triage dashboard
│   ├── auth/
│   │   ├── login/                 # Unified credentials login portal (7-day persistent JWT)
│   │   └── claim/                 # Student roll-number & PIN account claim
│   ├── batches/                   # Academic cohort management & Excel roster enrollment
│   ├── exams/                     # Exam creation wizard & management hub
│   │   ├── new/                   # Multi-step exam creation flow
│   │   └── [id]/                  # Exam overview, key upload, window controls & submissions
│   │       └── rubric/            # Interactive rubric studio & version approval
│   ├── grading/                   # Teacher inspection hub
│   │   └── [id]/                  # Spatial Document Canvas & inspection studio (by submission ID)
│   ├── marks/                     # Class scorecards & export studio
│   ├── results/[id]/              # Published exam rankings & student performance distributions
│   ├── student/
│   │   ├── portal/                # Mobile-optimized PWA student dashboard & live countdown timers
│   │   ├── exams/                 # Active student exam listing
│   │   └── submissions/[id]/      # Student view of evaluated paper & 7-day dispute filing
│   ├── revaluation/               # Revaluation dispute management interface
│   ├── notifications/             # Full-page notification history
│   └── analytics/                 # Telemetry dashboards, token charts, cost calculators
├── components/
│   ├── DocumentViewer.tsx         # Spatial Document Canvas with 8-handle bbox resize
│   ├── ClippedAnswerCrop.tsx      # Zero-network client-side question cropping via canvas/CSS
│   ├── PdfPageView.tsx            # High-DPI canvas streaming with LRU cache integration
│   ├── GradingModal.tsx           # Teacher verification, rubric breakdown & override studio
│   ├── RubricEditor.tsx           # Interactive rubric point editor & approval controls
│   ├── MarksTable.tsx             # Sortable student scorecard table with review badges
│   ├── NotificationDrawer.tsx     # Sliding notification center with Web Audio chime engine
│   ├── ExamRankedTable.tsx        # Published exam class rankings table
│   ├── ReportIssueModal.tsx       # Multi-screenshot technical issue reporter
│   ├── ServiceWorkerRegister.tsx  # PWA service worker & closed-app push interceptor
│   └── ui/                        # Apple-style micro-steppers, selects, and atomic skeletons
├── lib/
│   ├── api.ts                     # 50KB Exhaustive typed API client
│   ├── pdfAssembler.ts            # Client-side document downscaling and canonical PDF assembly
│   ├── pdfCache.ts                # Bounded LRU PDF document and page canvas cache
│   ├── queryKeys.ts               # Centralized TanStack React Query key factory
│   ├── QueryProvider.tsx          # Hydration boundary & query client provider
│   ├── TenantContext.tsx          # Multi-branch switching context for directors
│   ├── ThemeContext.tsx           # Notion-grade Warm Paper / Obsidian Paper theme provider
│   └── supabase.ts                # Supabase Realtime client initialization
└── workers/
    └── pdfWorker.ts               # Background Web Worker for 1920px image compression & assembly
```

### 13.2 Client-Side Context Mesh
The application mounts a unified context hierarchy wrapping the Next.js App Router:
- **`QueryProvider` (`@tanstack/react-query`):** Manages server-state caching with `staleTime = 30000` (30 seconds), deduplicating in-flight requests.
- **`TenantContext`:** Tracks current `instituteId` and `branchId`, providing the Director campus switcher.
- **`NotificationContext`:** Coordinates Supabase Realtime WebSockets, Page Visibility adaptive polling, and VAPID push subscriptions.
- **`ThemeContext`:** Persists dark/light preferences.

### 13.3 Notion-Grade Design System & Apple Micro-Tactility
- **Notion-Grade Warm/Obsidian Aesthetic:**
  - *Warm Paper Mode (`#f6f5f4`):* Soft, editorial background reducing glare during prolonged grading sessions.
  - *Obsidian Paper Mode (`#191919`):* Deep neutral dark mode preserving contrast without harsh blue light.
- **Apple-Style Curved-Glass Tactility:** Interactive components (`AppleSelect.tsx`, `AppleNumberStepper.tsx`) feature accelerated micro-stepping, spring physics transitions, and subtle borders (`border-black/[0.08]` / `border-white/[0.08]`).

### 13.4 Spatial Document Canvas (`DocumentViewer.tsx`) & Verification Studio
- **Multi-Touch Pinch-to-Zoom:** Supports 1.0x to 3.5x smooth zoom scaling on touch devices.
- **8-Handle Bounding Box Resize:** Evaluators can drag corners or edges (`nw`, `n`, `ne`, `e`, `se`, `s`, `sw`, `w`) to adjust answer bounding box coordinates directly on the canvas.
- **Real-Time Score Recalculation:** Adjusting a criterion mark in `GradingModal.tsx` immediately updates the teacher score stamp and recalculates total marks deterministically.

### 13.5 Student Mobile PWA & iOS Safari Banner Integration
- **Closed-App PWA:** Configured via `manifest.json` and service worker (`sw.js`) for full home-screen installation on Android and iOS.
- **iOS Safari Install Banner:** Detects non-standalone iOS Safari sessions (`navigator.standalone === false`) and displays step-by-step instructions (*"Tap Share $\to$ Add to Home Screen"*).

### 13.6 Academic Grace-Mark 404 Experience (`not-found.tsx`)
A custom branded 404 experience featuring academic Easter eggs:
- *"No Negative Marking Here (404 — Question Not in Syllabus)"*
- Displays a mock answer sheet with a teacher's red-ink stamp awarding `+0.5 / 0 Grace Marks` for exploring uncharted routes, with a one-click button returning students to their exam portal.

### 13.7 Public Site, Structured Data & Crawl Surface
- **Public routes:** The marketing landing page, About, Contact, FAQ, Privacy Policy, and Terms pages are available without an account. The Contact page submits pilot inquiries to `POST /api/contact/pilot`.
- **Authenticated manual:** `/help` contains operational procedures and requires a signed-in account for every role. It retains the authenticated role's application shell and is excluded from public sitemap and search indexing.
- **Crawl metadata:** Public content pages use canonical metadata and applicable structured data. The sitemap and `llms.txt` describe public pages only; `robots.txt` blocks private application routes. IndexNow submission is attached to the frontend deployment workflow.
- **Navigation behavior:** Public pages share the public site navigation; authenticated workspace links route each signed-in role to its own portal. Login and student-ID claim remain public entry points.

---

## 14. Observability, Telemetry & Quota Feasibility

### 14.1 Real-Time Token Telemetry & Paid-Equivalent Cost Tracking
Every multimodal Gemini call writes an immutable record to `api_usage_events`:
- **Logged Fields:** `model_name`, `input_tokens`, `output_tokens`, `thinking_tokens`, `cached_tokens`, `duration_ms`, `http_status`, `success`, `estimated_cost_usd`.
- **Post-Validation Logging:** Telemetry logs `success = True` **only after Pydantic schema validation succeeds**. If the API returns HTTP 200 but deserialization fails, it is recorded as `success = False` to prevent false observability metrics.
- **Estimated cost:** The application applies its versioned model-tier rates in `backend/app/gemini/pricing.py` (currently tagged `2026-03-gemini-flash`), including cached-input and thinking-token treatment. These are internal paid-equivalent estimates, not live billing data; review the pricing table when provider rates or model tiers change.

### 14.2 Latency Percentiles ($P_{50}, P_{95}$)
Historical observed sample of 500+ production evaluations across 5–10 page handwritten answer scripts (not a service-level target; refresh from telemetry before using as a current capacity commitment):
- **$P_{50}$ Latency:** **14.2 seconds** per submission (including visual analysis, handwriting transcription, bounding box localization, and criterion evaluation).
- **$P_{95}$ Latency:** **26.8 seconds** per submission (observed on dense 10-page papers with multiple diagrams and derivations).

### 14.3 Batch Capacity Model (Illustrative)

For a 41-submission batch, direct-to-storage upload separates upload traffic from evaluation work. The backend handles upload-ticket and confirmation requests; PDF bytes do not pass through backend memory on the signed-upload path. Evaluation begins when an authorized administrator starts a batch after the submission window is closed and the answer key and approved rubric are ready. There is no fixed time-of-day gate.

With the default single evaluation worker, using the historical planning assumptions of about 18 seconds of model work plus 4.12 seconds pacing per submission gives:

$$41 \times (18\text{s} + 4.12\text{s}) \approx 907\text{ seconds (15.1 minutes)}$$

Treat this as a rough capacity estimate from queue start, not a completion guarantee. Actual duration depends on page count, model latency, retries, quota backoff, and configured worker/key capacity. The 41-student ingestion figures and latency samples elsewhere in this section are historical observations, not service-level commitments.

---

## 15. DevOps, Deployment & Operations Runbook

### 15.1 Environment Configuration Reference

The backend reads environment variables through `backend/app/config.py`; frontend build-time variables are read by the Next.js app. Configure production values in the VPS service environment and Vercel project settings. The canonical, copy-paste-safe inventory is the checked-in `.env.example` (comments only, so it can be installed directly as a systemd `EnvironmentFile`). The names below are the current configuration keys; values are illustrative only.

```ini
# ==============================================================================
# ENVIRONMENT & GENERAL
# ==============================================================================
ENVIRONMENT=production
DEBUG=False
JWT_SECRET=<strong-random-secret>
ACCESS_TOKEN_EXPIRE_MINUTES=20160
FRONTEND_URL=https://www.papergradeai.in

# ==============================================================================
# DATABASE (SUPABASE POSTGRESQL TRANSACTION POOLER :6543)
# ==============================================================================
# Must use transaction pooler port 6543, not session port 5432
DATABASE_URL=postgresql://postgres.xxx:password@aws-0-ap-south-1.pooler.supabase.com:6543/postgres
DB_POOL_TYPE=queue
DB_POOL_SIZE=20
DB_POOL_MAX_OVERFLOW=20
DB_POOL_TIMEOUT=5.0
DB_POOL_RECYCLE=900

# ==============================================================================
# GOOGLE GEMINI MULTI-KEY FAILOVER RING (UP TO 100 KEYS)
# ==============================================================================
GEMINI_API_KEY=AIzaSy...key1
GEMINI_API_KEY_2=AIzaSy...key2
GEMINI_API_KEY_3=AIzaSy...key3
GEMINI_API_KEY_4=AIzaSy...key4
GEMINI_API_KEY_5=AIzaSy...key5
# Or comma-separated list:
# GEMINI_API_KEYS=key1,key2,key3,key4,key5

GEMINI_MODEL=gemini-3.8-flash
GEMINI_FALLBACK_MODEL_1=gemini-3.6-flash
GEMINI_FALLBACK_MODEL_2=gemini-3.5-flash
GEMINI_REEVAL_MODEL=gemini-3.5-flash-lite
GEMINI_THINKING_BUDGET=2048
MAX_EVALUATION_WORKERS=1

# ==============================================================================
# OBJECT STORAGE (production uses Cloudflare R2; Cloudinary is also supported)
# ==============================================================================
STORAGE_BACKEND=r2

# Cloudinary CDN Configuration
CLOUDINARY_CLOUD_NAME=your_cloud_name
CLOUDINARY_API_KEY=your_api_key
CLOUDINARY_API_SECRET=your_api_secret

# Cloudflare R2 Alternative Configuration
R2_ACCOUNT_ID=your_account_id
R2_ACCESS_KEY_ID=your_access_key
R2_SECRET_ACCESS_KEY=your_secret_key
R2_BUCKET_NAME=papergrade-bucket
R2_PUBLIC_URL=https://pub-xxx.r2.dev

# ==============================================================================
# SUBMISSION WINDOWS & RETENTION POLICY
# ==============================================================================
MAX_UPLOAD_SIZE_MB=7
MAX_PAGE_COUNT=15
WINDOW_DURATION_MINUTES=30
GRACE_PERIOD_MINUTES=2
REVALUATION_WINDOW_DAYS=7
SUBMISSION_RETENTION_DAYS=15

# ==============================================================================
# W3C WEB PUSH (VAPID CRYPTOGRAPHIC KEYS)
# ==============================================================================
VAPID_PUBLIC_KEY=your_p256_public_key
VAPID_PRIVATE_KEY=your_p256_private_key
VAPID_CLAIMS_EMAIL=mailto:admin@papergrade.ai

# ==============================================================================
# GOOGLE OAUTH, ENCRYPTION & TRANSACTIONAL EMAIL
# ==============================================================================
GOOGLE_CLIENT_ID=<oauth-client-id>
GOOGLE_CLIENT_SECRET=<oauth-client-secret>
GOOGLE_STORAGE_ENCRYPTION_KEY=<strong-fernet-key>
BREVO_API_KEY=<transactional-email-api-key>

# ==============================================================================
# RUNTIME PATHS, GRADING OVERRIDES & WORKER SAFETY NET
# ==============================================================================
PAPERGRADE_DATA_DIR=/opt/papergrade/app/backend/data
GEMINI_GRADING_MODEL_OVERRIDE=
GEMINI_COMPACT_GRADING_OUTPUT=false
GEMINI_REQUEST_TIMEOUT_MS=360000
GEMINI_FALLBACK_MODEL=gemini-3.6-flash
GEMINI_REEVAL_FALLBACK=gemini-3.5-flash
MAX_ACTIVE_GEMINI_KEYS=5
EVALUATION_STALE_MINUTES=30
WORKER_SAFETY_HEARTBEAT_SECONDS=1800

# ==============================================================================
# VERTEX BATCH PILOT (opt-in; explicit institute allowlist)
# ==============================================================================
VERTEX_BATCH_ENABLED=false
VERTEX_BATCH_BUCKET=<private-gcs-bucket>
VERTEX_BATCH_MODEL=gemini-3.8-flash
VERTEX_BATCH_INPUT_PREFIX=papergrade-batch/input
VERTEX_BATCH_OUTPUT_PREFIX=papergrade-batch/output
VERTEX_BATCH_POLL_SECONDS=60
# true = test institute only, regardless of the allowlist.
VERTEX_BATCH_TEST_INSTITUTE_ONLY=true
# Add inst_e1eeda3473c3 to enable production CATCH 25 after setting the switch above to false.
VERTEX_BATCH_ALLOWED_INSTITUTE_IDS=inst_test_institute
VERTEX_BATCH_UNKNOWN_GRACE_HOURS=24
VERTEX_BATCH_STORAGE_SERVICE_ACCOUNT_PATH=/etc/papergrade/vertex_batch_storage_service_account.json
SUPPRESS_TEST_INSTITUTE_NOTIFICATIONS=false
GCP_PROJECT_ID=<gcp-project-id>
GCP_LOCATION=global
GCP_SERVICE_ACCOUNT_PATH=/etc/papergrade/gcp_service_account.json

# ==============================================================================
# FRONTEND PUBLIC ENVIRONMENT VARIABLES
# ==============================================================================
NEXT_PUBLIC_API_URL=https://api.papergradeai.in
NEXT_PUBLIC_SUPABASE_URL=https://xxx.supabase.co
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=<supabase-publishable-key>
NEXT_PUBLIC_VAPID_PUBLIC_KEY=your_p256_public_key
```

### 15.2 Production Deployment Setup

#### Backend (GigaNodes VPS)
- **Runtime:** FastAPI/Uvicorn managed by the `papergrade-backend` systemd service on the VPS; public API traffic is proxied through Cloudflare at `https://api.papergradeai.in`.
- **Deployment:** `.github/workflows/deploy.yml` deploys backend changes from `main` over SSH, installs requirements, runs `alembic upgrade head`, restarts the systemd service, and checks `/api/status` on the host.
- **Worker model:** Keep one Uvicorn process so in-process locks and rate-limiter state are shared. Evaluation workers are separate on-demand threads inside that process; they remain dormant when the queue is empty.
- **Availability check:** Monitor `https://api.papergradeai.in/api/status` (for example, with the configured five-minute uptime check). This endpoint is public and does not require a user token.

#### Frontend (Vercel)
- **Framework:** Next.js App Router, deployed from the `frontend` project/root configuration on Vercel.
- **Environment:** Set `NEXT_PUBLIC_API_URL` to `https://api.papergradeai.in` and configure the required Supabase and VAPID public values in Vercel project settings.
- **Crawl updates:** The IndexNow workflow runs after deployment and submits the public sitemap URLs.

---

### 15.3 Emergency Troubleshooting Playbooks

#### Playbook 1: Submission Window Upload Failure / Network Block
- **Symptom:** Students encounter upload network errors when submitting answer sheets.
- **Root Cause:** College Wi-Fi firewall blocks the configured object-storage upload host (Cloudflare R2 or Cloudinary).
- **Resolution:**
  1. The client automatically falls back to `POST /api/submissions/{exam_id}/upload-single`.
  2. If client remains blocked, verify student is on an active cellular network.
  3. Ensure active submission window has not expired or been administratively hard-closed.

#### Playbook 2: Google Gemini 429 Quota Exhaustion
- **Symptom:** Worker logs report `429 ResourceExhausted` during batch evaluation.
- **Root Cause:** Consecutive heavy multimodal queries exceeded per-minute quota on active keys.
- **Resolution:**
  1. No manual intervention required: the failover ring automatically rotates to the next active key.
  2. If all keys exhaust quota, the worker sleeps for a 30-second cooldown without failing jobs.
  3. To expand throughput, append additional API keys to `GEMINI_API_KEYS` in `.env`.

#### Playbook 3: Stuck Jobs in Evaluation Queue
- **Symptom:** Submissions remain in `status = 'PROCESSING'` after a server redeploy.
- **Root Cause:** Backend process restarted while a worker thread held an active claim.
- **Resolution:**
  1. Check `GET /api/status`, then inspect the `papergrade-backend` systemd status and recent service logs on the VPS.
  2. The worker watchdog reclaims processing jobs that have been stale for 15 minutes; jobs at the retry limit are marked failed. The safety heartbeat runs every 30 minutes while the worker is dormant and wakes it if queued work remains.
  3. Avoid bulk-resetting every `PROCESSING` row: active jobs may be duplicated. Escalate for a targeted recovery if the stale-job watchdog has not handled the affected submission.

#### Playbook 4: 15-Day Storage Retention Manual Sweep
- **Symptom:** Stored submission documents need an immediate retention sweep.
- **Resolution:**
  1. Trigger an immediate manual purge sweep:
     ```bash
     curl -X POST https://api.papergradeai.in/api/submissions/purge-expired \
          -H "Authorization: Bearer <ROOT_ADMIN_JWT>"
     ```
  2. The purge process removes expired PDF objects from the configured storage backend and deletes document coordinates while retaining numerical scores according to the retention policy.

---

## Appendix A: Architecture Delta Since 2026-11-17

This appendix summarizes the material changes found in the 106 commits after the README's last committed revision (`acbcabb`, 2026-11-17) through `913faf0` (2026-11-28). The main sections above describe the resulting architecture; this is a decision history, not a second API or configuration reference.

- **Evaluation lifecycle and capacity:** Evaluation shifted to an on-demand worker pool that stays dormant when no work is queued, wakes for authorized batches, applies quota backoff, and recovers stale jobs with bounded retries. The deployment is a single Uvicorn process so in-process synchronization remains effective.
- **Storage and database:** Submission PDFs use signed direct-to-object-storage uploads and downloads. Cloudflare R2 became the production storage target; Cloudinary remains a supported alternative. JSON URL resolution was added for cross-origin PDF.js requests after redirect-based CORS failures. PostgreSQL connection pooling, query batching, indexes, transaction safety, retention handling, and schema migrations were hardened.
- **Identity, sessions, and Drive:** Authentication gained email OTP password recovery, session visibility/revocation, and Google sign-in. Google Drive BYOS uses separate OAuth consent and encrypted refresh-token storage, with explicit user-triggered subject-folder sync rather than automatic broad Drive access.
- **Navigation and route access:** Public marketing pages and role-specific workspaces were aligned across desktop and mobile. Shared manual content is now authenticated for every role and keeps the visitor's role shell; login, claim-ID, legal, FAQ, and contact routes have explicit public navigation behavior.
- **Frontend experience:** The release added or refined mobile drawer and modal motion, page transitions, theme-aware landing animations, the standalone contact page, privacy/terms presentation, sign-in branding, and route-aware progress/navigation behavior.
- **Search and public information:** Canonicals, structured metadata, FAQ content, sitemap scope, robots rules, `llms.txt`, favicon/alias handling, and post-deployment IndexNow submission were added. The authenticated manual is intentionally omitted from public crawl surfaces.

The detailed sequence, trade-offs, and individual commit references are recorded in `ARCHITECTURAL_AUDIT_AND_DIARY.md` (local operational diary; ignored by Git).

---

## Appendix B: Architecture Delta Since 2026-11-30

This appendix summarizes the material additions, updates, and removals across the 254 commits after `c3b338a` (2026-11-30) through `eb5b7fe` (2026-12-21).

### Major Additions
- **Read-Only Parent Portal (`PARENT` role):** Added dedicated routes (`/parent/login`, `/parent/portal`, `/parent/analytics`, `/parent/analytics/topics`, `/parent/exams`, `/parent/revaluation`, `/parent/settings`, `/parent/submissions/[id]`), 3-tab swipeable mobile layout, Google Sign-In & Drive linking, active session management, invite PDFs, and bulk Excel parent phone imports. Backend routers: `parents.py`, `parent_auth.py`, `parent_invites.py`.
- **Mark — Multi-Role RAG AI Assistant & Root Admin SysAdmin:** Added `chat.py` and `kb.py` backed by a dedicated `4+4` bulkhead SQLAlchemy pool (`chat_engine`), SSE streaming, `halfvec` HNSW + token-coverage retrieval, textbook diagram figure cards, `smiles-drawer` 2D chemistry structures + `mhchem` KaTeX rendering, frequency-reactive voice dictation, server-hydrated artifact cards, and Root Admin SysAdmin tools (live health, activity, and read-only SQL guarded with `SET LOCAL transaction_read_only = on`).
- **Academic Analytics & Topic Intelligence:** Added `/academic-analytics`, `/academic-analytics/topics`, `/student/analytics`, `/student/analytics/topics`, and `/telemetry` with precomputed topic snapshots, Recharts visualizations, Lost-Marks Autopsy drawers, deterministic criterion skill classification, and streamed AI briefings.
- **Notification Campaigns, App-Open Banners & Email Logs:** Added `banners.py`, `campaigns.py`, `campaign_media.py`, and `email_logs.py` powering `/admin/campaigns`, `/admin/email-logs`, R2-backed hero/banner media, audience preview & approval gates, delivery ledgers, and swipeable app-open state/campaign banners (`UpdateBannerHost`).
- **Android Safe Camera Drawer & Unified Crop Studio:** Added opt-in 3-stage `Camera → Review → Crop` drawer (`InAppCameraModal`, `SafeCameraReviewView`, `SafeCameraCropView`, `SafeCropDrawerModal`) with LMK crash recovery detection, `resizeMode: none` full-FOV capture, torch flash, pinch-to-zoom, curved SortableJS drag-and-drop filmstrip, velocity-following GPU `translate3d` carousel, `ResizeObserver`-fitted `0px`-gap crop grid, lightweight GPU-only stage slide transitions, and an active-flow window-close warning guard.
- **AI Grading Extensions:** Added opt-in Vercel AI Gateway Qwen realtime engine switching per exam (`ad2fda5`, `9792305`), compact criterion/sub-question rubric keying, root-admin paper seeding with drag-and-drop/paste, JPEG standings image export, and per-question revaluation verdicts with KaTeX/markdown preview and per-exam reopen/extension overrides.

### Notable Updates & Fixes
- **Auth & Sessions:** Upgraded JWT lifetime to **14-day sliding sessions** (`ACCESS_TOKEN_EXPIRE_MINUTES = 20160`, silent refresh via `POST /api/auth/refresh` when TTL < 10 days), redirected signed-in roles from `/` directly to their dashboards, and hardened forgot-password request resume/supersede flows.
- **Student Portal Window Sync & Toasts:** Added zero-egress `studentPortalState` invalidation on WebPush/Realtime/focus/resume, drift-free `useWindowCountdown` with one-shot `onExpire`, `WINDOW_EXTENDED` push notifications, foreground WebPush in-app toasts with symmetric deduplication, flipped opaque dark/light-scrim **bottom-fanned swipeable toast deck** (`ToastContext.tsx`) with front-only timer gating, and `SUPPRESS_TEST_INSTITUTE_NOTIFICATIONS=false` by default (CATCH 25 remains isolated in tests).
- **Uploads, Storage & Mobile Viewer:** Routed direct R2 presigned PUT uploads through `upload.papergradeai.in`, fixed storage-key owner validation against directory segments (`252968f`), excluded synthetic `ABSENT` rows from `ActiveExamSubmissionCard` (`fcbae44`), added unclipped docked mobile bounding-box controls with locked page swipe (`57949bc`), blocked synthetic/test email domains from Brevo (`47c2e49`), and restored `backend/Dockerfile` for Render hot-standby deploys.
- **Audit Batches A/B/C & Reliability:** Hardened tenancy, worker lifecycle, egress, DB indexes, ETag/status hygiene, canvas cleanup, PgBouncer read-only transaction resets (`1e69234`), duplicate `cmp_parent_phone_missing` banner exclusion (`cb64ac4`), and removed invalid `defer(Exam.rubric_data)` causing HTTP 500 on `/api/revaluation/requests` & `/my-requests` (`2278c83`).

### Removals & Simplifications
- Removed legacy `ImageCropRotateModal` after unifying all crop flows on `SafeCropDrawerModal` (`fe2c199`).
- Removed the experimental floating student submission dock and camera slot badge (`eb5b7fe`).
- Stopped auto-promoting standard inbox notifications into app-open banners (`dd1756c`).
- Removed the legacy server-side page/crop fallback chain (`b8b2737`) in favor of cached revision rasters and Pattern B client clipping.

---

**© 2026 PaperGrade AI Systems Inc. All rights reserved. Enterprise Assessment Integrity Platform.**
