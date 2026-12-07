from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.agents import Base


class ProjectRecord:
    organization_id: Mapped[UUID]
    project_id: Mapped[UUID]

    @classmethod
    def project_fk(cls):
        return ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        )


class MonitorPreference(ProjectRecord, Base):
    __tablename__ = "monitor_preferences"
    __table_args__ = (ProjectRecord.project_fk(),)
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    project_id: Mapped[UUID] = mapped_column(primary_key=True)
    configured_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    timezone: Mapped[str]
    options: Mapped[dict] = mapped_column(JSONB)
    next_daily: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    next_weekly: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class MonitorJob(ProjectRecord, Base):
    __tablename__ = "monitor_jobs"
    __table_args__ = (
        ProjectRecord.project_fk(),
        UniqueConstraint("organization_id", "project_id", "kind", "key"),
        Index("ix_monitor_jobs_due", "status", "available_at", "id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    kind: Mapped[str]
    key: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="queued")
    attempts: Mapped[int] = mapped_column(server_default="0")
    lease: Mapped[UUID | None]
    error: Mapped[str | None]
    subject_id: Mapped[UUID | None]
    slot: Mapped[date | None]
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MonitorSnapshot(ProjectRecord, Base):
    __tablename__ = "monitor_snapshots"
    __table_args__ = (
        ProjectRecord.project_fk(),
        Index("ix_monitor_snapshots_project_time", "organization_id", "project_id", "captured_at"),
    )
    id: Mapped[UUID] = mapped_column(ForeignKey("monitor_jobs.id"), primary_key=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    metrics: Mapped[dict] = mapped_column(JSONB)


class MonitorInsight(ProjectRecord, Base):
    __tablename__ = "monitor_insights"
    __table_args__ = (
        ProjectRecord.project_fk(),
        UniqueConstraint("organization_id", "project_id", "fingerprint"),
        ForeignKeyConstraint(
            ["organization_id", "approval_id"],
            ["approval_requests.organization_id", "approval_requests.id"],
        ),
        Index("ix_monitor_insights_project_time", "organization_id", "project_id", "last_seen"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    fingerprint: Mapped[str]
    code: Mapped[str]
    severity: Mapped[str]
    title: Mapped[str]
    explanation: Mapped[str]
    evidence: Mapped[dict] = mapped_column(JSONB)
    resources: Mapped[list] = mapped_column(JSONB)
    recommendation: Mapped[str | None]
    sensitive: Mapped[bool]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approval_id: Mapped[UUID | None]


class MonitorReport(ProjectRecord, Base):
    __tablename__ = "monitor_reports"
    __table_args__ = (
        ProjectRecord.project_fk(),
        UniqueConstraint("organization_id", "project_id", "kind", "period_start"),
        Index("ix_monitor_reports_workspace_time", "organization_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(ForeignKey("monitor_snapshots.id"), primary_key=True)
    kind: Mapped[str]
    period_start: Mapped[date]
    period_end: Mapped[date]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    content: Mapped[dict] = mapped_column(JSONB)


class MonitorNotice(ProjectRecord, Base):
    __tablename__ = "monitor_notices"
    __table_args__ = (
        ProjectRecord.project_fk(),
        Index("ix_monitor_notices_workspace_time", "organization_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    kind: Mapped[str]
    subject_id: Mapped[UUID]
    audience: Mapped[str]
    title: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MonitorReceipt(Base):
    __tablename__ = "monitor_receipts"
    notice_id: Mapped[UUID] = mapped_column(
        ForeignKey("monitor_notices.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MonitorUsage(ProjectRecord, Base):
    __tablename__ = "monitor_usage"
    __table_args__ = (ProjectRecord.project_fk(),)
    job_id: Mapped[UUID] = mapped_column(ForeignKey("monitor_jobs.id"), primary_key=True)
    attempt: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str]
    model: Mapped[str]
    prompt_version: Mapped[str]
    status: Mapped[str]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    estimated_usd: Mapped[Decimal | None] = mapped_column(Numeric(18, 9))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
