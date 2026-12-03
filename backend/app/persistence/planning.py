from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.approvals import Base


class PlanningRun(Base):
    __tablename__ = "planning_runs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "approval_id"],
            ["approval_requests.organization_id", "approval_requests.id"],
        ),
        CheckConstraint(
            "status IN ('running','clarification','draft','failed')", name="ck_planning_status"
        ),
        Index("ix_planning_owner_runs", "organization_id", "initiator_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    initiator_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    approval_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(String(16))
    version: Mapped[int] = mapped_column(server_default="1")
    prompt_version: Mapped[str] = mapped_column(String(40))
    provider: Mapped[str | None] = mapped_column(String(12))
    model: Mapped[str | None] = mapped_column(String(100))
    input_data: Mapped[dict] = mapped_column(JSONB)
    roster: Mapped[list] = mapped_column(JSONB)
    plan: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    questions: Mapped[list] = mapped_column(JSONB, server_default="[]")
    attempts: Mapped[list] = mapped_column(JSONB, server_default="[]")
    estimated_usd: Mapped[Decimal | None] = mapped_column(Numeric(14, 8))
    error_code: Mapped[str | None] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
