# AI meeting intelligence

Open **Meetings**, create a meeting, and select the workspace members who should have access. A project is optional for analysis and required for submitting tasks. The organizer and selected participants can see the meeting. Project meetings also require current project access. Workspace owners and project reviewers do not receive meeting access by role alone.

## Source authorization and processing

Upload a UTF-8 TXT or Markdown transcript, or an authorized WAV, MP3, M4A, or WebM recording. All uploads require authorization to share the source with the selected participants and configured processing providers. Recording uploads also require the organizer to attest that all recorded participants gave the required consent. The server records the authorizing account and time. Select participants who should receive the transcript. This access list is separate from the organizer's responsibility to obtain consent from every person recorded.

Recordings are bounded to 10 MiB and kept in a worker-only PostgreSQL table. The worker removes the recording after successful transcription or terminal processing failure. Database backups follow the deployment's retention policy. Uploaded or transcribed text, timestamps, and structured insights remain private to the meeting. TXT or Markdown can include a timestamp prefix such as `[03:12]` or `[01:03:12.250]`. The transcript limit is 48,000 characters across 600 segments.

Celery and Redis schedule the PostgreSQL-backed queue. A leased job runs transcription and analysis separately. Transient provider failures can retry with bounded backoff. An expired lease can be reclaimed and prevents late results from overwriting a newer attempt. The UI shows the current phase or a safe failure reason. Provider requests can repeat after worker loss. Source text and credentials stay out of application logs.

## Analysis and approvals

The analyzer produces a summary, topics, decisions, action suggestions, unresolved questions, and blockers. It returns exact transcript excerpts for each finding. The backend checks the excerpt against its cited segment and validates the report before saving any findings. The interface separates AI-identified explicit decisions from AI-inferred interpretations. Review the source excerpt to confirm the classification. Suggested names and dates are private meeting evidence.

The organizer reviews the proposed task title and description before explicitly sharing them with authorized project reviewers. The existing Approval Center requires a different, authorized reviewer. The request includes the reviewed title, description, and authorized project reference. One meeting action links to one approval, with repeat submissions returning its existing ID. Approved tasks are created through the central execution service. Suggested dates and owners are excluded from the submitted task fields, and the meeting workflow does not change project deadlines. [Human-in-the-loop policy](HITL_POLICY.md)

## Configuration

Apply `alembic upgrade head`. Start Redis, Celery Worker, and Celery Beat using the existing worker commands. Set `MEETING_AI_ENABLED=true` and configure `AI_PROVIDER`, `AI_MODEL`, and the corresponding server-side provider key. For audio, additionally set `MEETING_TRANSCRIPTION=openai` and `OPENAI_API_KEY`. The Whisper adapter requests segment timestamps. A text-only deployment can omit the transcription settings. [OpenAI speech-to-text guide](https://developers.openai.com/api/docs/guides/speech-to-text)

In production, set `MEETING_DATABASE_URL` to a separate `operate_meeting_worker` PostgreSQL login without ownership, superuser, or `BYPASSRLS`. Grant schema usage and the following table privileges.

| Privilege | Tables |
| --- | --- |
| SELECT, UPDATE | `meeting_jobs` |
| SELECT, DELETE | `meeting_recordings` |
| SELECT, INSERT | `meeting_transcripts`, `meeting_summaries`, `meeting_decisions`, `meeting_actions` |
| SELECT for policy evaluation | `meetings`, `meeting_participants`, `organization_memberships`, `projects`, `project_members` |

The API database role uses the application policies and needs no worker credentials. Phase 12 tests use synthetic provider responses, with the real queue, application, schema, and approval flow.

## Verification

Run `pytest tests/test_meetings.py` from `backend/` with `TEST_DATABASE_URL` set to a migrated disposable PostgreSQL database. For the browser journey, start the explicit `meeting_browser_app:create_app` API factory and `meeting_browser_app.worker()` with `backend/tests` on `PYTHONPATH`. Run the standard Celery scheduler, set `MEETING_AI_ENABLED=true` on the test worker and scheduler, and set `PLAYWRIGHT_MOCK_MEETINGS=1` when running `npm run test:e2e -- tests/meetings.spec.ts`. The browser fixture performs no live provider requests.
