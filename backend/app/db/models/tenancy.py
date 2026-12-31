import uuid
from typing import Optional, List
from sqlalchemy import String, Text, Integer, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from backend.app.db.base import Base, TimestampMixin, UpdatedTimestampMixin, get_iso_now


class Institute(Base, TimestampMixin):
    """Educational institution multi-tenant top-level boundary."""
    __tablename__ = "institutes"

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"inst_{uuid.uuid4().hex[:12]}")
    name: Mapped[str] = mapped_column(Text, nullable=False)
    code: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    subjects: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_deleted: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=0, server_default="0")
    deleted_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True, default=None)

    # Relationships
    branches: Mapped[List["Branch"]] = relationship("Branch", back_populates="institute", cascade="all, delete-orphan")
    subjects_rel: Mapped[List["Subject"]] = relationship("Subject", back_populates="institute", cascade="all, delete-orphan")
    users: Mapped[List["User"]] = relationship("User", back_populates="institute")


class Branch(Base, TimestampMixin):
    """Campus branch under an educational institute."""
    __tablename__ = "branches"
    __table_args__ = (
        Index("idx_branches_inst", "institute_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"br_{uuid.uuid4().hex[:12]}")
    institute_id: Mapped[str] = mapped_column(Text, ForeignKey("institutes.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    city: Mapped[str] = mapped_column(Text, nullable=False)
    subjects: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_roll_sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # Relationships
    institute: Mapped["Institute"] = relationship("Institute", back_populates="branches")
    batches: Mapped[List["Batch"]] = relationship("Batch", back_populates="branch", cascade="all, delete-orphan")
    subjects_rel: Mapped[List["Subject"]] = relationship("Subject", back_populates="branch", cascade="all, delete-orphan")
    users: Mapped[List["User"]] = relationship("User", back_populates="branch")


class Subject(Base, TimestampMixin):
    """Subject/Course catalog item belonging to an institute or branch."""
    __tablename__ = "subjects"
    __table_args__ = (
        Index("idx_subjects_inst", "institute_id"),
        Index("idx_subjects_branch", "branch_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"sub_{uuid.uuid4().hex[:12]}")
    institute_id: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("institutes.id", ondelete="CASCADE"), nullable=True)
    branch_id: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("branches.id", ondelete="CASCADE"), nullable=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False, default="")

    # Relationships
    institute: Mapped[Optional["Institute"]] = relationship("Institute", back_populates="subjects_rel")
    branch: Mapped[Optional["Branch"]] = relationship("Branch", back_populates="subjects_rel")


class Batch(Base, UpdatedTimestampMixin):
    """Student cohort or test administration batch."""
    __tablename__ = "batches"
    __table_args__ = (
        Index("idx_batches_branch", "branch_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"batch_{uuid.uuid4().hex[:12]}")
    branch_id: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("branches.id", ondelete="CASCADE"), nullable=True)
    exam_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    academic_year: Mapped[str] = mapped_column(Text, nullable=False, default="2026")
    status: Mapped[str] = mapped_column(Text, nullable=False, default="QUEUED")
    total_submissions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_submissions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_submissions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # Relationships
    branch: Mapped[Optional["Branch"]] = relationship("Branch", back_populates="batches")
    students: Mapped[List["Student"]] = relationship("Student", back_populates="batch", cascade="all, delete-orphan")
    invite_links: Mapped[List["BatchInviteLink"]] = relationship(
        "BatchInviteLink", back_populates="batch", cascade="all, delete-orphan"
    )


class BatchInviteLink(Base, UpdatedTimestampMixin):
    """Time-limited QR / invite link allowing students to self-register and claim into a batch."""
    __tablename__ = "batch_invite_links"
    __table_args__ = (
        Index("uq_batch_invite_token", "token", unique=True),
        Index("idx_batch_invite_active", "batch_id", "is_revoked", "expires_at"),
        Index("idx_batch_invite_branch", "branch_id"),
        Index("idx_batch_invite_inst", "institute_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"inv_{uuid.uuid4().hex[:12]}")
    token: Mapped[str] = mapped_column(Text, nullable=False)
    institute_id: Mapped[str] = mapped_column(Text, ForeignKey("institutes.id", ondelete="CASCADE"), nullable=False)
    branch_id: Mapped[str] = mapped_column(Text, ForeignKey("branches.id", ondelete="CASCADE"), nullable=False)
    batch_id: Mapped[str] = mapped_column(Text, ForeignKey("batches.id", ondelete="CASCADE"), nullable=False)
    created_by: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    label: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    max_uses: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    use_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    is_revoked: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    revoked_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    revoked_by: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Relationships
    batch: Mapped["Batch"] = relationship("Batch", back_populates="invite_links")
    branch: Mapped["Branch"] = relationship("Branch")
    institute: Mapped["Institute"] = relationship("Institute")


class Student(Base, TimestampMixin):
    """Student identity record with numeric student ID for self-service claim."""
    __tablename__ = "students"
    __table_args__ = (
        Index("idx_students_num", "student_id_num"),
        Index("idx_students_batch", "batch_id"),
        Index("idx_students_user_id", "user_id"),
        Index("idx_students_roll_unique", "roll_number", unique=True),
        Index("idx_students_parent_phone", "parent_phone"),
        Index("idx_students_invite_link", "invite_link_id"),
        Index("uq_students_reg_idempotency", "registration_idempotency_key", unique=True),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"stu_{uuid.uuid4().hex[:12]}")
    batch_id: Mapped[str] = mapped_column(Text, ForeignKey("batches.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[Optional[str]] = mapped_column(Text, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    student_id_num: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    roll_number: Mapped[str] = mapped_column(Text, nullable=False)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Normalized 10-digit guardian mobile used for read-only parent portal access.
    parent_phone: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    account_claimed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    claimed_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    invite_link_id: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("batch_invite_links.id", ondelete="SET NULL"), nullable=True
    )
    registration_idempotency_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Relationships
    batch: Mapped["Batch"] = relationship("Batch", back_populates="students")
    user: Mapped[Optional["User"]] = relationship("User", foreign_keys=[user_id])



class ParentStudent(Base, TimestampMixin):
    """Read-only link between a PARENT user and an enrolled student.

    One parent may hold several children (siblings) and a student may have more
    than one parent (mother/father). Rows are soft-disabled with is_active so an
    outdated phone number can lose access without losing the audit trail.
    """

    __tablename__ = "parent_students"
    __table_args__ = (
        Index("uq_parent_student", "parent_user_id", "student_id", unique=True),
        Index("idx_parent_students_parent", "parent_user_id", "is_active"),
        Index("idx_parent_students_student", "student_id", "is_active"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=lambda: f"ps_{uuid.uuid4().hex[:12]}")
    parent_user_id: Mapped[str] = mapped_column(
        Text, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    student_id: Mapped[str] = mapped_column(
        Text, ForeignKey("students.id", ondelete="CASCADE"), nullable=False
    )
    institute_id: Mapped[str] = mapped_column(
        Text, ForeignKey("institutes.id", ondelete="CASCADE"), nullable=False
    )
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")


class InstituteSettings(Base, UpdatedTimestampMixin):
    """Per-institute configuration overrides (sparse JSON validated by InstituteSettingsConfig)."""

    __tablename__ = "institute_settings"

    institute_id: Mapped[str] = mapped_column(
        Text, ForeignKey("institutes.id", ondelete="CASCADE"), primary_key=True
    )
    config_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}", server_default="'{}'"
    )
    updated_by: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    institute: Mapped["Institute"] = relationship("Institute")
