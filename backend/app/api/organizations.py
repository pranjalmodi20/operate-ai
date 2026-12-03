from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, Response
from pydantic import BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.auth import Auth, Database, EmailInput, Input, Name, Token, csrf_protected, throttle
from app.domain import identity, organizations
from app.domain.account_mail import deliver_workspace_invitation
from app.persistence.identity import User, utcnow
from app.persistence.organizations import (
    Invitation,
    MemberAvailability,
    Membership,
    MemberSkill,
    Organization,
    OrganizationSettings,
)

router = APIRouter(prefix="/api/v1", tags=["Workspaces"])
Role = Literal["owner", "manager", "member"]
AssignableRole = Literal["manager", "member"]
Decision = Literal["accept", "decline"]
Skill = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=60, pattern=r"^[^,\r\n]+$"),
]


class WorkspaceInput(Input):
    name: Name


class SettingsInput(WorkspaceInput):
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
    timezone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("Use an IANA timezone identifier.") from None
        return value


class InviteInput(EmailInput):
    role: AssignableRole = "member"


class RoleInput(Input):
    role: AssignableRole


class DecisionInput(Input):
    decision: Decision


class TokenDecision(DecisionInput):
    token: Token


class MemberProfileInput(Input):
    skills: list[Skill] = Field(max_length=20)
    weekly_hours: int | None = Field(ge=0, le=168, strict=True)

    @field_validator("skills")
    @classmethod
    def unique_skills(cls, skills: list[str]) -> list[str]:
        if len({skill.casefold() for skill in skills}) != len(skills):
            raise ValueError("Skills must be unique.")
        return skills


class Workspace(BaseModel):
    id: UUID
    name: str
    role: Role
    membership_id: UUID


class SettingsView(BaseModel):
    name: str
    description: str
    timezone: str


class Dashboard(Workspace):
    settings: SettingsView
    member_count: int


class Member(BaseModel):
    id: UUID
    name: str
    email: str
    role: Role
    joined_at: datetime


class MemberPage(BaseModel):
    items: list[Member]
    next_cursor: UUID | None


class MemberDetails(Member):
    skills: list[str]
    weekly_hours: int | None


class InvitationView(BaseModel):
    id: UUID
    organization_id: UUID
    organization_name: str
    role: AssignableRole
    status: str
    expires_at: datetime


def get_actor(request: Request, db: Database, auth: Auth) -> User:
    actor = identity.current_user(db, auth.cookie(request, auth.access))
    organizations.identify(db, actor)
    return actor


Actor = Annotated[User, Depends(get_actor)]


def throttle_actor(
    request: Request, db: Database, actor: User, action: str, ip: int, account: int
) -> None:
    # Release the identity lookup connection before the independent rate-limit transaction.
    db.commit()
    throttle(request, action, ip, (str(actor.id), account))
    organizations.identify(db, actor)


def read_scope(workspace_id: UUID, db: Database, actor: Actor) -> organizations.Scope:
    return organizations.authorize(db, actor, workspace_id)


def write_scope(workspace_id: UUID, db: Database, actor: Actor) -> organizations.Scope:
    return organizations.authorize(db, actor, workspace_id, write=True)


ReadScope = Annotated[organizations.Scope, Depends(read_scope)]
WriteScope = Annotated[organizations.Scope, Depends(write_scope)]


def workspace_view(org: Organization, membership: Membership) -> Workspace:
    return Workspace(id=org.id, name=org.name, role=membership.role, membership_id=membership.id)


def settings_view(db: Database, org: Organization) -> SettingsView:
    settings = db.get(OrganizationSettings, org.id)
    if settings is None:
        raise organizations.missing()
    return SettingsView(name=org.name, description=settings.description, timezone=settings.timezone)


def member_view(membership: Membership, user: User) -> Member:
    return Member(
        id=membership.id,
        name=user.name,
        email=user.email,
        role=membership.role,
        joined_at=membership.joined_at.astimezone(UTC),
    )


def details_view(db: Database, membership: Membership, user: User) -> MemberDetails:
    skills = db.scalars(
        select(MemberSkill.name)
        .where(
            MemberSkill.organization_id == membership.organization_id,
            MemberSkill.membership_id == membership.id,
        )
        .order_by(MemberSkill.name)
    ).all()
    availability = db.get(MemberAvailability, (membership.organization_id, membership.id))
    return MemberDetails(
        **member_view(membership, user).model_dump(),
        skills=list(skills),
        weekly_hours=availability.weekly_hours if availability else None,
    )


def invitation_view(invitation: Invitation) -> InvitationView:
    view = InvitationView.model_validate(invitation, from_attributes=True)
    view.expires_at = view.expires_at.astimezone(UTC)
    return view


@router.get("/workspaces")
def list_workspaces(db: Database, actor: Actor) -> list[Workspace]:
    rows = db.execute(
        select(Organization, Membership)
        .join(Membership, Membership.organization_id == Organization.id)
        .where(Membership.user_id == actor.id)
        .order_by(Organization.name, Organization.id)
    )
    return [workspace_view(org, membership) for org, membership in rows]


@router.post("/workspaces", status_code=201, dependencies=csrf_protected)
def create_workspace(
    data: WorkspaceInput, request: Request, response: Response, db: Database, actor: Actor
) -> Workspace:
    throttle_actor(request, db, actor, "workspace_create", 30, 10)
    scope = organizations.create_organization(db, actor, data.name)
    db.commit()
    response.headers["Location"] = f"/api/v1/workspaces/{scope.organization.id}"
    return workspace_view(scope.organization, scope.membership)


@router.get("/workspaces/{workspace_id}")
def workspace_dashboard(db: Database, scope: ReadScope) -> Dashboard:
    return Dashboard(
        **workspace_view(scope.organization, scope.membership).model_dump(),
        settings=settings_view(db, scope.organization),
        member_count=organizations.member_count(db, scope.organization.id),
    )


@router.get("/workspaces/{workspace_id}/settings")
def workspace_settings(db: Database, scope: ReadScope) -> SettingsView:
    return settings_view(db, scope.organization)


@router.patch("/workspaces/{workspace_id}/settings", dependencies=csrf_protected)
def update_settings(
    data: SettingsInput, db: Database, scope: WriteScope, actor: Actor
) -> SettingsView:
    scope.require("owner")
    org = scope.organization
    settings = db.get(OrganizationSettings, org.id)
    if settings is None:
        raise organizations.missing()
    org.name = data.name
    settings.description = data.description
    settings.timezone = data.timezone
    organizations.audit(db, org.id, actor.id, "organization.settings", org.id)
    db.commit()
    return SettingsView(name=org.name, description=settings.description, timezone=settings.timezone)


@router.get("/workspaces/{workspace_id}/members")
def members(
    db: Database,
    scope: ReadScope,
    q: Annotated[str, Query(max_length=120)] = "",
    cursor: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> MemberPage:
    rows, next_cursor = organizations.list_members(
        db, scope.organization.id, q.strip(), cursor, limit
    )
    return MemberPage(
        items=[member_view(member, user) for member, user in rows], next_cursor=next_cursor
    )


@router.get("/workspaces/{workspace_id}/members/{member_id}")
def member_details(member_id: UUID, db: Database, scope: ReadScope) -> MemberDetails:
    member, user = organizations.member_in_scope(db, scope.organization.id, member_id)
    return details_view(db, member, user)


@router.patch("/workspaces/{workspace_id}/members/{member_id}/profile", dependencies=csrf_protected)
def update_member_profile(
    member_id: UUID, data: MemberProfileInput, db: Database, scope: WriteScope
) -> MemberDetails:
    member, user = organizations.member_in_scope(db, scope.organization.id, member_id)
    organizations.update_member_profile(db, scope, member, data.skills, data.weekly_hours)
    view = details_view(db, member, user)
    db.commit()
    return view


@router.patch("/workspaces/{workspace_id}/members/{member_id}", dependencies=csrf_protected)
def change_role(member_id: UUID, data: RoleInput, db: Database, scope: WriteScope) -> Member:
    member, user = organizations.member_in_scope(db, scope.organization.id, member_id)
    organizations.update_role(db, scope, member, data.role)
    db.commit()
    return member_view(member, user)


@router.delete(
    "/workspaces/{workspace_id}/members/{member_id}", status_code=204, dependencies=csrf_protected
)
def remove_member(member_id: UUID, db: Database, scope: WriteScope) -> None:
    member, _ = organizations.member_in_scope(db, scope.organization.id, member_id)
    organizations.remove_member(db, scope, member)
    try:
        db.commit()
    except IntegrityError as error:
        if (
            getattr(getattr(error.orig, "diag", None), "constraint_name", None)
            != "fk_projects_owner_membership"
        ):
            raise
        db.rollback()
        raise identity.IdentityError(
            409, "member_owns_projects", "Transfer this member’s projects before removing them."
        ) from None


@router.post("/workspaces/{workspace_id}/invitations", status_code=201, dependencies=csrf_protected)
def invite(
    workspace_id: UUID,
    data: InviteInput,
    request: Request,
    tasks: BackgroundTasks,
    db: Database,
    actor: Actor,
    auth: Auth,
) -> InvitationView:
    throttle_actor(request, db, actor, "workspace_invite", 60, 30)
    scope = organizations.authorize(db, actor, workspace_id, write=True)
    invitation, token = organizations.issue_invitation(db, scope, data.normalized_email, data.role)
    db.commit()
    tasks.add_task(
        deliver_workspace_invitation,
        auth.settings,
        invitation.email,
        scope.organization.name,
        token,
    )
    return invitation_view(invitation)


@router.get("/workspace-invitations")
def incoming_invitations(db: Database, actor: Actor) -> list[InvitationView]:
    if actor.email_verified_at is None:
        return []
    invitations = db.scalars(
        select(Invitation)
        .where(
            Invitation.email == actor.email,
            Invitation.status == "pending",
            Invitation.expires_at > utcnow(),
        )
        .order_by(Invitation.created_at.desc(), Invitation.id)
        .limit(100)
    )
    return [invitation_view(invitation) for invitation in invitations]


@router.post("/workspace-invitations/{invitation_id}/decision", dependencies=csrf_protected)
def invitation_decision(
    invitation_id: UUID,
    data: DecisionInput,
    request: Request,
    db: Database,
    actor: Actor,
) -> InvitationView:
    throttle_actor(request, db, actor, "workspace_invite_decision", 100, 50)
    invitation = organizations.decide_invitation(
        db, actor, data.decision, invitation_id=invitation_id
    )
    db.commit()
    return invitation_view(invitation)


@router.post("/workspace-invitations/redeem", dependencies=csrf_protected)
def redeem_invitation(
    data: TokenDecision, request: Request, db: Database, actor: Actor
) -> InvitationView:
    throttle_actor(request, db, actor, "workspace_invite_decision", 100, 50)
    invitation = organizations.decide_invitation(db, actor, data.decision, token=data.token)
    db.commit()
    return invitation_view(invitation)
