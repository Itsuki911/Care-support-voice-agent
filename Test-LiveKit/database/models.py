"""SQLAlchemy 2.x ORM models for users, conversations, memories, and memory_history."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class UserModel(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        onupdate=_utcnow,
        server_default=func.now(),
    )

    conversations: Mapped[list["ConversationModel"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    memories: Mapped[list["MemoryModel"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class ConversationModel(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant', 'system')", name="ck_conversations_role"),
        Index("ix_conversations_user_session_created", "user_id", "session_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[str] = mapped_column(String(255), nullable=False)
    trace_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    trace_span_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    livekit_item_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    user: Mapped["UserModel"] = relationship(back_populates="conversations")


class MemoryModel(Base):
    __tablename__ = "memories"
    __table_args__ = (
        CheckConstraint("importance >= 0.0 AND importance <= 1.0", name="ck_memories_importance"),
        CheckConstraint("confidence >= 0.0 AND confidence <= 1.0", name="ck_memories_confidence"),
        CheckConstraint("embedding_dimension > 0", name="ck_memories_embedding_dimension"),
        Index("ix_memories_user_updated", "user_id", "updated_at"),
        Index("ix_memories_user_model", "user_id", "embedding_model"),
        Index("ix_memories_user_type", "user_id", "memory_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    memory_type: Mapped[str] = mapped_column(String(64), nullable=False, default="fact")
    embedding: Mapped[list[float]] = mapped_column(Vector(768), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(128), nullable=False)
    embedding_dimension: Mapped[int] = mapped_column(Integer, nullable=False)
    importance: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.8)
    source_session_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        onupdate=_utcnow,
        server_default=func.now(),
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["UserModel"] = relationship(back_populates="memories")
    history_entries: Mapped[list["MemoryHistoryModel"]] = relationship(
        back_populates="memory", passive_deletes=True
    )


class MemoryHistoryModel(Base):
    """Audit trail for ADD / UPDATE / DELETE operations on memories."""

    __tablename__ = "memory_history"
    __table_args__ = (
        CheckConstraint("action IN ('ADD', 'UPDATE', 'DELETE')", name="ck_memory_history_action"),
        Index("ix_memory_history_user_created", "user_id", "created_at"),
        Index("ix_memory_history_memory_created", "memory_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    memory_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("memories.id", ondelete="SET NULL"), nullable=True
    )
    user_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    previous_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_session_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    backend: Mapped[str] = mapped_column(String(32), nullable=False, default="postgres", server_default="postgres")
    external_memory_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    memory: Mapped["MemoryModel | None"] = relationship(back_populates="history_entries")


class Mem0MemoryIdMapModel(Base):
    """Mapping between legacy PostgreSQL memory UUIDs and Mem0 memory UUIDs."""

    __tablename__ = "mem0_memory_id_map"
    __table_args__ = (
        Index("ix_mem0_memory_id_map_user", "user_id"),
    )

    legacy_memory_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    mem0_memory_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), unique=True, nullable=False)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    migrated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )


class RAGCorpusModel(Base):
    """Logical collection of external documents for RAG."""

    __tablename__ = "rag_corpora"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        onupdate=_utcnow,
        server_default=func.now(),
    )

    documents: Mapped[list["RAGDocumentModel"]] = relationship(
        back_populates="corpus", cascade="all, delete-orphan"
    )


class RAGDocumentModel(Base):
    """Source document metadata stored for RAG ingestion and citation tracking."""

    __tablename__ = "rag_documents"
    __table_args__ = (
        Index("ix_rag_documents_corpus_created", "corpus_id", "created_at"),
        Index("ix_rag_documents_corpus_filename", "corpus_id", "filename"),
        Index("uq_rag_documents_corpus_hash", "corpus_id", "file_hash", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    corpus_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("rag_corpora.id", ondelete="CASCADE"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    file_type: Mapped[str] = mapped_column(String(32), nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        onupdate=_utcnow,
        server_default=func.now(),
    )

    corpus: Mapped["RAGCorpusModel"] = relationship(back_populates="documents")
    chunks: Mapped[list["RAGChunkModel"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class RAGChunkModel(Base):
    """Chunked text and pgvector embedding belonging to a RAG document."""

    __tablename__ = "rag_chunks"
    __table_args__ = (
        CheckConstraint("chunk_index >= 0", name="ck_rag_chunks_chunk_index"),
        CheckConstraint("embedding_dimension > 0", name="ck_rag_chunks_embedding_dimension"),
        Index("ix_rag_chunks_document_index", "document_id", "chunk_index", unique=True),
        Index("ix_rag_chunks_embedding_model", "embedding_model"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("rag_documents.id", ondelete="CASCADE"), nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    embedding: Mapped[list[float]] = mapped_column(Vector(768), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(128), nullable=False)
    embedding_dimension: Mapped[int] = mapped_column(Integer, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    document: Mapped["RAGDocumentModel"] = relationship(back_populates="chunks")


class SecretaryEmployeeModel(Base):
    """Fictional employee directory for TEST-Secretary mode verification."""

    __tablename__ = "secretary_employees"

    employee_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    department: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    events: Mapped[list["SecretaryEventModel"]] = relationship(
        back_populates="employee", cascade="all, delete-orphan"
    )
    tasks: Mapped[list["SecretaryTaskModel"]] = relationship(
        back_populates="employee", cascade="all, delete-orphan"
    )


class SecretaryEventModel(Base):
    """Scheduled meetings and work blocks for TEST-Secretary mode."""

    __tablename__ = "secretary_events"
    __table_args__ = (
        Index("ix_secretary_events_emp_start", "employee_id", "start_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    seed_key: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    employee_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("secretary_employees.employee_id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)  # "meeting" | "work"
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    location: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    employee: Mapped["SecretaryEmployeeModel"] = relationship(back_populates="events")


class SecretaryTaskModel(Base):
    """Tasks with deadlines for TEST-Secretary mode."""

    __tablename__ = "secretary_tasks"
    __table_args__ = (
        Index("ix_secretary_tasks_emp_due", "employee_id", "due_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    seed_key: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    employee_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("secretary_employees.employee_id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")  # "pending" | "completed"
    priority: Mapped[str] = mapped_column(String(32), nullable=False, default="medium")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    employee: Mapped["SecretaryEmployeeModel"] = relationship(back_populates="tasks")
