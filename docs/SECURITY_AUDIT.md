# Operate AI security and QA audit

**Date** 2026-12-08

**Scope** The application through Phase 17, starting at commit `debea9c`

**Release assessment** Production readiness remains open. This audit used local infrastructure and synthetic workspaces. Production configuration, live integrations, and load and recovery targets still require validation.

## Findings and fixes

| ID | Severity | Verified finding | Remediation |
| --- | --- | --- | --- |
| SEC-01 | High | JSON request bodies could be buffered before schema validation without an application-wide size ceiling. | Added an ASGI limit that checks declared size and counts received bytes before JSON parsing or stream buffering. General requests have a 1 MiB cap. Existing document and meeting uploads retain 10 MiB, task attachments retain 5 MiB, and GitHub webhooks retain 2 MiB. |
| SEC-02 | High | Runtime DB URLs were configuration-only boundaries. A production login with privileged PostgreSQL rights could bypass row-level policies. | Production API and Celery connections reject superuser, BYPASSRLS, CREATEROLE, and ownership or membership in the owning role of an RLS-protected `public` table. A real restricted login passed, while privileged and table-owner logins were rejected. |
| SEC-03 | Medium | Document and meeting uploads started buffering after workspace admission but before checking the specific document or meeting permission. | Added authorization dependencies before buffering. The mutation still checks its write scope. Tests verify forbidden document requests never enter the body reader. |
| SEC-04 | Medium | Valid meeting intake could queue provider work without an actor or organization admission quota. | Added transactional admission through existing rate buckets using the shared hourly AI settings. A rejected request leaves the meeting without a queued source. Independent organizations retain independent quotas. |
| SEC-05 | Medium | Workspace pages lacked anti-framing headers, and the API lacked a site-wide referrer policy. | Added anti-framing, MIME-sniffing, and referrer headers. Frontend CSP restricts framing, base URLs, and embedded objects. The API retains its existing response caching policy and sets `no-referrer` on OAuth redirects. |
| SEC-06 | Medium | Replacing a RAG source used the full source key, while the chunk table only had workspace/project and text-search indexes. | Migration `0018_rag_source_index` adds a composite index on organization, source type, and source ID for worker replacement and foreign-key deletion. |
| SEC-07 | Low | JSON strings with embedded null bytes could reach PostgreSQL and return a sanitized server error. | The shared request schema rejects null characters in strings and object keys, including nested values, as invalid input. Responses omit the rejected value. |
| QA-01 | Medium | The workspace switcher, search, and account controls had accessible names that omitted visible text or initials. | Matched accessible names to their visible labels and preserved keyboard navigation and the search shortcut. |
| SUP-01 | Medium | The local Python bootstrap tool, pip 25.2, matched published security advisories. | Updated the local development environment to the patched release. The development setup now upgrades the bootstrap tool before dependency installation. |

PostgreSQL role checks supplement the application’s tenant filters and existing row policies. Production service accounts still require explicit grants, and the migration account remains separate. [PostgreSQL row security](https://www.postgresql.org/docs/17/ddl-rowsecurity.html)

## Coverage by module

| Application area | Audit evidence |
| --- | --- |
| Foundation, API client, and application shell | Checked the health and error envelopes, browser origin policy, caching headers, navigation routes, keyboard interaction, and mobile rendering. Added regressions for oversize request bodies, privacy headers, and route availability. |
| Authentication and account settings | Traced cookie issuance, CSRF proofs, sign-in throttles, session expiry and rotation, refresh replay, logout, password reset, and profile updates. Existing tests cover secure cookie prefixes and token revocation. |
| Organizations, roles, invitations, and project membership | Exercised independent organizations with restricted PostgreSQL test roles. Coverage includes direct IDs, search, nested records, active project membership, ownership transfer, invitations, and immediate removal. The browser test uses independent accounts and cookie contexts. |
| Projects, tasks, milestones, and attachments | Reviewed scoped reads and writes, versions and dependency checks, private downloads, upload limits, and optimistic rollback. Tests cover project archive and restore, task updates, nested resources, invalid dependencies, and permission changes. |
| Approval Center and action execution | Reviewed action validation, requester and reviewer distinction, current roles, exact revision digest, expiry, stale state, and execution receipts. Tests cover unauthorized approval, replay and concurrency, modified actions, and partial-write rollback. |
| Planner and agent orchestration | Traced explicit workflow routing, typed tools, checkpoint ownership, approval interrupts, resumption using the persisted reviewer decision, and usage bounds. Tests cover owner and cross-tenant restrictions, restart recovery, approval rejection and modification, and idempotent execution. |
| Dependency intelligence, proactive monitoring, and reports | Checked dependency and event scope, queue claim and retry rules, notification audiences, report periods, alert cooldowns, and spending estimates. Tests cover failed jobs, duplicate deliveries, no telemetry payload leaks, and approved follow-ups. |
| Messaging, WebSockets, and notification delivery | Traced origin checks, session and workspace validation, channel permissions, Redis event pointers, and scope checks on each dispatch. The new test verifies that a connected socket closes when membership is removed. |
| Documents and meetings | Checked project, document grant, and meeting participant scopes, file signatures and size bounds, download integrity, private object operations, and extraction subprocess limits. Regression coverage includes invalid uploads, recording consent, retries, deletion, and duplicate action proposals. |
| Workspace RAG and Assistant | Traced permission filtering before retrieval, source versions and revocation, verified citations, and current-access checks when reopening history. Existing tests cover two organizations, documents, messages, transcripts, project and task sources, and prompt-injection text. |
| Task delay prediction | Checked snapshot scope and cutoff, chronological splits, model validation and loading, and fallback to deterministic rules. Prediction reads expose no task mutation capability. Synthetic evaluation remains separate from real-world performance. |
| GitHub integrations | Reviewed OAuth state and PKCE binding, encrypted token rotation, signed webhook deduplication, mapped tenant and provider permissions, retry and cache cleanup, and revalidation on agent reads. Mocked tests cover provider denial and revoked access. |

### Human-in-the-Loop boundary

The reviewed agent, planner, meeting, RAG, monitoring, prediction, and GitHub paths expose typed reads or proposals. Sensitive mutations use registered handlers after an independent reviewer’s persisted decision matches the live revision and resource state. The LangGraph resume path rereads the approval and reviewer's authority. Tests cover unauthorized self-approval, changed or expired evidence, rejection, replay, checkpoint recovery, and transaction rollback. Within these reviewed paths and tested cases, no agent approval bypass was found.

### Database performance

Reviewed tenant predicates, joins and foreign-key lookup indexes around RAG, memberships, inboxes, approval receipts, and background queues. In one PostgreSQL 17 run, the RAG source-key query over 80,000 synthetic chunks split across two organizations changed from scanning 40,000 rows for one tenant and removing 39,996 by filter to an index scan on all three source keys returning the four matching rows. Execution took 8.309 ms and 0.025 ms respectively in that run. `EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)` measured the source-key lookup on a temporary table. Revision `0018` uses a standard index build that blocks writes to `rag_chunks` during creation. Hybrid retrieval, index creation time, and simultaneous worker workloads still need representative deployment measurements.

## Verification record

- `pytest -q -ra --tb=short` passed 94 tests with disposable PostgreSQL and Redis. The optional paid planner-provider check was skipped. Ruff lint and format checks and `pip check` passed.
- All 22 Playwright scenarios passed in four isolated database groups against a Webpack production build. The browser ran against local FastAPI, PostgreSQL, Redis, Celery Worker and Beat, and Mailpit for email fixtures. The new tests verified 16 workspace navigation destinations, six selected views with axe and WCAG 2.0/2.1 A/AA rules, and tenant isolation in separate browser sessions. ESLint, Prettier, and TypeScript checks passed.
- The default Turbopack build failed when its CSS worker was denied permission to bind a local port. `npm run build -- --webpack` succeeded.
- Alembic upgrade to `0018`, downgrade to `0017_integrations`, re-upgrade, and `alembic check` passed on disposable PostgreSQL. Migration verification was confined to the audit database. The existing local API and database health endpoints both returned `ok`.
- `npm audit` and `pip-audit` reported zero known advisories after the pip update. The Python scans covered 23 directly pinned runtime dependencies and 93 installed packages. A pattern-based repository history scan inspected 411 reachable blobs and found no matches for the tested common token and private-key formats. Ignored local environment files were excluded from inspection.
- Live AI provider, S3 and GitHub checks require deployment credentials. Mocked provider coverage and local role tests verify the application paths exercised in this environment.

## Remaining risks and release gates

| Priority | Remaining verification or control |
| --- | --- |
| High before public deployment | Verify the production TLS and same-origin proxy, body and connection timeouts, Redis authentication and network exposure, DB grants, private storage policy, backup restoration, and operational isolation of workers. |
| High before paid production use | Enforce provider-side spending ceilings and alerting. Per-feature rates, token and time bounds, and usage estimates exist. A hard aggregate dollar ceiling across AI providers, embeddings, and transcription is outside the present application controls. |
| Medium | Run malware scanning and evaluate OS and network isolation for document parsers. Format checks and bounded extraction address invalid files and resource use. Uploaded content still needs the deployment’s file-handling controls. |
| Medium | Establish retention and deletion policies for expired authentication data, queue and audit history, RAG material, cached integration data, and task snapshot history. Verify backups and erasure behavior with representative data. |
| Medium | Verify real SMTP, object storage, GitHub consent and webhooks, and AI providers in a staging environment. The incremental Google Drive, Google Calendar and Slack connectors remain upcoming. |
| Medium | Validate account recovery and enrollment policy for the intended deployment. Immediate signup allows an unverified email address to reserve its account identifier. Workspace invitation redemption still requires the addressed token or verified identity. |
| Medium | Run representative concurrency, worker termination and failover exercises, hardware and assistive-technology testing, and responsive checks for filled states. Local Chromium and automated axe checks cover selected views and states. |
