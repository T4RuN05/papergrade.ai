"""SQLAlchemy 2.0 ORM Declarative Models for PaperGrade AI.

Exports all domain models for tenancy, auth, academics, grading, and telemetry.
"""

from backend.app.db.base import Base, TimestampMixin, UpdatedTimestampMixin, UUIDPrimaryKeyMixin, get_iso_now

# Tenancy Domain
from backend.app.db.models.tenancy import (
    Institute,
    Branch,
    Subject,
    Batch,
    Student,
)

# Auth Domain
from backend.app.db.models.auth import (
    User,
    PasswordResetRequest,
    UserSession,
)

# Academic Domain
from backend.app.db.models.academic import (
    Exam,
    ExamBatch,
    SubmissionWindow,
    RubricVersion,
)

# Grading Domain
from backend.app.db.models.grading import (
    Submission,
    Answer,
    AnswerRegion,
    CriterionScore,
    EvaluationQueue,
    VertexBatchRun,
    RevaluationRequest,
)

# AI Studio Batch Domain (free Gemini Developer API batch path)
from backend.app.db.models.ai_studio_batch import AIStudioBatchRun

# Telemetry Domain
from backend.app.db.models.telemetry import (
    Notification,
    PushSubscription,
    TechnicalReport,
    AuditLog,
    ApiUsageEvent,
    UserQuotaSetting,
    ExperimentBenchmark,
)

# BYOS & Storage Domain
from backend.app.db.models.byos import (
    GoogleStorageConnection,
    PublishedDocumentArchive,
)

__all__ = [
    "Base",
    "TimestampMixin",
    "UpdatedTimestampMixin",
    "UUIDPrimaryKeyMixin",
    "get_iso_now",
    # Tenancy
    "Institute",
    "Branch",
    "Subject",
    "Batch",
    "Student",
    # Auth
    "User",
    "PasswordResetRequest",
    "UserSession",
    # BYOS
    "GoogleStorageConnection",
    "PublishedDocumentArchive",
    # Academic
    "Exam",
    "ExamBatch",
    "SubmissionWindow",
    "RubricVersion",
    # Grading
    "Submission",
    "Answer",
    "AnswerRegion",
    "CriterionScore",
    "EvaluationQueue",
    "VertexBatchRun",
    "AIStudioBatchRun",
    "RevaluationRequest",
    # Telemetry
    "Notification",
    "PushSubscription",
    "TechnicalReport",
    "AuditLog",
    "ApiUsageEvent",
    "UserQuotaSetting",
    "ExperimentBenchmark",
]

