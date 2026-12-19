import uuid
from typing import Optional, List
from sqlalchemy import String, Text, Integer, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from backend.app.db.base import Base, TimestampMixin, get_iso_now


class User(Base, TimestampMixin):
    """User account entity covering ROOT_ADMIN, INSTITUTE_DIRECTOR, BRANCH_MANAGER, and STUDENT personas."""
    __tablename__ = "users"
    __table_args__ = (
        Index("idx_users_email", "email"),
        Index("idx_users_role", "role"),
        Index("idx_users_branch_inst", "branch_id", "institute_id"),
        Index("idx_users_phone_number", "phone_number"),
        Index("idx_users_inst_phone", "institute_id", "phone_number"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"usr_{uuid.uuid4().hex[:12]}")
    institute_id: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("institutes.id", ondelete="SET NULL"), nullable=True)
    branch_id: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(Text, unique=True, nullable=True)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    # PARENT accounts authenticate by phone + child roll number, so they carry no password.
    password_hash: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    phone_number: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    has_changed_password: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    last_login_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Google OAuth 2.0 Identity
    google_sub: Mapped[Optional[str]] = mapped_column(Text, unique=True, nullable=True, index=True)
    google_email: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    google_picture: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    google_linked_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    chat_consent_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Relationships
    institute: Mapped[Optional["Institute"]] = relationship("Institute", back_populates="users")
    branch: Mapped[Optional["Branch"]] = relationship("Branch", back_populates="users")
    notifications: Mapped[List["Notification"]] = relationship("Notification", back_populates="user", cascade="all, delete-orphan")
    push_subscriptions: Mapped[List["PushSubscription"]] = relationship("PushSubscription", back_populates="user", cascade="all, delete-orphan")


class PasswordResetRequest(Base, TimestampMixin):
    """Student password reset request requiring Branch Manager approval flow."""
    __tablename__ = "password_reset_requests"
    __table_args__ = (
        Index("idx_pwd_reset_user", "user_id"),
        Index("idx_pwd_reset_branch", "branch_id"),
        Index("idx_pwd_reset_status", "status"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"prr_{uuid.uuid4().hex[:12]}")
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    student_id: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("students.id", ondelete="SET NULL"), nullable=True)
    branch_id: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True)
    roll_number: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    student_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    student_email: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="PENDING")
    reset_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    otp_code_hash: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    otp_expires_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    otp_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    verification_method: Mapped[str] = mapped_column(Text, nullable=False, default="EMAIL_OTP", server_default="'EMAIL_OTP'")
    approved_by: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    completed_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)

    # Relationships
    user: Mapped["User"] = relationship("User", foreign_keys=[user_id])
    approver: Mapped[Optional["User"]] = relationship("User", foreign_keys=[approved_by])


class UserSession(Base, TimestampMixin):
    """Persisted multi-device authentication session ledger mapped to JWT `sid` claims."""
    __tablename__ = "user_sessions"
    __table_args__ = (
        Index("idx_user_sessions_user_active", "user_id", "is_revoked", "expires_at"),
        Index("idx_user_sessions_last_active", "last_active_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"sess_{uuid.uuid4().hex[:16]}")
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    auth_method: Mapped[str] = mapped_column(Text, nullable=False, default="PASSWORD", server_default="'PASSWORD'")
    device_label: Mapped[str] = mapped_column(Text, nullable=False, default="Unknown Device")
    user_agent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_revoked: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    revoked_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_active_at: Mapped[str] = mapped_column(Text, nullable=False, default=get_iso_now)
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)

    # Relationships
    user: Mapped["User"] = relationship("User", foreign_keys=[user_id])

