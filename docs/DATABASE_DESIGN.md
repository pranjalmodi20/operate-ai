# Operate AI database design

Use PostgreSQL, pgvector, SQLAlchemy, and Alembic. This is the target schema for phased migrations. Store IDs as UUIDs and instants as UTC timestamps. Give mutable business records a version for optimistic concurrency. Preserve immutable decisions, receipts, and audit records independently from active views.

## Records and relationships

| Area | Tables | Integrity rules |
| --- | --- | --- |
| Identity | `users`, `sessions`, `refresh_tokens`, `email_challenges`, `auth_rate_limits` | Globally unique normalized email and UUID user ID. Store Argon2id hashes and token digests. Associate sessions and verification or reset challenges with one user. Track expiry, session revocation, and token use. Refresh-token history identifies replay within the lifetime of a session. |
| Tenancy | `organizations`, `organization_memberships`, `organization_invitations`, `organization_settings` | An organization is a workspace in the UI and API. Membership is unique by organization and user. Creation commits the owner and default settings together. A partial unique index limits each organization to one owner. Invitations store a token digest, intended normalized email, role, status, expiry, and an organization name snapshot. |
| Member profiles | `member_skills`, `member_availability` | Compound foreign keys pair the organization with the membership ID. Membership removal cascades to its skills and availability. Store up to one weekly availability row per membership with an integer from 0 to 168. An absent row means unspecified availability. |
| Workspace auditing | `organization_audit_events` | Keep organization, actor, action, target, and timestamp for creation, settings, role changes, removal, and invitation actions. Database policy permits scoped reads and inserts. |
| Projects | `projects`, `project_members`, `milestones`, `project_activity_logs` | Each project belongs to a workspace and has one owner. Every child references the project by organization and project ID. A project member also references a membership in the same organization. Activity records are append-only for the API runtime role. |
| Tasks | `tasks`, `task_assignees`, `subtasks`, `task_comments`, `task_attachments`, `task_dependencies`, `task_activity` | Children reference organization, project, and task together. Assignees reference the project roster. Dependency endpoints reference the same project and cannot be identical. Activity retains status and assignment changes. |
| Files | `files`, `source_revisions`, `document_chunks`, `chunk_embeddings` | Files use opaque private object keys and verified metadata. A revision references exactly one supported origin, file, project, or task, through tenant-qualified foreign keys. Chunks preserve revision and source location. Record embedding space and fix the vector dimension per indexed space. |
| AI workflows | `ai_runs`, `ai_answer_citations` | Record workflow kind, initiator, status, provider and model identifiers, validated output, and safe failure metadata. Citations retain authorized source revision and location references. |
| Intelligence | `project_health`, `domain_events` | Project-qualified health snapshots use deterministic evidence. The outbox persists event metadata, retry state, and processing receipts. |
| Predictive risk | `prediction_schedule`, `prediction_snapshots`, `prediction_outcomes` | Capture point-in-time task features and immutable outcome events. Workspace-scoped model artifacts are versioned by content hash. |
| Approvals | `approval_requests`, `approval_revisions`, `approval_decisions`, `approval_executions`, `approval_audit_logs` | Project-qualified approvals keep an immutable payload and reviewed digest for each revision. Decisions reference the exact revision, and each approval has one execution record. |
| Operations | `audit_events`, `outbox_events`, `idempotency_records` | Audit rows retain actor, workspace, action, target, outcome, and request correlation. Outbox rows carry dispatch state and minimal event data. Idempotency records hold a request fingerprint and replayable outcome. Enforce key uniqueness by workspace, actor, and operation for tenant requests and by actor and operation for account-scoped requests. |

## Tenant isolation

Workspace and project tables use `organization_id` as their tenant key. Future collaboration and AI tables should reuse that key.

- Initialize the actor ID, email, and historical verification status with transaction-local PostgreSQL settings. There is no organization scope during workspace discovery or the invitation inbox. The invitation bootstrap policy requires a matching recipient and either a previously verified address or the exact submitted invitation token digest.
- Validate membership to establish the scope. In invitation acceptance and decline, validate the pending invitation and its verified recipient before establishing a scope. For creation, establish a scope using a freshly generated UUID. PostgreSQL clears transaction-local context when the connection returns to the pool after commit or rollback.
- Enable and force row-level security on workspace and project tables. Scoped queries also include the organization ID explicitly. Use a production runtime role that does not own the tables and lacks superuser and `BYPASSRLS` privileges. Use a separate migration role. Local PostgreSQL bootstrap accounts are privileged and bypass row-level security.
- Serialize workspace mutations by locking the organization row and rechecking authority. The owner is created with the workspace. Phase 3 forbids changing or removing the owner. Role demotion or member removal revokes pending invitations issued by that account in the workspace.

- Lead tenant query indexes with `organization_id` where appropriate. Use composite foreign keys such as `(organization_id, task_id)` and project-qualified keys for both endpoints of dependency edges.
- Enable and force row-level security for tenant tables. Use explicit read and write policies and default-deny behavior when transaction context is absent. Application roles cannot own these tables, alter their policies, or bypass RLS.
- Set tenant context in each transaction and let it clear when the transaction ends. Test pooled connection reuse and concurrent requests for context leakage.
- Before establishing tenant context, use narrowly scoped identity and membership lookup paths for workspace selection, invitations, and bootstrap. Grant the outbox dispatcher access to delivery pointers and dispatch metadata only. Use migration credentials separately from runtime credentials.
- Revoke membership transactionally and preserve historical attribution in audit records. Removing workspace membership cascades to project assignments. The project owner foreign key restricts membership removal until ownership has been transferred.

## Phase 5 project records

- `projects` stores the owner’s workspace membership ID, name, description, timeline, constrained priority and status, optional archive timestamp, version, and creation and update timestamps. The archive timestamp controls visibility in default lists and editing.
- `project_members` uses a composite primary key of organization, project, and workspace membership. Records store Editor or Viewer. The project owner is reported as Owner based on the project record.
- `milestones` stores a name, description, due date, status, version, and timestamps. Project dates and milestone due dates are validated under the workspace write lock.
- `project_activity_logs` retains the actor UUID and name, action, target name, and timestamp after project or workspace membership changes. Application transactions commit project activity with the corresponding mutation.
- Project selection policies check tenant scope and current workspace or project membership. After authorization, operations on project children use the verified project ID and access mode as transaction-local settings. Bootstrap project membership reads are limited to the caller’s own assignments.
- Project metadata, archive transitions, and milestone edits use version preconditions. Indexes support listing by workspace and timestamp or deadline, assignment cleanup, milestone ordering, and recent project activity.

## Phase 6 task records

- Every task has a project, title, priority, status, completion percentage, timestamps, and version. Description, estimated effort in minutes, and start and due dates are supported. A check constraint aligns Done with 100% completion.
- The task assignee foreign key pairs project membership with the task's project. Revoking project membership removes its assignments. Explicit assignment changes record the member ID and name in append-only task activity.
- Dependencies link a task to its prerequisite. The project-qualified endpoints and the organization write lock let the domain reject cycles and commit changes safely. Deleting a task detaches incoming and outgoing edges and increments the affected task versions.
- Read policies recheck referenced project visibility. Write policies also require the selected project, an unarchived project, and effective owner or editor access. Task activity permits inserts by the active actor.
- Deletion marks the task with `deleted_at` and keeps its history. Active lists and progress exclude deleted tasks. Project progress counts Done tasks and averages the completion percentage of all active tasks. Every task has equal weight.
- Attachments use bounded PostgreSQL binary storage in this phase. The table defers loading bytes on metadata reads. Contents are purged on attachment or task deletion. Large file and object storage will use the separate private file pipeline.

## Phase 8 planning and approval scope

`planning_runs` stores the requesting organization and user, draft and roster snapshots, prompt version, provider and model, attempted calls and token totals per attempt, and the optional approval link. Only the requester can edit a draft. RLS grants workspace reviewers access to the run after submission for execution validation. Approval children reference their request by organization and approval ID. Existing project approvals retain their project-qualified parent foreign key. Workspace approvals use a null project ID and keep that scope in history. The execution receipt identifies the new project.

## Phase 9 event processing

`domain_events` keeps workspace, project, event type, subject UUID, and timestamps for retry, completion, or terminal failure. Database triggers capture changes atomically. `project_health` uses a composite organization and project key and retains the latest report and its source event ID. Worker RLS derives tenant and project scope from a claimed outbox row. Project visibility governs API reads. Redis receives generic worker wakeups and PostgreSQL holds recovery state.

## Concurrency and indexes

- Use version preconditions for writes to mutable resources. Lock the project for dependency edge insertion and cycle validation, including writes performed by the proposal executor.
- Recheck approval preconditions against current rows under lock. Apply the entire eligible action batch atomically with its audit records, receipt, and outbox entries.
- Index common workspace lookups for memberships, project status, task due date and assignee, both endpoints of dependency edges, and proposal status and expiry. Add queue indexes for dispatchable outbox entries and pending work.
- A revision becomes searchable after verification and indexing succeed. Exclude superseded or deleted revisions and inaccessible origins before returning results. Begin with exact tenant-scoped vector search and evaluate approximate indexes against measured tenant-filtered recall and query plans.

## Lifecycle and migrations

- Archive projects through explicit lifecycle transitions. Task deletion hides the record and retains its activity. Document deletion removes access immediately and queues idempotent removal of the original object and derived content. Preserve minimal audit metadata and invalidate stored answers whose citations are withdrawn.
- Set retention for files, AI content, audit records, and backups before production. Keep audit details minimal and use privileged, auditable maintenance operations for retention cleanup.
- Introduce extensions and schema through Alembic. Stage incompatible changes through additive migrations, backfill tenant-scoped rows in batches, validate constraints, and remove old paths after compatible code is deployed.
- Verify upgrades from an empty database and the previous supported schema against PostgreSQL. Test runtime grants, tenant boundaries, composite keys, retention, and restoration from backup.

See the [architecture](ARCHITECTURE.md) and [approval policy](HITL_POLICY.md) for execution boundaries.

## Phase 10 collaboration

Revision `0010_chat` adds `chat_channels`, `chat_channel_members`, `chat_messages`, `chat_threads`, `chat_reactions`, `chat_read_receipts`, `chat_mentions`, `chat_notifications`, and `chat_events`. Composite foreign keys include the workspace and channel for related records. Project channels reference the parent project by workspace and project ID. A partial unique index on the ordered pair of user IDs prevents duplicate direct conversations within a workspace.

The existing workspace write lock serializes mutations. Messages use a unique per-channel sequence for pagination and monotonic receipts. A unique author-scoped client ID deduplicates sends. A version detects conflicting edits and deletes. Deletion removes the body from the live row and preserves the thread relationship. Mentions and notifications commit alongside their message. Each recipient has at most one notification per message. Historical message authorship and mention references use stable user IDs. Workspace membership removal cascades to the private channel roster and the member’s receipts and notifications.

Forced row-level security checks workspace membership, project visibility, private channel membership, and the DM pair. Child rows inherit channel access. Notification rows are visible only to their recipient. DM read receipts are visible to the peer. The application binds write access to the active channel and author, recipient, or roster-management permissions as appropriate. Application runtime roles must lack table ownership and `BYPASSRLS`.

`chat_events` is an append-only stream for the API role, with a UUID, workspace, channel, actor, event kind, optional message ID and timestamp. Event rows commit in the same transaction as the change and contain no message bodies. [Collaboration permissions and delivery](TEAM_COLLABORATION.md)

## Phase 11 workspace documents

Revision `0011_documents` creates `documents`, `document_versions`, `document_grants`, `document_jobs`, `document_text` and `document_events`. Tenant-qualified keys bind projects, versions, grants, text, and jobs to their parent. Version numbers are unique per document. Each version retains its safe display filename, integrity hash, size, status, and creation metadata. Extracted text records reference their exact version and source page, paragraph, or line.

Forced row-level security uses current workspace membership, project visibility, and restricted document grants. The worker leases a document row with `FOR UPDATE SKIP LOCKED`. An upload reservation survives API interruptions. A deletion tombstone hides the document immediately and purge jobs remove bytes and text by version. Metadata events append transactionally for future retrieval consumers. [Worker permissions and file lifecycle](WORKSPACE_DOCUMENTS.md)

## Phase 12 meeting intelligence

Revision `0012_meetings` creates `meetings`, `meeting_participants`, `meeting_recordings`, `meeting_transcripts`, `meeting_summaries`, `meeting_decisions`, `meeting_actions`, and `meeting_jobs`. Tenant-qualified references bind each child to its meeting and link a submitted action to one approval. Job consent data records the authorizing actor, time, and recording consent. Recordings are transient private data. Transcript segments retain text and optional start and end timestamps.

The worker claims jobs with row locks, fences writes with a lease ID, and persists a report and its decision and action rows atomically. API-facing row policies check current workspace membership, project visibility, and meeting membership. Scoped worker policies control recording and transcript access. Workspace audit events record creation, source authorization, and action submission without copying meeting contents. [Schema and worker operations](MEETING_INTELLIGENCE.md)

## Phase 13 workspace retrieval

Revision `0013_rag` creates `rag_sources`, `rag_chunks`, `rag_threads`, and `rag_turns`. Sources record their tenant, project, access resource, monotonic revision, index status and worker lease. Chunks include these scope keys, the indexed source revision, source locator, normalized content, a generated keyword vector, and an optional `vector(1536)` embedding. Source triggers invalidate previous revisions before asynchronous work. Owner-scoped history references chunk IDs and excerpt offsets. [RAG schema and permissions](WORKSPACE_RAG.md)

## Phase 14 agent orchestration

Revision `0014_agents` adds owner-scoped `agent_runs`, a leased `agent_jobs` queue, a deferred execution flag on approval requests, and PostgreSQL checkpoint tables in `agent_checkpoints`. The public run holds its tenant and resource references, workflow input, reserved model budget and structured result. Queue rows contain routing identifiers and lease state. The API role does not need checkpoint access. [Checkpoint and role setup](AGENT_ORCHESTRATION.md)

## Phase 15 monitoring

Revision `0015_monitoring` introduces project-scoped `monitor_preferences`, leased `monitor_jobs`, `monitor_snapshots`, `monitor_insights`, `monitor_reports`, `monitor_notices`, and `monitor_usage`. The queue deduplicates event keys and scheduled periods per project, and each insight fingerprint groups observations with the project cooldown. Snapshots attach to the calculating job. Reports retain their snapshot, reporting interval, evidence and selected emphasis. Usage stores provider, model, prompt version, attempt status and nullable token counts and cost. `monitor_receipts` keys per-user read state by notification.

Project business records use organization and project foreign keys. The migration adds row-level access policies for project readers and the scoped intelligence worker, narrower operations access, and per-recipient notification authorization. The definer trigger can enqueue but performs no business mutation. Existing projects acquire no settings or scheduled jobs by default. Downgrade removes Phase 15 artifacts and worker policies. [Production grants](PROACTIVE_MONITORING.md#operation-and-recovery)

## Phase 16 task prediction history

Revision `0016_predictions` adds a per-project collection schedule, unique daily task snapshots, and outcome changes timestamped near commit. The composite task foreign keys anchor history to the organization and project. A snapshot stores its original deadline instant and feature schema version. Future transitions are joined only for label construction. Model artifacts remain private deployment files. Downgrade removes the capture schedule, snapshots, outcome history, triggers, and policies. [History and database privileges](TASK_DELAY_PREDICTION.md)

## Phase 17 external integrations

Revision `0017_integrations` adds `integration_connections`, `integration_oauth_attempts`, `integration_sources`, `integration_items` and `integration_webhook_receipts`. Connections are unique to a user, provider and workspace. Mapping foreign keys include the tenant, connecting user and project. Source and item row-level policies require current project visibility. AES-GCM ciphertext protects OAuth credentials and temporary PKCE verifiers. Minimal security-definer functions enqueue verified deliveries and expose queue coordinates without granting access to provider data. [Database roles and grants](EXTERNAL_INTEGRATIONS.md#production-database-grants)
