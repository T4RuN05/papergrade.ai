"""SQLAlchemy 2.0 ORM Models for Multi-Role RAG Assistant (Zero Heavy ML Deps)."""

import struct
from typing import List, Optional

from sqlalchemy import ForeignKey, Index, Integer, LargeBinary, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import TypeDecorator, UserDefinedType

from backend.app.db.base import Base


class _PgVector768(UserDefinedType):
    cache_ok = True

    def get_col_spec(self, **kw):
        return "vector(768)"


class Vector768(TypeDecorator):
    """Stores L2-normalized 768-dim float32 vectors in pgvector (PG) or BLOB (SQLite)."""

    impl = LargeBinary
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(_PgVector768())
        return dialect.type_descriptor(LargeBinary())

    def process_bind_param(self, value: Optional[List[float]], dialect):
        if value is None:
            return None
        if dialect.name == "postgresql":
            return "[" + ",".join(f"{float(x):.6f}" for x in value) + "]"
        return struct.pack(f"<{len(value)}f", *[float(x) for x in value])

    def process_result_value(self, value, dialect) -> Optional[List[float]]:
        if value is None:
            return None
        if isinstance(value, (bytes, bytearray)):
            n = len(value) // 4
            return list(struct.unpack(f"<{n}f", value))
        if isinstance(value, str):
            return [float(x) for x in value.strip("[]").split(",") if x]
        return list(value)


class KbDocument(Base):
    __tablename__ = "kb_documents"
    __table_args__ = (
        Index("idx_kb_docs_inst_vis_status", "institute_id", "visibility", "status"),
        Index("idx_kb_docs_inst_hash", "institute_id", "content_hash"),
        Index("idx_kb_docs_student_vis", "institute_id", "is_student_visible", "status"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    # NULL for GLOBAL (platform policy) and LIBRARY (shared multi-institute curriculum) docs.
    institute_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("institutes.id", ondelete="CASCADE"), nullable=True
    )
    branch_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("branches.id", ondelete="SET NULL"), nullable=True
    )
    batch_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("batches.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    doc_type: Mapped[str] = mapped_column(Text, nullable=False)
    subject: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    visibility: Mapped[str] = mapped_column(
        Text, nullable=False, default="INSTITUTE", server_default="INSTITUTE"
    )
    is_student_visible: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    enable_embeddings: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    allow_download: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="READY", server_default="READY"
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    content_hash: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    file_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    file_size_bytes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    page_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    storage_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    uploaded_by: Mapped[Optional[str]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    figure_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class KbDocumentInstitute(Base):
    """Explicit private access grants linking shared LIBRARY KB documents to institutes."""

    __tablename__ = "kb_document_institutes"
    __table_args__ = (
        Index("idx_kb_doc_inst_institute", "institute_id", "document_id"),
    )

    document_id: Mapped[str] = mapped_column(
        ForeignKey("kb_documents.id", ondelete="CASCADE"), primary_key=True
    )
    institute_id: Mapped[str] = mapped_column(
        ForeignKey("institutes.id", ondelete="CASCADE"), primary_key=True
    )
    granted_by: Mapped[Optional[str]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    is_student_visible: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class KbChunk(Base):
    __tablename__ = "kb_chunks"
    __table_args__ = (
        Index("idx_kb_chunks_doc_id", "document_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("kb_documents.id", ondelete="CASCADE"), nullable=False
    )
    institute_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("institutes.id", ondelete="CASCADE"), nullable=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[Optional[List[float]]] = mapped_column(Vector768(), nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class KbFigure(Base):
    """Multi-tenant extracted PDF figure/diagram linked to a KB document."""

    __tablename__ = "kb_figures"
    __table_args__ = (
        Index("idx_kb_figures_doc_page", "document_id", "pdf_page"),
        Index("idx_kb_figures_doc_fignum", "document_id", "fig_num"),
        Index("idx_kb_figures_inst", "institute_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("kb_documents.id", ondelete="CASCADE"), nullable=False
    )
    institute_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("institutes.id", ondelete="CASCADE"), nullable=True
    )
    pdf_page: Mapped[int] = mapped_column(Integer, nullable=False)
    printed_page: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    chapter_title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fig_label: Mapped[str] = mapped_column(Text, nullable=False)
    fig_num: Mapped[str] = mapped_column(Text, nullable=False)
    caption: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    semantic_caption: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    keywords_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    r2_key: Mapped[str] = mapped_column(Text, nullable=False)
    width: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    height: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_valid_diagram: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    __table_args__ = (Index("idx_chat_sessions_user", "user_id", "updated_at"),)

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    institute_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (Index("idx_chat_messages_session", "session_id", "created_at"),)

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    sender: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # Serialized Mark artifact cards for frontend reload ONLY. Never sent back to the LLM.
    artifacts_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Serialized citation chips (document_id, page_number, excerpt, can_open_pdf) for reload ONLY.
    sources_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
