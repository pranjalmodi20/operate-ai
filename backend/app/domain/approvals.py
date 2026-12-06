import hmac
from dataclasses import dataclass
from datetime import UTC, timedelta
from uuid import UUID, uuid4

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.logging import logger
from app.domain import action_policy, organizations, projects
from app.domain.action_policy import EvidenceInput, Policy
from app.domain.identity import IdentityError
from app.persistence.approvals import (
    ApprovalAudit,
    ApprovalDecision,
    ApprovalExecution,
    ApprovalRequest,
    ApprovalRevision,
)
from app.persistence.identity import User, utcnow
from app.persistence.organizations import Membership
from app.persistence.planning import PlanningRun
from app.persistence.projects import Project, ProjectMember

OPEN = ("pending", "changes_requested")
REVIEWER_ROLES = ("owner", "manager")


@dataclass(frozen=True)
class Review:
    request: ApprovalRequest
    workspace: organizations.Scope | None
    scope: projects.ProjectScope | None
    policy: Policy


def keys(request: ApprovalRequest):
    return {
        "organization_id": request.organization_id,
        "approval_id": request.id,
    }


def in_request(model, request: ApprovalRequest):
    return tuple(getattr(model, key) == value for key, value in keys(request).items())


def record(db: Session, request: ApprovalRequest, actor: User, event: str, code: str | None = None):
    db.add(
        ApprovalAudit(
            **keys(request),
            actor_id=actor.id,
            event=event,
            code=code,
            revision=request.current_revision,
            created_at=utcnow(),
        )
    )


def set_status(request: ApprovalRequest, status: str):
    request.status = status
    request.updated_at = utcnow()


def workspace_visible(workspace: organizations.Scope):
    if workspace.membership.role in REVIEWER_ROLES:
        return ApprovalRequest.project_id.is_(None)
    return and_(
        ApprovalRequest.project_id.is_(None),
        ApprovalRequest.initiator_id == workspace.membership.user_id,
    )


def visible_queue(db, workspace, status, page, page_size):
    query = (
        select(
            ApprovalRequest,
            func.coalesce(Project.name, ApprovalRevision.payload["plan"]["project_name"].astext),
            ApprovalExecution.status.label("execution_status"),
        )
        .outerjoin(
            Project,
            and_(
                Project.id == ApprovalRequest.project_id,
                Project.organization_id == ApprovalRequest.organization_id,
            ),
        )
        .join(
            ApprovalExecution,
            and_(
                ApprovalExecution.organization_id == ApprovalRequest.organization_id,
                ApprovalExecution.approval_id == ApprovalRequest.id,
            ),
        )
        .outerjoin(
            ApprovalRevision,
            and_(
                ApprovalRevision.organization_id == ApprovalRequest.organization_id,
                ApprovalRevision.approval_id == ApprovalRequest.id,
                ApprovalRevision.revision == ApprovalRequest.current_revision,
            ),
        )
        .where(
            or_(workspace_visible(workspace), projects.visibility(workspace)),
            ApprovalRequest.organization_id == workspace.organization.id,
        )
    )
    if status == "expired":
        query = query.where(
            or_(
                ApprovalRequest.status == "expired",
                and_(
                    ApprovalRequest.status.in_(OPEN),
                    ApprovalRequest.expires_at <= func.now(),
                ),
            )
        )
    elif status is not None:
        query = query.where(ApprovalRequest.status == status)
        if status in OPEN:
            query = query.where(ApprovalRequest.expires_at > func.now())
    rows = db.execute(
        query.order_by(ApprovalRequest.created_at.desc(), ApprovalRequest.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size + 1)
    ).all()
    return rows[:page_size], len(rows) > page_size


def get(db: Session, workspace: organizations.Scope, request_id: UUID) -> Review:
    request = db.scalar(
        select(ApprovalRequest).where(
            ApprovalRequest.organization_id == workspace.organization.id,
            ApprovalRequest.id == request_id,
        )
    )
    if request is None:
        raise organizations.missing()
    if request.project_id is None:
        if workspace.membership.role not in REVIEWER_ROLES and (
            workspace.membership.user_id != request.initiator_id
        ):
            raise organizations.missing()
        scope = None
    else:
        scope = projects.authorize(db, workspace, request.project_id)
    return Review(request, workspace, scope, action_policy.policy_for(request.action_type))


def get_revision(db: Session, request: ApprovalRequest, number: int) -> ApprovalRevision:
    revision = db.get(ApprovalRevision, (*keys(request).values(), number))
    if revision is None:
        raise organizations.missing()
    return revision


def current_revision(db: Session, request: ApprovalRequest) -> ApprovalRevision:
    return get_revision(db, request, request.current_revision)


def receipt(db: Session, request: ApprovalRequest) -> ApprovalExecution:
    result = db.get(ApprovalExecution, tuple(keys(request).values()))
    if result is None:
        raise organizations.missing()
    return result


def decisions(db: Session, request: ApprovalRequest):
    return db.scalars(
        select(ApprovalDecision)
        .where(*in_request(ApprovalDecision, request))
        .order_by(ApprovalDecision.revision.desc())
    ).all()


def history(db: Session, request: ApprovalRequest):
    return db.scalars(
        select(ApprovalAudit)
        .where(*in_request(ApprovalAudit, request))
        .order_by(ApprovalAudit.created_at.desc(), ApprovalAudit.id.desc())
        .limit(100)
    ).all()


def effective_status(request: ApprovalRequest):
    if request.status in OPEN and request.expires_at <= utcnow():
        return "expired"
    return request.status


def expire_open(db: Session, request: ApprovalRequest, actor: User) -> bool:
    if request.status in OPEN and request.expires_at <= utcnow():
        set_status(request, "expired")
        record(db, request, actor, "request.expired")
        return True
    return False


def revision_digest(request: ApprovalRequest, revision: ApprovalRevision) -> str:
    return action_policy.canonical_digest(
        {
            "organization_id": str(request.organization_id),
            "project_id": str(request.project_id) if request.project_id is not None else None,
            "approval_id": str(request.id),
            "target_id": str(request.target_id),
            "initiator_id": str(request.initiator_id),
            "agent_name": request.agent_name,
            "action": request.action_type,
            "expires_at": request.expires_at.astimezone(UTC).isoformat(),
            "revision": revision.revision,
            "policy_version": revision.policy_version,
            "resource_version": revision.resource_version,
            "payload": revision.payload,
            "reasoning": revision.reasoning,
            "original_state": revision.original_state,
            "evidence": revision.evidence,
            "affected_resources": revision.affected_resources,
        }
    )


def prepare(db, review: Review, data: dict, evidence: list[EvidenceInput]):
    if review.scope is None:
        if evidence:
            raise IdentityError(
                422, "approval_payload_invalid", "Workspace plans use draft evidence."
            )
        prepared = action_policy.prepare_workspace(
            db,
            review.workspace,
            review.policy,
            review.request.target_id,
            data,
        )
        if prepared.target.initiator_id != review.request.initiator_id or (
            prepared.target.approval_id is not None
            and prepared.target.approval_id != review.request.id
        ):
            raise organizations.missing()
        return prepared, action_policy.workspace_evidence(prepared)
    prepared = action_policy.prepare(
        db,
        review.scope.project,
        review.policy,
        review.request.target_id,
        data,
    )
    return prepared, action_policy.evidence_resources(db, review.scope.project, evidence)


def new_revision(
    db: Session,
    review: Review,
    author: User,
    data: dict,
    reasoning: str,
    evidence: list[EvidenceInput],
) -> ApprovalRevision:
    request = review.request
    prepared, resolved_evidence = prepare(db, review, data, evidence)
    revision = ApprovalRevision(
        **keys(request),
        revision=request.current_revision,
        author_id=author.id,
        payload=prepared.payload.model_dump(mode="json"),
        reasoning=reasoning,
        original_state=prepared.original,
        affected_resources=prepared.affected,
        evidence=resolved_evidence,
        resource_version=prepared.target.version,
        policy_version=action_policy.POLICY_VERSION,
        digest="",
    )
    revision.digest = revision_digest(request, revision)
    db.add(revision)
    return revision


def submit(
    db: Session,
    scope: projects.ProjectScope,
    requester: User,
    *,
    agent_name: str,
    action_type: str,
    target_id: UUID,
    payload: dict,
    reasoning: str,
    evidence: list[EvidenceInput],
    expires_in_minutes: int,
    defer_execution: bool = False,
) -> ApprovalRequest:
    """Trusted proposal capability. The caller must supply a validated human/project scope."""
    policy = action_policy.policy_for(action_type)
    policy.require_project(scope)
    request = ApprovalRequest(
        id=uuid4(),
        organization_id=scope.project.organization_id,
        project_id=scope.project.id,
        initiator_id=requester.id,
        agent_name=agent_name,
        deferred_execution=defer_execution,
        action_type=action_type,
        target_id=target_id,
        status="pending",
        current_revision=1,
        expires_at=utcnow() + timedelta(minutes=expires_in_minutes),
    )
    db.add(request)
    db.flush()
    store_submission(
        db, Review(request, None, scope, policy), requester, payload, reasoning, evidence
    )
    return request


def store_submission(db, review, requester, payload, reasoning, evidence):
    request = review.request
    new_revision(db, review, requester, payload, reasoning, evidence)
    db.add(ApprovalExecution(**keys(request), status="not_started"))
    record(db, request, requester, "request.submitted")
    return request


def submit_plan(
    db: Session,
    workspace: organizations.Scope,
    requester: User,
    run: PlanningRun,
    version: int,
    *,
    defer_execution: bool = False,
) -> UUID:
    if run.version != version or run.plan is None:
        raise IdentityError(409, "planner_version_conflict", "Reload the completed draft first.")
    if run.approval_id is not None:
        return run.approval_id
    if run.initiator_id != requester.id or run.organization_id != workspace.organization.id:
        raise organizations.missing()
    action = "workspace_plan_publish"
    request = ApprovalRequest(
        id=uuid4(),
        organization_id=workspace.organization.id,
        project_id=None,
        initiator_id=requester.id,
        agent_name="AI Project Planner",
        deferred_execution=defer_execution,
        action_type=action,
        target_id=run.id,
        status="pending",
        current_revision=1,
        expires_at=utcnow() + timedelta(days=1),
    )
    db.add(request)
    db.flush()
    store_submission(
        db,
        Review(request, workspace, None, action_policy.policy_for(action)),
        requester,
        {"plan": run.plan},
        "Publish the reviewed AI project plan.",
        [],
    )
    run.approval_id = request.id
    return request.id


def is_reviewer(review: Review, actor: User) -> bool:
    permitted_project = ("owner",) if review.policy.owner_only else ("owner", "editor")
    return (
        actor.id != review.request.initiator_id
        and review.workspace.membership.role in REVIEWER_ROLES
        and (review.scope is None or review.scope.access in permitted_project)
    )


def can_cancel(review: Review, actor: User) -> bool:
    return review.request.initiator_id == actor.id or is_reviewer(review, actor)


def can_modify(review: Review, actor: User) -> bool:
    if is_reviewer(review, actor):
        return True
    eligible = ("owner",) if review.policy.owner_only else ("owner", "editor")
    return (
        review.request.status == "changes_requested"
        and review.request.initiator_id == actor.id
        and (review.scope is None or review.scope.access in eligible)
    )


def match_revision(db: Session, request: ApprovalRequest, digest: str) -> ApprovalRevision:
    revision = current_revision(db, request)
    if not hmac.compare_digest(revision.digest, digest):
        raise IdentityError(
            409, "approval_revision_conflict", "This proposal changed. Review the latest revision."
        )
    return revision


def require_state(request: ApprovalRequest, *statuses: str):
    if effective_status(request) == "expired":
        raise IdentityError(409, "approval_expired", "This approval request expired.")
    if request.status not in statuses:
        raise IdentityError(
            409, "approval_state_conflict", "This action is unavailable in the current state."
        )


def revise(
    db: Session,
    review: Review,
    actor: User,
    digest: str,
    payload: dict,
    reasoning: str | None,
    evidence: list[EvidenceInput] | None,
):
    request = review.request
    if not can_modify(review, actor):
        raise organizations.denied()
    require_state(request, *OPEN)
    if review.scope is not None:
        review.policy.require_project(review.scope)
    old = match_revision(db, request, digest)
    request.current_revision += 1
    new_revision(
        db,
        review,
        actor,
        payload,
        old.reasoning if reasoning is None else reasoning,
        evidence if evidence is not None else revision_references(review, old),
    )
    set_status(request, "pending")
    record(db, request, actor, "request.revised")


def revision_references(review: Review, revision: ApprovalRevision) -> list[EvidenceInput]:
    if review.scope is None:
        return []
    return [EvidenceInput(kind=item["kind"], id=item["id"]) for item in revision.evidence]


def decide(
    db: Session,
    review: Review,
    actor: User,
    digest: str,
    kind: str,
    reason: str | None,
) -> ApprovalDecision:
    request = review.request
    if not is_reviewer(review, actor):
        raise organizations.denied()
    revision = match_revision(db, request, digest)
    if request.status == "approved" and kind == "approved":
        previous = db.get(ApprovalDecision, (*keys(request).values(), revision.revision))
        if previous is not None and previous.reviewer_id == actor.id and previous.kind == kind:
            return previous
    require_state(request, "pending")
    decision = ApprovalDecision(
        **keys(request),
        revision=revision.revision,
        reviewer_id=actor.id,
        reviewer_name=actor.name,
        kind=kind,
        digest=revision.digest,
        reason=reason,
    )
    db.add(decision)
    set_status(request, kind)
    record(db, request, actor, f"request.{kind}")
    return decision


def cancel(db: Session, review: Review, actor: User, digest: str):
    if not can_cancel(review, actor):
        raise organizations.denied()
    request = review.request
    require_state(request, *OPEN)
    match_revision(db, request, digest)
    set_status(request, "cancelled")
    record(db, request, actor, "request.cancelled")


def requester_still_authorized(db: Session, review: Review) -> bool:
    request = review.request
    member = db.scalar(
        select(Membership)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.organization_id == request.organization_id,
            Membership.user_id == request.initiator_id,
            User.status == "active",
        )
    )
    if member is None:
        return False
    if review.scope is None:
        return True
    project = review.scope.project
    if member.role == "owner" or member.id == project.owner_membership_id:
        return True
    assigned = db.get(ProjectMember, (request.organization_id, project.id, member.id))
    return not review.policy.owner_only and assigned is not None and assigned.role == "editor"


def execute(db: Session, review: Review, actor: User) -> ApprovalExecution:
    """Run an approved decision within the same tenant lock as ordinary writes."""
    request = review.request
    outcome = receipt(db, request)
    revision = current_revision(db, request)
    decision = db.get(ApprovalDecision, (*keys(request).values(), revision.revision))
    if (
        not is_reviewer(review, actor)
        or decision is None
        or decision.kind != "approved"
        or decision.reviewer_id != actor.id
    ):
        raise organizations.denied()
    if outcome.status in ("executed", "failed"):
        return outcome
    require_state(request, "approved")
    outcome.revision = revision.revision
    outcome.status = "executing"
    outcome.started_at = utcnow()
    record(db, request, actor, "execution.started")
    db.flush()

    try:
        with db.begin_nested():
            if request.expires_at <= utcnow():
                raise IdentityError(
                    409, "approval_expired", "This approval expired before execution."
                )
            if review.scope is not None:
                review.policy.require_project(review.scope)
            if not requester_still_authorized(db, review):
                raise IdentityError(
                    409, "approval_permissions_changed", "The requester lost project access."
                )
            if revision.policy_version != action_policy.POLICY_VERSION or not hmac.compare_digest(
                decision.digest, revision_digest(request, revision)
            ):
                raise IdentityError(
                    409, "approval_revision_conflict", "The reviewed revision changed."
                )
            try:
                prepared, evidence = prepare(
                    db,
                    review,
                    revision.payload,
                    revision_references(review, revision),
                )
            except IdentityError:
                raise IdentityError(
                    409, "approval_stale", "The affected resources changed."
                ) from None
            if (
                (review.scope is None and prepared.target.approval_id != request.id)
                or prepared.target.version != revision.resource_version
                or prepared.original != revision.original_state
                or prepared.affected != revision.affected_resources
                or evidence != revision.evidence
            ):
                raise IdentityError(409, "approval_stale", "The affected resources changed.")
            outcome.result = review.policy.handler(
                db, review.scope or review.workspace, actor, prepared.target, prepared.payload
            )
            db.flush()
    except IdentityError as error:
        outcome.status = "failed"
        outcome.error_code = error.code
        if error.code == "approval_expired":
            set_status(request, "expired")
            record(db, request, actor, "request.expired")
    except Exception as error:
        logger.error("approval_execution_failed", extra={"exception_type": type(error).__name__})
        outcome.status = "failed"
        outcome.error_code = "approval_execution_failed"
    else:
        outcome.status = "executed"
    outcome.finished_at = utcnow()
    record(db, request, actor, f"execution.{outcome.status}", outcome.error_code)
    return outcome
