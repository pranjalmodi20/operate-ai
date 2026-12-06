from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Path, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.api.auth import Database, Input, csrf_protected
from app.api.organizations import Actor, ReadScope, WriteScope
from app.api.projects import WireTime, WriteProject
from app.domain import approvals
from app.domain.action_policy import EvidenceInput
from app.persistence.approvals import ApprovalRequest, ApprovalRevision

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}", tags=["Approvals"])
collection = "/approvals"
item = collection + "/{approval_id}"
Status = Literal["pending", "approved", "rejected", "changes_requested", "expired", "cancelled"]
Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
Evidence = Annotated[list[EvidenceInput], Field(max_length=20)]


class Submission(Input):
    action_type: Annotated[str, StringConstraints(min_length=1, max_length=40)]
    target_id: UUID
    payload: dict
    reasoning: Reason
    evidence: Evidence = Field(default_factory=list)
    expires_in_minutes: Annotated[int, Field(strict=True, ge=1, le=10080)] = 1440


class ReviewInput(Input):
    digest: Digest


class Justification(ReviewInput):
    reason: Reason


class RevisionInput(ReviewInput):
    payload: dict
    reasoning: Reason | None = None
    evidence: Evidence | None = None


class ExecutionView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    status: Literal["not_started", "executing", "executed", "failed"]
    revision: int | None
    result: dict | None
    error_code: str | None
    started_at: WireTime | None
    finished_at: WireTime | None


class DecisionView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    revision: int
    reviewer_name: str
    kind: Literal["approved", "rejected", "changes_requested"]
    reason: str | None
    created_at: WireTime


class AuditView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    revision: int
    event: str
    code: str | None
    created_at: WireTime


class RevisionView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    revision: int
    digest: str
    payload: dict
    original_state: dict
    reasoning: str
    evidence: list[dict]
    affected_resources: list[dict]
    resource_version: int
    policy_version: int
    created_at: WireTime


class Summary(BaseModel):
    id: UUID
    organization_id: UUID
    project_id: UUID | None
    project_name: str
    agent_name: str
    action_type: str
    status: Status
    execution_status: str
    current_revision: int
    expires_at: WireTime
    created_at: WireTime
    updated_at: WireTime


class Detail(Summary):
    target_id: UUID
    consequence: str
    revision: RevisionView
    decisions: list[DecisionView]
    audit: list[AuditView]
    execution: ExecutionView
    can_review: bool
    can_modify: bool
    can_cancel: bool


class Page(BaseModel):
    items: list[Summary]
    has_more: bool


def summary(request: ApprovalRequest, project_name: str, execution_status: str) -> Summary:
    return Summary(
        id=request.id,
        organization_id=request.organization_id,
        project_id=request.project_id,
        project_name=project_name or "New project",
        agent_name=request.agent_name,
        action_type=request.action_type,
        status=approvals.effective_status(request),
        execution_status=execution_status,
        current_revision=request.current_revision,
        expires_at=request.expires_at,
        created_at=request.created_at,
        updated_at=request.updated_at,
    )


def revision_view(current: ApprovalRevision) -> RevisionView:
    original = {
        key: value for key, value in current.original_state.items() if key != "plan_baseline"
    }
    return RevisionView.model_validate(current).model_copy(update={"original_state": original})


def detail(db: Database, review: approvals.Review, actor: Actor) -> Detail:
    request = review.request
    execution = approvals.receipt(db, request)
    current = approvals.current_revision(db, request)
    name = review.scope.project.name if review.scope else current.payload["plan"]["project_name"]
    row = summary(request, name, execution.status)
    return Detail(
        **row.model_dump(),
        target_id=request.target_id,
        consequence=review.policy.consequence,
        revision=revision_view(current),
        decisions=[
            DecisionView.model_validate(entry) for entry in approvals.decisions(db, request)
        ],
        audit=[AuditView.model_validate(entry) for entry in approvals.history(db, request)],
        execution=ExecutionView.model_validate(execution),
        can_review=row.status == "pending" and approvals.is_reviewer(review, actor),
        can_modify=row.status in approvals.OPEN and approvals.can_modify(review, actor),
        can_cancel=row.status in approvals.OPEN and approvals.can_cancel(review, actor),
    )


@router.get(collection)
def list_approvals(
    db: Database,
    scope: ReadScope,
    status: Status | None = None,
    page: Annotated[int, Query(ge=1, le=10000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
) -> Page:
    rows, has_more = approvals.visible_queue(db, scope, status, page, page_size)
    return Page(
        items=[summary(request, name, state) for request, name, state in rows], has_more=has_more
    )


@router.post("/projects/{project_id}/approvals", status_code=201, dependencies=csrf_protected)
def submit_approval(
    data: Submission,
    response: Response,
    db: Database,
    project: WriteProject,
    actor: Actor,
) -> Summary:
    request = approvals.submit(
        db,
        project,
        actor,
        agent_name="Manual proposal",
        action_type=data.action_type,
        target_id=data.target_id,
        payload=data.payload,
        reasoning=data.reasoning,
        evidence=data.evidence,
        expires_in_minutes=data.expires_in_minutes,
    )
    db.commit()
    response.headers["Location"] = (
        f"/api/v1/workspaces/{request.organization_id}/approvals/{request.id}"
    )
    return summary(request, project.project.name, "not_started")


@router.get(item)
def read_approval(approval_id: UUID, db: Database, scope: ReadScope, actor: Actor) -> Detail:
    return detail(db, approvals.get(db, scope, approval_id), actor)


@router.get(item + "/revisions/{number}")
def revision_history(
    approval_id: UUID,
    number: Annotated[int, Path(ge=1)],
    db: Database,
    scope: ReadScope,
) -> RevisionView:
    review = approvals.get(db, scope, approval_id)
    return revision_view(approvals.get_revision(db, review.request, number))


@router.get(item + "/execution")
def execution(approval_id: UUID, db: Database, scope: ReadScope) -> ExecutionView:
    review = approvals.get(db, scope, approval_id)
    return ExecutionView.model_validate(approvals.receipt(db, review.request))


def persist_expiry(db: Database, review: approvals.Review, actor: Actor, allowed: bool) -> None:
    if allowed and approvals.expire_open(db, review.request, actor):
        db.commit()
        approvals.require_state(review.request, *approvals.OPEN)


@router.post(item + "/approve", dependencies=csrf_protected)
def approve(
    approval_id: UUID,
    data: ReviewInput,
    db: Database,
    scope: WriteScope,
    actor: Actor,
) -> Detail:
    review = approvals.get(db, scope, approval_id)
    persist_expiry(db, review, actor, approvals.is_reviewer(review, actor))
    approvals.decide(db, review, actor, data.digest, "approved", None)
    if not review.request.deferred_execution:
        approvals.execute(db, review, actor)
    response = detail(db, review, actor)
    db.commit()
    return response


@router.patch(item + "/revision", dependencies=csrf_protected)
def modify(
    approval_id: UUID,
    data: RevisionInput,
    db: Database,
    scope: WriteScope,
    actor: Actor,
) -> Detail:
    review = approvals.get(db, scope, approval_id)
    persist_expiry(db, review, actor, approvals.can_modify(review, actor))
    approvals.revise(db, review, actor, data.digest, data.payload, data.reasoning, data.evidence)
    response = detail(db, review, actor)
    db.commit()
    return response


@router.post(item + "/cancel", dependencies=csrf_protected)
def cancel(
    approval_id: UUID,
    data: ReviewInput,
    db: Database,
    scope: WriteScope,
    actor: Actor,
) -> Detail:
    review = approvals.get(db, scope, approval_id)
    persist_expiry(db, review, actor, approvals.can_cancel(review, actor))
    approvals.cancel(db, review, actor, data.digest)
    response = detail(db, review, actor)
    db.commit()
    return response


def review_decision(
    approval_id: UUID,
    kind: str,
    data: Justification,
    db: Database,
    scope: WriteScope,
    actor: Actor,
) -> Detail:
    review = approvals.get(db, scope, approval_id)
    persist_expiry(db, review, actor, approvals.is_reviewer(review, actor))
    approvals.decide(db, review, actor, data.digest, kind, data.reason)
    response = detail(db, review, actor)
    db.commit()
    return response


@router.post(item + "/reject", dependencies=csrf_protected)
def reject(
    approval_id: UUID,
    data: Justification,
    db: Database,
    scope: WriteScope,
    actor: Actor,
) -> Detail:
    return review_decision(approval_id, "rejected", data, db, scope, actor)


@router.post(item + "/request-changes", dependencies=csrf_protected)
def request_changes(
    approval_id: UUID,
    data: Justification,
    db: Database,
    scope: WriteScope,
    actor: Actor,
) -> Detail:
    return review_decision(approval_id, "changes_requested", data, db, scope, actor)
