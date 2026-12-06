from uuid import UUID, uuid4

from sqlalchemy import exists, or_, select, text
from sqlalchemy.orm import Session

from app.domain import approvals, organizations, projects
from app.domain.action_policy import EvidenceInput
from app.domain.identity import IdentityError
from app.persistence.identity import utcnow
from app.persistence.meetings import Meeting, MeetingAction, MeetingJob, MeetingParticipant
from app.persistence.projects import Project


def keys(meeting):
    return {"organization_id": meeting.organization_id, "meeting_id": meeting.id}


def scoped(model, meeting):
    return model.organization_id == meeting.organization_id, model.meeting_id == meeting.id


def visibility(scope):
    membership = scope.membership
    participant = exists(
        select(MeetingParticipant.membership_id).where(
            *scoped(MeetingParticipant, Meeting),
            MeetingParticipant.membership_id == membership.id,
        )
    )
    project = exists(
        select(Project.id).where(
            Project.id == Meeting.project_id,
            projects.visibility(scope),
        )
    )
    return (
        Meeting.organization_id == scope.organization.id,
        or_(Meeting.creator_id == membership.user_id, participant),
        or_(Meeting.project_id.is_(None), project),
    )


def bind(db: Session, id: UUID, *, edit=False):
    db.execute(
        text(
            "SELECT set_config('operate.meeting_id', :id, true), "
            "set_config('operate.meeting_edit', :edit, true)"
        ),
        {"id": str(id), "edit": "yes" if edit else ""},
    )


def resolve(db, scope, id, *, write=False):
    meeting = db.scalar(select(Meeting).where(Meeting.id == id, *visibility(scope)))
    if meeting is None:
        raise organizations.missing()
    project = projects.authorize(db, scope, meeting.project_id) if meeting.project_id else None
    if write:
        if meeting.creator_id != scope.membership.user_id:
            raise organizations.denied()
        if project:
            project.require("owner", "editor")
    bind(db, meeting.id, edit=write)
    return meeting, project


def can_submit(meeting, project, actor):
    return bool(
        meeting.creator_id == actor.id
        and project
        and project.access in ("owner", "editor")
        and project.project.archived_at is None
    )


def create(db, scope, actor, data):
    project = projects.authorize(db, scope, data.project_id) if data.project_id else None
    if project:
        project.require("owner", "editor")
    attendees = []
    for id in set(data.participant_ids) - {scope.membership.id}:
        member, user = organizations.member_in_scope(db, scope.organization.id, id)
        if user.status != "active" or (
            project
            and member.role != "owner"
            and project.project.owner_membership_id != id
            and projects.member_entry(db, project.project, id) is None
        ):
            raise organizations.missing()
        attendees.append(id)
    meeting = Meeting(
        id=uuid4(),
        organization_id=scope.organization.id,
        project_id=data.project_id,
        creator_id=actor.id,
        title=data.title,
    )
    bind(db, meeting.id, edit=True)
    db.add(meeting)
    db.flush()
    db.add_all([MeetingParticipant(**keys(meeting), membership_id=id) for id in attendees])
    organizations.audit(db, meeting.organization_id, actor.id, "meeting.created", meeting.id)
    return meeting


def queue(db, meeting, actor, filename, source, recording_consent):
    pk = (meeting.organization_id, meeting.id)
    if db.get(MeetingJob, pk):
        raise IdentityError(409, "meeting_source_exists", "This meeting already has a source.")
    db.add(
        MeetingJob(
            **keys(meeting),
            filename=filename,
            source=source,
            state="queued",
            consent_actor=actor.id,
            consent_at=utcnow(),
            recording_consent=recording_consent,
        )
    )
    organizations.audit(
        db, meeting.organization_id, actor.id, "meeting.source_authorized", meeting.id
    )


def submit_action(db, meeting, project, actor, id, data, *, defer_execution=False):
    if project is None:
        raise IdentityError(
            422,
            "meeting_requires_project",
            "Choose a project when creating the meeting to submit tasks.",
        )
    action = db.scalar(
        select(MeetingAction).where(
            *scoped(MeetingAction, meeting),
            MeetingAction.id == id,
        )
    )
    if action is None:
        raise organizations.missing()
    if action.approval_id:
        return action.approval_id
    approval = approvals.submit(
        db,
        project,
        actor,
        agent_name="Meeting intelligence",
        action_type="task_create",
        target_id=project.project.id,
        payload={"title": data.title, "description": data.description},
        reasoning="A meeting organizer reviewed this proposed task and shared it for approval.",
        evidence=[EvidenceInput(kind="project", id=project.project.id)],
        expires_in_minutes=1440,
        defer_execution=defer_execution,
    )
    action.approval_id = approval.id
    organizations.audit(
        db, meeting.organization_id, actor.id, "meeting.action_submitted", action.id
    )
    return approval.id
