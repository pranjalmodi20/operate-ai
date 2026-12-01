# Operate AI

Operate AI is a planned multi-tenant workspace for project delivery, collaboration, and AI-assisted decisions. The current application includes account management, a connectivity page, and a FastAPI service backed by PostgreSQL.

## Local development

Use Node.js 22.13 or newer in the Node.js 22 series, npm, Python 3.13, and Docker with the Compose plugin.

From the repository root, prepare the local environment and start PostgreSQL.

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

Open [the connectivity page](http://127.0.0.1:3000). Select **Refresh status** to rerun both checks. FastAPI also serves [interactive API documentation](http://127.0.0.1:8000/docs).

## Account and email workflow

Open [Sign up](http://127.0.0.1:3000/signup) to create an account and go straight to Workspaces. For later visits, use your email and password at [Sign in](http://127.0.0.1:3000/login). Signup and sign-in require no email or Mailpit. Mailpit captures password reset and workspace invitation messages at [the local inbox](http://127.0.0.1:8025).

To test password resets or invitations, start the optional local inbox with `docker compose up -d mailpit`.

After sign-in, [Workspaces](http://127.0.0.1:3000/workspaces) lists your memberships. Create a workspace to open team onboarding, invite colleagues by email, then continue to the dashboard. Invitees can sign in or sign up from the emailed invitation link and accept there. Accounts with previously verified addresses can also respond from the workspace inbox.

If signup reports that it cannot connect to the account service, open [Connectivity](http://127.0.0.1:3000) to check the API and database separately. With the default settings, FastAPI must be listening on `127.0.0.1:8000` and `GET /api/v1/auth/csrf` must respond before the signup request can be submitted.

Use `127.0.0.1` for both development services so the browser sends cookies to both ports. `FRONTEND_ORIGIN` determines the destination of email links. For a native Mailpit installation, run `mailpit --listen 127.0.0.1:8025 --smtp 127.0.0.1:1025` with the same backend defaults.

For a deployed environment, set `APP_ENV=production`, an HTTPS `FRONTEND_ORIGIN`, a stable random `AUTH_SECRET` of at least 32 characters, and a real SMTP sender and provider using `SMTP_SECURITY=starttls` or `tls`. Generate the secret with `openssl rand -hex 32`, keep it server-side, and share it across API replicas. Keep the API and UI on the same origin. Configure trusted proxy addresses so client-IP rate limits operate on the actual client. Honor the message-acceptance semantics and database retention notes in the [authentication API contract](docs/API_CONTRACTS.md#authentication).

## Connectivity checks

| Endpoint | Meaning |
| --- | --- |
| `GET /api/v1/health` | Returns HTTP 200 when FastAPI can serve requests. |
| `GET /api/v1/health/db` | Runs `SELECT 1` through SQLAlchemy. Returns HTTP 200 on success and HTTP 503 if the database check fails. |

```sh
curl -fsS http://127.0.0.1:8000/api/v1/health
curl -fsS http://127.0.0.1:8000/api/v1/health/db
```

Set `NEXT_PUBLIC_API_BASE_URL` to the browser-facing API base before starting Next.js or building for deployment. Use `/` for same-origin requests when a reverse proxy routes `/api/v1` to FastAPI. The backend allows the explicit JSON array in `CORS_ORIGINS` when `APP_ENV=development`. In other environments, use same-origin routing.

Alembic enables the `vector` extension. In production, set `DATABASE_URL` to a non-owner PostgreSQL role without superuser or `BYPASSRLS` privileges. Set `MIGRATION_DATABASE_URL` to the separate migration account. It must have permission to install the extension or run against a database where a privileged operator has already enabled it. [Database design](docs/DATABASE_DESIGN.md)

## Development checks

From `backend/` with the virtual environment activated, run the backend tests and checks.

```sh
pytest -q
ruff check .
ruff format --check .
python -m pip check
```

Apply `alembic upgrade head` to a disposable PostgreSQL test database, then set `TEST_DATABASE_URL` to it and rerun `pytest -q` for database-backed connectivity, authentication, and tenant tests. The test connection must be able to create and grant a temporary restricted PostgreSQL role for row-level security checks. Tests use synthetic accounts and intercept the email adapter.

From `frontend/`, run the frontend checks.

```sh
npm run lint
npm run format:check
npm run typecheck
npm run build
```

## Repository layout

- `frontend/` contains the Next.js App Router UI, shadcn/ui primitives, and typed API client.
- `backend/` contains the FastAPI application, SQLAlchemy persistence, Alembic migrations, and Pytest tests.
- `compose.yaml` configures the local PostgreSQL service.
- [Architecture](docs/ARCHITECTURE.md), [roadmap](docs/DEVELOPMENT_ROADMAP.md), and [progress log](docs/PROGRESS.md) describe the design and implementation status.
