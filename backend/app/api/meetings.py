from pathlib import PurePath
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field
from sqlalchemy import and_, select

from app.ai import meetings as intelligence
from app.ai.providers import ProviderError, configured_provider
from app.api.auth import Database, Input, csrf_protected
from app.api.organizations import Actor, ReadScope, WriteScope
from app.domain import meetings, organizations
from app.domain.auth_rate_limit import consume_limits
from app.domain.identity import IdentityError
from app.persistence.meetings import (
    Meeting,
    MeetingAction,
    MeetingDecision,
    MeetingJob,
    MeetingRecording,
    MeetingSummary,
    MeetingTranscript,
)

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/meetings", tags=["Meetings"])
item = "/{meeting_id}"


class MeetingInput(Input):
    title: intelligence.Title
    project_id: UUID | None = None
    participant_ids: Annotated[list[UUID], Field(max_length=40)] = Field(default_factory=list)


class ActionInput(Input):
    title: intelligence.Title
    description: intelligence.Line
    share_with_project_reviewers: Literal[True]


def state(job):
    return job.state if job else "awaiting_upload"


def view(meeting, job=None):
    return {
        "id": meeting.id,
        "project_id": meeting.project_id,
        "title": meeting.title,
        "created_at": meeting.created_at,
        "status": state(job),
        "source": job.source if job else None,
        "error_code": job.error_code if job else None,
    }


@router.get("")
def list_meetings(
    db: Database,
    scope: ReadScope,
    cursor: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
):
    query = (
        select(Meeting, MeetingJob)
        .outerjoin(MeetingJob, and_(*meetings.scoped(MeetingJob, Meeting)))
        .where(*meetings.visibility(scope))
        .order_by(Meeting.id)
    )
    if cursor:
        query = query.where(Meeting.id > cursor)
    rows = db.execute(query.limit(limit + 1)).all()
    return {
        "items": [view(meeting, job) for meeting, job in rows[:limit]],
        "next_cursor": rows[limit - 1][0].id if len(rows) > limit else None,
    }


@router.post("", status_code=201, dependencies=csrf_protected)
def create_meeting(data: MeetingInput, db: Database, scope: WriteScope, actor: Actor):
    meeting = meetings.create(db, scope, actor, data)
    db.commit()
    return view(meeting)


@router.get(item)
def details(meeting_id: UUID, db: Database, scope: ReadScope, actor: Actor):
    meeting, project = meetings.resolve(db, scope, meeting_id)
    pk = (meeting.organization_id, meeting.id)
    job = db.get(MeetingJob, pk)
    transcript = db.get(MeetingTranscript, pk)
    summary = db.get(MeetingSummary, pk)
    decisions = db.scalars(
        select(MeetingDecision)
        .where(
            *meetings.scoped(MeetingDecision, meeting),
        )
        .order_by(MeetingDecision.id)
    )
    actions = db.scalars(
        select(MeetingAction)
        .where(
            *meetings.scoped(MeetingAction, meeting),
        )
        .order_by(MeetingAction.id)
    )
    return view(meeting, job) | {
        "can_upload": meeting.creator_id == actor.id
        and job is None
        and (project is None or meetings.can_submit(meeting, project, actor)),
        "can_submit": meetings.can_submit(meeting, project, actor),
        "transcript": transcript.segments if transcript else None,
        "summary": summary.report if summary else None,
        "decisions": [decision.content for decision in decisions],
        "actions": [
            action.content | {"id": action.id, "approval_id": action.approval_id}
            for action in actions
        ],
    }


def require_meeting_upload(meeting_id: UUID, db: Database, scope: ReadScope):
    meeting, _ = meetings.resolve(db, scope, meeting_id, write=True)
    if db.get(MeetingJob, (meeting.organization_id, meeting.id)):
        raise IdentityError(409, "meeting_source_exists", "This meeting already has a source.")


async def source_content(request: Request, _: Annotated[None, Depends(require_meeting_upload)]):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > intelligence.MAX_AUDIO:
            raise IdentityError(413, "meeting_file_size", "Meeting sources can be up to 10 MiB.")
        data.extend(chunk)
    if not data:
        raise IdentityError(422, "meeting_file_empty", "Choose a non-empty source file.")
    return bytes(data)


@router.post(item + "/source", status_code=202, dependencies=csrf_protected)
def upload(
    request: Request,
    meeting_id: UUID,
    db: Database,
    scope: ReadScope,
    actor: Actor,
    data: Annotated[bytes, Depends(source_content)],
    filename: Annotated[str, Query(min_length=1, max_length=180)],
    processing_consent: bool = False,
    recording_consent: bool = False,
):
    if not processing_consent:
        raise IdentityError(
            422,
            "meeting_processing_consent",
            "Confirm authorization to share this source for processing.",
        )
    ext = PurePath(filename).suffix.lower()[1:]
    if (
        PurePath(filename).name != filename
        or "\\" in filename
        or ":" in filename
        or any(ord(char) < 32 or ord(char) == 127 for char in filename)
    ):
        raise invalid_source()
    settings = request.app.state.settings
    if ext in intelligence.MEDIA:
        if not recording_consent:
            raise IdentityError(
                422, "meeting_recording_consent", "Confirm recording consent for all attendees."
            )
        if not intelligence.audio_type(ext, data):
            raise invalid_source()
        source = "audio"
        transcript = None
    elif ext in ("txt", "md"):
        try:
            transcript = intelligence.transcript(data)
        except ValueError:
            raise invalid_source() from None
        source = "transcript"
    else:
        raise invalid_source()

    if not settings.meeting_ai_enabled:
        raise IdentityError(
            503, "meeting_ai_disabled", "Meeting analysis is disabled for this deployment."
        )
    try:
        if source == "audio":
            intelligence.transcriber(settings)
        if request.app.state.meeting_provider is None:
            configured_provider(settings)
    except ProviderError:
        raise IdentityError(
            503, "meeting_provider_unavailable", "Configure the meeting processing providers."
        ) from None

    scope = organizations.authorize(db, actor, scope.organization.id, write=True)
    meeting, _ = meetings.resolve(db, scope, meeting_id, write=True)
    meetings.queue(db, meeting, actor, filename, source, recording_consent and source == "audio")
    consume_limits(
        request.app.state.database_engine,
        request.app.state.browser_auth.key,
        "meeting_analysis",
        [
            (f"actor:{actor.id}", settings.ai_runs_per_hour),
            (f"organization:{meeting.organization_id}", settings.ai_workspace_runs_per_hour),
        ],
        3600,
    )
    if source == "audio":
        db.add(MeetingRecording(**meetings.keys(meeting), data=data))
    else:
        db.add(MeetingTranscript(**meetings.keys(meeting), source=source, segments=transcript))
    db.commit()
    return {"status": "queued"}


def invalid_source():
    return IdentityError(
        422,
        "meeting_file_invalid",
        "Use UTF-8 TXT or Markdown, or a matching WAV, MP3, M4A, or WebM recording.",
    )


@router.post(item + "/actions/{action_id}/submit", dependencies=csrf_protected)
def submit(
    meeting_id: UUID,
    action_id: UUID,
    data: ActionInput,
    db: Database,
    scope: WriteScope,
    actor: Actor,
):
    meeting, project = meetings.resolve(db, scope, meeting_id, write=True)
    approval = meetings.submit_action(db, meeting, project, actor, action_id, data)
    db.commit()
    return {"approval_id": approval}
