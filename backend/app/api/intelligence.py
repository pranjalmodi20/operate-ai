from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.api.auth import Database
from app.api.projects import ReadProject, WireTime
from app.domain import dependency_graph, intelligence, organizations
from app.domain.identity import IdentityError

router = APIRouter(
    prefix="/api/v1/workspaces/{workspace_id}/projects/{project_id}/intelligence",
    tags=["Project intelligence"],
)


class GraphTask(BaseModel):
    id: UUID
    title: str
    status: Literal["backlog", "todo", "in_progress", "in_review", "done"]
    layer: int
    blocked_by: list[UUID]
    critical: bool
    slack_minutes: int | None
    estimated_finish: date | None


class Edge(BaseModel):
    source: UUID
    target: UUID


class MilestoneSummary(BaseModel):
    id: UUID
    name: str
    status: Literal["planned", "in_progress", "completed"]
    due_date: date


class Risk(BaseModel):
    code: str
    severity: Literal["warning", "high"]
    summary: str
    explanation: str
    task_ids: list[UUID]
    milestone_ids: list[UUID]
    metrics: dict[str, int | str | None]


class Report(BaseModel):
    health: Literal["critical", "at_risk", "on_track", "no_data"]
    estimated_completion_date: date | None
    forecast_minutes: int
    critical_path: list[UUID]
    blocked_tasks: list[UUID]
    topological_order: list[UUID]
    milestones_completed: int
    milestones_total: int
    tasks: list[GraphTask]
    edges: list[Edge]
    risks: list[Risk]
    milestones: list[MilestoneSummary]
    as_of: date
    source: Literal["snapshot", "live"]
    calculated_at: WireTime
    worker_failed: bool
    refresh_pending: bool


class AffectedTask(BaseModel):
    task_id: UUID
    delay_minutes: int
    baseline_finish: date | None
    delayed_finish: date | None


class Impact(BaseModel):
    task_id: UUID
    delay_workdays: int
    prerequisites: list[UUID]
    dependents: list[UUID]
    upstream: list[UUID]
    downstream: list[UUID]
    baseline_completion: date | None
    delayed_completion: date | None
    project_delay_minutes: int
    affected: list[AffectedTask]


def lock_for_read(db: Database, scope: ReadProject):
    project = scope.project
    intelligence.acquire_project(db, project.organization_id, project.id)
    db.refresh(project)
    return project


@router.get("", response_model=Report)
def overview(db: Database, scope: ReadProject) -> dict:
    try:
        return intelligence.cached(db, lock_for_read(db, scope))
    except dependency_graph.InvalidGraph:
        raise IdentityError(
            409, "intelligence_invalid_graph", "The task dependencies are inconsistent."
        ) from None


@router.get("/tasks/{task_id}/impact", response_model=Impact)
def impact(
    task_id: UUID,
    db: Database,
    scope: ReadProject,
    delay_workdays: Annotated[int, Query(ge=0, le=365)] = 0,
) -> dict:
    data = intelligence.inputs(db, lock_for_read(db, scope))
    if str(task_id) not in {task.id for task in data.tasks}:
        raise organizations.missing()
    try:
        return dependency_graph.impact(data, str(task_id), delay_workdays)
    except dependency_graph.InvalidGraph:
        raise IdentityError(
            409, "intelligence_invalid_graph", "The task dependencies are inconsistent."
        ) from None
