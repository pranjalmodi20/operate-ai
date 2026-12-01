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

PostgreSQL is authoritative for product state, runs, audit records, and outbox notifications. Redis carries Celery messages and real-time signals. Docker Compose is the local entry point for the frontend, API, worker, scheduler, PostgreSQL with pgvector, Redis, and an S3-compatible service. Pin compatible runtime and dependency versions during Phase 1.

## Planned source layout

| Area | Responsibility |
| --- | --- |
| `frontend/` | Workspace navigation, forms, project views, AI interactions, review queue, and WebSocket client. |
| `backend/app/api/` | Request validation, authentication, workspace authorization, HTTP error mapping, and WebSocket adapters. |
| `backend/app/domain/` | Identity, workspace, projects, collaboration, files, approval, audit, and risk services. Domain services enforce business invariants across entry points. |
| `backend/app/persistence/` and `backend/alembic/` | SQLAlchemy mappings, repositories, transactions, tenant context, and Alembic migrations. |
| `backend/app/ai/` | LangGraph workflows, typed tools and proposals, retrieval, provider adapters, and structured output validation. |
| `backend/app/workers/` | Celery entry points, indexing, run processing, risk calculation, proposal execution, and outbox dispatch. |
| `backend/tests/` and `frontend/e2e/` | Pytest unit and integration coverage and Playwright user journeys. |

## Tenant and identity boundaries

- Represent authentication with an opaque server-side session delivered in a Secure, HttpOnly, SameSite cookie in production. Rotate sessions at login and privilege transitions, and expire or revoke them on logout. Require CSRF protection for state-changing browser requests.
- Resolve workspace membership and effective role on each protected request. Validate path tenancy, resource ownership, and operation permissions before accessing content. Apply deny-by-default policies for identities without active membership.
- Set transaction-local tenant context before tenant queries. Enforce PostgreSQL row-level security on tenant tables and tenant-qualified foreign keys. Use runtime database roles without ownership or bypass rights. Queued work carries workspace and job identifiers, reloads scoped records, and validates current authorization before acting.
- Enforce workspace-scoped visibility in retrieval and object access. Authorize signed downloads before issuing short-lived URLs. Revoke future authorization immediately on deletion or membership loss. An already issued URL can remain usable until it expires or its object is removed.
- Validate WebSocket origin and session at connection, on delivery, and periodically while idle. Terminate invalid subscriptions. Notifications carry workspace-scoped invalidation metadata, and clients fetch current data through authorized endpoints.

## AI, retrieval, and risk

LangGraph workflows handle intent routing, retrieval, plan drafting, risk explanation, and recommendation generation. Tools receive a validated workspace context and expose narrowly scoped reads and proposal submission. No workflow receives credentials for business mutation. Separate the proposal executor from the AI runtime with distinct service permissions.

Use provider adapters for structured generation and embeddings. Configure provider, model, timeouts, quotas, and permitted data transfer per deployment. Keep keys server-side. Validate fields and resource references on the backend. Treat retrieved content and model output as data, including text that asks the system to take actions. Store run status and validated outputs with provenance. Bound retries and workflow steps.

Upload to a staging key, capture an immutable snapshot under a server-controlled key, and verify that snapshot before making it available. Parse verified files in bounded workers and chunk them with source locators. Index chunks and selected project content using pgvector. Search only current ready content in the caller's tenant and embedding space. Recheck source permissions on answer and citation reads. Changing embedding spaces requires reindexing and a readiness check before switching traffic.

Construct a project DAG with NetworkX from committed dependency edges. Compute blockers and downstream impact from the graph. Persist deterministic signals as risk assessments. Add Scikit-learn predictions after representative labeled data, time-based validation, and sufficient quality are demonstrated. Initially keep training and prediction scoped to each workspace.

## Consistency and operations

- Write committed state, audit records where required, and outbox rows in the same database transaction. Dispatch only committed events. An isolated dispatcher leases delivery pointers with narrowly granted cross-tenant access. Consumers handle duplicate messages and clients refetch after reconnect.
- Bound worker tasks with timeouts and retry only transient failures. Use idempotent job keys, compare-and-set transitions, and execution receipts to keep retries safe.
- Pass the policy and data boundary for each generated action through the [approval workflow](HITL_POLICY.md). Reject attempts to mutate via provider text, application routes lacking policy checks, or stale worker messages.
- Keep request and run identifiers in structured logs. Measure request latency, queue age, provider failures and usage, approval latency, and indexing failures without logging credentials or raw private inputs.
- Separate production credentials by service. Use encrypted transports and storage, and rehearse database restoration, object recovery, and release rollback during hardening.

See the [database design](DATABASE_DESIGN.md) and [API contracts](API_CONTRACTS.md) for schema and interface details.
