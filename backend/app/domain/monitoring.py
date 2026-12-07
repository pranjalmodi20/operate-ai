import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.domain import dependency_graph, intelligence, tasks
from app.persistence.approvals import ApprovalRequest
from app.persistence.monitoring import MonitorPreference, MonitorSnapshot
from app.persistence.organizations import OrganizationSettings

Audience = Literal["none", "project_managers", "project_members"]
Severity = Literal["info", "warning", "high"]
SEVERITY = {"info": 0, "warning": 1, "high": 2}


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    events: bool = True
    daily: bool = True
    weekly: bool = True
    hour: Annotated[int, Field(strict=True, ge=0, le=23)] = 9
    weekday: Annotated[int, Field(strict=True, ge=0, le=6)] = 0
    audience: Audience = "none"
    minimum_severity: Severity = "warning"
    cooldown_hours: Annotated[int, Field(strict=True, ge=1, le=168)] = 24
    ai_summaries: bool = False
    auto_propose: bool = False


def next_slot(now: datetime, timezone: str, hour: int, weekday: int | None = None) -> datetime:
    local = now.astimezone(ZoneInfo(timezone))
    day = local.date()
    if weekday is not None:
        day += timedelta(days=(weekday - day.weekday()) % 7)
    candidate = datetime.combine(day, time(hour), tzinfo=local.tzinfo)
    if candidate <= local:
        candidate += timedelta(days=1 if weekday is None else 7)
    return candidate


def workspace_timezone(db, organization_id) -> str:
    return (
        db.scalar(
            select(OrganizationSettings.timezone).where(
                OrganizationSettings.organization_id == organization_id
            )
        )
        or "UTC"
    )


def configure(db, project, actor, preferences: Preferences, now: datetime) -> MonitorPreference:
    intelligence.acquire_project(db, project.organization_id, project.id)
    key = (project.organization_id, project.id)
    timezone = workspace_timezone(db, key[0])
    row = db.get(MonitorPreference, key, with_for_update=True)
    if row is None:
        row = MonitorPreference(organization_id=key[0], project_id=key[1])
        db.add(row)
    previous = row.options or {}
    same_hour = row.timezone == timezone and previous.get("hour") == preferences.hour
    row.configured_by = actor.id
    row.timezone = timezone
    row.options = preferences.model_dump()
    if not (preferences.enabled and preferences.daily):
        row.next_daily = None
    elif not (same_hour and row.next_daily):
        row.next_daily = next_slot(now, timezone, preferences.hour)
    if not (preferences.enabled and preferences.weekly):
        row.next_weekly = None
    elif not (same_hour and row.next_weekly and previous.get("weekday") == preferences.weekday):
        row.next_weekly = next_slot(now, timezone, preferences.hour, preferences.weekday)
    db.flush()
    return row


@dataclass(frozen=True)
class Finding:
    code: str
    severity: Severity
    title: str
    explanation: str
    evidence: dict
    resources: list[dict]
    identity: object
    recommendation: str | None = None
    sensitive: bool = False
    persistent: bool = True

    @property
    def fingerprint(self):
        value = json.dumps([self.code, self.identity], sort_keys=True)
        return hashlib.sha256(value.encode()).hexdigest()


RECOMMENDATIONS = {
    "task_overdue": "Review the overdue task and agree on a recovery step.",
    "dependency_blocked": "Review unfinished prerequisites and propose a follow-up task.",
    "negative_slack": "Review the affected task and its scheduling constraints.",
    "tight_slack": "Check whether the task can retain its remaining schedule margin.",
    "missing_estimate": "Ask the project team to confirm the effort estimate.",
    "project_finish_late": "Review the critical path with the project owner.",
    "milestone_overdue": "Review unfinished milestone work and confirm a recovery plan.",
    "milestone_due_soon": "Confirm the milestone handoff and outstanding work.",
    "workload_exceeds_availability": "Review forecast effort against the recorded availability.",
}


def refs(kind, ids):
    return [{"kind": kind, "id": str(id)} for id in ids]


def analyze(db, project, now, timezone):
    data = intelligence.inputs(db, project, as_of=now.astimezone(ZoneInfo(timezone)).date())
    graph = dependency_graph.analyze(data)
    total, completed, percent = tasks.progress(db, project)
    approvals = db.execute(
        select(ApprovalRequest.id, ApprovalRequest.created_at)
        .where(
            *intelligence.by_project(ApprovalRequest, project),
            ApprovalRequest.status.in_(("pending", "changes_requested")),
            ApprovalRequest.expires_at > now,
        )
        .order_by(ApprovalRequest.created_at, ApprovalRequest.id)
    ).all()
    metrics = {
        key: graph[key]
        for key in (
            "health",
            "as_of",
            "estimated_completion_date",
            "forecast_minutes",
            "critical_path",
            "blocked_tasks",
            "milestones_completed",
            "milestones_total",
        )
    }
    metrics.update(
        total_tasks=total,
        completed_tasks=completed,
        progress=percent,
        unresolved_approvals=len(approvals),
    )
    findings = {}
    for risk in graph["risks"]:
        code = risk["code"]
        task_ids = risk["task_ids"]
        milestone_ids = risk["milestone_ids"]
        evidence = risk["metrics"]
        # Slack and workload values can fluctuate on each analysis. Keep the alert identity stable.
        identity = [
            task_ids[:1] if code == "dependency_blocked" else sorted(task_ids),
            sorted(milestone_ids),
        ]
        if code == "workload_exceeds_availability":
            identity = [evidence["member_id"], evidence["week_of"]]
        if code == "project_finish_late":
            identity = str(project.id)
        finding = Finding(
            code,
            risk["severity"],
            risk["summary"],
            risk["explanation"],
            evidence,
            [
                *refs("project", [project.id]),
                *refs("task", task_ids),
                *refs("milestone", milestone_ids),
            ],
            identity,
            RECOMMENDATIONS.get(code),
            sensitive=code == "dependency_blocked",
        )
        findings[finding.fingerprint] = finding
    if approvals:
        finding = Finding(
            "unresolved_approvals",
            "warning",
            "Approval requests need review",
            "These requests are pending or awaiting changes and have a valid review window.",
            {"count": len(approvals), "oldest_request_at": approvals[0].created_at.isoformat()},
            [*refs("project", [project.id]), *refs("approval", [row.id for row in approvals[:10]])],
            str(project.id),
            "Open the Approval Center and review the outstanding decisions.",
        )
        findings[finding.fingerprint] = finding
    return metrics, list(findings.values())


def latest(db, project):
    return db.scalar(
        select(MonitorSnapshot)
        .where(*intelligence.by_project(MonitorSnapshot, project))
        .order_by(MonitorSnapshot.captured_at.desc(), MonitorSnapshot.id.desc())
        .limit(1)
    )


def changes(project, before, after, previous_id):
    result = []
    for field, title, explanation in (
        (
            "critical_path",
            "Critical path changed",
            "The forecast identifies a different sequence of critical tasks.",
        ),
        (
            "progress",
            "Project progress changed",
            "The mean completion percentage across current tasks changed.",
        ),
    ):
        if before[field] == after[field]:
            continue
        resources = refs("project", [project.id])
        if field == "critical_path":
            resources += refs("task", sorted(set(before[field]) | set(after[field])))
        result.append(
            Finding(
                f"{field}_changed",
                "info",
                title,
                explanation,
                {"previous": before[field], "current": after[field]},
                resources,
                str(previous_id),
                persistent=False,
            )
        )
    return result
