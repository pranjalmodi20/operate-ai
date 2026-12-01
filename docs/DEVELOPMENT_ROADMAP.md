# Operate AI development roadmap

Start each phase by inspecting the existing workspace and confirming the requested scope. Include migrations, backend validation, tenant checks, and UI states as each affected capability is introduced. End each phase by running its checks and updating [progress](PROGRESS.md) with the recorded results. Schedule and release decisions depend on the evidence collected at each gate.

| Phase | Deliverables | Completion gate |
| --- | --- | --- |
| 0 · Product and system design | Contributor rules, product requirements, architecture, database design, API contracts, approval policy, roadmap, and progress log. | Verify all eight documents exist and agree on phase scope, tenancy, and approval. |
| 1 · Project foundation | Scaffold Next.js and FastAPI, configure Tailwind CSS and shadcn/ui, add a local PostgreSQL service, establish SQLAlchemy and Alembic, and expose live connectivity checks. | Verify health through the UI and API, migration to pgvector, and outage recovery. |
| 2 · Secure authentication and user management | Deliver accounts, password hashing, email verification and reset, browser sessions, and protected profile settings. | Verify credentials, CSRF, expiry, replay, revocation, rate limits, and receipt of local SMTP messages. |
| 3 · Multi-tenant organization workspaces | Add workspace creation, invitations, membership and role checks, organization settings, member profiles, RLS, and workspace audit foundations. | Verify workspace onboarding, cross-tenant denial, role boundaries, and reused connections under a restricted database role. |
| Planned · Projects and collaboration | Deliver overview, projects, milestones, tasks, assignees, comments, and private uploads with verification. Add Celery, Redis, transactional outbox delivery, and authorized WebSocket updates. | Verify full collaboration journeys, concurrent edits, duplicate jobs, invalid file uploads, and revoked access to files and live updates. |
| Planned · Dependencies and deterministic risks | Build the NetworkX dependency graph, cycle checks, blocker views, and downstream impact. Add explainable rule-based assessments and project risk views. | Verify cross-project edges are denied, concurrent edits preserve acyclicity, blockers reflect committed data, and risk evidence traces to source records. |
| 4 · Approval and AI planning | Implement proposal storage and policy, reviewer UI, decisions, execution receipts, workspace audit history, and execution workers. Add provider adapters for OpenAI and Gemini, LangGraph plan drafting, and typed corrective recommendations based on available risk evidence. Ship approvals and their execution guards before enabling AI-assisted writes. | Verify generated plans from brief to committed project with explicit human approval. Verify denied self-approval, revocation, expiry, stale edits, replay, competing decisions, and atomic rollback. Exercise configured providers through controlled smoke checks before enabling them. |
| 5 · Workspace retrieval and Q&A | Verify and parse eligible files, index current file and project revisions with embeddings and pgvector, and serve workspace-scoped answers with citations. Integrate document evidence into eligible workflows. | Evaluate retrieval relevance and citation accuracy. Verify cross-tenant denial, access revocation, deletion, reindexing, malicious document instructions, and fallback when evidence or providers are unavailable. |
| 6 · Predictive machine learning | Define and collect workspace-scoped labels, build a Scikit-learn baseline, evaluate predictive lift, and expose versioned predictions with evidence and measurement context. | Use time-ordered validation and check leakage, calibration, and data sufficiency. Enable predictions only where evaluation clears documented thresholds. Show deterministic assessments when a learned model is unavailable. |
| 7 · Production hardening and release | Set retention and operational targets. Harden session and upload controls, production secrets, provider policies, observability, backup and recovery, data migration, and release operations. Complete integration, accessibility, and load exercises. | Meet agreed release targets. Rehearse restore and rollback. Review tenant isolation and approval evidence and resolve release-blocking findings. |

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
| Allowed file formats, upload limits, and storage lifecycle | Projects and collaboration file rollout |
| Initial provider and model configuration, permitted provider data transfer, AI quotas, and proposal expiry | Phase 4 AI rollout |
| Embedding model and dimension, retrieval evaluation set, and readiness thresholds | Phase 5 retrieval rollout |
| Predicted outcome, label definition, evaluation window, and minimum useful model quality | Phase 6 model rollout |
| Service objectives, data retention, region, recovery objectives, and release ownership | Phase 7 release review |
