from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Computed,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import UserDefinedType

from app.persistence.meetings import Base

DIMENSIONS = 1536
SOURCE_KEYS = ("organization_id", "source_type", "source_id")


class Vector(UserDefinedType):
    cache_ok = True

    def __init__(self, dimensions=DIMENSIONS):
        self.dimensions = int(dimensions)

    def get_col_spec(self, **_kwargs):
        return f"VECTOR({self.dimensions})"


class RagSource(Base):
    __tablename__ = "rag_sources"
    __table_args__ = (Index("ix_rag_queue", "state", "available_at"),)
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    source_type: Mapped[str] = mapped_column(String(16), primary_key=True)
    source_id: Mapped[UUID] = mapped_column(primary_key=True)
    project_id: Mapped[UUID | None]
    access_resource: Mapped[UUID]
    revision: Mapped[int] = mapped_column(BigInteger, server_default="1")
    indexed_revision: Mapped[int | None] = mapped_column(BigInteger)
    space: Mapped[str | None] = mapped_column(String(128))
    deleted: Mapped[bool] = mapped_column(server_default="false")
    state: Mapped[str] = mapped_column(String(12), server_default="pending")
    attempts: Mapped[int] = mapped_column(server_default="0")
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    lease: Mapped[UUID | None]


class RagChunk(Base):
    __tablename__ = "rag_chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            SOURCE_KEYS, [f"rag_sources.{key}" for key in SOURCE_KEYS], ondelete="CASCADE"
        ),
        Index("ix_rag_chunks_scope", "organization_id", "project_id", "space"),
        Index("ix_rag_chunks_source", *SOURCE_KEYS),
        Index("ix_rag_chunks_search", "search", postgresql_using="gin"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID]
    project_id: Mapped[UUID | None]
    source_type: Mapped[str] = mapped_column(String(16))
    source_id: Mapped[UUID]
    access_resource: Mapped[UUID]
    source_version: Mapped[int] = mapped_column(BigInteger)
    space: Mapped[str] = mapped_column(String(128))
    ordinal: Mapped[int]
    label: Mapped[str] = mapped_column(String(180))
    locator: Mapped[str] = mapped_column(String(100))
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[str | None] = mapped_column(Vector())
    search: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('simple'::regconfig, label || ' ' || content)", persisted=True),
    )


class RagThread(Base):
    __tablename__ = "rag_threads"
    __table_args__ = (Index("ix_rag_threads_owner", "organization_id", "user_id", "created_at"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    project_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RagTurn(Base):
    __tablename__ = "rag_turns"
    __table_args__ = (Index("ix_rag_turns_thread", "thread_id", "created_at"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    thread_id: Mapped[UUID] = mapped_column(ForeignKey("rag_threads.id", ondelete="CASCADE"))
    question: Mapped[str] = mapped_column(String(1200))
    result: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
