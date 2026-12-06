from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import PurePath
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import meetings as ai
from app.ai.providers import ProviderError
from app.core.logging import logger
from app.domain import meetings, organizations
from app.persistence.identity import utcnow
from app.persistence.meetings import (
    MeetingAction,
    MeetingDecision,
    MeetingJob,
    MeetingRecording,
    MeetingSummary,
    MeetingTranscript,
)

STATES = ("queued", "transcribing", "analyzing")
MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class Claim:
    workspace: UUID
    meeting: UUID
    lease: UUID
    phase: str
    extension: str
    audio: bytes | None = field(repr=False)
    segments: list[dict] | None = field(repr=False)

    @property
    def key(self):
        return self.workspace, self.meeting

    @property
    def scope(self):
        return {"organization_id": self.workspace, "meeting_id": self.meeting}


def remove_recording(db, key):
    recording = db.get(MeetingRecording, key)
    if recording:
        db.delete(recording)


def failed(db, job, code):
    job.state = "failed"
    job.error_code = code
    job.lease = None
    if job.source == "audio":
        remove_recording(db, (job.organization_id, job.meeting_id))


def claim_next(engine):
    with Session(engine) as db, db.begin():
        job = db.scalar(
            select(MeetingJob)
            .where(
                MeetingJob.state.in_(STATES),
                MeetingJob.available_at <= utcnow(),
            )
            .order_by(MeetingJob.available_at, MeetingJob.meeting_id)
            .limit(1)
            .with_for_update(
                skip_locked=True,
            )
        )
        if job is None:
            return None
        organizations.set_scope(db, job.organization_id)
        meetings.bind(db, job.meeting_id)
        key = (job.organization_id, job.meeting_id)
        if job.attempts >= MAX_ATTEMPTS:
            failed(db, job, "meeting_processing_interrupted")
            return None
        transcribing = job.state == "transcribing" or (
            job.state == "queued" and job.source == "audio"
        )
        audio, segments = None, None
        if transcribing:
            recording = db.get(MeetingRecording, key)
            if recording is None or not job.recording_consent:
                failed(db, job, "transcription_source_unavailable")
                return None
            audio = recording.data
        else:
            transcript = db.get(MeetingTranscript, key)
            if transcript is None:
                failed(db, job, "meeting_transcript_unavailable")
                return None
            segments = transcript.segments
        job.state = "transcribing" if transcribing else "analyzing"
        job.attempts += 1
        job.lease = uuid4()
        job.error_code = None
        job.available_at = utcnow() + timedelta(minutes=2)
        return Claim(
            *key, job.lease, job.state, PurePath(job.filename).suffix.lower()[1:], audio, segments
        )


def finish(engine, claim, settings, result, failure):
    with Session(engine) as db, db.begin():
        organizations.set_scope(db, claim.workspace)
        meetings.bind(db, claim.meeting)
        job = db.get(MeetingJob, claim.key, with_for_update=True)
        if job is None or job.lease != claim.lease or job.state != claim.phase:
            return
        job.lease = None
        if failure:
            if failure.retryable and job.attempts < MAX_ATTEMPTS:
                job.error_code = failure.code
                job.available_at = utcnow() + timedelta(seconds=min(60, 2**job.attempts))
            else:
                failed(db, job, failure.code)
            logger.warning(
                "meeting_processing_failed", extra={"code": failure.code, "attempt": job.attempts}
            )
            return
        if claim.phase == "transcribing":
            db.add(MeetingTranscript(**claim.scope, source="audio", segments=result))
            remove_recording(db, claim.key)
            job.attempts = 0
            job.state = "analyzing"
            job.available_at = utcnow()
            return
        report = result.model_dump(mode="json")
        decisions, actions = report.pop("decisions"), report.pop("actions")
        db.add(
            MeetingSummary(
                **claim.scope,
                report=report,
                model=settings.ai_model or "injected-provider",
                prompt_version=ai.PROMPT_VERSION,
            )
        )
        db.add_all([MeetingDecision(**claim.scope, content=row) for row in decisions])
        db.add_all([MeetingAction(**claim.scope, content=row) for row in actions])
        job.state = "ready"


def process_one(engine, settings, *, speech=None, analyzer=ai.summarize):
    claim = claim_next(engine)
    if claim is None:
        return False
    result, failure = None, None
    try:
        if not settings.meeting_ai_enabled:
            raise ProviderError("meeting_ai_disabled")
        if claim.phase == "transcribing":
            provider = speech if speech is not None else ai.transcriber(settings)
            result = ai.validate_segments(provider.transcribe(claim.extension, claim.audio))
        else:
            result = ai.validate_report(analyzer(settings, claim.segments), claim.segments)
    except ProviderError as error:
        if claim.phase == "transcribing":
            code = error.code if error.code.startswith("transcription_") else "transcription_failed"
        else:
            code = (
                "meeting_ai_disabled"
                if error.code == "meeting_ai_disabled"
                else "meeting_analysis_failed"
            )
        failure = ProviderError(code, retryable=error.retryable)
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        failure = ProviderError(
            "transcription_invalid_output"
            if claim.phase == "transcribing"
            else "meeting_invalid_output",
        )
    finish(engine, claim, settings, result, failure)
    return True
