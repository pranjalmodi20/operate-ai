# Operate AI architecture

## Runtime layout

Use a modular monolith with one domain codebase. FastAPI serves the API and WebSockets. Celery workers and the scheduler run as separate processes using the same domain services and persistence layer. Next.js, TypeScript, Tailwind CSS, and shadcn/ui provide the browser workspace. Route browser traffic through a common origin in production so session and WebSocket handling share the same trust boundary.

```mermaid
flowchart LR
    UI[Next.js workspace] --> API[FastAPI HTTP and WebSockets]
    API --> DB[(PostgreSQL and pgvector)]
    API --> S3[(Private S3-compatible storage)]
    Dispatch[Outbox publisher and scheduler] --> DB
    Dispatch --> Redis[(Redis)]
    Redis --> Worker[Celery workers]
    Worker --> DB
    Worker --> S3
    Worker --> AI[LangGraph and provider adapters]
    AI --> Provider[OpenAI or Gemini]
    Redis --> API
```

PostgreSQL is authoritative for product state, runs, audit records, and outbox notifications. Redis carries Celery messages and real-time signals. Local Docker Compose starts PostgreSQL with pgvector, Redis, and Mailpit. `scripts/dev.sh` starts the frontend, API, worker, and scheduler on the host. Local documents use private filesystem storage. The separate production Compose configuration uses a private object store.

## Source layout

| Area | Responsibility |
| --- | --- |
| `frontend/` | Workspace navigation, forms, project views, AI interactions, review queue, and WebSocket client. |
| `backend/app/api/` | Request validation, authentication, workspace authorization, HTTP error mapping, and WebSocket adapters. |
| `backend/app/domain/` | Identity, workspace, projects, collaboration, files, approval, audit, and risk services. Domain services enforce business invariants across entry points. |
| `backend/app/persistence/` and `backend/alembic/` | SQLAlchemy mappings, repositories, transactions, tenant context, and Alembic migrations. |
| `backend/app/ai/` | LangGraph workflows, typed tools and proposals, retrieval, provider adapters, and structured output validation. |
| `backend/app/workers/` | Celery entry points, indexing, run processing, risk calculation, proposal execution, and outbox dispatch. |
| `backend/tests/` and `frontend/tests/` | Pytest unit and integration coverage and Playwright user journeys. |

## Tenant and identity boundaries

- Represent authentication with an opaque server-side session delivered in a Secure, HttpOnly, SameSite cookie in production. Rotate sessions at login and privilege transitions, and expire or revoke them on logout. Require CSRF protection for state-changing browser requests.
- Resolve workspace membership and effective role on each protected request. Validate path tenancy, resource ownership, and operation permissions before accessing content. Apply deny-by-default policies for identities without active membership.
- Set transaction-local tenant context before tenant queries. Enforce PostgreSQL row-level security on tenant tables and tenant-qualified foreign keys. Use runtime database roles without ownership or bypass rights. Queued work carries workspace and job identifiers, reloads scoped records, and validates current authorization before acting.
- Enforce workspace-scoped visibility in retrieval and object access. Authorize signed downloads before issuing short-lived URLs. Revoke future authorization immediately on deletion or membership loss. An already issued URL can remain usable until it expires or its object is removed.
- Validate WebSocket origin and session at connection, on delivery, and periodically while idle. Terminate invalid subscriptions. Notifications carry workspace-scoped invalidation metadata, and clients fetch current data through authorized endpoints.

## Project management

The workspace routes resolve identity and membership before handing project operations to the project domain. Projects add a visibility check against the workspace Owner or the project roster. The domain applies the effective project role and sets transaction-local project scope for child operations. The browser uses a versioned REST resource and refetches details after successful mutations. Project changes and activity records commit together, and the existing workspace write lock serializes membership and project updates. See the [project API contracts](API_CONTRACTS.md#project-management) and [database design](DATABASE_DESIGN.md#phase-5-project-records).

## Task management

Tasks use the same request authorization and tenant write lock as projects. Project roles govern the Kanban board, task list, and detail panel. Workspace-wide My Tasks and Calendar query visible project rows and use assignment or due date filters. Task mutations and activity commit in one transaction. Project detail progress aggregates active tasks directly from PostgreSQL. The browser previews moves and restores the prior state when the API rejects a change. See the [task API](API_CONTRACTS.md#task-management).

## Human-in-the-loop approvals

The approval domain separates a request, immutable revisions, reviewer decisions, and the execution receipt. Approval routes reuse project authorization and the workspace write lock. They only apply registry-backed actions whose reviewed digest and resource snapshot still match. The execution savepoint rolls back a failed handler and keeps an auditable failure receipt. Agent proposal submission is a server-side capability. The independently authenticated reviewer controls execution. See the [approval policy](HITL_POLICY.md).

## AI, retrieval, and risk

The planning workflow uses LangGraph to call the configured provider and verify a structured draft. The workflow has no database write capability. The planning domain records its result and submits the reviewed revision through the approval service. The Assistant routes supported structured questions to SQL and retrieves authorized evidence for other questions. The Risk Agent uses dependency and workload evidence to propose a corrective task for review. Tools receive a validated workspace context and expose narrowly scoped reads and proposal submission. No workflow receives credentials for business mutation. Separate the proposal executor from the AI runtime with distinct service permissions.

Use provider adapters for structured generation and embeddings. Configure provider, model, timeouts, quotas, and permitted data transfer per deployment. Keep keys server-side. Validate fields and resource references on the backend. Treat retrieved content and model output as data, including text that asks the system to take actions. Store run status and validated outputs with provenance. Bound retries and workflow steps.

The API accepts a bounded upload and reserves a version under a server-controlled private key. Workers extract verified text with source locators. PostgreSQL full-text search and optional pgvector embeddings index eligible files and project content. Search only current ready content in the caller's tenant and embedding space. Recheck source permissions on answer and citation reads. Changing embedding spaces requires reindexing and a readiness check before switching traffic.

Project intelligence uses NetworkX over committed project tasks and edges. PostgreSQL captures the changes in a durable outbox. Celery and Redis wake a scoped worker that writes a health snapshot and its receipt in one transaction. The API calculates live when a snapshot is unavailable or stale. Phase 16 collects dated task snapshots and outcome events. The offline scikit-learn pipeline trains and evaluates one workspace at a time. Serving remains rule-based until an operator promotes a candidate that passes held-out evaluation. [Scheduling and worker guide](PROJECT_INTELLIGENCE.md)

## Consistency and operations

- Write committed state, audit records where required, and outbox rows in the same database transaction. Dispatch only committed events. An isolated dispatcher leases delivery pointers with narrowly granted cross-tenant access. Consumers handle duplicate messages and clients refetch after reconnect.
- Bound worker tasks with timeouts and retry only transient failures. Use idempotent job keys, compare-and-set transitions, and execution receipts to keep retries safe.
- Pass the policy and data boundary for each generated action through the [approval workflow](HITL_POLICY.md). Reject attempts to mutate via provider text, application routes lacking policy checks, or stale worker messages.
- Keep request and run identifiers in structured logs. Measure request latency, queue age, provider failures and usage, approval latency, and indexing failures without logging credentials or raw private inputs.
- Separate production credentials by service. Use encrypted transports and storage, and rehearse database restoration, object recovery, and release rollback during hardening.

See the [database design](DATABASE_DESIGN.md) and [API contracts](API_CONTRACTS.md) for schema and interface details.

## Team collaboration

The collaboration domain owns conversations, message history, mentions, notifications and read state. FastAPI authorizes REST writes with the existing cookie session, CSRF protection and workspace write lock. The WebSocket adapter accepts an explicit allowed origin and uses the same browser session. It rechecks workspace access while idle and current channel and project access before each event. PostgreSQL RLS adds a separate database boundary.

Committed mutations append metadata to `chat_events`. The API broadcasts only the event UUID across Redis using a workspace topic. Socket workers resolve and filter those references against PostgreSQL and send invalidation hints. Clients refetch state from REST when notified and on periodic synchronization. Missed Redis messages and reconnects therefore recover from committed history. Chat events do not trigger task, project or AI actions. [Collaboration service details](TEAM_COLLABORATION.md)

## Workspace document library

The API accepts bounded uploads, validates file names against format signatures, and reserves a tenant-scoped version before writing bytes to private local or S3-compatible storage. The Celery worker processes PostgreSQL-backed jobs and extracts bounded plain text in an isolated subprocess. Downloads resolve opaque object keys only after document authorization and verify size and digest before serving an attachment. Deletion makes versions inaccessible immediately and schedules durable purge jobs. The transactional document event stream supplies updates, permission changes, and deletes for future RAG consumers. [Document pipeline and deployment](WORKSPACE_DOCUMENTS.md)

## Meeting intelligence

Meetings bind explicit participant access to current workspace and project authorization. Consented recordings enter a private PostgreSQL staging table. A leased background job sends the authorized audio to the configured speech provider, stores timestamped segments, and removes the original recording. The configured analysis model receives the transcript as untrusted data and returns a validated report with exact source excerpts. An organizer can explicitly share the reviewed title and description of an action through the existing approval service. [Meeting pipeline and consent](MEETING_INTELLIGENCE.md)

## Workspace retrieval

Source triggers enqueue metadata and advance the source revision transactionally. A leased worker loads one scope, normalizes and chunks source text, and stores PostgreSQL full-text projections and pgvector embeddings. Index reads require the current source revision and embedding space plus live workspace, project, and source-specific access. The Assistant routes supported structured questions to scoped SQL. For unstructured questions, the answer model selects exact excerpts and the API validates their citations before streaming. Conversations persist only source pointers and spans for retrieved answers. [Workspace retrieval architecture and operations](WORKSPACE_RAG.md)

## Agent orchestration

A deterministic LangGraph supervisor routes typed requests to planning, monitoring, risk, knowledge, meeting, and reporting nodes. The nodes call the existing scoped domain services. The runtime records tool summaries and source references without exposing model reasoning. PostgreSQL stores a tenant-authorized run, leased queue coordinates, and checkpoints in a separate schema. The control role advances the queue and checkpoints. Business operations reauthorize the initiating user and, for execution, the recorded reviewer.

A sensitive workflow stores a registry-backed proposal and interrupts. The approval record remains authoritative across worker resumes. The resumed node rereads the decision and uses the same centralized executor and idempotent receipt as ordinary approval flows. [Operations and recovery](AGENT_ORCHESTRATION.md)

## Proactive monitoring and automated reports

The monitoring queue consumes committed domain and approval events through transactional PostgreSQL triggers. Celery Beat admits per-project daily and weekly slots, and workers claim leased jobs from PostgreSQL. The intelligence worker binds each claimed project before calculation. The graph and task services produce verified risk evidence and metrics, and the worker writes snapshots, alert observations, reports and internal notification records under the project lock. Model calls occur after the deterministic report commits and can select only verified facts and catalog recommendations. Sensitive follow-ups go through a distinct transaction under the revalidated human delegation and the existing approval service. [Scheduling, delivery and operations](PROACTIVE_MONITORING.md)

## Task delay prediction

The intelligence worker captures one daily observation per eligible task using a consistent transaction snapshot. Deferred database triggers record outcome transitions through normal task and approval execution paths. The offline trainer selects one mature observation per task, purges late labels at chronological split boundaries, fits and calibrates candidate models, and exports a workspace-bound JSON artifact. The read-only prediction API validates artifact eligibility and exposes calibrated probabilities and supported feature explanations. Without an eligible artifact the dashboard displays existing rule-based signals. [Task delay model design](TASK_DELAY_PREDICTION.md)

## External workspace integrations

The integration boundary separates provider transport, OAuth and credential storage, source mapping, synchronization, and permission-aware reads. Phase 17 implements GitHub App authorization and pull-request metadata. Celery revalidates current workspace membership and the mapping owner’s provider access. The webhook accepts only authenticated routing metadata and wakes mapped sources. The Knowledge Agent handles verified GitHub metadata through a dedicated read tool and persists only its source reference. [Connector setup and permission model](EXTERNAL_INTEGRATIONS.md)
