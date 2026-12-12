from typing import Optional, Dict, Any, List
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from backend.app.config import settings
from backend.app.db.session import get_session
from backend.app.db.models import Batch, Submission, Exam, ApiUsageEvent, Branch, Student
from backend.app.services.auth import get_current_user
from sqlalchemy import select, func
from backend.app.worker.queue_worker import queue_worker
from backend.app.worker.vertex_batch_worker import vertex_batch_worker
from backend.app.worker.campaign_worker import campaign_worker
from backend.app.services.retention_service import retention_daemon
from backend.app.routers import (
    exams,
    submissions,
    grading,
    analytics,
    chat,
    exports,
    auth,
    tenancy,
    windows,
    storage,
    revaluation,
    notifications,
    students,
    reports,
    oauth,
    contact,
    email_logs,
    campaigns,
    campaign_media,
    parents,
    parent_auth,
    parent_invites,
    kb,
    banners,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: ensure local directories exist, start worker/retention if needed (schema managed via Alembic)
    settings.ensure_directories()
    # On startup, only wake queue_worker if there are unfinished evaluation jobs left in DB
    if queue_worker.has_pending_jobs():
        print("[QueueWorker] Unfinished evaluation jobs detected on startup. Waking worker pool...")
        queue_worker.wake_up()
    else:
        print("[QueueWorker] No real-time evaluation jobs on startup; worker remains dormant.")
    if vertex_batch_worker.has_pending_jobs():
        print("[VertexBatchWorker] Unfinished batch runs or queued batch exams detected. Waking worker...")
        vertex_batch_worker.wake_up()
    else:
        print("[VertexBatchWorker] No active batch work on startup; worker remains dormant.")

    # Low-frequency safety net so an orphaned job left by a crashed request is
    # picked up even when no new start-evaluation call arrives.
    queue_worker.start_safety_heartbeat()

    retention_daemon.start()
    campaign_worker.start()
    yield
    # Shutdown: stop daemons cleanly
    campaign_worker.stop()
    retention_daemon.stop()
    queue_worker.stop()

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Enterprise AI answer sheet evaluation platform with multi-tenant RBAC, Notion aesthetic, and multi-key quota management.",
    lifespan=lifespan
)

# Allowed CORS Origins - restricted to official frontend and local development
ALLOWED_ORIGINS = [
    "https://papergrade-ai.vercel.app",
    "https://papergradeai.in",
    "https://www.papergradeai.in",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]
if settings.FRONTEND_URL and settings.FRONTEND_URL not in ALLOWED_ORIGINS:
    ALLOWED_ORIGINS.append(settings.FRONTEND_URL)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=r"^https:\/\/.*(\.vercel\.app|papergradeai\.in)$",
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "Content-Type", "Content-Length"],
)

# Compression Middleware: gzip payloads >= 1KB to reduce WAN egress bandwidth and latency
app.add_middleware(GZipMiddleware, minimum_size=1024)

# OWASP Recommended HTTP Security Headers
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"
    response.headers["Permissions-Policy"] = "camera=(self), microphone=(self), geolocation=()"
    return response

# Backward compatibility middleware: transparently rewrite legacy /api/v1/... to /api/...
@app.middleware("http")
async def v1_compatibility_middleware(request: Request, call_next):
    if request.scope.get("path", "").startswith("/api/v1/"):
        request.scope["path"] = request.scope["path"].replace("/api/v1/", "/api/", 1)
    return await call_next(request)

# Standardized unified /api routers (D-04)
app.include_router(auth.router)
app.include_router(parent_auth.router)
app.include_router(parents.router)
app.include_router(tenancy.router)
app.include_router(windows.router)
app.include_router(storage.router)
app.include_router(exams.router, prefix="/api/exams")
app.include_router(submissions.router, prefix="/api/submissions")
app.include_router(revaluation.router)
app.include_router(notifications.router)
app.include_router(banners.router)
app.include_router(campaign_media.router)
app.include_router(campaigns.router)
app.include_router(students.router)
app.include_router(reports.router, prefix="/api/reports")
app.include_router(oauth.router)
app.include_router(contact.router)
app.include_router(email_logs.router, prefix="/api/email-logs")
app.include_router(grading.router)
app.include_router(analytics.router, prefix="/api/analytics")
app.include_router(chat.router)
app.include_router(kb.router)
app.include_router(exports.router)
app.include_router(parent_invites.router)

@app.get("/api/batches")
def get_batches_shortcut(
    branch_id: Optional[str] = None,
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    user_role = current_user.get("role")
    user_branch = current_user.get("branch_id")
    with get_session() as session:
        stmt = select(Batch)
        if user_role == "STUDENT":
            stu = session.scalar(select(Student.batch_id).where(Student.user_id == current_user["sub"]).limit(1))
            if not stu:
                return []
            stmt = stmt.where(Batch.id == stu)
        elif user_role == "BRANCH_MANAGER":
            if not user_branch:
                return []
            stmt = stmt.where(Batch.branch_id == user_branch)
        elif user_role == "INSTITUTE_DIRECTOR":
            inst_id = current_user.get("institute_id")
            inst_branches = select(Branch.id).where(Branch.institute_id == inst_id)
            stmt = stmt.where(Batch.branch_id.in_(inst_branches))
            if branch_id:
                stmt = stmt.where(Batch.branch_id == branch_id)
        elif branch_id:
            stmt = stmt.where(Batch.branch_id == branch_id)
        stmt = stmt.order_by(Batch.created_at.desc())
        batches = session.scalars(stmt).all()
        return [
            {
                "id": b.id,
                "branch_id": b.branch_id,
                "name": b.name,
                "code": getattr(b, "code", b.name),
                "academic_year": b.academic_year,
                "created_at": b.created_at,
                "updated_at": b.updated_at,
            }
            for b in batches
        ]

@app.get("/api/batches/{batch_id}")
def get_batch_by_id(
    batch_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    user_role = current_user.get("role")
    user_branch = current_user.get("branch_id")
    with get_session() as session:
        batch = session.scalar(select(Batch).where(Batch.id == batch_id))
        if not batch:
            raise HTTPException(status_code=404, detail="Batch not found")
        if user_role == "STUDENT":
            stu = session.scalar(select(Student.batch_id).where(Student.user_id == current_user["sub"]).limit(1))
            if not stu or batch.id != stu:
                raise HTTPException(status_code=403, detail="Forbidden: You can only view your enrolled batch.")
        if user_role == "BRANCH_MANAGER":
            if not user_branch or batch.branch_id != user_branch:
                raise HTTPException(status_code=403, detail="Forbidden: batch belongs to another branch.")
        if user_role == "INSTITUTE_DIRECTOR":
            inst_id = current_user.get("institute_id")
            br = session.scalar(select(Branch).where(Branch.id == batch.branch_id))
            if not br or br.institute_id != inst_id:
                raise HTTPException(status_code=403, detail="Forbidden: batch belongs to another institute.")
        if user_role == "STUDENT":
            raise HTTPException(status_code=403, detail="Forbidden: students cannot inspect batch admin rosters.")
        submissions = session.scalars(
            select(Submission).where(Submission.batch_id == batch_id).order_by(Submission.roll_number.asc())
        ).all()
        return {
            "id": batch.id,
            "branch_id": batch.branch_id,
            "name": batch.name,
            "code": getattr(batch, "code", batch.name),
            "academic_year": batch.academic_year,
            "total_submissions": len(submissions),
            "completed_submissions": sum(1 for s in submissions if s.status in ("COMPLETED", "NEEDS_REVIEW", "GRADED")),
            "created_at": batch.created_at,
            "updated_at": batch.updated_at,
            "submissions": [
                {
                    "id": s.id,
                    "roll_number": s.roll_number,
                    "student_name": s.student_name,
                    "submission_status": s.submission_status,
                    "status": s.status,
                    "total_awarded_marks": s.total_awarded_marks,
                    "max_marks": s.max_marks,
                    "percentage": s.percentage,
                    "created_at": s.created_at,
                }
                for s in submissions
            ]
        }

@app.api_route("/", methods=["GET", "HEAD"])
def root():
    return {
        "status": "online",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "message": "PaperGrade AI Backend API is running successfully.",
        "docs": "/docs",
        "status_check": "/api/status"
    }

@app.api_route("/api/health", methods=["GET", "HEAD"])
def health_check():
    from backend.app.services.storage import get_storage_service
    storage = get_storage_service()
    return {
        "status": "healthy",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "gemini_live": settings.is_gemini_configured,
        "model": settings.GEMINI_MODEL,
        "storage": type(storage).__name__
    }

@app.api_route("/api/status", methods=["GET", "HEAD"])
def system_status():
    with get_session() as session:
        exam_count = session.scalar(select(func.count(Exam.id))) or 0
        sub_count = session.scalar(select(func.count(Submission.id))) or 0
        queued_count = session.scalar(select(func.count(Submission.id)).where(Submission.status == 'QUEUED')) or 0
        api_events_count = session.scalar(select(func.count(ApiUsageEvent.id))) or 0

    return {
        "gemini_configured": settings.is_gemini_configured,
        "active_api_keys": len(settings.configured_api_keys),
        "model": settings.GEMINI_MODEL,
        "mode": "LIVE_GEMINI" if settings.is_gemini_configured else "DEMO_MOCK",
        "total_exams": exam_count,
        "total_submissions": sub_count,
        "queued_jobs": queued_count,
        "total_api_calls_recorded": api_events_count,
        "storage_backend": settings.STORAGE_BACKEND,
    }

@app.exception_handler(Exception)
async def generic_exception_handler(request, exc):
    import traceback
    import logging
    logging.getLogger("uvicorn.error").error(f"Unhandled server error on {request.method} {request.url}: {exc}\n{traceback.format_exc()}")
    detail = f"Internal server error: {str(exc)}" if settings.DEBUG else "An internal server error occurred."
    return JSONResponse(
        status_code=500,
        content={"detail": detail},
    )

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.app.main:app", host=settings.HOST, port=settings.PORT, reload=True)
