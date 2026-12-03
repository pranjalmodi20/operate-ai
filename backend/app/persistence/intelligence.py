from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKeyConstraint, Index, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.planning import Base


class DomainEvent(Base):
    __tablename__ = "domain_events"
    __table_args__ = (
        Index(
            "ix_domain_events_ready",
            "available_at",
            "created_at",
            "id",
            postgresql_where=text("processed_at IS NULL AND dead_at IS NULL"),
        ),
        Index("ix_domain_events_project", "organization_id", "project_id", "created_at"),
        CheckConstraint("attempts >= 0", name="ck_domain_events_attempts"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    organization_id: Mapped[UUID]
    project_id: Mapped[UUID]
    event_type: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dead_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(server_default="0")
    error_code: Mapped[str | None] = mapped_column(String(40))


class ProjectHealth(Base):
    __tablename__ = "project_health"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    project_id: Mapped[UUID] = mapped_column(primary_key=True)
    report: Mapped[dict] = mapped_column(JSONB)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_event_id: Mapped[UUID]
