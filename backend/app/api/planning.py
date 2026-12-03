from datetime import timedelta
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel

from app.ai import planning_schema as schemas
from app.api.auth import Auth, Database, Input, csrf_protected
from app.api.organizations import Actor, ReadScope, WriteScope
from app.api.projects import Revision, WireTime
from app.domain import approvals, organizations, planning
from app.domain.auth_rate_limit import consume_limits
from app.persistence.identity import utcnow
from app.persistence.planning import PlanningRun

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/planning", tags=["AI planning"])


class Usage(BaseModel):
    attempts: int
    input_tokens: int | None
    output_tokens: int | None
    complete: bool
    estimated_usd: Decimal | None


class RunView(BaseModel):
    id: UUID
    approval_id: UUID | None
    status: Literal["running", "clarification", "draft", "failed"]
    version: int
    input: schemas.Brief
    team: list[schemas.TeamMember]
    plan: schemas.Plan | None
    questions: list[str]
    error_code: str | None
    provider: str | None
    model: str | None
    prompt_version: str
    usage: Usage
    created_at: WireTime


class RunSummary(BaseModel):
    id: UUID
    status: str
    project_name: str | None
    approval_id: UUID | None
    created_at: WireTime


class Edit(Input):
    version: Revision
    plan: schemas.Plan


class Review(Input):
    version: Revision


class ReviewLink(BaseModel):
    approval_id: UUID


class TeamPage(BaseModel):
    items: list[schemas.TeamMember]
    next_cursor: UUID | None


def interrupted(run: PlanningRun) -> bool:
    return run.status == "running" and run.created_at < utcnow() - timedelta(minutes=2)


def view(run: PlanningRun) -> RunView:
    timed_out = interrupted(run)
    known = [attempt["usage"] for attempt in run.attempts if attempt["usage"] is not None]
    return RunView(
        id=run.id,
        approval_id=run.approval_id,
        status="failed" if timed_out else run.status,
        version=run.version,
        input=schemas.Brief.model_validate(run.input_data),
        team=run.roster,
        plan=run.plan,
        questions=run.questions,
        provider=run.provider,
        model=run.model,
        prompt_version=run.prompt_version,
        created_at=run.created_at,
        error_code="planner_timeout" if timed_out else run.error_code,
        usage=Usage(
            attempts=len(run.attempts),
            input_tokens=sum(item["input"] for item in known) if known else None,
            output_tokens=sum(item["output"] for item in known) if known else None,
            complete=bool(known) and len(known) == len(run.attempts),
            estimated_usd=run.estimated_usd,
        ),
    )


@router.get("/team")
def team(
    db: Database,
    scope: ReadScope,
    q: Annotated[str, Query(max_length=120)] = "",
    cursor: UUID | None = None,
) -> TeamPage:
    items, next_cursor = organizations.list_members(
        db, scope.organization.id, q.strip(), cursor, 50
    )
    ids = [membership.id for membership, user in items if user.status == "active"]
    return TeamPage(
        items=planning.roster_for(db, scope.organization.id, ids), next_cursor=next_cursor
    )


@router.get("/runs")
def recent(db: Database, scope: ReadScope) -> list[RunSummary]:
    return [
        RunSummary(
            id=run.id,
            status="failed" if interrupted(run) else run.status,
            approval_id=run.approval_id,
            project_name=run.plan["project_name"] if run.plan else None,
            created_at=run.created_at,
        )
        for run in planning.recent(db, scope)
    ]


@router.post("/runs", status_code=201, dependencies=csrf_protected)
def generate(
    workspace_id: UUID,
    data: schemas.Brief,
    request: Request,
    db: Database,
    actor: Actor,
    scope: ReadScope,
    auth: Auth,
) -> RunView:
    settings = request.app.state.settings
    organization_id = scope.organization.id
    db.commit()
    consume_limits(
        request.app.state.database_engine,
        auth.key,
        "ai_planning",
        [
            (f"workspace:{organization_id}", settings.ai_workspace_runs_per_hour),
            (f"user:{actor.id}", settings.ai_runs_per_hour),
        ],
        3600,
    )
    organizations.identify(db, actor)
    workspace = organizations.authorize(db, actor, workspace_id)
    run = planning.reserve(db, workspace, actor, data, settings)
    db.commit()
    if run.status != "running":
        return view(run)

    changes = planning.generate(run, settings, request.app.state.planning_provider)
    organizations.identify(db, actor)
    workspace = organizations.authorize(db, actor, workspace_id)
    run = planning.get(db, workspace, run.id, own=True)
    for name, value in changes.items():
        setattr(run, name, value)
    db.commit()
    return view(run)


@router.get("/runs/{run_id}")
def get_run(run_id: UUID, db: Database, scope: ReadScope) -> RunView:
    return view(planning.get(db, scope, run_id, own=True))


@router.patch("/runs/{run_id}", dependencies=csrf_protected)
def update_run(run_id: UUID, data: Edit, db: Database, scope: WriteScope) -> RunView:
    run = planning.get(db, scope, run_id, own=True)
    planning.save(db, scope, run, data.plan, data.version)
    db.commit()
    return view(run)


@router.post("/runs/{run_id}/submit", dependencies=csrf_protected)
def submit(run_id: UUID, data: Review, db: Database, scope: WriteScope, actor: Actor) -> ReviewLink:
    run = planning.get(db, scope, run_id, own=True)
    result = approvals.submit_plan(db, scope, actor, run, data.version)
    db.commit()
    return ReviewLink(approval_id=result)
