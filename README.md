# Operate AI

Operate AI is a multi-tenant project delivery workspace. Teams turn a brief into a reviewable plan, coordinate work across dependencies, investigate blockers, and ask questions grounded in their own records. Independent human approval governs sensitive AI-proposed changes.

## Problem

Project teams often split delivery plans, tasks, decisions, and documents across separate tools. When a deadline moves, it is hard to see which commitments are affected and which evidence is current. Operate AI brings those records together and gives teams a way to review proposed changes before they affect delivery.

## Architecture

```mermaid
flowchart LR
    B --> E[Same-origin HTTPS edge]
    E --> UI[Next.js workspace]
    E --> API[FastAPI HTTP and WebSockets]
    API --> D[Domain services and approval policy]
    D --> PG[(PostgreSQL and pgvector)]
    D --> OBJ[(Private document storage)]
    API --> R[(Redis)]
    BEAT[Celery Beat] --> R
    R --> W[Scoped Celery workers]
    W --> D
    W --> G[LangGraph workflows]
    G --> D
    G --> P[Configured model providers]
    API --> P
```

PostgreSQL is authoritative for project records, tenant policies, workflow state, and audit. Redis delivers Celery jobs and real-time chat hints. The codebase is a modular monolith with separate API, worker, and scheduler processes. A reference HTTPS edge forwards REST and WebSocket traffic. In split hosting, Next.js can rewrite REST requests to the separate API. [Architecture](docs/ARCHITECTURE.md) · [Database design](docs/DATABASE_DESIGN.md)

| Layer | Technology |
| --- | --- |
| Browser | Next.js App Router, React, TypeScript, Tailwind CSS, shadcn/ui, React Flow |
| API and persistence | FastAPI, Pydantic, SQLAlchemy, Alembic, PostgreSQL, pgvector |
| Background work | Celery, Redis, transactional outbox, PostgreSQL-backed LangGraph checkpoints |
| AI and analytics | OpenAI and Gemini adapters, LangGraph, NetworkX, scikit-learn for offline training |
| Storage and local email | Private filesystem storage in development, private S3-compatible storage in production, Mailpit locally |
| Verification | Pytest, Playwright, axe, Ruff, ESLint, TypeScript, GitHub Actions |

## Agentic AI and human review

The supervisor routes explicit workflows for planning, monitoring, risk, knowledge, meetings, and reporting. The planner calls a configured model and validates structured milestones, tasks, assignments, dates, and prerequisite references. Risk and progress workflows use deterministic project evidence. The risk workflow can draft a corrective task from that evidence.

A typed proposal stores evidence, the impact, affected resource versions, and an immutable review revision. An eligible workspace Owner or Manager with the required project access can approve, revise, or reject it. The requester cannot approve their own proposal. Revisions require a separate decision. Deferred workflows pause at the approval boundary and the worker resumes them from the recorded decision. Execution revalidates current access, expiry, and reviewed state before applying the registered action once. [Agent orchestration](docs/AGENT_ORCHESTRATION.md) · [Human-in-the-loop policy](docs/HITL_POLICY.md)

## Retrieval and grounded answers

Workers extract and index eligible documents, project records, channel messages, and authorized meeting transcripts. PostgreSQL full-text search and optional pgvector embeddings rank evidence inside the caller's current permissions. The Assistant also answers supported structured questions directly from scoped SQL. It validates exact excerpts before publishing citations, can label model-generated synthesis when multiple sources support it, and reports insufficient evidence when appropriate. Opening a citation or old answer rechecks current source access. [RAG pipeline](docs/WORKSPACE_RAG.md)

## Dependency graph and scheduling

Task dependencies form a directed acyclic graph with finish-to-start edges. NetworkX topological ordering drives a forward pass for earliest starts and finishes. The backward pass computes available schedule slack. Critical paths and blocked tasks are calculated from unfinished work. A delay simulation recomputes affected downstream dates without editing the project. Forecasts use weekdays, recorded estimates and completion, and a documented default effort when an estimate is missing. [Scheduling assumptions](docs/PROJECT_INTELLIGENCE.md)

## Task-delay methodology

The model target is whether a task was unfinished at the deadline recorded at observation time. The offline pipeline builds point-in-time features from one workspace, matures labels after the cutoff, and uses chronological splits for training, selection, calibration, and held-out testing. It compares logistic regression, random forest, and gradient boosting against rule flags using classification and calibration measures. The service shows a probability only if an operator deploys a workspace-qualified model artifact. Rules are the default. The repository does not establish real-world predictive accuracy. [Data, evaluation, and deployment gates](docs/TASK_DELAY_PREDICTION.md)

## Security architecture

- Opaque browser sessions use HttpOnly cookies, Secure cookies in production, CSRF protection for mutations, and rate limits.
- Server-side membership and project roles apply to HTTP, WebSockets, jobs, and retrieval. PostgreSQL row-level security and restricted runtime roles provide a separate data boundary.
- AI tools receive scoped reads and typed proposal capabilities. Approval execution validates the recorded human decision and persists an auditable receipt.
- Document and meeting access is checked before processing or download. Uploads have format and size checks, and logs omit raw private content and credentials.
- Production uses separate runtime and migration identities, protected provider credentials, TLS, and private object storage. [Security review](docs/ENGINEERING_REVIEW.md) · [Deployment runbook](docs/DEPLOYMENT.md)

## Install and run locally

Use Python 3.13, Node.js 22.24.0 or a newer patched Node 22 release, npm, and Docker with Compose. From the repository root:

```sh
bash scripts/dev.sh
```

Open [Operate AI](http://127.0.0.1:3000), [Connectivity](http://127.0.0.1:3000/connectivity), or [Mailpit](http://127.0.0.1:8025). The launcher starts local PostgreSQL, Redis, Mailpit, the backend, the frontend, and the background jobs. Example environment files are for local use. Configure AI, mail, and OAuth on the backend. Keep provider keys out of client environment variables.

For split hosting, set `OPERATE_API_UPSTREAM` to the HTTPS API origin on Vercel, then redeploy. Keep the backend's `FRONTEND_ORIGIN` aligned with the public frontend. For production workers, object storage, and WebSocket routing, follow the [deployment runbook](docs/DEPLOYMENT.md).

## Demonstration

[Follow the Aster Launch demonstration](docs/DEMONSTRATION.md). It uses a clearly labeled fictional workspace, three accounts, a launch and support project, task dependencies, private documents, and two timestamped transcripts. The automated version uses fixture responses for planning, meeting analysis, and grounded answer selection. It exercises the real API, tenant permissions, Celery workers, and revision-bound approvals.

![The demo dependency graph shows the Aster checklist, review, and launch decision](docs/screenshots/aster-dependency-impact.png)

## API documentation

FastAPI serves [interactive OpenAPI documentation](http://127.0.0.1:8000/docs) in development. The [API contract](docs/API_CONTRACTS.md) describes account sessions, workspace and project resources, approvals, jobs, uploads, and integration endpoints.

| Example | Purpose |
| --- | --- |
| `GET /api/v1/health/ready` | Check the expected database revision, pgvector, and Redis. |
| `GET /api/v1/health/background` | Check for a recent scheduler-to-worker heartbeat. |
| `GET /api/v1/auth/csrf` | Issue a CSRF cookie and proof before a browser mutation. |
| `POST /api/v1/workspaces/{workspace_id}/planning/runs` | Generate a scoped project draft. |
| `POST /api/v1/workspaces/{workspace_id}/approvals/{approval_id}/approve` | Record an eligible reviewer's decision for the exact revision digest. |
| `GET /api/v1/workspaces/{workspace_id}/projects/{project_id}/intelligence` | Read the committed graph and risk report. |

## Testing

Install the development Python requirements in the backend virtual environment. Use a disposable migrated PostgreSQL database and Redis for the integration suite.

```sh
cd backend
. .venv/bin/activate
python -m pip install --upgrade 'pip>=26.2'
python -m pip install -r requirements-dev.txt
# Set TEST_DATABASE_URL and TEST_CHAT_REDIS_URL to disposable services.
test -n "$TEST_DATABASE_URL" && test -n "$TEST_CHAT_REDIS_URL"
APP_ENV=test DATABASE_URL="$TEST_DATABASE_URL" alembic upgrade head
pytest -q -ra
ruff check .
ruff format --check .
python -m pip check
```

```sh
cd frontend
npm ci
npm run lint
npm run format:check
npm run typecheck
npm run build -- --webpack
```

Browser tests use the repository fixture runner and a separate migrated database per group. The groups are `intelligence`, `projects`, `library`, `security`, and `demo`. The [browser CI workflow](.github/workflows/ci.yml) provisions the restricted roles and starts local mail and background workers. See the [verified review report](docs/ENGINEERING_REVIEW.md) for checks run and skipped.

## Known limitations and next improvements

- The hosted API readiness route is separate from worker readiness. Deploy and verify Celery workers and Beat before relying on hosted agents, indexing, meeting analysis, scheduled notices, or reports.
- Real AI providers, OAuth integrations, production email, and private object storage require configuration and live staging checks. Real-time chat also requires a WebSocket-capable same-origin edge. REST polling is available when live chat transport is unavailable.
- The backend's required transitive `orjson` dependency has open advisories. Track a compatible patched dependency before a general public release. [Engineering review](docs/ENGINEERING_REVIEW.md#dependency-and-security-review)
- Monitor aggregate provider spend, rehearse recovery and retention policies, verify upload scanning and isolation, and measure capacity with representative workloads before a wider rollout.
- Evaluate citation coverage and real task-delay history before publishing quality results or enabling prediction probabilities. External integration writes and billing are outside the current scope.

[Product requirements](docs/PRODUCT_REQUIREMENTS.md) · [Roadmap and release gates](docs/DEVELOPMENT_ROADMAP.md) · [Progress log](docs/PROGRESS.md)
