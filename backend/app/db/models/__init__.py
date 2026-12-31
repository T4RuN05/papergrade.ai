"""SQLAlchemy 2.0 ORM Declarative Models for PaperGrade AI.

Exports all domain models for tenancy, auth, academics, grading, and telemetry.
"""

from backend.app.db.base import Base, TimestampMixin, UpdatedTimestampMixin, UUIDPrimaryKeyMixin, get_iso_now

# Tenancy Domain
from backend.app.db.models.tenancy import (
    Institute,
    InstituteSettings,
    Branch,
    Subject,
    Batch,
    BatchInviteLink,
    Student,
    ParentStudent,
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
    RevaluationQuestionDecision,
)

# Telemetry Domain
from backend.app.db.models.telemetry import (
    Notification,
    PushSubscription,
    NotificationCampaign,
    CampaignRecipient,
    CampaignMedia,
    TechnicalReport,
    TechnicalReportContext,
    AuditLog,
    ApiUsageEvent,
    UserQuotaSetting,
    ExperimentBenchmark,
    EmailLog,
)

# BYOS & Storage Domain
from backend.app.db.models.byos import (
    GoogleStorageConnection,
    PublishedDocumentArchive,
)

from backend.app.db.models.analytics import (
    ExamAnalyticsSnapshot,
    AnalyticsAiSummary,
    ExamQuestionTopic,
)
from backend.app.db.models.chat import (
    KbDocument,
    KbDocumentInstitute,
    KbChunk,
    KbFigure,
    ChatSession,
    ChatMessage,
)

__all__ = [
    "Base",
    "TimestampMixin",
    "UpdatedTimestampMixin",
    "UUIDPrimaryKeyMixin",
    "get_iso_now",
    # Tenancy
    "Institute",
    "InstituteSettings",
    "Branch",
    "Subject",
    "Batch",
    "BatchInviteLink",
    "Student",
    "ParentStudent",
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
    "RevaluationRequest",
    "RevaluationQuestionDecision",
    # Telemetry
    "Notification",
    "PushSubscription",
    "NotificationCampaign",
    "CampaignRecipient",
    "CampaignMedia",
    "TechnicalReport",
    "TechnicalReportContext",
    "AuditLog",
    "ApiUsageEvent",
    "UserQuotaSetting",
    "ExperimentBenchmark",
    "EmailLog",
    # Analytics
    "ExamAnalyticsSnapshot",
    "AnalyticsAiSummary",
    "ExamQuestionTopic",
    # Chat / RAG
    "KbDocument",
    "KbDocumentInstitute",
    "KbChunk",
    "KbFigure",
    "ChatSession",
    "ChatMessage",
]

