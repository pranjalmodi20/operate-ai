# Operate AI

Operate AI is a multi-tenant workspace for teams. The current application includes workspace and account management, project, milestone, and task management, real-time team messaging, an application shell, and a FastAPI service backed by PostgreSQL.

## Local development

Use Node.js 22.13 or newer in the Node.js 22 series, npm, Python 3.13, and Docker with the Compose plugin.

Start Docker Desktop, then run `bash scripts/dev.sh` from the repository root. The script fills in missing local configuration, starts PostgreSQL, Redis and Mailpit, installs dependencies, applies migrations, and runs the frontend, API, Celery worker and scheduler. Open `http://127.0.0.1:3000`. Stop any existing local API, frontend or Celery processes for this checkout before starting the script. Use Ctrl+C to stop its application processes. The Docker services stay available.

For manual setup, prepare the local environment and start PostgreSQL.

```sh
cp .env.example .env
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env.local
docker compose up -d --wait postgres
```

The example credentials are for local development. If you change the database name, user, password, or port in the root `.env`, update `DATABASE_URL` in `backend/.env` to match. URL-encode special characters in the password. Compose binds PostgreSQL to loopback and preserves data in the named `postgres_data` volume across restarts. PostgreSQL only uses the initialization settings when creating a new data directory.

In one terminal, start the backend from the repository root.

```sh
cd backend
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade "pip>=26.2"
python -m pip install -r requirements-dev.txt
alembic upgrade head
uvicorn app.main:create_app --factory --reload --host 127.0.0.1 --port 8000 --no-access-log
```

In another terminal, start the frontend from the repository root.

```sh
cd frontend
npm ci
npm run dev
```

Open [the landing page](http://127.0.0.1:3000) or check [API and database connectivity](http://127.0.0.1:3000/connectivity). FastAPI also serves [interactive API documentation](http://127.0.0.1:8000/docs).

## Account and email workflow

Open [Sign up](http://127.0.0.1:3000/signup) to create an account and go straight to Workspaces. For later visits, use your email and password at [Sign in](http://127.0.0.1:3000/login). Signup and sign-in require no email or Mailpit. Mailpit captures password reset and workspace invitation messages at [the local inbox](http://127.0.0.1:8025).

To test password resets or invitations, start the optional local inbox with `docker compose up -d mailpit`.

After sign-in, [Workspaces](http://127.0.0.1:3000/workspaces) lists your memberships. Create a workspace to open team onboarding, invite colleagues by email, then continue to the dashboard. Invitees can sign in or sign up from the emailed invitation link and accept there. Accounts with previously verified addresses can also respond from the workspace inbox.

If signup reports that it cannot connect to the account service, open [Connectivity](http://127.0.0.1:3000/connectivity) to check the API and database separately. With the default settings, FastAPI must be listening on `127.0.0.1:8000` and `GET /api/v1/auth/csrf` must respond before the signup request can be submitted.

Use `127.0.0.1` for both development services so the browser sends cookies to both ports. `FRONTEND_ORIGIN` determines the destination of email links. For a native Mailpit installation, run `mailpit --listen 127.0.0.1:8025 --smtp 127.0.0.1:1025` with the same backend defaults.

For a deployed environment, set `APP_ENV=production`, an HTTPS `FRONTEND_ORIGIN`, a stable random `AUTH_SECRET` of at least 32 characters, and a real SMTP sender and provider using `SMTP_SECURITY=starttls` or `tls`. Generate the secret with `openssl rand -hex 32`, keep it server-side, and share it across API replicas. Keep the API and UI on the same origin. Configure trusted proxy addresses so client-IP rate limits operate on the actual client. Honor the message-acceptance semantics and database retention notes in the [authentication API contract](docs/API_CONTRACTS.md#authentication).

## Connectivity checks

| Endpoint | Meaning |
| --- | --- |
| `GET /api/v1/health` | Returns HTTP 200 when FastAPI can serve requests. |
| `GET /api/v1/health/db` | Runs `SELECT 1` through SQLAlchemy. Returns HTTP 200 on success and HTTP 503 if the database check fails. |
| `GET /api/v1/health/background` | Returns HTTP 200 after a recent Beat-scheduled task reaches a worker. Returns HTTP 503 if Redis is unavailable or the heartbeat is missing or expired. |

```sh
curl -fsS http://127.0.0.1:8000/api/v1/health
curl -fsS http://127.0.0.1:8000/api/v1/health/db
curl -fsS http://127.0.0.1:8000/api/v1/health/background
```

Beat publishes a heartbeat task every 15 seconds. Workers record it in Redis for two minutes. Give Beat and the worker time to run the first task after startup. If the heartbeat becomes stale, check that Beat is running, workers consume its queue, and pending jobs can finish. Combine this endpoint with the database check and feature-level job monitoring. Deployments that share one Redis server use a separate Redis database per Operate AI environment.

Before a release, rehearse restoring PostgreSQL into an isolated database with the same pgvector support. Restore the corresponding private document objects, model artifacts and operator-managed integration encryption key for deployments that use them. Confirm the runtime roles can sign in, enforce workspace boundaries, open an authorized document, and resume a queued job before switching traffic. Record elapsed recovery time and restore-point age against the deployment's recovery targets.

Set `NEXT_PUBLIC_API_BASE_URL` to the browser-facing API base before starting Next.js or building for deployment. Use `/` for same-origin requests when a reverse proxy routes `/api/v1` to FastAPI. The backend allows the explicit JSON array in `CORS_ORIGINS` when `APP_ENV=development`. In other environments, use same-origin routing.

Alembic enables the `vector` extension. In production, set `DATABASE_URL` to a non-owner PostgreSQL role without superuser or `BYPASSRLS` privileges. Production API and worker pools reject privileged database logins and owners of row-secured tables. Set `MIGRATION_DATABASE_URL` to the separate migration account. It must have permission to install the extension or run against a database where a privileged operator has already enabled it. [Database design](docs/DATABASE_DESIGN.md)

## Team collaboration

Choose **Messages** in a workspace to open channels, project conversations, and direct messages. Use the notification bell for mentions, direct messages, and replies. PostgreSQL stores history, and Redis distributes live updates between API instances.

Start Redis with `docker compose up -d --wait redis` and apply `alembic upgrade head`. For a same-origin deployment, proxy `/ws/v1` to FastAPI with WebSocket upgrade support as well as `/api/v1`. [Messaging and permissions](docs/TEAM_COLLABORATION.md)

## Workspace documents

Open **Documents** or follow **Project documents** from a project's overview. Apply `alembic upgrade head` and run Redis, Celery Worker, and Celery Beat for text previews and cleanup. Local development uses private disk storage by default. Production uses a private S3-compatible bucket. [Document setup, limits, and permissions](docs/WORKSPACE_DOCUMENTS.md)

## AI meeting intelligence

Open **Meetings** to create a private meeting and upload an authorized transcript or recording. Apply `alembic upgrade head`, enable `MEETING_AI_ENABLED`, and configure the existing Celery services and AI providers. Reviewed task suggestions use the Approval Center. [Meeting setup and recording consent](docs/MEETING_INTELLIGENCE.md)

## Workspace Assistant

Use **AI Assistant** to ask questions in workspace or project context. Apply `alembic upgrade head`, configure Redis and the Celery services, and set `RAG_ENABLED=true` to enable knowledge indexing. Configure an embedding provider for hybrid retrieval and an answer model for verified evidence selection. [Workspace Assistant setup](docs/WORKSPACE_RAG.md)

## Agent Activity

Use **Agent Activity** to start planning, monitoring, risk, knowledge, meeting, and reporting workflows. Apply `alembic upgrade head` and run Redis, Celery Worker, and Celery Beat. Production uses a dedicated control role for its queue and PostgreSQL checkpoints. [Workflow setup and approval behavior](docs/AGENT_ORCHESTRATION.md)

## Projects

Open a workspace and choose **Projects**. Workspace Owners and Managers can create projects. The project dashboard shows its actual milestones, team, and recent activity. Use **Members** to assign Editors or Viewers, **Milestones** to track deliverables, and **Settings** to update the project, transfer ownership, archive, or restore it. Workspace Owners can manage all projects. Other workspace members only see projects they have joined.

Apply `alembic upgrade head` before opening the project routes. Project data is introduced by revision `0005_projects`. [Project API](docs/API_CONTRACTS.md#project-management)

## Tasks

Open a project’s **Tasks** tab to switch between the board and list, create tasks, and manage assignees, prerequisites, subtasks, comments, and attachments. Drag a card between columns or use its status selector. Find assigned work under **My Tasks** and project due dates under **Calendar**. The project overview shows progress from saved task completion values.

Apply `alembic upgrade head` for revision `0006_tasks`. Task attachments are private downloads limited to 5 MiB per file. [Task API](docs/API_CONTRACTS.md#task-management)

## Approvals

Open **Approval Center** from the workspace navigation. Project readers can inspect proposals. An independent workspace Owner or Manager with sufficient project access can review them. Apply migration `0007_approvals` using `alembic upgrade head`. Manual proposals and test fixtures work without an AI provider. [Approval policy](docs/HITL_POLICY.md) · [Approval API](docs/API_CONTRACTS.md#approval-infrastructure)

## AI Project Planner

Choose **Projects → Plan with AI** in a workspace. Configure the provider and model on the backend and apply `alembic upgrade head`. The wizard saves editable drafts and publishes a project only through independent human approval. [Planner setup and tests](docs/AI_PROJECT_PLANNING.md)

## Project intelligence

Open **AI Insights** from a workspace or **Project insights** from a project. Use the graph to inspect prerequisites and simulate a delay. Health reports come from committed tasks, milestones, and team availability. The local background worker requires Redis and Celery. [Scheduling assumptions and worker setup](docs/PROJECT_INTELLIGENCE.md)

## Proactive monitoring and reports

In **AI Insights**, choose a project and open **Monitoring settings**. Enable analysis and scheduled reporting, then configure the in-app alert audience. Daily and weekly summaries appear under **Reports**. Risk alerts and report notifications appear in the **Notification center**. Apply the latest migration and restart Celery Worker and Beat to load the new schedule. [Monitoring setup, permissions, and recovery](docs/PROACTIVE_MONITORING.md)

## Task delay prediction

**AI Insights** shows rule-based deadline risk by default. Daily Celery capture collects private, point-in-time task features for each project. Install the optional training dependencies on a trusted offline host to train and evaluate a per-workspace model. Serving starts only after an eligible artifact is deployed. [History, evaluation, and rollout](docs/TASK_DELAY_PREDICTION.md)

## External integrations

Open **Integrations** in a workspace to map authorized GitHub repositories and review synchronized pull requests, or connect Google Drive, Google Calendar and Slack for private previews. Each connector uses the connecting user's provider access. [Connector setup and operations](docs/EXTERNAL_INTEGRATIONS.md)

## Development checks

From `backend/` with the virtual environment activated, run the backend tests and checks.

```sh
pytest -q
ruff check .
ruff format --check .
python -m pip check
```

Apply `alembic upgrade head` to a database on a disposable PostgreSQL test cluster, then set `TEST_DATABASE_URL` to it and rerun `pytest -q` for database-backed connectivity, authentication, tenant, project, task, and approval tests. The test login creates temporary restricted roles, including named worker fixtures, so use a separate cluster from deployed or browser-test worker roles. Tests use synthetic accounts and intercept the email adapter.

From `frontend/`, run the frontend checks.

```sh
npm run lint
npm run format:check
npm run typecheck
npm run build -- --webpack
```

Run `npm run test:e2e` against a frontend and backend connected to a disposable PostgreSQL database. The tests create synthetic accounts, workspaces, projects, milestones, and tasks. Set `PLAYWRIGHT_BASE_URL` and `PLAYWRIGHT_API_URL` when using alternate ports. Install Chromium with `npx playwright install chromium` or set `PLAYWRIGHT_BROWSER_CHANNEL=chrome` to use an installed Chrome. Set `PLAYWRIGHT_MAILPIT_URL` to the test mailbox, with the test API configured to deliver to its SMTP port, to enable the independent-review and two-user collaboration journeys. This fixture uses an ordinary workspace invitation.

## Production deployment

Use the [deployment runbook](docs/DEPLOYMENT.md) for Docker builds, protected GitHub image releases, staging promotion, migration, monitoring, rollback, and recovery. The reference Compose stack uses an HTTPS edge, separate API, worker, and scheduler services, and private managed PostgreSQL, Redis, and object storage.

## Repository layout

- `frontend/` contains the Next.js App Router UI, shadcn/ui primitives, and typed API client.
- `backend/` contains the FastAPI application, SQLAlchemy persistence, Alembic migrations, and Pytest tests.
- `compose.yaml` configures the local PostgreSQL service.
- [Security and QA audit](docs/SECURITY_AUDIT.md), [architecture](docs/ARCHITECTURE.md), [roadmap](docs/DEVELOPMENT_ROADMAP.md), and [progress log](docs/PROGRESS.md) describe the design and implementation status.
