from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from app.api.auth import Database
from app.api.projects import ReadProject, WireTime
from app.domain import dependency_graph, intelligence, organizations, predictions, tasks
from app.domain.identity import IdentityError
from app.ml import artifacts
from app.persistence.identity import utcnow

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
    task = next((item for item in data.tasks if item.id == str(task_id)), None)
    if task is None:
        raise organizations.missing()
    if delay_workdays and task.status == "done":
        raise IdentityError(422, "task_already_completed", "Only unfinished work can be delayed.")
    try:
        return dependency_graph.impact(data, str(task_id), delay_workdays)
    except dependency_graph.InvalidGraph:
        raise IdentityError(
            409, "intelligence_invalid_graph", "The task dependencies are inconsistent."
        ) from None


class FeatureExplanation(BaseModel):
    feature: str
    label: str
    value: int | float
    reference_value: int | float
    probability_difference: Annotated[float, Field(ge=-1, le=1)]


class TaskPrediction(BaseModel):
    task_id: UUID
    title: str
    source: Literal["model", "rules", "unavailable"]
    model_version: str | None
    prediction_timestamp: WireTime
    deadline_at: WireTime | None
    delay_probability: Annotated[float, Field(ge=0, le=1)] | None
    rule_flag: bool | None
    rule_reasons: list[str]
    explanations: list[FeatureExplanation]


class PredictionPage(BaseModel):
    source: Literal["model", "rules"]
    model_version: str | None
    prediction_timestamp: WireTime
    horizon_days: int
    items: list[TaskPrediction]
    has_more: bool


def prediction_inputs(db, scope, request):
    project = lock_for_read(db, scope)
    now = utcnow()
    directory = request.app.state.settings.prediction_model_directory
    model = artifacts.load_model(directory, project.organization_id, predictions.FEATURE_VERSION)
    try:
        observations = [] if project.archived_at else predictions.observe(db, project, now)
    except dependency_graph.InvalidGraph:
        raise IdentityError(
            409, "intelligence_invalid_graph", "The task dependencies are inconsistent."
        ) from None
    timestamp = utcnow()
    observations = [item for item in observations if item.deadline_at > timestamp]
    return observations, timestamp, model, model.version() if model else None


def prediction_view(item, now, model, version):
    probability = artifacts.probability(model, item.features) if model else None
    return {
        "task_id": item.task_id,
        "title": item.title,
        "source": "model" if model else "rules",
        "model_version": version,
        "prediction_timestamp": now,
        "deadline_at": item.deadline_at,
        "delay_probability": probability,
        "rule_flag": item.rule_flag,
        "rule_reasons": item.rule_reasons,
        "explanations": artifacts.explanations(model, item.features, probability) if model else [],
    }


@router.get("/predictions", response_model=PredictionPage)
def prediction_page(
    db: Database,
    scope: ReadProject,
    request: Request,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
):
    observations, now, model, version = prediction_inputs(db, scope, request)
    observations.sort(key=lambda item: (not item.rule_flag, item.deadline_at, item.task_id))
    last = page * 25
    return {
        "source": "model" if model else "rules",
        "model_version": version,
        "prediction_timestamp": now,
        "horizon_days": predictions.HORIZON_DAYS,
        "items": [
            prediction_view(item, now, model, version) for item in observations[last - 25 : last]
        ],
        "has_more": len(observations) > last,
    }


@router.get("/tasks/{task_id}/prediction", response_model=TaskPrediction)
def task_prediction(task_id: UUID, db: Database, scope: ReadProject, request: Request):
    task = tasks.get(db, scope.project, task_id)
    observations, now, model, version = prediction_inputs(db, scope, request)
    for item in observations:
        if item.task_id == task_id:
            return prediction_view(item, now, model, version)
    return {
        "task_id": task_id,
        "title": task.title,
        "source": "unavailable",
        "model_version": None,
        "prediction_timestamp": now,
        "deadline_at": None,
        "delay_probability": None,
        "rule_flag": None,
        "rule_reasons": [],
        "explanations": [],
    }
