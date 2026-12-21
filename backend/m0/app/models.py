"""m0 SQLAlchemy ORM models — documents, chunks, chunk_embeddings, agent_traces.

Source of target_metadata for Alembic migrations.
alembic/env.py must import this module.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from shared.db import Base

try:
    from pgvector.sqlalchemy import Vector
    _VECTOR_AVAILABLE = True
except ImportError:
    # Fallback so importing models does not break where pgvector is not installed (CI etc.)
    Vector = None  # type: ignore[assignment,misc]
    _VECTOR_AVAILABLE = False


# ---------------------------------------------------------------------------
# documents
# ---------------------------------------------------------------------------

class Document(Base):
    __tablename__ = "documents"

    doc_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    title: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source: Mapped[str] = mapped_column(
        String(50), nullable=False, default="upload"
    )
    category: Mapped[str | None] = mapped_column(String(100), nullable=True)
    file_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    markdown_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_filename: Mapped[str | None] = mapped_column(Text, nullable=True)
    upload_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="processing"
    )
    storage_synced: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    neo4j_synced: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    parser_used: Mapped[str | None] = mapped_column(String(50), nullable=True)
    doc_complexity: Mapped[str | None] = mapped_column(String(20), nullable=True)
    parsing_time_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # RBAC permission metadata — for future access control (currently only stored)
    department_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    user_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    permission_level: Mapped[str] = mapped_column(String(20), nullable=False, default="public")
    visibility: Mapped[str] = mapped_column(String(20), nullable=False, default="all")
    # SHA256 hash for duplicate detection (NULL for existing documents)
    file_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Stage 5b metadata validation quality score (0.0~1.0)
    metadata_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Stage 5 Gemini LLM call duration (ms) — for pipeline performance analysis
    stage5_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    chunks: Mapped[list["Chunk"]] = relationship(
        "Chunk", back_populates="document", cascade="all, delete-orphan"
    )


# ---------------------------------------------------------------------------
# chunks
# ---------------------------------------------------------------------------

class Chunk(Base):
    __tablename__ = "chunks"

    chunk_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    doc_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("documents.doc_id", ondelete="CASCADE"),
        nullable=False,
    )
    parent_chunk_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("chunks.chunk_id", ondelete="SET NULL"),
        nullable=True,
    )
    chunk_type: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # "parent" | "child"
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_header: Mapped[str | None] = mapped_column(Text, nullable=True)
    chunk_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # RBAC denormalization — used directly in pgVector filtering without a documents JOIN
    department_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    permission_level: Mapped[str] = mapped_column(String(20), nullable=False, default="public")

    document: Mapped["Document"] = relationship("Document", back_populates="chunks")
    embedding: Mapped["ChunkEmbedding | None"] = relationship(
        "ChunkEmbedding", back_populates="chunk", uselist=False
    )


# ---------------------------------------------------------------------------
# chunk_embeddings (pgVector)
# ---------------------------------------------------------------------------

def _embedding_column():
    """Choose the column type depending on whether pgvector is installed."""
    if _VECTOR_AVAILABLE:
        return mapped_column(Vector(1024), nullable=True)
    # Without pgvector: fall back to a Float array (cannot migrate/run — development convenience only)
    return mapped_column(Text, nullable=True)


class ChunkEmbedding(Base):
    __tablename__ = "chunk_embeddings"

    chunk_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("chunks.chunk_id", ondelete="CASCADE"),
        primary_key=True,
    )
    embedding: Mapped[list[float] | None] = _embedding_column()
    model_name: Mapped[str] = mapped_column(
        String(100), nullable=False, default="bge-m3"
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_: Mapped[dict | None] = mapped_column(
        "metadata", JSONB, nullable=True
    )

    chunk: Mapped["Chunk"] = relationship("Chunk", back_populates="embedding")


# ---------------------------------------------------------------------------
# agent_traces
# ---------------------------------------------------------------------------

class AgentTrace(Base):
    __tablename__ = "agent_traces"

    trace_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    task_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    agent_name: Mapped[str] = mapped_column(String(100), nullable=False)
    doc_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="running"
    )  # "running" | "success" | "fail"
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    execution_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
