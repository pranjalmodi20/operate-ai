# Operate AI API contracts

These are version 1 contracts. Authentication, workspaces, projects, tasks, approvals, and AI planning are implemented. Use JSON and RFC 3339 timestamps in UTC. Identifiers are opaque UUIDs. Workspace-scoped routes use `/api/v1/workspaces/{workspace_id}` as their base.

## Common behavior

- Authenticate browser requests with the server-side access cookie. Require CSRF proof on unsafe methods, including browser session changes. The bootstrap endpoint issues the proof needed before login.
- Return resource representations for reads and successful writes. List responses use bounded limits and stable ordering. Pagination is defined for each route. Validate filters, sort fields, identifiers, and request schemas.
- Return `201` for creations, `202` for queued work, and `204` for operations with no response body. Include a resource URL in `Location` for queued runs and creations with a dedicated read route.
- Future AI creation routes will require an `Idempotency-Key` where specified. Phase 3 uses state transitions to prevent duplicate pending invitations and replay. Repeated successful workspace creation requests create separate workspaces.
- Require version checks for stale edits. The implemented project, milestone, and task APIs use a `version` field or query parameter as documented below.
- Use this error shape consistently. Keep messages safe to show and omit database, provider, and secret details.

```json
{
  "error": {
    "code": "version_conflict",
    "message": "The task changed. Refresh and try again.",
    "request_id": "<request-id>",
    "details": []
  }
}
```

| Status | Use |
| --- | --- |
| `401` | Missing or expired authentication. |
| `403` | An active member lacks permission for an operation, or CSRF proof is invalid. |
| `404` | Resource missing, outside accessible scope, or workspace membership absent. |
| `409` | Business conflict such as a dependency cycle, already decided proposal, stale reviewed digest, or invalid state transition. |
| `412`, `428` | Write precondition failed or missing. |
| `413`, `415`, `422` | Payload too large, unsupported media, or invalid input. |
| `429`, `503` | Rate limit exceeded or a dependency is temporarily unavailable. |

## Authentication

All paths below are relative to `/api/v1/auth`. Send credentials with browser requests and send the current `csrf_token` from `GET /csrf` as `X-CSRF-Token` on every mutation. Use a configured browser origin. Login and refresh replace session cookies, so obtain a new proof after either operation.

| Method and path | Contract |
| --- | --- |
| `GET /csrf` | Return `{ "csrf_token": "…" }` and set a browser context cookie as needed. |
| `POST /register` | Accept `name`, `email`, and `password`. Return the profile with `201` and set access and refresh cookies. Return `409 email_in_use` for an existing normalized email. |
| `POST /login` | Accept `email` and `password`. Return the profile and set access and refresh cookies. Invalid credentials return `401 invalid_credentials`. |
| `GET /session` | Return the current profile or `401 session_required`. |
| `POST /refresh` | Rotate both cookies and return `204`. Expired, revoked, or replayed refresh tokens return `401 session_required`. Replaying a used refresh token revokes its session. |
| `POST /logout` | Revoke the current session and clear the auth and CSRF cookies. Return `204`, including when the session has already expired. |
| `POST /password-reset/request` | Accept `email` and return `202` with `{ "status": "accepted" }`. |
| `POST /password-reset/confirm` | Accept the single-use `token` and `new_password`. Return `204`, update the password, and revoke all of the account’s sessions. |
| `PATCH /profile` | Accept `name` and return the updated profile. Email is read-only in this phase. |
| `POST /password` | Accept `current_password` and `new_password`. Return `204` and revoke all of the account’s sessions. |

Profiles include `id`, `name`, `email`, `status`, `email_verified_at`, `created_at`, and `updated_at`. Signup and password changes accept 12–128 password characters. The backend normalizes email addresses and checks current account status. Existing email verification timestamps are retained for workspace invitation inbox access.

Access expires after ten minutes by default. Refresh rotates within a fixed 14-day session lifetime. Password reset links expire after 30 minutes. An invalid, spent, or expired reset link returns `400 invalid_link`. Requests with invalid CSRF proof return `403 csrf_invalid`.

Sensitive routes apply PostgreSQL-backed limits. Login allows 20 attempts per IP and eight per account in 15 minutes. Reset requests allow 15 per IP and four per email per 15 minutes. Other protected actions have their own limits. Throttled requests return `429 rate_limited` and `Retry-After`.

SMTP is used for password resets and workspace invitations. Dispatch runs after the database commit, and HTTP success acknowledges the request. Use the local inbox to confirm development delivery. SMTP failures log an event without recipient, body, or token. Dispatch uses in-process background work, so a stopped process can lose pending email. Users can request another link. Plan database maintenance to prune expired sessions, challenges, and rate-limit buckets. Keep refresh history until the parent session expires.

## Workspace management

A workspace is an organization. All API routes below require an active account. Mutations require CSRF proof. A caller can list and switch among their own memberships. Each scoped request independently resolves the caller’s membership and role, even when the frontend has already selected the workspace.

| Method and path | Contract |
| --- | --- |
| `GET /api/v1/workspaces` | List the caller’s memberships with workspace ID, name, role, and membership ID. |
| `POST /api/v1/workspaces` | Accept `name`. Create the workspace, default settings, and caller’s Owner membership. Return `201` and the workspace URL in `Location`. |
| `GET /api/v1/workspaces/{workspace_id}` | Read the caller’s workspace dashboard with role, settings, and member count. Switching selects this URL and does not change another tab’s scope. |
| `GET /api/v1/workspaces/{workspace_id}/settings`, `PATCH /api/v1/workspaces/{workspace_id}/settings` | Read settings as a member. The Owner can update `name`, `description`, and `timezone` using an IANA identifier. |
| `GET /api/v1/workspaces/{workspace_id}/members` | List member name, email, role, and join date. Filter by literal name or email substring using `q`. Accept a UUID `cursor` and `limit` from 1 to 100. |
| `GET /api/v1/workspaces/{workspace_id}/members/{member_id}` | Read one member in the selected workspace, including skills and weekly availability. |
| `PATCH /api/v1/workspaces/{workspace_id}/members/{member_id}/profile` | Replace the caller’s own skills and `weekly_hours`. Use up to 20 case-insensitively unique skills without commas or line breaks and pass an integer from 0 to 168 or `null`. |
| `PATCH /api/v1/workspaces/{workspace_id}/members/{member_id}` | The Owner may change a non-owner’s `role` to `manager` or `member`. |
| `DELETE /api/v1/workspaces/{workspace_id}/members/{member_id}` | The Owner can remove Managers and Members. Managers can remove Members. Return `204`, or `409 member_owns_projects` until the member’s projects have been transferred. |
| `POST /api/v1/workspaces/{workspace_id}/invitations` | Accept `email` and optional `role` defaulting to `member`. Owners may invite Managers or Members. Managers may invite Members. Return `201` when created and queue SMTP delivery. |
| `GET /api/v1/workspace-invitations` | List up to 100 pending, unexpired invitations addressed to the caller’s verified email. |
| `POST /api/v1/workspace-invitations/{invitation_id}/decision` | Accept `decision` of `accept` or `decline` from the verified recipient. Success returns the invitation with its updated status. |
| `POST /api/v1/workspace-invitations/redeem` | Accept `token` and `decision` for an emailed invitation. The signed-in account’s email must match the invitation, and the invitation must be pending and unexpired. The token proves inbox access for accounts without a prior verification timestamp. |

Missing and cross-workspace resources return `404 workspace_resource_not_found`. A valid workspace member with insufficient authority receives `403 workspace_permission_denied`. The Owner cannot be removed or demoted. Duplicate pending invitations and invitations to existing members return `409`.

Invitations expire in seven days. Accepting creates membership and consumes the invitation atomically. Declining consumes it without granting access. Tokens are stored as digests and excluded from API responses. Invitees can sign in or register from the invitation link and then accept or decline. Accounts without a prior verification timestamp use the link for every invitation.

## Workspace search

`GET /api/v1/workspaces/{workspace_id}/search?q=...` requires current workspace access. The trimmed query must contain 2–120 characters. It performs literal, case-insensitive search and returns up to five results per group.

| Group | Matching field | Result fields |
| --- | --- | --- |
| Projects | Name | `id`, `name` |
| Tasks | Title | `id`, `project_id`, `title`, `project_name` |
| Documents | Title | `id`, `title` |
| Messages | Body | `id`, `channel_id`, `thread_root_id`, `name`, `excerpt` |

Project membership, document grants, and channel visibility apply at query time, including participant checks for direct messages. Removed tasks, documents, and messages are excluded. These queries use PostgreSQL and work with AI indexing disabled.

## Project management

Project routes are relative to `/api/v1/workspaces/{workspace_id}`. Workspace Owners see and manage every project in their workspace. Workspace Managers and Members only see projects they own or have been added to, including in search and paginated totals. Workspace Owners and Managers can create projects. Project Owners manage the project, Project Editors manage milestones, and Project Viewers have read-only access. Every mutation requires the browser session and CSRF protection.

| Method and path | Input and result |
| --- | --- |
| `GET /projects` | Return `items`, `total`, `page`, and `page_size`. Filter by literal, case-insensitive name or description substring with `q` (up to 120 characters), `status`, `priority`, and `archive` (`active` by default, `archived`, or `all`). Use `sort` of `updated_desc` (default), `deadline_asc`, `deadline_desc`, or `name_asc`. Pages start at 1 and page size defaults to 10, with a maximum of 50. |
| `POST /projects` | Accept `name`, optional `description`, `start_date`, `deadline`, optional `priority` and `status`. Return `201`, the project, and its URL in `Location`. The creator is the project owner and first member. |
| `GET /projects/{project_id}` | Return metadata with owner name, timestamps, archive time and version, plus effective `access` (`owner`, `editor`, or `viewer`), members, milestones, the 25 most recent project activity records, and `task_progress` with `total`, `completed`, and `percentage`. |
| `PATCH /projects/{project_id}` | Replace the project metadata with the fields accepted on create and the current `version`. An optional `owner_membership_id` transfers ownership to an existing member of this project. The previous project owner remains an Editor. Workspace Owners retain workspace-level access. |
| `PATCH /projects/{project_id}/archive` | Accept `archived` as a boolean and the current `version`. Set or clear the archive timestamp. Archived projects are read-only pending restoration. |
| `PATCH /projects/{project_id}/members/{membership_id}`, `DELETE /projects/{project_id}/members/{membership_id}` | Add or update a workspace member using `role` of `editor` or `viewer`, or remove that assignment and return `204`. Change the project owner through project settings. |
| `POST /projects/{project_id}/milestones` | Accept `name`, optional `description`, `due_date`, and optional `status` (`planned` by default, `in_progress`, or `completed`). Return `201` and the milestone. |
| `PATCH /projects/{project_id}/milestones/{milestone_id}`, `DELETE /projects/{project_id}/milestones/{milestone_id}` | Replace milestone fields with the current `version` in the request body, or delete using `?version=` and return `204`. |

Project priorities are `low`, `normal` (default), `high`, and `urgent`. Project statuses are `planned` (default), `active`, `on_hold`, and `completed`. Names contain 1 to 120 characters after trimming and descriptions allow up to 5,000. Use calendar dates in `YYYY-MM-DD` form. The deadline must be on or after the start date, and every milestone due date must fall inside that range.

Unavailable and cross-scope project or child IDs return `404 workspace_resource_not_found`. Visible resources with insufficient permissions return `403 workspace_permission_denied`. Stale versions, edits to archived projects, and date changes that would exclude an existing milestone return `409`. Invalid input, including a milestone outside the project timeline and a transfer to someone outside the project, returns `422`.

## Task management

Project task paths are relative to `/api/v1/workspaces/{workspace_id}/projects/{project_id}`. Workspace Owners, Project Owners and Project Editors can mutate tasks in active projects. Project Viewers can read. Archived projects allow project-scoped reads. Workspace-wide results omit archived projects. All mutations require CSRF protection.

| Method and path | Input and result |
| --- | --- |
| `GET /tasks` | List project tasks. Workspace-wide listing lives at `/api/v1/workspaces/{workspace_id}/tasks` and includes only projects visible to the requester. Both forms allow `status`, `priority`, `mine`, `due_from`, `due_to`, `page`, and `page_size` (1–100, default 50). Return `items` and `has_more`, ordered by due date with undated tasks last. |
| `POST /tasks`, `GET /tasks/{task_id}`, `PATCH /tasks/{task_id}` | Create, read, or replace task fields. Create returns `201`. Details include the assignee IDs, prerequisites, subtasks, attachments, and the 50 most recent comments and activity entries. Replacement requires the current `version`. |
| `PATCH /tasks/{task_id}/status` | Move the task with `status` and current `version`. Moving to Done sets completion to 100%. Reopening a Done task resets it to 0%. Moves between other statuses preserve the percentage. |
| `DELETE /tasks/{task_id}` | Require `?version=` and return `204`. Hide the task, remove its dependency edges and file contents, update affected task versions, and retain task activity. |
| `GET /tasks/dependency-options` | Return up to 50 active tasks in the project, with optional literal title search `q`. |
| `POST /tasks/{task_id}/subtasks`, `PATCH /tasks/{task_id}/subtasks/{subtask_id}`, `DELETE /tasks/{task_id}/subtasks/{subtask_id}` | Create, update, or remove a checklist item. Write fields are `title` and boolean `completed`. |
| `POST /tasks/{task_id}/comments` | Add a plain-text comment using `body` (1–5,000 characters). Return the saved body, author display name, and creation time. |
| `POST /tasks/{task_id}/attachments?filename=…`, `GET /tasks/{task_id}/attachments/{attachment_id}`, `DELETE /tasks/{task_id}/attachments/{attachment_id}` | Upload raw bytes up to 5 MiB, download with an attachment disposition, or remove. A task allows up to 10 attachments. A download rechecks matching workspace, project, task, and attachment. |

Task fields are `title`, `description`, `priority` (`low`, `normal`, `high`, `urgent`), `status` (`backlog`, `todo`, `in_progress`, `in_review`, `done`), optional `estimated_minutes` (1–100,000), optional `start_date` and `due_date` in `YYYY-MM-DD` format, `completion_percentage`, and up to 50 distinct UUIDs each in `assignee_ids` and `dependency_ids`. Assignees must be current project members. Dependencies reference active tasks in the same project and must form a directed acyclic graph. A dependency records ordering. All five status values can be reached directly. Only Done tasks can have 100% completion.

Out-of-scope resources return `404 workspace_resource_not_found`. Insufficient write access returns `403 workspace_permission_denied`. Archived project writes and stale versions return `409`. Invalid assignments, dependencies, and field values return `422`. Oversized uploads return `413`.

## Planned collaboration routes

The following paths are relative to the workspace base. Project-owned resources inherit the project visibility checks.

| Method and path | Input and result |
| --- | --- |
| `GET /overview` | Aggregate project progress, blocked tasks, upcoming deadlines, and role-scoped approval counts. |
| `GET /projects/{project_id}/blockers`, `GET /projects/{project_id}/risks` | Return affected tasks and unresolved prerequisites, or risk signals with evidence and optional prediction metadata. |
| `GET /files`, `POST /files/uploads` | List visible file metadata and readiness, or initialize a constrained upload with name, media type, size, and checksum. Return file ID and expiring upload instructions. |
| `GET /files/{file_id}`, `POST /files/{file_id}/complete` | Read file status or queue verification and, when enabled, indexing. Verify object attributes independently of the client and promote a verified snapshot to private storage. |
| `GET /files/{file_id}/download`, `DELETE /files/{file_id}` | Authorize access and issue an expiring private download URL, or revoke access and queue removal. Apply `Cache-Control: no-store` to signed URL responses. |

## Project intelligence

Routes below are scoped to an existing workspace and project. Read access matches the project, and task IDs resolve inside that project. Mutations require a project Owner or Editor, an active project, CSRF, and the current task version.

| Method and path beneath `/api/v1/workspaces/{workspace_id}/projects/{project_id}` | Contract |
| --- | --- |
| `GET /intelligence` | Return health, the date and source of the calculation, graph nodes and prerequisite-to-dependent edges, topological order, blocked task IDs, critical path, forecasts, deadline slack, milestone progress, and risk evidence. |
| `GET /intelligence/tasks/{task_id}/impact` | Accept `delay_workdays` from 0 to 365. A positive delay for a completed task returns HTTP 422 with `task_already_completed`. Use zero to inspect its dependencies. Return direct and transitive traversal, forecast changes for affected downstream tasks, and the baseline and delayed project completion dates. This request does not persist changes. |
| `POST /tasks/{task_id}/dependencies` | Add `prerequisite_id` with the current `version`. Validate project scope, existence, and acyclicity. |
| `DELETE /tasks/{task_id}/dependencies/{prerequisite_id}` | Remove the scoped edge with `?version=`. Both dependency writes return the current task and its version. |

Task duration, slack, and impact offsets use working minutes. A project with no remaining work has null forecast completion. Read results may come from a snapshot or a live calculation over committed data. The [scheduling and worker guide](PROJECT_INTELLIGENCE.md) describes the assumptions and deployment.

## Approval infrastructure

These routes are relative to `/api/v1/workspaces/{workspace_id}`. Reads enforce both workspace and project visibility. Mutations require an authenticated human session and CSRF. The [human-in-the-loop policy](HITL_POLICY.md) defines reviewer roles and the action catalog.

| Method and path | Contract |
| --- | --- |
| `GET /approvals` | List visible requests with proposal and execution status. Filter by `status` and paginate via `page` and `page_size`. |
| `POST /projects/{project_id}/approvals` | Submit a manual proposal using `action_type`, `target_id`, typed `payload`, `reasoning`, optional `evidence` (`kind` and `id`), and optional `expires_in_minutes` (default 1440, maximum 10080). Return `201` with the approval URL in `Location`. The server assigns the initiating identity and source label. |
| `GET /approvals/{approval_id}` | Read the current immutable revision, decision history, execution result, audit events, and available review actions. |
| `GET /approvals/{approval_id}/revisions/{number}` | Read a previous immutable review snapshot. |
| `PATCH /approvals/{approval_id}/revision` | Bind to the current `digest` and save a replacement `payload`, optional `reasoning`, and optional `evidence`. Return the new Pending revision. |
| `POST /approvals/{approval_id}/approve` | Approve the exact `digest` and run the registered handler transactionally. The response includes the separate execution outcome. A repeated request by the deciding reviewer returns the existing receipt. |
| `POST /approvals/{approval_id}/reject`, `POST /approvals/{approval_id}/request-changes` | Use the current `digest` and a nonempty `reason`. |
| `POST /approvals/{approval_id}/cancel` | Close an open request using its current `digest`. |
| `GET /approvals/{approval_id}/execution` | Read the separate execution state, stable result or safe failure code, and timestamps. |

Wrong-tenant and invisible projects return `404`. Visible requests with insufficient action authority return `403`. Stale reviewed digests, expiry, and incompatible states return `409`. Invalid action types and payloads return `422`. Stale resources or handler failures after approval are represented in the recorded execution result.

## AI project planning

All routes use the workspace base and authenticated, active workspace membership. Writes require CSRF. Runs are private to their requester before submission. An independent workspace Owner or Manager can review a submitted plan as a workspace-scoped approval.

| Method and path | Contract |
| --- | --- |
| `GET /planning/team` | List authorized workspace member profiles with skills and weekly hours, optional literal `q` and UUID `cursor`. |
| `GET /planning/runs` | List up to ten recent runs belonging to the caller. |
| `POST /planning/runs` | Accept `brief`, `start_date`, `deadline`, `team_size`, `member_ids`, `business_requirements`, `constraints`, `priorities`, and `clarifications`. A created run returns `201` with a validated draft, clarification questions, or a safe error code. The provider call is bounded and runs outside a database transaction. |
| `GET /planning/runs/{run_id}` | Return the caller’s run with status, editable draft, usage estimate, and approval ID when submitted. |
| `PATCH /planning/runs/{run_id}` | Replace a pre-submission draft with a validated `plan` and matching `version`. |
| `POST /planning/runs/{run_id}/submit` | Submit the matching version for approval. Return `approval_id`. Replaying the same submission returns the existing ID. |

Workspace-plan approvals retain a null `project_id` in their history. The execution receipt returns the created project, task, and milestone IDs. Unsubmitted drafts are private to their requester. Cross-workspace requests return `404`. Provider configuration and optional test instructions are in the [planner guide](AI_PROJECT_PLANNING.md).

## Planned AI routes

| Method and path | Contract |
| --- | --- |
| `POST /ai/runs` | Queue a tagged request. `question` accepts a question and optional project ID. `corrective_action` accepts a project ID and risk assessment ID. Viewers may submit `question` only. |
| `GET /ai/runs/{run_id}` | Initiator reads `queued`, `running`, `succeeded`, or `failed` status. Return a validated plan or recommendation, proposal references when present, or an answer with evidence status and citations. Recheck source access at read time. |
| `GET /audit-events` | Admin or owner lists audit metadata with action, resource, and time filters. |

Each citation identifies a source type, resource ID, revision, and source locator where available. Resolve citations through the authorized workspace API. Include safe failure codes for provider unavailability, invalid structured output, and insufficient accessible evidence where applicable.

## Team collaboration

Paths are relative to `/api/v1/workspaces/{workspace_id}/chat`. Mutations require the session cookie, CSRF protection and a trusted origin. Unavailable nested resources return `404`. A visible resource with insufficient write permission returns `403`.

| Method and path | Contract |
| --- | --- |
| `GET /channels` | List visible conversations and unread counts using an optional UUID `cursor` and `limit`. Returns `items` and `next_cursor`. |
| `POST /channels` | Create a workspace or project channel with `name`, optional `project_id`, `private` and up to 50 prior workspace `membership_ids`. |
| `POST /direct` | Open or create a conversation with another active workspace `membership_id`. Returns the same ID for either participant. |
| `GET /channels/{channel_id}` | Read channel metadata including `can_manage` and `writable`. |
| `GET /channels/{channel_id}/people` | Resolve up to 50 eligible members by optional name query `q`. |
| `PATCH`, `DELETE /channels/{channel_id}/members/{membership_id}` | Add or remove an invited member when the caller manages the private channel. Returns `204`. |
| `GET /channels/{channel_id}/messages` | Read root messages or replies under `root`. Use `before` and `limit` for older history. Returns `items` in ascending sequence order and `next_before` for the next page. |
| `POST /channels/{channel_id}/messages` | Send a plain-text `body` of 1 to 8,000 characters, a stable UUID `client_id`, and optionally `thread_root_id`. Idempotent per channel and author. Mentions use `<@USER_UUID>`. |
| `GET`, `PATCH`, `DELETE /channels/{channel_id}/messages/{message_id}` | Read a message, edit with `body` and `version`, or delete using the `version` query parameter. Mutations require authorship and return `409` for stale versions. |
| `PATCH /channels/{channel_id}/messages/{message_id}/reaction` | Set `enabled` for a `kind` of `like`, `celebrate` or `thanks`. Returns current message with aggregated reactions. |
| `PATCH /channels/{channel_id}/read` | Advance the current user’s receipt through a persisted `sequence` and clear notifications through it. |
| `GET /notifications` | List the current user’s 50 most recent accessible mentions, replies and DM notifications, with read state and channel/thread/message IDs. |

The channel and message page-size maximum is 100. History includes a stable sequence, safe mention names, counts and the caller's reactions, thread reply count, edit and deletion timestamps, and DM peer receipt state.

## WebSocket contract

Connect to `/ws/v1/workspaces/{workspace_id}/chat` with the browser session cookie and an origin in the explicit allowlist. The stream provides `{"type":"sync"}` at connection and every eight seconds. A visible change sends `type: "event"`, `event_id`, `channel_id`, an optional `message_id`, and `kind`. Kinds include `channel.created`, `channel.members_changed`, `channel.read`, `message.created`, `message.edited`, `message.deleted`, and `message.reaction`. The browser can deduplicate and refetch current authorized data after an event or reconnect.

After connection, invalid sessions close with `4401`, lost workspace access with `4403`, and client-sent frames with `4400`. The handshake rejects invalid sessions and origins before upgrade. All writes stay on REST. A generic workspace stream for future modules remains planned.

## Workspace documents

Routes below are relative to `/api/v1/workspaces/{workspace_id}/documents`. Write requests use the session cookie and CSRF header. Retrieval rechecks workspace membership, project membership where applicable, and restricted document grants. A hidden resource or mismatched nested ID returns `404`.

| Method and path | Contract |
| --- | --- |
| `GET /` | List visible metadata and latest-version status. Accepts `q`, `collection` (workspace or a project UUID), `kind`, `status`, `cursor`, and `limit`. |
| `POST /` | Upload raw bytes with `filename`, optional `project_id`, and optional `restricted`. Returns the document and queued version. |
| `GET /{document_id}` | Read metadata and descending versions. Use `before` and `limit` to paginate. |
| `POST /{document_id}/versions` | Upload raw bytes with `filename` as a new version. |
| `GET /{document_id}/versions/{version_id}/download` | Download through FastAPI with attachment headers after an authorization and integrity check. |
| `GET /{document_id}/versions/{version_id}/preview` | Read a bounded plain-text excerpt with page, paragraph, or line references. Returns `409` while a preview is unavailable. |
| `GET /{document_id}/permissions` | List grants by workspace membership ID for an authorized document manager. |
| `PATCH /{document_id}/permissions/{membership_id}` | Grant or revoke restricted access with `{"allowed":true}` or `{"allowed":false}`. |
| `DELETE /{document_id}` | Revoke read access to all versions immediately and queue object and text deletion. |

Invalid content and names return `422`, oversized files return `413`, and unavailable storage returns `503`. Downloads and previews expose neither bucket URLs nor object keys. [Workspace document guide](WORKSPACE_DOCUMENTS.md)

## AI meeting intelligence

Paths are relative to `/api/v1/workspaces/{workspace_id}/meetings`. Mutations use the session cookie and CSRF header. Reads require the organizer or a selected participant and current project access when applicable.

| Method and path | Contract |
| --- | --- |
| `GET /` | List visible meetings with status, optionally using a UUID cursor. |
| `POST /` | Create with `title`, optional `project_id`, and up to 40 workspace `participant_ids`. |
| `GET /{meeting_id}` | Return processing state, transcript segments with optional start/end milliseconds, summary, explicit/inferred decisions, and draft actions with evidence and approval IDs. |
| `POST /{meeting_id}/source` | Upload raw bytes with `filename` and `processing_consent=true`. Audio additionally requires `recording_consent=true`. Returns `202` after storing a durable job. |
| `POST /{meeting_id}/actions/{action_id}/submit` | Organizer submits reviewed `title` and `description` with `share_with_project_reviewers=true`. Returns the existing or new `approval_id`. |

Processing progresses from awaiting upload to queued, transcribing for audio, analyzing, and ready or failed. Invalid input returns `422`, unsupported access returns `403` or `404`, oversized uploads return `413`, duplicate sources return `409`, and disabled or unconfigured providers return `503`. [Meeting intelligence guide](MEETING_INTELLIGENCE.md)

## Workspace Assistant

Paths are relative to `/api/v1/workspaces/{workspace_id}/assistant`. Mutations require CSRF protection. Threads belong to their creator and project-linked threads require current project access.

| Method and path | Contract |
| --- | --- |
| `GET /threads` | List the current user's conversations with pagination. |
| `POST /threads` | Start a conversation with optional `project_id`. |
| `GET /threads/{thread_id}` | Return paginated questions, answer sections and current citations. Withdraw material when cited sources are no longer authorized or current. |
| `POST /threads/{thread_id}/ask` | Submit `question` and receive newline-delimited JSON events of type `status`, `part`, `done`, or `error`. Each part has `kind`, `text`, and optional `citation`. |
| `GET /sources/{chunk_id}` | Return a currently authorized source preview, with `404` for hidden, deleted or superseded chunks. |
| `GET /index` | Return index counts for visible sources and optional `project_id`. |

Rate limits apply per actor and workspace. [Workspace Assistant guide](WORKSPACE_RAG.md)

## Agent activity

Paths are relative to `/api/v1/workspaces/{workspace_id}/agents`.

| Method and path | Contract |
| --- | --- |
| `POST /runs` | Start a run with a workflow or automatic routing, optional project and meeting context, and typed planning or meeting input when required. Returns `202` after persisting the run and job. Uses session and CSRF protection. |
| `GET /runs` | List runs for the current actor, filtered by current project and meeting access. Supports `page`. |
| `GET /runs/{id}` | Return status, tool summaries, authorized evidence, approval state and execution receipt. Retired knowledge excerpts are withdrawn. |

Planning accepts `plan_brief` or `revision` with a draft ID, version and typed plan. Planning publication and risk proposals use the explicit `request_approval` flag. A meeting proposal requires `meeting_action` with the action ID, reviewed title and description, and affirmative sharing consent. The Approval Center continues to use its existing decision endpoints. For deferred approvals, the initial execution receipt is `not_started` until the linked workflow resumes. [Agent API lifecycle](AGENT_ORCHESTRATION.md)

## Proactive monitoring and reporting

All routes below use `/api/v1/workspaces/{workspace_id}`. They require authentication and current tenant and project access. Mutations require CSRF protection. List endpoints accept `page` from 1 to 1000 and return up to 25 items with `has_more`.

| Method and path | Behavior |
| --- | --- |
| `GET /projects/{project_id}/monitoring/preferences` | Returns preferences, time zone, next scheduled runs and caller capabilities. |
| `PATCH /projects/{project_id}/monitoring/preferences` | Project or workspace Owner replaces the options. Accepts `enabled`, `events`, `daily`, `weekly`, `ai_summaries`, `auto_propose`, `hour` 0–23, `weekday` 0 for Monday through 6, `audience` `none\|project_managers\|project_members`, `minimum_severity` `info\|warning\|high`, and `cooldown_hours` 1–168. |
| `GET /projects/{project_id}/monitoring/insights` | Returns evidence, resources, severity, timestamps, status, recommendation and any approval link. Accepts optional `severity` and `insight_id`. |
| `GET /projects/{project_id}/monitoring/history` | Returns captured health and progress snapshots. |
| `GET /monitoring/reports` | Lists authorized briefs and reports, filterable by `kind=daily\|weekly`, `project_id`, or `report_id`. |
| `GET /monitoring/notifications` | Lists notices for the caller’s current audience eligibility and includes total `unread`. |
| `POST /monitoring/notifications/{notice_id}/read` | Idempotently records the caller's read receipt and returns 204. |
| `GET /projects/{project_id}/monitoring/operations` | Returns job-state counts, retry errors, and provider-attempt records. Requires project owner access or a workspace Manager with edit access. |

[Operational behavior and timing](PROACTIVE_MONITORING.md)

## Task delay predictions

All routes require project read access and use `/api/v1/workspaces/{workspace_id}/projects/{project_id}/intelligence`.

| Method and path | Behavior |
| --- | --- |
| `GET /predictions?page=1` | Lists up to 25 eligible tasks, with rule-flagged tasks first, and returns `has_more`, the current prediction timestamp, source, model version, and calendar-day horizon. |
| `GET /tasks/{task_id}/prediction` | Returns the task’s prediction or an unavailable result for a visible task outside the scoring window. Foreign or missing task IDs return 404. |

Each result includes `task_id`, `title`, `source` (`model`, `rules`, or `unavailable`), `model_version`, `prediction_timestamp`, `deadline_at`, `delay_probability`, `rule_flag`, `rule_reasons`, and `explanations`. With rule fallback, the model version and probability are null. Responses are read-only and never change work assignments or dates. [Prediction horizon and evidence](TASK_DELAY_PREDICTION.md)

## External workspace integrations

Workspace endpoints are under `/api/v1/workspaces/{workspace_id}/integrations`. Mutations require the session and CSRF protection. A repository mapping is visible only to its connecting user while that user has project access.

| Method and suffix | Behavior |
| --- | --- |
| `GET /` | Returns connection status, confirmed read grants, mapping statuses and last synchronization times. |
| `POST /github/authorize` | Starts a GitHub App OAuth flow and returns its authorization URL. |
| `DELETE /github` | Disconnects the current user and deletes their local integration data for this workspace. |
| `GET /github/repositories` | Lists accessible installed repositories with installation IDs. |
| `POST /github/mappings` | Maps a verified repository to a project. Requires project owner or editor access and a body with `project_id`, `installation_id` and `repository_id`. |
| `GET /projects/{project_id}/github/{source_id}` | Rechecks current permissions and returns the latest authorized pull-request window. |
| `POST /projects/{project_id}/github/{source_id}/sync` | Queues a synchronization subject to the active retry delay. |
| `DELETE /projects/{project_id}/github/{source_id}` | Removes the caller’s mapping and cached metadata. |
| `POST /{provider}/authorize` | Starts a read-only OAuth flow for `google_drive`, `google_calendar`, or `slack`. |
| `GET /{provider}/preview` | Loads the current caller's authorized provider page. Accepts optional `resource` and `cursor`. Returns `items` with `id`, `label`, and `description`, plus `next_cursor`. |
| `DELETE /{provider}` | Removes the caller’s saved authorization for Google Drive, Google Calendar, or Slack. |

GitHub redirects to `GET /api/v1/integrations/github/callback`. The signed webhook receiver is `POST /api/v1/integrations/github/webhook`. The Knowledge Agent launch API accepts `github_source` with the mapped `project_id`, and run details recheck provider permissions before materializing counts. [Provider setup and operational limits](EXTERNAL_INTEGRATIONS.md)

## Production readiness

`GET /api/v1/health` reports API process liveness. `GET /api/v1/health/ready` checks the running image's Alembic heads, pgvector, and Redis, returning `503` with `not_ready` when a dependency fails. The production edge keeps readiness and the database-only check internal. The Next.js process exposes `GET /healthz`. [Deployment and monitoring](DEPLOYMENT.md)

## Request size and browser protections

API bodies have a 1 MiB default limit before JSON parsing. Document and meeting source uploads allow 10 MiB, task attachments allow 5 MiB, and GitHub webhook delivery accepts up to 2 MiB. The server returns 413 for bodies over the applicable limit, including streamed bodies. Public JSON request models reject null characters with a validation response. GitHub OAuth callback responses use the same no-referrer policy as other API responses.

Meeting source intake consumes a separate actor and workspace hourly bucket using `AI_RUNS_PER_HOUR` and `AI_WORKSPACE_RUNS_PER_HOUR`. A quota rejection returns 429 with `Retry-After` and leaves the source unqueued.
