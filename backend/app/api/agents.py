from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from sqlalchemy import select

from app.ai.agents import Request as AgentRequest
from app.api.auth import Auth, Database, csrf_protected
from app.api.organizations import Actor, ReadScope
from app.domain import agents, approvals, integrations, organizations, rag
from app.domain.auth_rate_limit import consume_limits
from app.domain.identity import IdentityError
from app.integrations.github import Unavailable
from app.persistence.agents import AgentRun

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/agents", tags=["Agent activity"])


def view(row):
    return {
        "id": row.id,
        "workflow": row.workflow,
        "status": row.status,
        "project_id": row.project_id,
        "meeting_id": row.meeting_id,
        "approval_id": row.approval_id,
        "error_code": row.error_code,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


@router.get("/runs")
def list_runs(
    db: Database,
    scope: ReadScope,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
):
    rows = db.scalars(
        select(AgentRun)
        .where(*agents.visible(scope))
        .order_by(AgentRun.created_at.desc(), AgentRun.id.desc())
        .offset((page - 1) * 25)
        .limit(26)
    ).all()
    return {"items": [view(row) for row in rows[:25]], "has_more": len(rows) > 25}


@router.post("/runs", status_code=202, dependencies=csrf_protected)
def launch(
    data: AgentRequest,
    db: Database,
    scope: ReadScope,
    actor: Actor,
    request: Request,
    auth: Auth,
):
    settings = request.app.state.settings
    if settings.app_env == "production" and settings.agent_control_database_url is None:
        raise IdentityError(503, "agent_unconfigured", "Agent workflows are unavailable.")
    workspace_id = scope.organization.id
    db.commit()
    consume_limits(
        request.app.state.database_engine,
        auth.key,
        "agent_launch",
        [(f"actor:{actor.id}", 20), (f"organization:{workspace_id}", 120)],
        3600,
    )
    organizations.identify(db, actor)
    scope = organizations.authorize(db, actor, workspace_id, write=True)
    row = agents.create(db, scope, actor, data)
    db.commit()
    return view(row)


@router.get("/runs/{run_id}")
def detail(run_id: UUID, db: Database, scope: ReadScope, request: Request):
    row = agents.get(db, scope, run_id)
    state = row.result or {}
    output = dict(state.get("result") or {})
    evidence = state.get("evidence", [])
    if "knowledge" in output:
        kind, parts = rag.materialize(
            db,
            scope,
            row.project_id,
            request.app.state.settings,
            output.pop("knowledge"),
        )
        output["answer"] = {"kind": kind, "parts": parts}
        evidence = [item for item in evidence if item["kind"] != "source"]
    if source_id := output.pop("github_source", None):
        settings = request.app.state.settings
        try:
            provider = integrations.client(settings)
            live = integrations.authorized_items(
                db, scope, row.project_id, UUID(source_id), settings, provider
            )
            output["github"] = integrations.summary(live)
        except (Unavailable, IdentityError):
            output["github"] = {"unavailable": True}
    if row.meeting_id and output.get("meeting_id"):
        output["meeting"] = agents.meeting_output(db, scope, row.meeting_id)
    approval_status = state.get("approval_status")
    if row.approval_id:
        approval_status = approvals.effective_status(
            approvals.get(db, scope, row.approval_id).request
        )
    return view(row) | {
        "tools": state.get("tools", []),
        "evidence": evidence,
        "result": output,
        "proposal": state.get("proposal"),
        "approval_status": approval_status,
        "execution": state.get("execution"),
        "usage_bound": row.usage_bound,
    }
