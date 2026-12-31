import os
from pathlib import Path
from typing import Dict, List, Optional, Any
from dotenv import load_dotenv

# Locate project root and load .env if present
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT_DIR / ".env")
load_dotenv()  # fallback to current working directory

# Selectable realtime grading engines. Persisted per exam in exams.realtime_engine.
REALTIME_ENGINE_GEMINI_POOL = "GEMINI_POOL"
REALTIME_ENGINE_AI_GATEWAY = "AI_GATEWAY_QWEN"
REALTIME_ENGINES = (REALTIME_ENGINE_GEMINI_POOL, REALTIME_ENGINE_AI_GATEWAY)

# Selectable Vertex Batch models. Persisted per exam in exams.vertex_batch_model.
VERTEX_BATCH_MODEL_3_8_FLASH = "gemini-3.8-flash"
VERTEX_BATCH_MODEL_3_FLASH_PREVIEW = "gemini-3-flash-preview"
SELECTABLE_VERTEX_BATCH_MODELS = (
    VERTEX_BATCH_MODEL_3_8_FLASH,
    VERTEX_BATCH_MODEL_3_FLASH_PREVIEW,
)

class Settings:
    APP_NAME: str = "PaperGrade AI"
    APP_VERSION: str = "1.0.0-phase1-poc"
    DEBUG: bool = os.getenv("DEBUG", "false").lower() in ("true", "1", "yes")
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", os.getenv("ENV", "development")).strip().lower()
    HOST: str = "127.0.0.1"
    PORT: int = 8000
    FRONTEND_URL: str = os.getenv("FRONTEND_URL", "https://www.papergradeai.in").strip()
    # Absolute base used to build durable public URLs for campaign banner images.
    # Production defaults to the API host; development defaults to local uvicorn.
    PUBLIC_API_BASE_URL: str = os.getenv(
        "PUBLIC_API_BASE_URL",
        "https://api.papergradeai.in"
        if (
            os.getenv("ENVIRONMENT", os.getenv("ENV", "development")).strip().lower()
            == "production"
        )
        else "http://localhost:8000",
    ).strip().rstrip("/")

    # Gemini API settings (Single-Pass Flash-Only Architecture: 3.8 -> 3.6 -> 3.5)
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()
    GEMINI_GRADING_MODEL_OVERRIDE: str = os.getenv("GEMINI_GRADING_MODEL_OVERRIDE", "").strip()
    GEMINI_FALLBACK_MODEL_1: str = os.getenv("GEMINI_FALLBACK_MODEL_1", "gemini-3.6-flash").strip()
    GEMINI_FALLBACK_MODEL_2: str = os.getenv("GEMINI_FALLBACK_MODEL_2", "gemini-3.5-flash").strip()
    GEMINI_FALLBACK_MODEL: str = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.6-flash").strip()
    GEMINI_REEVAL_MODEL: str = os.getenv("GEMINI_REEVAL_MODEL", "gemini-3.5-flash-lite").strip()
    GEMINI_REEVAL_FALLBACK: str = os.getenv("GEMINI_REEVAL_FALLBACK", "gemini-3.5-flash").strip()
    GEMINI_THINKING_BUDGET: int = int(os.getenv("GEMINI_THINKING_BUDGET", "2048"))
    GEMINI_COMPACT_GRADING_OUTPUT: bool = os.getenv(
        "GEMINI_COMPACT_GRADING_OUTPUT", "false"
    ).strip().lower() in ("true", "1", "yes")
    # Transport timeout for one multimodal provider request; this is not the job deadline.
    GEMINI_REQUEST_TIMEOUT_MS: int = int(os.getenv("GEMINI_REQUEST_TIMEOUT_MS", "360000"))

    # Vercel AI Gateway (OpenAI-compatible) grading path - opt-in evaluation only.
    # This switch only exposes the gateway engine; an exam must also select
    # realtime_engine=AI_GATEWAY_QWEN before any grading call is routed to it.
    AI_GATEWAY_ENABLED: bool = os.getenv(
        "AI_GATEWAY_ENABLED", "false"
    ).strip().lower() in ("true", "1", "yes")
    AI_GATEWAY_API_KEY: str = os.getenv("AI_GATEWAY_API_KEY", "").strip()
    # Gateway model id served by the AI_GATEWAY_QWEN realtime engine.
    AI_GATEWAY_MODEL: str = os.getenv("AI_GATEWAY_MODEL", "alibaba/qwen3.7-flash").strip()
    AI_GATEWAY_BASE_URL: str = os.getenv(
        "AI_GATEWAY_BASE_URL", "https://ai-gateway.vercel.sh/v1"
    ).strip()
    # One multimodal grading call can take minutes on a reasoning model.
    AI_GATEWAY_TIMEOUT_S: int = int(os.getenv("AI_GATEWAY_TIMEOUT_S", "600"))
    # Gateway providers reject PDFs, so pages are rasterized; cap at the upload limit.
    AI_GATEWAY_MAX_PAGES: int = int(os.getenv("AI_GATEWAY_MAX_PAGES", "25"))
    AI_GATEWAY_DPI: int = int(os.getenv("AI_GATEWAY_DPI", "150"))
    # Thinking-token budget sent as `reasoning.max_tokens`. 0 leaves reasoning
    # uncapped (pre-2026-12 behaviour); a positive value caps hidden reasoning,
    # which is billed inside completion_tokens.
    AI_GATEWAY_REASONING_BUDGET: int = int(os.getenv("AI_GATEWAY_REASONING_BUDGET", "0") or 0)
    EVALUATION_STALE_MINUTES: int = int(os.getenv("EVALUATION_STALE_MINUTES", "30"))
    ENABLE_TWO_STAGE_PIPELINE: bool = False
    GRADING_BATCH_SIZE: int = 1
    MAX_EVALUATION_WORKERS: int = int(os.getenv("MAX_EVALUATION_WORKERS", "1"))

    # Google Cloud Vertex AI & Paid API Key Settings
    GCP_PROJECT_ID: str = os.getenv("GCP_PROJECT_ID", "").strip()
    GCP_LOCATION: str = os.getenv("GCP_LOCATION", "global").strip()
    GCP_SERVICE_ACCOUNT_EMAIL: str = os.getenv("GCP_SERVICE_ACCOUNT_EMAIL", "").strip()
    GCP_SERVICE_ACCOUNT_PATH: Path = Path(os.getenv("GCP_SERVICE_ACCOUNT_PATH", str(Path(__file__).resolve().parent.parent / "credentials" / "gcp_service_account.json")))
    GCP_SERVICE_ACCOUNT_JSON: str = os.getenv("GCP_SERVICE_ACCOUNT_JSON", "").strip()
    GCP_PAID_API_KEY: str = os.getenv("GCP_PAID_API_KEY", "").strip()
    VERTEX_BATCH_STORAGE_SERVICE_ACCOUNT_PATH: Optional[Path] = (
        Path(os.getenv("VERTEX_BATCH_STORAGE_SERVICE_ACCOUNT_PATH", "")).expanduser()
        if os.getenv("VERTEX_BATCH_STORAGE_SERVICE_ACCOUNT_PATH", "").strip()
        else None
    )
    VERTEX_BATCH_STORAGE_SERVICE_ACCOUNT_JSON: str = os.getenv(
        "VERTEX_BATCH_STORAGE_SERVICE_ACCOUNT_JSON", ""
    ).strip()

    # Vertex Batch API (opt-in; primary grading only)
    VERTEX_BATCH_ENABLED: bool = os.getenv("VERTEX_BATCH_ENABLED", "false").strip().lower() in ("true", "1", "yes")
    VERTEX_BATCH_BUCKET: str = os.getenv("VERTEX_BATCH_BUCKET", "").strip()
    VERTEX_BATCH_MODEL: str = os.getenv("VERTEX_BATCH_MODEL", GEMINI_MODEL).strip()
    VERTEX_BATCH_INPUT_PREFIX: str = os.getenv("VERTEX_BATCH_INPUT_PREFIX", "papergrade-batch/input").strip("/")
    VERTEX_BATCH_OUTPUT_PREFIX: str = os.getenv("VERTEX_BATCH_OUTPUT_PREFIX", "papergrade-batch/output").strip("/")
    VERTEX_BATCH_POLL_SECONDS: int = int(os.getenv("VERTEX_BATCH_POLL_SECONDS", "60"))
    VERTEX_BATCH_TEST_INSTITUTE_ONLY: bool = os.getenv(
        "VERTEX_BATCH_TEST_INSTITUTE_ONLY", "true"
    ).strip().lower() in ("true", "1", "yes")
    # Explicit institute allowlist. Production CATCH 25 is included only when its
    # institute ID is added here AND VERTEX_BATCH_TEST_INSTITUTE_ONLY is false.
    VERTEX_BATCH_ALLOWED_INSTITUTE_IDS: str = os.getenv(
        "VERTEX_BATCH_ALLOWED_INSTITUTE_IDS", "inst_test_institute"
    ).strip()
    # Hold time before an unresolved provider submission outcome can be released.
    VERTEX_BATCH_UNKNOWN_GRACE_HOURS: int = int(
        os.getenv("VERTEX_BATCH_UNKNOWN_GRACE_HOURS", "24")
    )
    # Optional pilot guard: set true in env to suppress TEST INSTITUTE notifications.
    # Defaults to false so live testing on TEST INSTITUTE delivers real WebPush/Realtime alerts.
    # Production CATCH 25 remains strictly isolated from pytest/test runs via _is_prod_c25_scope_in_test().
    SUPPRESS_TEST_INSTITUTE_NOTIFICATIONS: bool = os.getenv(
        "SUPPRESS_TEST_INSTITUTE_NOTIFICATIONS", "false"
    ).strip().lower() in ("true", "1", "yes")
    # Low-frequency safety net for the on-demand workers. This is not a grading poller.
    WORKER_SAFETY_HEARTBEAT_SECONDS: int = int(
        os.getenv("WORKER_SAFETY_HEARTBEAT_SECONDS", "1800")
    )

    # Data & Storage
    BASE_DIR: Path = Path(__file__).resolve().parent.parent
    DATA_DIR: Path = Path(os.getenv("PAPERGRADE_DATA_DIR", str(BASE_DIR / "data"))).expanduser().resolve()
    UPLOADS_DIR: Path = DATA_DIR / "uploads"
    RENDERS_DIR: Path = DATA_DIR / "page_renders"
    EXPORTS_DIR: Path = DATA_DIR / "exports"
    REPORTS_DIR: Path = DATA_DIR / "reports"
    # Database (Supabase PostgreSQL or local SQLite)
    _raw_db: str = (os.getenv("DATABASE_URL") or os.getenv("SUPABASE_DB_URL") or "").strip()
    DATABASE_URL: str = _raw_db.replace("pooler.supabase.com:5432", "pooler.supabase.com:6543") if "pooler.supabase.com:5432" in _raw_db else _raw_db
    DATABASE_PATH: Path = DATA_DIR / "papergrade.db"
    # Database Connection Pool Settings (Phase 1 QueuePool)
    DB_POOL_TYPE: str = os.getenv("DB_POOL_TYPE", "queue").strip().lower()  # "queue" (default) or "null" (fallback)
    DB_POOL_SIZE: int = int(os.getenv("DB_POOL_SIZE", "20"))
    DB_POOL_MAX_OVERFLOW: int = int(os.getenv("DB_POOL_MAX_OVERFLOW", "20"))
    DB_POOL_TIMEOUT: float = float(os.getenv("DB_POOL_TIMEOUT", "5.0"))
    DB_POOL_RECYCLE: int = int(os.getenv("DB_POOL_RECYCLE", "240"))
    # Coarse time bucket folded into the student portal ETag so that multiple
    # uvicorn workers (which do not share RAM epochs) resynchronise. Production
    # runs a single worker, so 0 is the default: no forced full re-download every
    # minute. Set to 60 if `uvicorn --workers > 1` is ever used.
    PORTAL_ETAG_SYNC_BUCKET_SECONDS: int = int(
        os.getenv("PORTAL_ETAG_SYNC_BUCKET_SECONDS", "0") or 0
    )

    # Cloudflare R2 / S3 Object Storage Settings
    STORAGE_BACKEND: str = (os.getenv("STORAGE_BACKEND") or os.getenv("STORAGE_PROVIDER") or "cloudinary").strip().lower() # "auto", "cloudinary", "r2", "local"
    R2_ACCOUNT_ID: str = os.getenv("R2_ACCOUNT_ID", "").strip()
    R2_ACCESS_KEY_ID: str = os.getenv("R2_ACCESS_KEY_ID", "").strip()
    R2_SECRET_ACCESS_KEY: str = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
    R2_BUCKET_NAME: str = os.getenv("R2_BUCKET_NAME", "papergrade-bucket").strip()
    R2_PUBLIC_URL: str = os.getenv("R2_PUBLIC_URL", "").strip() # Optional custom domain / r2.dev URL
    R2_UPLOAD_PROXY_URL: str = os.getenv("R2_UPLOAD_PROXY_URL", "").strip().rstrip("/") # Optional Cloudflare Worker proxy for presigned PUTs

    # Cloudinary Storage Settings (Free tier zero-billing alternative)
    CLOUDINARY_CLOUD_NAME: str = os.getenv("CLOUDINARY_CLOUD_NAME", "").strip()
    CLOUDINARY_API_KEY: str = os.getenv("CLOUDINARY_API_KEY", "").strip()
    CLOUDINARY_API_SECRET: str = os.getenv("CLOUDINARY_API_SECRET", "").strip()
    CLOUDINARY_URL: str = os.getenv("CLOUDINARY_URL", "").strip()

    @property
    def parsed_cloudinary_config(self) -> Dict[str, str]:
        c_name = self.CLOUDINARY_CLOUD_NAME
        a_key = self.CLOUDINARY_API_KEY
        a_sec = self.CLOUDINARY_API_SECRET
        if self.CLOUDINARY_URL and "@" in self.CLOUDINARY_URL:
            try:
                import urllib.parse
                parsed = urllib.parse.urlparse(self.CLOUDINARY_URL)
                if parsed.hostname:
                    c_name = parsed.hostname
                if parsed.username:
                    a_key = parsed.username
                if parsed.password:
                    a_sec = parsed.password
            except Exception:
                pass
        return {
            "cloud_name": c_name,
            "api_key": a_key,
            "api_secret": a_sec,
        }

    # Supabase Settings
    SUPABASE_URL: str = os.getenv("NEXT_PUBLIC_SUPABASE_URL", "").strip()
    SUPABASE_KEY: str = os.getenv("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "").strip()
    SUPABASE_SERVICE_ROLE_KEY: str = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()

    # Authentication & Security
    JWT_SECRET: str = os.getenv("JWT_SECRET", "pg_dev_jwt_secret_change_in_production").strip()
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", str(60 * 24 * 14))) # 14 days (sliding refresh on app open)
    # Parents stay signed in for 90 days; they have no password to re-enter.
    PARENT_ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("PARENT_ACCESS_TOKEN_EXPIRE_MINUTES", "129600"))

    # Web Push / VAPID Settings (100% Free W3C Browser Push)
    VAPID_PUBLIC_KEY: str = os.getenv("VAPID_PUBLIC_KEY", "").strip("\"' ")
    VAPID_PRIVATE_KEY: str = os.getenv("VAPID_PRIVATE_KEY", "").strip("\"' ")
    VAPID_CLAIMS_EMAIL: str = os.getenv("VAPID_CLAIMS_EMAIL", "mailto:notifications@papergrade.ai").strip("\"' ")

    # Brevo Transactional Email Gateway (300/day Free Quota)
    BREVO_API_KEY: str = os.getenv("BREVO_API_KEY", "").strip()
    EMAIL_FROM_ADDRESS: str = os.getenv("EMAIL_FROM_ADDRESS", "noreply@papergradeai.in").strip()
    EMAIL_FROM_NAME: str = os.getenv("EMAIL_FROM_NAME", "Papergrade AI").strip()
    ADMIN_NOTIFICATION_EMAIL: str = os.getenv("ADMIN_NOTIFICATION_EMAIL", "support@papergradeai.in").strip()

    # Google OAuth 2.0 & Drive BYOS (Bring Your Own Storage)
    GOOGLE_CLIENT_ID: str = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    GOOGLE_CLIENT_SECRET: str = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    GOOGLE_REDIRECT_URI: str = os.getenv("GOOGLE_REDIRECT_URI", "https://api.papergradeai.in/api/oauth/google/callback").strip()
    GOOGLE_STORAGE_ENCRYPTION_KEY: str = os.getenv("GOOGLE_STORAGE_ENCRYPTION_KEY", "papergrade-byos-default-vault-key-2026").strip()

    # Submission & Evaluation Lifecycle Constraints
    WINDOW_DURATION_MINUTES: int = int(os.getenv("WINDOW_DURATION_MINUTES", "30"))
    GRACE_PERIOD_MINUTES: int = int(os.getenv("GRACE_PERIOD_MINUTES", "2"))
    MAX_UPLOAD_SIZE_MB: int = int(os.getenv("MAX_UPLOAD_SIZE_MB", "12"))
    MAX_PAGE_COUNT: int = int(os.getenv("MAX_PAGE_COUNT", "25"))
    STUDENT_REPLACEMENT_GRACE_MINUTES: int = int(os.getenv("STUDENT_REPLACEMENT_GRACE_MINUTES", "7"))
    STUDENT_REPLACEMENT_CONFIRM_BUFFER_SECONDS: int = int(os.getenv("STUDENT_REPLACEMENT_CONFIRM_BUFFER_SECONDS", "60"))
    REVALUATION_WINDOW_DAYS: int = int(os.getenv("REVALUATION_WINDOW_DAYS", "7"))
    SUBMISSION_RETENTION_DAYS: int = int(os.getenv("SUBMISSION_RETENTION_DAYS", "360"))

    # User configured AI Studio limits (defaults)
    DEFAULT_RPM_LIMIT: int = int(os.getenv("USER_RPM_LIMIT", "15"))
    DEFAULT_TPM_LIMIT: int = int(os.getenv("USER_TPM_LIMIT", "1000000"))
    DEFAULT_RPD_LIMIT: int = int(os.getenv("USER_RPD_LIMIT", "1500"))

    # Pricing table version
    PRICING_VERSION: str = "2026-11-vertex-gemini-flash"

    def ensure_directories(self):
        for directory in [self.DATA_DIR, self.UPLOADS_DIR, self.RENDERS_DIR, self.EXPORTS_DIR, self.REPORTS_DIR]:
            directory.mkdir(parents=True, exist_ok=True)

    def validate_production_secrets(self) -> None:
        if (self.ENVIRONMENT or "").strip().lower() != "production":
            return
        if not self.JWT_SECRET or self.JWT_SECRET == "pg_dev_jwt_secret_change_in_production":
            raise RuntimeError("Production startup aborted: JWT_SECRET is missing or using dev default.")
        if not self.GOOGLE_STORAGE_ENCRYPTION_KEY or self.GOOGLE_STORAGE_ENCRYPTION_KEY == "papergrade-byos-default-vault-key-2026":
            raise RuntimeError("Production startup aborted: GOOGLE_STORAGE_ENCRYPTION_KEY is missing or using dev default.")

    @property
    def configured_api_keys(self) -> list[str]:
        raw_candidates: list[str] = []
        # 1. Support comma-separated list in GEMINI_API_KEYS
        csv_keys = os.getenv("GEMINI_API_KEYS", "")
        if csv_keys:
            raw_candidates.extend(csv_keys.split(","))

        # 2. Support GEMINI_API_KEY and GEMINI_API_KEY_1 .. GEMINI_API_KEY_100
        if os.getenv("GEMINI_API_KEY"):
            raw_candidates.append(os.getenv("GEMINI_API_KEY", ""))
        for i in range(1, 101):
            val = os.getenv(f"GEMINI_API_KEY_{i}", "")
            if val:
                raw_candidates.append(val)

        # Deduplicate while preserving order
        seen = set()
        valid_keys = []
        for k in raw_candidates:
            clean = k.strip().strip("\"'")
            if clean and clean != "your_gemini_api_key_here" and clean not in seen:
                seen.add(clean)
                valid_keys.append(clean)

        # Active Gemini key pool (default 5, supports AI Studio keys + GCP Paid Key)
        max_pool = int(os.getenv("MAX_ACTIVE_GEMINI_KEYS", "5"))
        return valid_keys[:max_pool]

    @property
    def is_ai_gateway_configured(self) -> bool:
        return bool(self.AI_GATEWAY_ENABLED and self.AI_GATEWAY_API_KEY and self.AI_GATEWAY_MODEL)

    @property
    def is_gemini_configured(self) -> bool:
        return len(self.configured_api_keys) > 0

    @property
    def is_gcp_paid_configured(self) -> bool:
        if bool(self.GCP_SERVICE_ACCOUNT_JSON):
            return True
        try:
            return self.GCP_SERVICE_ACCOUNT_PATH.exists()
        except Exception:
            return False

    @property
    def is_vertex_batch_credentials_configured(self) -> bool:
        storage_credentials_configured = bool(self.VERTEX_BATCH_STORAGE_SERVICE_ACCOUNT_JSON)
        if not storage_credentials_configured and self.VERTEX_BATCH_STORAGE_SERVICE_ACCOUNT_PATH:
            storage_credentials_configured = self.VERTEX_BATCH_STORAGE_SERVICE_ACCOUNT_PATH.is_file()
        # Fall back to the main GCP service account when a dedicated bucket identity is
        # not configured. The bucket IAM still decides what that identity may read/write.
        if not storage_credentials_configured:
            storage_credentials_configured = self.is_gcp_paid_configured
        return bool(
            self.VERTEX_BATCH_BUCKET
            and self.GCP_PROJECT_ID
            and self.is_gcp_paid_configured
            and storage_credentials_configured
        )

    @property
    def is_vertex_batch_configured(self) -> bool:
        return self.VERTEX_BATCH_ENABLED and self.is_vertex_batch_credentials_configured

    @property
    def vertex_batch_allowed_institute_ids(self) -> set[str]:
        ids = {
            part.strip()
            for part in self.VERTEX_BATCH_ALLOWED_INSTITUTE_IDS.split(",")
            if part.strip()
        }
        return ids or {"inst_test_institute"}

settings = Settings()
settings.ensure_directories()
