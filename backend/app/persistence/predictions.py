from datetime import date, datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKeyConstraint, Index, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.monitoring import Base
from app.persistence.tasks import task_fk


class PredictionSchedule(Base):
    __tablename__ = "prediction_schedule"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        Index("ix_prediction_schedule_due", "next_at", "project_id"),
    )
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    project_id: Mapped[UUID] = mapped_column(primary_key=True)
    next_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PredictionSnapshot(Base):
    __tablename__ = "prediction_snapshots"
    __table_args__ = (
        task_fk(),
        Index("ix_prediction_snapshots_timeline", "organization_id", "captured_at", "task_id"),
    )
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    project_id: Mapped[UUID] = mapped_column(primary_key=True)
    task_id: Mapped[UUID] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(primary_key=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    features: Mapped[dict] = mapped_column(JSONB)
    rule_flag: Mapped[bool]
    feature_version: Mapped[int]


class PredictionOutcome(Base):
    __tablename__ = "prediction_outcomes"
    __table_args__ = (
        task_fk(),
        Index(
            "ix_prediction_outcomes_task_time",
            "organization_id",
            "project_id",
            "task_id",
            "observed_at",
            "id",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    organization_id: Mapped[UUID]
    project_id: Mapped[UUID]
    task_id: Mapped[UUID]
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp()")
    )
    status: Mapped[str | None]
    deleted: Mapped[bool]
