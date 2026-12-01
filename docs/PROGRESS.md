# Operate AI progress

## Phase 0 · Project documentation

**Date** 2026-12-01

**Status** Complete

### Implemented features and deliverables

- Established repository contributor guidance in [AGENTS.md](../AGENTS.md).
- Documented the product vision, roles, user journeys, and acceptance criteria in [product requirements](PRODUCT_REQUIREMENTS.md).
- Specified the modular monolith, tenant boundaries, and persistence design in [architecture](ARCHITECTURE.md) and [database design](DATABASE_DESIGN.md).
- Defined planned HTTP and WebSocket interfaces and human approval rules in [API contracts](API_CONTRACTS.md) and [HITL policy](HITL_POLICY.md).
- Established phased delivery and verification gates in the [development roadmap](DEVELOPMENT_ROADMAP.md).

### Test and verification results

- Python documentation checks passed for all eight requested files, 28 relative links, 12 Markdown tables, and the API error JSON example. Checks also confirmed the Phase 0–7 sequence, requested architecture stack, and approval states.
- Application tests, lint, type checks, and migrations are inapplicable in Phase 0. The workspace has no application source or tool configuration.

### Known issues and open decisions

- Delivery, provider, retention, model readiness, and service settings remain open as scheduled in the [roadmap](DEVELOPMENT_ROADMAP.md).

### Remaining work

- Phase 1 starts after the user requests implementation. Phases 1 through 7 are planned.

## Phase 1 · Project foundation

**Date** 2026-12-01

**Status** Complete for the requested foundation scope

### Implemented features

- Created separate Next.js and FastAPI applications. The frontend uses App Router, TypeScript, Tailwind CSS, shadcn/ui primitives, ESLint, Prettier, and a reusable HTTP client.
- Added Pydantic settings, SQLAlchemy engine lifecycle management, Alembic, structured request logs, standardized API errors, and development CORS.
- Added independent API and PostgreSQL health checks and a browser page that displays their live results.
- Added the pinned PostgreSQL 17 and pgvector Compose service, a persistent database volume, environment templates, dependency pins, and [startup commands](../README.md).
- Added Alembic revision `0001_enable_pgvector` to enable the extension in the application database.

### Test and verification results

- `pytest -q` passed all 9 tests with `TEST_DATABASE_URL` set to the temporary PostgreSQL 17 instance.
- `ruff check .`, `ruff format --check .`, and `python -m pip check` passed.
- `alembic upgrade head`, `alembic current`, and `alembic check` passed. A SQL query confirmed pgvector 0.8.7 and the vector type after a database restart.
- `npm ci`, `npm run lint`, `npm run format:check`, `npm run typecheck`, and `npm run build` passed.
- A Playwright smoke check against the production Next.js build confirmed live API and database connectivity, a database outage and recovery, API outage reporting, keyboard refresh, and a mobile-width layout.
- `docker compose --env-file .env.example config --quiet` passed using the standalone Compose CLI. Container startup could not be exercised because the host has no Docker daemon. Live checks used a temporary native PostgreSQL 17 cluster with pgvector.

### Known issues and remaining work

- Compose container startup and named-volume behavior still need a Docker-backed smoke check.
- Authentication, accounts, workspace membership, tenant enforcement, and audit foundations from the original roadmap remain deferred under the requested Phase 1 scope. Project management and AI functionality remain planned for later implementation.

## Phase 2 · Secure authentication and user management

**Date** 2026-12-01

**Status** Complete for the requested account scope

### Implemented features

- Added Alembic revision `0002_identity` for UUID users, sessions, refresh-token history, email challenges, and rate-limit buckets.
- Implemented registration, verified-email sign-in, current-user lookup, logout, profile name updates, password changes, and email-based recovery.
- Added Argon2id hashing, short-lived access tokens, rotating refresh tokens with replay revocation, HttpOnly cookies, signed CSRF proof, and PostgreSQL-backed throttling. Production requires HTTPS, a stable auth secret, and encrypted SMTP.
- Added signup, sign-in, email confirmation, password recovery, and protected account settings pages. The frontend restores expired access using the refresh cookie and keeps authentication tokens out of browser storage.
- Added local Mailpit configuration and documented SMTP setup and request semantics in the [README](../README.md) and [API contracts](API_CONTRACTS.md#authentication).

### Test and verification results

- `alembic upgrade head` and `alembic check` passed on an existing Phase 1 PostgreSQL database and a fresh database.
- `pytest -q` passed all 17 tests with the disposable PostgreSQL database. Coverage includes duplicate email, invalid credentials, unauthorized access, CSRF, access and refresh expiry, refresh replay, logout, password changes, reset expiry and reuse, and rate limiting.
- Ruff lint and formatting checks, `python -m pip check`, frontend lint and formatting checks, TypeScript checks, and the Next.js production build passed.
- Local SMTP verification confirmed that Mailpit received real verification and reset messages. Both tokens were redeemed through the API.
- A headless Chrome smoke test confirmed signup, both email flows, protected navigation, expired-access recovery, refresh rotation, profile updates, logout, password changes, and mobile layout.
- Compose configuration passed validation. A native PostgreSQL instance and native Mailpit provided live services because the host has no Docker daemon.

### Known issues and remaining work

- Container startup and volume persistence still need a Docker-backed check.
- Email dispatch uses in-process background work. Production SMTP delivery, durable delivery retries, and scheduled pruning of expired authentication records remain operational work.
- Organization and workspace management, membership, tenant enforcement, project management, and AI remain planned.

## Phase 3 · Multi-tenant organization workspaces

**Date** 2026-12-01

**Status** Complete for the requested workspace scope

### Implemented features

- Added Alembic revision `0003_organizations` with organizations, memberships, invitations, workspace settings, member skills, weekly availability, and audit records.
- Added Owner, Manager, and Member permissions. Workspace requests resolve current membership before querying tenant records. PostgreSQL row-level policies use transaction-local scope, and compound foreign keys keep profile records tied to the correct membership.
- Added secure, expiring invitations with verified-recipient checks, accept and decline actions, an inbox, and SMTP delivery. Removal or demotion revokes the account’s pending invitations in that workspace.
- Added create-or-join onboarding, team invitations, workspace switching, member search and management, dashboard, navigation, and settings.

### Test and verification results

- `alembic upgrade head`, `alembic current`, and `alembic check` passed against a Phase 2 database, a fresh database, and the running local development database.
- `pytest -q` passed all 20 tests on PostgreSQL. Two independently owned organizations exercised direct IDs, nested resources, scoped search, organization switching, member permissions, invitation replay and expiry, and removal. Tests used a restricted runtime role to verify row-level isolation, compound foreign keys, and scope reset across transactions.
- Ruff, frontend ESLint, formatting, TypeScript checks, and the Next.js production build passed.
- A headless browser smoke test passed for signup, verification and invitations through a real local Mailpit inbox, workspace creation and joining, member profile edits, promotion, settings changes, switching, mobile layout, and denial of a cross-workspace dashboard.
- The running local API reports PostgreSQL healthy and denies workspace discovery to anonymous requests. Native PostgreSQL and Mailpit were used for live verification.

### Known issues and remaining work

- Ownership transfer is outside this phase. The existing Owner cannot be removed or demoted.
- Production deployments need separate migration and non-bypass runtime database roles. The local bootstrap database account remains privileged.
- Project management, collaboration, and AI remain planned.

## Authentication follow-up · Direct signup and sign-in

**Date** 2026-12-01

Signup now creates a browser session without sending email. Existing accounts can sign in with a password regardless of their previous email verification status. Password reset and workspace invitations continue to use email. Migration `0004_secure_invitation_bootstrap` requires an exact emailed token for invitation access by accounts without a prior verification timestamp.

All 21 PostgreSQL-backed tests passed. Ruff passed, along with frontend lint, formatting, type checks, and the production build. Headless Chrome confirmed signup and password sign-in with SMTP stopped, then confirmed a signed-out invitee could create an account and accept a real workspace invitation. The migration was applied to the running local database.

## Phase update format

Add a dated entry after each phase. Record the phase status, implemented features and any migrations, test and verification commands with actual outcomes, known issues, and remaining work. Include skipped checks and reasons. Preserve prior entries so the log reflects the project's history.
