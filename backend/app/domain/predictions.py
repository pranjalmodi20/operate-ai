from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select

from app.domain import dependency_graph, intelligence, monitoring
from app.persistence.predictions import PredictionOutcome
from app.persistence.tasks import Subtask, Task

FEATURE_VERSION = 1
HORIZON_DAYS = 7
RULE_FLAGS = {"task_overdue", "dependency_blocked", "negative_slack", "tight_slack"}
PRIORITIES = {"low": 0, "normal": 1, "high": 2, "urgent": 3}
Count = Annotated[int, Field(ge=0, le=1_000_000)]


class Features(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    estimated_minutes: Annotated[int, Field(ge=0, le=100000)]
    estimate_missing: Annotated[int, Field(ge=0, le=1)]
    remaining_hours: Annotated[float, Field(ge=0, le=194, allow_inf_nan=False)]
    priority: Annotated[int, Field(ge=0, le=3)]
    completion: Annotated[int, Field(ge=0, le=99)]
    subtasks: Count
    dependencies: Count
    blocked_dependencies: Count
    assignee_open_work: Count
    prior_status_changes: Count

    @model_validator(mode="after")
    def consistency(self):
        if (self.estimated_minutes == 0) != bool(self.estimate_missing):
            raise ValueError("Missing effort must agree with its indicator.")
        if self.blocked_dependencies > self.dependencies:
            raise ValueError("Blocked dependencies exceed total dependencies.")
        return self

    def vector(self) -> list[float]:
        return list(self.model_dump().values())


FEATURE_NAMES = tuple(Features.model_fields)
FEATURE_LABELS = {
    "estimated_minutes": "Estimated effort (minutes)",
    "estimate_missing": "Missing effort estimate",
    "remaining_hours": "Hours until the deadline",
    "priority": "Task priority",
    "completion": "Task completion percentage",
    "subtasks": "Subtask count",
    "dependencies": "Direct dependency count",
    "blocked_dependencies": "Unfinished prerequisites",
    "assignee_open_work": "Other open tasks for the busiest assignee in this project",
    "prior_status_changes": "Recorded status changes before prediction",
}


@dataclass(frozen=True)
class Observation:
    task_id: UUID
    title: str
    deadline_at: datetime
    features: Features
    rule_flag: bool
    rule_reasons: tuple[str, ...] = ()


def deadline_at(due: date | None, captured_at: datetime, timezone: ZoneInfo) -> datetime | None:
    local_day = captured_at.astimezone(timezone).date()
    if due is None or not 0 <= (due - local_day).days <= HORIZON_DAYS:
        return None
    return datetime.combine(due + timedelta(days=1), time.min, tzinfo=timezone).astimezone(UTC)


def observe(db, project, captured_at: datetime) -> list[Observation]:
    timezone = ZoneInfo(monitoring.workspace_timezone(db, project.organization_id))
    local_day = captured_at.astimezone(timezone).date()
    eligible = db.execute(
        select(Task.id, Task.priority)
        .where(
            *intelligence.by_project(Task, project),
            Task.deleted_at.is_(None),
            Task.status != "done",
            Task.due_date.between(local_day, local_day + timedelta(days=HORIZON_DAYS)),
        )
        .order_by(Task.id)
    ).all()
    if not eligible:
        return []
    ids = {id for id, _ in eligible}
    inputs = intelligence.inputs(db, project, as_of=local_day)
    graph = dependency_graph.analyze(inputs)
    work = {item.id: item for item in inputs.tasks}
    blocked = {item["id"]: len(item["blocked_by"]) for item in graph["tasks"]}
    prerequisites = Counter(target for _, target in inputs.edges)
    flagged: dict[str, set[str]] = {}
    for risk in graph["risks"]:
        if risk["code"] in RULE_FLAGS:
            for task_id in risk["task_ids"]:
                flagged.setdefault(task_id, set()).add(risk["code"])
    workload = Counter(
        member for task in inputs.tasks if task.status != "done" for member in task.assignees
    )
    subtask_counts = dict(
        db.execute(
            select(Subtask.task_id, func.count())
            .where(*intelligence.by_project(Subtask, project), Subtask.task_id.in_(ids))
            .group_by(Subtask.task_id)
        ).all()
    )
    changes = dict(
        db.execute(
            select(PredictionOutcome.task_id, func.count())
            .where(
                *intelligence.by_project(PredictionOutcome, project),
                PredictionOutcome.task_id.in_(ids),
                PredictionOutcome.observed_at <= captured_at,
                PredictionOutcome.status.is_not(None),
            )
            .group_by(PredictionOutcome.task_id)
        ).all()
    )
    result = []
    for id, priority in eligible:
        ref = str(id)
        task = work[ref]
        cutoff = deadline_at(task.due_date, captured_at, timezone)
        if cutoff is None:
            continue
        hours = (cutoff - captured_at).total_seconds() / 3600
        features = Features(
            estimated_minutes=task.estimated_minutes or 0,
            estimate_missing=int(task.estimated_minutes is None),
            remaining_hours=round(hours, 4),
            priority=PRIORITIES[priority],
            completion=task.completion_percentage,
            subtasks=subtask_counts.get(id, 0),
            dependencies=prerequisites[ref],
            blocked_dependencies=blocked[ref],
            assignee_open_work=max((workload[member] - 1 for member in task.assignees), default=0),
            prior_status_changes=changes.get(id, 0),
        )
        reasons = tuple(sorted(flagged.get(ref, ())))
        result.append(Observation(id, task.title, cutoff, features, bool(reasons), reasons))
    return result
