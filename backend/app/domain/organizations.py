from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.orm import Session

from app.domain.identity import IdentityError, digest, new_token
from app.persistence.identity import User, utcnow
from app.persistence.organizations import (
    Invitation,
    MemberAvailability,
    Membership,
    MemberSkill,
    Organization,
    OrganizationAuditEvent,
    OrganizationSettings,
)


def missing() -> IdentityError:
    return IdentityError(
        404, "workspace_resource_not_found", "This workspace resource is unavailable."
    )


def denied() -> IdentityError:
    return IdentityError(403, "workspace_permission_denied", "Your workspace role cannot do this.")


def identify(db: Session, actor: User) -> None:
    db.execute(
        text(
            "SELECT set_config('operate.actor_id', :actor, true), "
            "set_config('operate.actor_email', :email, true), "
            "set_config('operate.actor_email_verified', :verified, true), "
            "set_config('operate.invitation_digest', '', true), "
            "set_config('operate.organization_id', '', true)"
        ),
        {
            "actor": str(actor.id),
            "email": actor.email,
            "verified": "true" if actor.email_verified_at is not None else "",
        },
    )


def set_scope(db: Session, organization_id: UUID) -> None:
    db.execute(
        text("SELECT set_config('operate.organization_id', :organization, true)"),
        {"organization": str(organization_id)},
    )


@dataclass(frozen=True)
class Scope:
    organization: Organization
    membership: Membership

    def require(self, *roles: str) -> None:
        if self.membership.role not in roles:
            raise denied()


def authorize(db: Session, actor: User, organization_id: UUID, *, write: bool = False) -> Scope:
    member = select(Membership).where(
        Membership.organization_id == organization_id, Membership.user_id == actor.id
    )
    membership = db.scalar(member)
    if membership is None:
        raise missing()
    set_scope(db, organization_id)
    organization = db.get(Organization, organization_id, with_for_update=write)
    if write:
        # Membership changes take the same organization lock as other tenant writes.
        membership = db.scalar(member.execution_options(populate_existing=True))
    if organization is None or membership is None:
        raise missing()
    return Scope(organization, membership)


def audit(db: Session, organization_id: UUID, actor_id: UUID, action: str, target_id: UUID) -> None:
    db.add(
        OrganizationAuditEvent(
            organization_id=organization_id, actor_id=actor_id, action=action, target_id=target_id
        )
    )


def create_organization(db: Session, actor: User, name: str) -> Scope:
    organization_id = uuid4()
    set_scope(db, organization_id)
    organization = Organization(id=organization_id, name=name)
    db.add(organization)
    db.flush()
    membership = Membership(organization_id=organization_id, user_id=actor.id, role="owner")
    db.add_all([membership, OrganizationSettings(organization_id=organization_id)])
    audit(db, organization_id, actor.id, "organization.created", organization_id)
    db.flush()
    return Scope(organization, membership)


def member_in_scope(
    db: Session, organization_id: UUID, membership_id: UUID
) -> tuple[Membership, User]:
    row = db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.organization_id == organization_id, Membership.id == membership_id)
    ).one_or_none()
    if row is None:
        raise missing()
    membership, user = row
    return membership, user


def list_members(
    db: Session,
    organization_id: UUID,
    search: str,
    cursor: UUID | None,
    limit: int,
) -> tuple[list[tuple[Membership, User]], UUID | None]:
    query = (
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.organization_id == organization_id)
        .order_by(Membership.id)
        .limit(limit + 1)
    )
    if search:
        query = query.where(
            or_(
                User.name.icontains(search, autoescape=True),
                User.email.icontains(search, autoescape=True),
            )
        )
    if cursor is not None:
        query = query.where(Membership.id > cursor)
    rows = [(membership, user) for membership, user in db.execute(query)]
    return rows[:limit], rows[limit - 1][0].id if len(rows) > limit else None


def member_count(db: Session, organization_id: UUID) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(Membership)
            .where(Membership.organization_id == organization_id)
        )
        or 0
    )


def update_role(db: Session, scope: Scope, target: Membership, role: str) -> None:
    scope.require("owner")
    if target.role == "owner":
        raise denied()
    if target.role == role:
        return
    target.role = role
    if role == "member":
        revoke_invitations(db, target)
    audit(db, target.organization_id, scope.membership.user_id, f"member.role.{role}", target.id)


def revoke_invitations(db: Session, target: Membership) -> None:
    db.execute(
        update(Invitation)
        .where(
            Invitation.organization_id == target.organization_id,
            Invitation.invited_by == target.user_id,
            Invitation.status == "pending",
        )
        .values(status="revoked", decided_at=utcnow())
    )


def remove_member(db: Session, scope: Scope, target: Membership) -> None:
    scope.require("owner", "manager")
    if target.role == "owner" or (scope.membership.role == "manager" and target.role != "member"):
        raise denied()
    revoke_invitations(db, target)
    audit(db, target.organization_id, scope.membership.user_id, "member.removed", target.id)
    db.delete(target)


def update_member_profile(
    db: Session, scope: Scope, target: Membership, skills: list[str], weekly_hours: int | None
) -> None:
    if scope.membership.id != target.id:
        raise denied()
    db.execute(
        delete(MemberSkill).where(
            MemberSkill.organization_id == target.organization_id,
            MemberSkill.membership_id == target.id,
        )
    )
    db.add_all(
        MemberSkill(organization_id=target.organization_id, membership_id=target.id, name=name)
        for name in skills
    )
    pk = (target.organization_id, target.id)
    availability = db.get(MemberAvailability, pk)
    if weekly_hours is None:
        if availability:
            db.delete(availability)
    elif availability is not None:
        availability.weekly_hours = weekly_hours
    else:
        db.add(
            MemberAvailability(
                organization_id=target.organization_id,
                membership_id=target.id,
                weekly_hours=weekly_hours,
            )
        )
    db.flush()


def issue_invitation(db: Session, scope: Scope, email: str, role: str) -> tuple[Invitation, str]:
    scope.require("owner", "manager")
    if role == "manager" and scope.membership.role != "owner":
        raise denied()
    organization = scope.organization
    existing = db.scalar(
        select(Membership.id)
        .join(User, User.id == Membership.user_id)
        .where(Membership.organization_id == organization.id, User.email == email)
    )
    if existing:
        raise IdentityError(409, "already_a_member", "This person is already a workspace member.")
    now = utcnow()
    pending = db.scalar(
        select(Invitation).where(
            Invitation.organization_id == organization.id,
            Invitation.email == email,
            Invitation.status == "pending",
        )
    )
    if pending:
        if pending.expires_at > now:
            raise IdentityError(409, "invitation_pending", "An invitation is already pending.")
        pending.status = "expired"
        pending.decided_at = now
        db.flush()
    token = new_token()
    invitation = Invitation(
        organization_id=organization.id,
        organization_name=organization.name,
        invited_by=scope.membership.user_id,
        email=email,
        role=role,
        token_digest=digest(token),
        expires_at=now + timedelta(days=7),
    )
    db.add(invitation)
    db.flush()
    audit(db, organization.id, scope.membership.user_id, "invitation.created", invitation.id)
    return invitation, token


def decide_invitation(
    db: Session,
    actor: User,
    decision: str,
    *,
    invitation_id: UUID | None = None,
    token: str | None = None,
) -> Invitation:
    if token is None:
        if actor.email_verified_at is None:
            raise missing()
        identifier = Invitation.id == invitation_id
    else:
        token_digest = digest(token)
        db.execute(
            text("SELECT set_config('operate.invitation_digest', :digest, true)"),
            {"digest": token_digest},
        )
        identifier = Invitation.token_digest == token_digest
    match = select(Invitation).where(identifier, Invitation.email == actor.email)
    invitation = db.scalar(match)
    if invitation is None or invitation.status != "pending" or invitation.expires_at <= utcnow():
        raise missing()
    organization_id = invitation.organization_id
    set_scope(db, organization_id)
    organization = db.get(Organization, organization_id, with_for_update=True)
    invitation = db.scalar(
        match.where(Invitation.organization_id == organization_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    now = utcnow()
    if (
        organization is None
        or invitation is None
        or invitation.status != "pending"
        or invitation.expires_at <= now
    ):
        raise missing()
    if decision == "accept":
        db.add(Membership(organization_id=organization_id, user_id=actor.id, role=invitation.role))
    invitation.status = "accepted" if decision == "accept" else "declined"
    invitation.decided_at = now
    audit(db, organization_id, actor.id, f"invitation.{invitation.status}", invitation.id)
    return invitation
