# Operate AI API contracts

These are version 1 contracts. Authentication and workspace management are implemented. Project and AI interfaces remain planned. Use JSON and RFC 3339 timestamps in UTC. Identifiers are opaque UUIDs. Workspace-scoped routes use `/api/v1/workspaces/{workspace_id}` as their base.

## Common behavior

- Authenticate browser requests with the server-side access cookie. Require CSRF proof on unsafe methods, including browser session changes. The bootstrap endpoint issues the proof needed before login.
- Return resource representations for reads and successful writes. List responses use `items` and `next_cursor`, with bounded limits and stable ordering. Validate filters, sort fields, identifiers, and request schemas.
- Return `201` for creations, `202` for queued work, and `204` for operations with no response body. Include a resource URL in `Location` for queued runs and creations with a dedicated read route.
- Future project and AI creation routes will require an `Idempotency-Key` where specified. Phase 3 uses state transitions to prevent duplicate pending invitations and replay. Repeated successful workspace creation requests create separate workspaces.
- Include a strong `ETag` on individually addressable mutable project, task, and milestone representations. Require `If-Match` for their updates and archive operations. Return `428 precondition_required` when it is absent and `412 version_conflict` when it is stale.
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
| `DELETE /api/v1/workspaces/{workspace_id}/members/{member_id}` | The Owner can remove Managers and Members. Managers can remove Members. Return `204`. |
| `POST /api/v1/workspaces/{workspace_id}/invitations` | Accept `email` and optional `role` defaulting to `member`. Owners may invite Managers or Members. Managers may invite Members. Return `201` when created and queue SMTP delivery. |
| `GET /api/v1/workspace-invitations` | List up to 100 pending, unexpired invitations addressed to the caller’s verified email. |
| `POST /api/v1/workspace-invitations/{invitation_id}/decision` | Accept `decision` of `accept` or `decline` from the verified recipient. Success returns the invitation with its updated status. |
| `POST /api/v1/workspace-invitations/redeem` | Accept `token` and `decision` for an emailed invitation. The signed-in account’s email must match the invitation, and the invitation must be pending and unexpired. The token proves inbox access for accounts without a prior verification timestamp. |

Missing and cross-workspace resources return `404 workspace_resource_not_found`. A valid workspace member with insufficient authority receives `403 workspace_permission_denied`. The Owner cannot be removed or demoted. Duplicate pending invitations and invitations to existing members return `409`.

Invitations expire in seven days. Accepting creates membership and consumes the invitation atomically. Declining consumes it without granting access. Tokens are stored as digests and excluded from API responses. Invitees can sign in or register from the invitation link and then accept or decline. Accounts without a prior verification timestamp use the link for every invitation.

## Planned workspace project routes

Paths in this table and subsequent sections are relative to the workspace base. Reads are available to all active workspace roles unless the table narrows access. Members, Managers, and Owners can perform ordinary project writes. Archive actions and file removal are planned for Managers and Owners.

Project, task, and milestone archive actions use their respective `PATCH` routes with `archived: true`. The API omits archived records from default lists.

| Method and path | Input and result |
| --- | --- |
| `GET /overview` | Aggregate project progress, blocked tasks, upcoming deadlines, and role-scoped approval counts. |
| `GET /projects`, `POST /projects` | List by lifecycle state or create from name and optional description. |
| `GET /projects/{project_id}`, `PATCH /projects/{project_id}` | Read or update project metadata and lifecycle subject to role. |
| `GET /projects/{project_id}/milestones`, `POST /projects/{project_id}/milestones`, `GET /milestones/{milestone_id}`, `PATCH /milestones/{milestone_id}` | List, create, read, or update milestone records with a title and optional due date. |
| `GET /projects/{project_id}/tasks`, `POST /projects/{project_id}/tasks`, `GET /tasks/{task_id}`, `PATCH /tasks/{task_id}` | Filter tasks by status or assignee. Write fields include title, description, status, assignee, milestone, and due date. Validate assignment and project scope. |
| `GET /tasks/{task_id}/comments`, `POST /tasks/{task_id}/comments` | List comments or append a plain-text comment. |
| `GET /projects/{project_id}/dependencies`, `POST /projects/{project_id}/dependencies`, `DELETE /projects/{project_id}/dependencies/{dependency_id}` | List or change prerequisite-to-dependent edges within a project. Return `409 dependency_cycle` upon cycle detection. |
| `GET /projects/{project_id}/blockers`, `GET /projects/{project_id}/risks` | Return affected tasks and unresolved prerequisites, or risk signals with evidence and optional prediction metadata. |
| `GET /files`, `POST /files/uploads` | List visible file metadata and readiness, or initialize a constrained upload with name, media type, size, and checksum. Return file ID and expiring upload instructions. |
| `GET /files/{file_id}`, `POST /files/{file_id}/complete` | Read file status or queue verification and, when enabled, indexing. Verify object attributes independently of the client and promote a verified snapshot to private storage. |
| `GET /files/{file_id}/download`, `DELETE /files/{file_id}` | Authorize access and issue an expiring private download URL, or revoke access and queue removal. Apply `Cache-Control: no-store` to signed URL responses. |

## AI and approval routes

| Method and path | Contract |
| --- | --- |
| `POST /ai/runs` | Queue a tagged request. `plan` accepts a brief and optional project ID. `question` accepts a question and optional project ID. `corrective_action` accepts a project ID and risk assessment ID. Viewers may submit `question` only. |
| `GET /ai/runs/{run_id}` | Initiator reads `queued`, `running`, `succeeded`, or `failed` status. Return a validated plan or recommendation, proposal references when present, or an answer with evidence status and citations. Recheck source access at read time. |
| `GET /proposals`, `GET /proposals/{proposal_id}` | Owner and admin see the review queue and history. Initiators see their own proposals while their workspace membership remains active. Expose current state, versioned operations, digest, evidence, expiry, and execution outcome. |
| `POST /proposals/{proposal_id}/decision` | Receive `decision` (`approve` or `reject`), `reviewed_digest`, and `reason` when rejecting. Return `202` with the recorded approval and execution status, or `200` for rejection. Apply all [approval policy](HITL_POLICY.md) checks. |
| `POST /proposals/{proposal_id}/cancel` | Initiator, admin, or owner cancels a pending proposal. An existing decision returns a state conflict. |
| `GET /audit-events` | Admin or owner lists audit metadata with action, resource, and time filters. |

Each citation identifies a source type, resource ID, revision, and source locator where available. Resolve citations through the authorized workspace API. Include safe failure codes for provider unavailability, invalid structured output, and insufficient accessible evidence where applicable.

## WebSocket contract

Connect to `/ws/v1/workspaces/{workspace_id}` with the browser session and a permitted origin. Validate current membership and the event's visibility before delivery. Send metadata envelopes with `event_id`, `type`, `resource_id`, and `occurred_at`. Events such as `task.updated`, `file.updated`, `ai_run.updated`, and `proposal.updated` invalidate corresponding views. Clients tolerate duplicates, reconnect with backoff, and refetch after reconnect. The socket provides notifications. Writes use the HTTP API.
