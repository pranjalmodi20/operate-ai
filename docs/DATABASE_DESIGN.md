# Operate AI database design

Use PostgreSQL, pgvector, SQLAlchemy, and Alembic. This is the target schema for phased migrations. Store IDs as UUIDs and instants as UTC timestamps. Give mutable business records a version for optimistic concurrency. Preserve immutable decisions, receipts, and audit records independently from active views.

## Records and relationships

| Area | Planned tables | Integrity rules |
| --- | --- | --- |
| Identity | `users`, `sessions`, `refresh_tokens`, `email_challenges`, `auth_rate_limits` | Globally unique normalized email and UUID user ID. Store Argon2id hashes and token digests. Associate sessions and verification or reset challenges with one user. Track expiry, session revocation, and token use. Refresh-token history identifies replay within the lifetime of a session. |
| Tenancy | `organizations`, `organization_memberships`, `organization_invitations`, `organization_settings` | An organization is a workspace in the UI and API. Membership is unique by organization and user. Creation commits the owner and default settings together. A partial unique index limits each organization to one owner. Invitations store a token digest, intended normalized email, role, status, expiry, and an organization name snapshot. |
| Member profiles | `member_skills`, `member_availability` | Compound foreign keys pair the organization with the membership ID. Membership removal cascades to its skills and availability. Store up to one weekly availability row per membership with an integer from 0 to 168. An absent row means unspecified availability. |
| Workspace auditing | `organization_audit_events` | Keep organization, actor, action, target, and timestamp for creation, settings, role changes, removal, and invitation actions. Database policy permits scoped reads and inserts. |
| Projects | `projects`, `milestones`, `tasks`, `task_dependencies` | Tasks and milestones belong to a project. A task's optional milestone belongs to the same project. Assignees must have active membership at assignment time. Dependencies are unique directed edges within one project with no self-edges. |
| Collaboration | `task_comments` | Each comment belongs to a task and records its author and creation time. Preserve authorship after membership changes. |
| Files | `files`, `source_revisions`, `document_chunks`, `chunk_embeddings` | Files use opaque private object keys and verified metadata. A revision references exactly one supported origin, file, project, or task, through tenant-qualified foreign keys. Chunks preserve revision and source location. Record embedding space and fix the vector dimension per indexed space. |
| AI workflows | `ai_runs`, `ai_answer_citations` | Record workflow kind, initiator, status, provider and model identifiers, validated output, and safe failure metadata. Citations retain authorized source revision and location references. |
| Risk | `risk_assessments`, `risk_model_versions` | Link an assessment to a project and capture the input snapshot time, signals, explanation, and optional model version, prediction horizon, and confidence context. Keep model metadata and private artifact references scoped to the workspace. |
| Approvals | `proposals`, `proposal_decisions`, `proposal_executions` | Proposals retain immutable typed payloads, source run, version preconditions, digest, expiry, and state. Store the deciding user and reviewed digest. Enforce one final reviewer decision and one successful execution receipt per proposal. |
| Operations | `audit_events`, `outbox_events`, `idempotency_records` | Audit rows retain actor, workspace, action, target, outcome, and request correlation. Outbox rows carry dispatch state and minimal event data. Idempotency records hold a request fingerprint and replayable outcome. Enforce key uniqueness by workspace, actor, and operation for tenant requests and by actor and operation for account-scoped requests. |

## Tenant isolation

Phase 3 uses `organization_id` as the tenant key for all workspace tables. Future project, collaboration, and AI tables should reuse that key.

- Initialize the actor ID, email, and historical verification status with transaction-local PostgreSQL settings. There is no organization scope during workspace discovery or the invitation inbox. The invitation bootstrap policy requires a matching recipient and either a previously verified address or the exact submitted invitation token digest.
- Validate membership to establish the scope. In invitation acceptance and decline, validate the pending invitation and its verified recipient before establishing a scope. For creation, establish a scope using a freshly generated UUID. PostgreSQL clears transaction-local context when the connection returns to the pool after commit or rollback.
- Enable and force row-level security on the seven workspace tables. Scoped queries also include the organization ID explicitly. Use a production runtime role that does not own the tables and lacks superuser and `BYPASSRLS` privileges. Use a separate migration role. Local PostgreSQL bootstrap accounts are privileged and bypass row-level security.
- Serialize workspace mutations by locking the organization row and rechecking authority. The owner is created with the workspace. Phase 3 forbids changing or removing the owner. Role demotion or member removal revokes pending invitations issued by that account in the workspace.

- Lead tenant query indexes with `organization_id` where appropriate. Use composite foreign keys such as `(organization_id, task_id)` and project-qualified keys for both endpoints of dependency edges.
- Enable and force row-level security for tenant tables. Use explicit read and write policies and default-deny behavior when transaction context is absent. Application roles cannot own these tables, alter their policies, or bypass RLS.
- Set tenant context in each transaction and let it clear when the transaction ends. Test pooled connection reuse and concurrent requests for context leakage.
- Before establishing tenant context, use narrowly scoped identity and membership lookup paths for workspace selection, invitations, and bootstrap. Grant the outbox dispatcher access to delivery pointers and dispatch metadata only. Use migration credentials separately from runtime credentials.
- Revoke membership transactionally and preserve historical attribution in audit records. When assignments and ownership transfer are introduced, resolve active assignments and preserve the owner invariant under the workspace lock.

## Concurrency and indexes

- Use version preconditions for writes to mutable resources. Lock the project for dependency edge insertion and cycle validation, including writes performed by the proposal executor.
- Recheck approval preconditions against current rows under lock. Apply the entire eligible action batch atomically with its audit records, receipt, and outbox entries.
- Index common workspace lookups for memberships, project status, task due date and assignee, both endpoints of dependency edges, and proposal status and expiry. Add queue indexes for dispatchable outbox entries and pending work.
- A revision becomes searchable after verification and indexing succeed. Exclude superseded or deleted revisions and inaccessible origins before returning results. Begin with exact tenant-scoped vector search and evaluate approximate indexes against measured tenant-filtered recall and query plans.

## Lifecycle and migrations

- Archive projects and tasks through explicit lifecycle transitions. Document deletion removes access immediately and queues idempotent removal of the original object and derived content. Preserve minimal audit metadata and invalidate stored answers whose citations are withdrawn.
- Set retention for files, AI content, audit records, and backups before production. Keep audit details minimal and use privileged, auditable maintenance operations for retention cleanup.
- Introduce extensions and schema through Alembic. Stage incompatible changes through additive migrations, backfill tenant-scoped rows in batches, validate constraints, and remove old paths after compatible code is deployed.
- Verify upgrades from an empty database and the previous supported schema against PostgreSQL. Test runtime grants, tenant boundaries, composite keys, retention, and restoration from backup.

See the [architecture](ARCHITECTURE.md) and [approval policy](HITL_POLICY.md) for execution boundaries.
