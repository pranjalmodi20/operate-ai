import json
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import pytest
from sqlalchemy import event, text
from sqlalchemy.orm import Session
from test_approvals import detail
from test_approvals import review_setup as review_setup
from test_documents import upload
from test_workspaces import BASE, ORIGIN, write
from test_workspaces import actors as actors
from test_workspaces import runtime_database as runtime_database

from app.ai import meetings as ai
from app.ai.providers import ProviderError
from app.domain import organizations
from app.persistence.database import create_database_engine
from app.persistence.meetings import MeetingRecording
from app.workers import meetings as worker

QUOTE = "We agreed that Casey would prepare the rollout notes."
RECORDING = b"RIFF\x10\x00\x00\x00WAVEfmt "


def report():
    evidence = {"segment": 1, "quote": QUOTE}
    return {
        "summary": "The team planned a rollout.",
        "decisions": [
            {"text": "Prepare rollout notes", "classification": "explicit", "evidence": evidence},
            {
                "text": "Rollout coordination may be needed",
                "classification": "inferred",
                "evidence": evidence,
            },
        ],
        "topics": [{"text": "Rollout planning", "evidence": evidence}],
        "actions": [
            {
                "title": "Prepare rollout notes",
                "description": "Draft the rollout notes.",
                "suggested_owner": "Casey",
                "suggested_deadline": "2027-01-04",
                "evidence": evidence,
            }
        ],
        "unresolved_questions": [],
        "blockers": [],
    }


@pytest.fixture
def meeting_env(review_setup):
    owner, manager, member, outsider, org, foreign, project, path, *_tail, admin, runtime = (
        review_setup
    )
    settings = owner.app.state.settings
    settings.meeting_ai_enabled = True
    settings.meeting_transcription = "openai"
    from pydantic import SecretStr

    settings.openai_api_key = SecretStr("fixture-only")
    owner.app.state.meeting_provider = object()
    return owner, manager, member, outsider, org, foreign, project, path, settings, admin, runtime


def create(owner, base, project=None, participants=()):
    response = write(
        owner,
        base,
        {
            "title": "Rollout meeting",
            "project_id": project,
            "participant_ids": list(participants),
        },
    )
    assert response.status_code == 201, response.json()
    return f"{base}/{response.json()['id']}"


def test_consent_transcription_failure_and_recording_erasure(meeting_env):
    owner, _, _, _, org, _, _, _, settings, admin, _ = meeting_env
    base = f"{BASE}/{org['id']}/meetings"
    url = create(owner, base)
    assert (
        upload(owner, url + "/source", "audio.wav", RECORDING).json()["error"]["code"]
        == "meeting_processing_consent"
    )
    no_consent = upload(owner, url + "/source", "audio.wav", RECORDING, processing_consent="true")
    assert no_consent.json()["error"]["code"] == "meeting_recording_consent"
    assert (
        upload(
            owner,
            url + "/source",
            "invalid.wav",
            b"wrong",
            processing_consent="true",
            recording_consent="true",
        ).status_code
        == 422
    )
    accepted = upload(
        owner,
        url + "/source",
        "audio.wav",
        RECORDING,
        processing_consent="true",
        recording_consent="true",
    )
    assert accepted.status_code == 202, accepted.json()

    class Fails:
        def transcribe(self, _ext, _bytes):
            raise ProviderError("transcription_failed")

    assert worker.process_one(admin, settings, speech=Fails())
    row = owner.get(url).json()
    assert row["status"] == "failed" and row["error_code"] == "transcription_failed"
    assert row["transcript"] is None and not row["actions"]
    with Session(admin) as db:
        assert db.get(MeetingRecording, (UUID(org["id"]), UUID(url.rsplit("/", 1)[1]))) is None


def test_structured_output_verifies_evidence_and_reports_invalid_analysis(meeting_env):
    owner, _, _, _, org, _, _, _, settings, admin, _ = meeting_env
    segments = ai.transcript(f"[00:08] {QUOTE}".encode())
    assert segments[0]["start_ms"] == 8000
    assert (
        ai.validate_report(json.dumps(report()), segments).decisions[0].classification == "explicit"
    )
    invalid = report()
    invalid["actions"][0]["evidence"] = {"segment": 1, "quote": "Invented quotation"}
    with pytest.raises(ValueError):
        ai.validate_report(json.dumps(invalid), segments)
    invalid_owner = report()
    invalid_owner["actions"][0]["suggested_owner"] = "Invented owner"
    with pytest.raises(ValueError):
        ai.validate_report(json.dumps(invalid_owner), segments)
    invalid_fields = report()
    invalid_fields["actions"][0]["assignee_ids"] = []
    with pytest.raises(ValueError):
        ai.validate_report(json.dumps(invalid_fields), segments)

    url = create(owner, f"{BASE}/{org['id']}/meetings")
    assert (
        upload(
            owner, url + "/source", "notes.txt", QUOTE.encode(), processing_consent="true"
        ).status_code
        == 202
    )
    assert worker.process_one(admin, settings, analyzer=lambda *_: json.dumps(invalid))
    row = owner.get(url).json()
    assert row["error_code"] == "meeting_invalid_output"
    assert row["transcript"][0]["text"] == QUOTE
    assert row["summary"] is None and not row["actions"]


def test_meeting_access_and_independent_approval_prevent_duplicate_tasks(meeting_env):
    owner, manager, member, outsider, org, foreign, project, path, settings, admin, runtime = (
        meeting_env
    )
    base = f"{BASE}/{org['id']}/meetings"
    members = owner.get(f"{BASE}/{org['id']}/members").json()["items"]
    participant = next(person["id"] for person in members if person["name"] == "New member")
    url = create(owner, base, project["id"], [participant])
    assert manager.get(url).status_code == 404
    assert member.get(url).status_code == 200
    assert outsider.get(url).status_code == 404
    assert (
        outsider.get(f"{BASE}/{foreign['id']}/meetings/{url.rsplit('/', 1)[1]}").status_code == 404
    )
    assert manager.get(base).json()["items"] == []
    assert (
        upload(
            owner, url + "/source", "notes.txt", QUOTE.encode(), processing_consent="true"
        ).status_code
        == 202
    )
    assert worker.process_one(admin, settings, analyzer=lambda *_: json.dumps(report()))
    assert not worker.process_one(admin, settings, analyzer=lambda *_: json.dumps(report()))
    result = member.get(url).json()
    assert result["status"] == "ready"
    assert {entry["classification"] for entry in result["decisions"]} == {"explicit", "inferred"}
    action = result["actions"][0]
    submit_url = f"{url}/actions/{action['id']}/submit"
    payload = {
        "title": "Reviewed release notes",
        "description": "Human-reviewed task description.",
        "share_with_project_reviewers": True,
    }
    assert write(member, submit_url, payload).status_code == 403
    assert (
        write(owner, submit_url, payload | {"share_with_project_reviewers": False}).status_code
        == 422
    )
    csrf = owner.get("/api/v1/auth/csrf", headers={"Origin": ORIGIN}).json()["csrf_token"]

    def submit():
        return owner.post(
            submit_url, json=payload, headers={"Origin": ORIGIN, "X-CSRF-Token": csrf}
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        submissions = list(pool.map(lambda _: submit(), range(2)))
    assert all(res.status_code == 200 for res in submissions), [res.json() for res in submissions]
    assert submissions[0].json() == submissions[1].json()
    assert owner.get(path + "/tasks").json()["items"] == []
    approval_id = submissions[0].json()["approval_id"]
    approval_url = f"{BASE}/{org['id']}/approvals/{approval_id}"
    proposal = detail(manager, approval_url)
    assert QUOTE not in json.dumps(proposal)
    assert proposal["revision"]["payload"]["assignee_ids"] == []
    assert proposal["revision"]["payload"]["due_date"] is None
    digest = {"digest": proposal["revision"]["digest"]}
    assert write(owner, approval_url + "/approve", digest).status_code == 403
    for _ in range(2):
        approval = write(manager, approval_url + "/approve", digest)
        assert approval.status_code == 200, approval.json()
        assert approval.json()["execution"]["status"] == "executed"
    tasks = owner.get(path + "/tasks").json()["items"]
    assert len(tasks) == 1 and tasks[0]["title"] == "Reviewed release notes"
    assert owner.get(path).json()["deadline"] == project["deadline"]

    with Session(runtime) as db:
        organizations.set_scope(db, UUID(org["id"]))
        assert db.scalar(text("SELECT count(*) FROM meeting_transcripts")) == 0
    assert write(owner, f"{path}/members/{participant}", method="DELETE").status_code == 204
    assert member.get(url).status_code == 404


def test_restricted_worker_can_transcribe_and_analyze(meeting_env):
    owner, _, _, _, org, _, _, _, settings, admin, _ = meeting_env
    url = create(owner, f"{BASE}/{org['id']}/meetings")
    response = upload(
        owner,
        url + "/source",
        "recording.wav",
        RECORDING,
        recording_consent="true",
        processing_consent="true",
    )
    assert response.status_code == 202, response.json()
    with admin.begin() as conn:
        conn.execute(text("CREATE ROLE operate_meeting_worker NOLOGIN NOSUPERUSER NOBYPASSRLS"))
        conn.execute(text("GRANT USAGE ON SCHEMA public TO operate_meeting_worker"))
        conn.execute(
            text(
                "GRANT SELECT ON meetings, meeting_participants, organization_memberships, "
                "projects, project_members TO operate_meeting_worker"
            )
        )
        conn.execute(text("GRANT SELECT, UPDATE ON meeting_jobs TO operate_meeting_worker"))
        conn.execute(text("GRANT SELECT, DELETE ON meeting_recordings TO operate_meeting_worker"))
        conn.execute(
            text(
                "GRANT SELECT, INSERT ON meeting_transcripts, meeting_summaries, "
                "meeting_decisions, meeting_actions TO operate_meeting_worker"
            )
        )
    engine = create_database_engine(admin.url.render_as_string(hide_password=False))

    @event.listens_for(engine, "connect")
    def worker_role(connection, _record):
        with connection.cursor() as cursor:
            cursor.execute("SET ROLE operate_meeting_worker")
        connection.commit()

    class Speech:
        def transcribe(self, ext, data):
            assert ext == "wav" and data == RECORDING
            return [{"text": QUOTE, "start_ms": 2000, "end_ms": 9000}]

    try:
        with Session(engine) as db:
            assert db.scalar(text("SELECT count(*) FROM meeting_recordings")) == 0
        assert worker.process_one(engine, settings, speech=Speech())
        assert owner.get(url).json()["status"] == "analyzing"
        assert worker.process_one(engine, settings, analyzer=lambda *_: json.dumps(report()))
        assert owner.get(url).json()["transcript"][0]["start_ms"] == 2000
        assert owner.get(url).json()["status"] == "ready"
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text("DROP OWNED BY operate_meeting_worker"))
            conn.execute(text("DROP ROLE operate_meeting_worker"))


def test_whisper_multipart_contract_and_timestamps(monkeypatch):
    from io import BytesIO

    class Transport:
        def open(self, request, timeout):
            assert request.full_url == "https://api.openai.com/v1/audio/transcriptions"
            assert timeout == 45
            assert b'name="model"\r\n\r\nwhisper-1' in request.data
            assert b'name="response_format"\r\n\r\nverbose_json' in request.data
            assert b'name="timestamp_granularities[]"\r\n\r\nsegment' in request.data
            return BytesIO(
                json.dumps(
                    {
                        "segments": [{"start": 1.25, "end": 5, "text": QUOTE}],
                    }
                ).encode()
            )

    monkeypatch.setattr(ai, "build_opener", lambda _: Transport())
    assert ai.Whisper("test-placeholder").transcribe("wav", RECORDING) == [
        {"start_ms": 1250, "end_ms": 5000, "text": QUOTE},
    ]
