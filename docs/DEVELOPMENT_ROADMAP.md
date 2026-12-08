# Operate AI development roadmap

Start each phase by inspecting the existing workspace and confirming the requested scope. Include migrations, backend validation, tenant checks, and UI states as each affected capability is introduced. End each phase by running its checks and updating [progress](PROGRESS.md) with the recorded results. Schedule and release decisions depend on the evidence collected at each gate.

| Phase | Deliverables | Completion gate |
| --- | --- | --- |
| 0 · Product and system design | Contributor rules, product requirements, architecture, database design, API contracts, approval policy, roadmap, and progress log. | Verify all eight documents exist and agree on phase scope, tenancy, and approval. |
| 1 · Project foundation | Scaffold Next.js and FastAPI, configure Tailwind CSS and shadcn/ui, add a local PostgreSQL service, establish SQLAlchemy and Alembic, and expose live connectivity checks. | Verify health through the UI and API, migration to pgvector, and outage recovery. |
| 2 · Secure authentication and user management | Deliver accounts, password hashing, email verification and reset, browser sessions, and protected profile settings. | Verify credentials, CSRF, expiry, replay, revocation, rate limits, and receipt of local SMTP messages. |
| 3 · Multi-tenant organization workspaces | Add workspace creation, invitations, membership and role checks, organization settings, member profiles, RLS, and workspace audit foundations. | Verify workspace onboarding, cross-tenant denial, role boundaries, and reused connections under a restricted database role. |
| 4 · Design system and application shell | Add the public landing page, shared UI components, responsive workspace navigation, dashboard, search, and notification UI. | Verify keyboard access, mobile and tablet layouts, workspace switching, and real data and error states with Playwright. |
| 5 · Core project management | Deliver tenant-scoped projects, ownership and project roles, project lists and detail dashboards, milestones, and activity history. | Verify independent organizations, direct and nested resource isolation, role changes and revocation, lifecycle mutations, and live Playwright journeys. |
| 6 · Advanced task management | Deliver task CRUD, assignees, subtasks, comments, private task attachments, prerequisites and activity history. Add Kanban, list, My Tasks, Calendar, and actual task progress. | Verify authorization, stale edits, status and assignment history, invalid dependency graphs, private attachments, and optimistic rollback. |
| 7 · Human-in-the-loop approvals | Deliver immutable review revisions, policy registry, Approval Center, execution receipts, and audit history. | Verify independent review, scope and role checks, expiry, revision binding, duplicate execution, stale resources, and transactional rollback. |
| 8 · AI project planning | Add OpenAI and Gemini adapters, LangGraph draft generation, validation, plan editing, and transactional publication through approvals. | Verify clarification, invalid provider output, dependencies, workload, and independent human review with synthetic data. Exercise configured providers before enabling them. |
| 9 · Event-driven project intelligence | Deliver dependency scheduling, critical paths and slack, delay simulation, deterministic risk evidence, and the React Flow dashboard. Project updates drive a transactional outbox and Celery projection. | Verify disconnected graphs, invalid edges, delay propagation, scoped workers, retries, and duplicate delivery. |
| 10 · Real-time team collaboration | Deliver workspace and project channels, direct messages, history, threaded replies, mentions, reactions, read receipts and in-app notifications. Persist message events and route scoped WebSocket hints across API processes using Redis. | Verify tenant and channel boundaries, live delivery and reconnect, persisted history, notification and receipt behavior, and mobile messaging. |
| 11 · Workspace document management | Deliver private PDF, DOCX, TXT and Markdown storage, collection search, versions, restricted access, previews, and background extraction. | Verify size and format validation, version history, tenant and project permissions, processing failure, recovery and deletion. |
| 12 · AI meeting intelligence | Deliver consented transcript and audio uploads, background transcription and structured analysis, private meeting review, and approved task creation. | Verify consent, tenant and participant boundaries, provider failures, evidence validation, and idempotent approval execution. |
| 13 · Workspace retrieval and Q&A | Verify and parse eligible files, index current file and project revisions with embeddings and pgvector, and serve workspace-scoped answers with citations. Integrate document evidence into eligible workflows. | Evaluate retrieval relevance and citation accuracy. Verify cross-tenant denial, access revocation, deletion, reindexing, malicious document instructions, and fallback when evidence or providers are unavailable. |
| 14 · Agentic AI orchestration | Add the deterministic supervisor, six scoped workflows, Agent Activity, persistent checkpoints, and approval-driven execution. | Verify routing, tenant tools, interrupted runs, durable resumption, modified approvals, rejection and duplicate execution. |
| 15 · Proactive monitoring and reporting | Add event and scheduled analysis, evidence-backed risk alerts, health history, daily and weekly project reports, and an in-app notification center. | Verify scheduling, event admission, deduplication, permission changes, retries, provider usage, and independent approval. |
| 16 · Task delay prediction | Collect point-in-time task history, train and calibrate workspace-scoped models, and expose versioned delay estimates with rule-based fallback. | Verify cutoff and leakage safety, chronological evaluation, tenant boundaries, model loading and fallback. Real-data promotion requires the documented held-out gates. |
| 17 · External workspace integrations | Deliver the integration boundary and GitHub repositories and pull requests first. Stage Google Drive, Google Calendar and Slack as subsequent connectors. | Verify OAuth, encrypted credentials, webhook authentication, tenant and provider access, synchronization, and the approval boundary for future writes. |
| 18 · Security and QA audit | Review tenant isolation, upload authorization, approval enforcement, accessibility, and sensitive configurations. Fix verified issues and document release gates. | Run Pytest, browser security regressions, lint, production build, migration checks, and dependency review. |
| 19 · Production deployment and observability | Package the application, workers, and scheduler. Add protected image delivery, readiness checks, operational telemetry, and staging, migration, and recovery procedures. | Verify isolated release and restart paths. Rehearse restore and rollback and validate managed infrastructure, live providers, and operational alerts before public rollout. |

## Verification by surface

- **Backend** runs Pytest unit and integration suites, using PostgreSQL for RLS, relational constraints, graph concurrency, migrations, and approval execution. Cover successful, denied, and retry paths.
- **Frontend** runs ESLint, TypeScript type checks, and Playwright journeys. Verify keyboard interaction, responsive layouts, and loading, empty, success, and error states.
- **AI** uses isolated provider fixtures for deterministic policy and workflow tests. Evaluate supported providers explicitly in controlled environments. Track prompt injection resistance, malformed output handling, evidence coverage, and data exposure.
- **Operations** exercise Docker Compose startup, worker retry and recovery, job and socket authorization, and migration and rollback procedures as those surfaces become available.

Pin tool versions and publish executable check commands during Phase 1. Record dated, actual results in [progress](PROGRESS.md).

## Decisions to close before production use

| Decision | Resolve by |
| --- | --- |
| Supported runtime versions and deployment topology | Phase 1 baseline and deployment planning |
| Account verification delivery | Phase 2 authentication |
| Allowed file formats, upload limits, and storage lifecycle | Document storage rollout |
| Initial provider and model configuration, permitted provider data transfer, AI quotas, and proposal expiry | AI planning rollout |
| Embedding model and dimension, retrieval evaluation set, and readiness thresholds | Retrieval rollout |
| Predicted outcome, label definition, evaluation window, and minimum useful model quality | Predictive model rollout |
| Service objectives, data retention, region, recovery objectives, and release ownership | Production release review |
