# Operate AI deployment and recovery

The reference deployment runs Next.js, FastAPI, Celery Worker, and a single Celery Beat scheduler as separate processes. It uses managed PostgreSQL with pgvector, private Redis, and private S3-compatible storage. The Compose reference puts Nginx at the HTTPS edge. Managed container platforms can use equivalent health probes, TLS termination, and network rules. The repository supplies build and release automation. Operators authorize and run deployments against their own infrastructure.

## Separate staging and production

| Resource | Isolation requirement |
| --- | --- |
| HTTPS | Separate hosts, certificates, and deployment configuration. Deploy staging and production on separate hosts with the supplied fixed host ports. |
| PostgreSQL | Separate databases and login credentials, preferably separate managed instances. Enable pgvector and automated point-in-time recovery. Keep migration credentials outside runtime secrets. |
| Redis | Separate instances or equivalent ACL and network isolation. Broker wake-ups and chat notifications must stay within each environment. Use private networking, authenticated TLS, and provider limits suitable for Celery. |
| Object storage | Separate private buckets with blocked public access, encryption, object versioning, and retention that matches database recovery. Prefer distinct workload identities for API and document worker. Limit actions to the required object namespace and read/write/delete operations used by each service. |
| Integrations | Separate provider projects, spending limits, SMTP credentials and verified senders. If enabled, use a separate GitHub App registration or installation scope and its HTTPS callback and webhook URL for each environment. |
| Secret manager | Issue a random stable `AUTH_SECRET` for each environment. Restrict access to registry pull credentials, signing keys, SMTP, database roles, AI keys and GitHub secrets. Preserve the environment's OAuth encryption key for recovery. Control access to checkpoints and log collectors. |

Use Docker Engine, Docker Compose 2.30 or later, access to the release registry, and a private network route to all managed services. Open HTTPS and the HTTP redirect at the edge only. The reference ingress should receive the client connection directly. If placing a trusted load balancer in front, configure the platform's verified client-IP forwarding before accepting traffic so rate limits do not group unrelated users and clients cannot supply their own address. [Docker Compose service options](https://docs.docker.com/reference/compose-file/services/#env_file)

## Configuration

1. Copy [the staging release template](../deploy/env/release.env.example) and [the production release template](../deploy/env/production.release.env.example) to separate protected deployment directories outside the checkout. Fill in real DNS names, network ranges, and immutable registry image digests.
2. Inject the per-service files from [the API](../deploy/env/api.env.example), [worker](../deploy/env/worker.env.example), [scheduler](../deploy/env/beat.env.example), and [migration](../deploy/env/migrate.env.example) templates through your secret manager. Files should be readable only by the deployment account. Compose reads values in raw format. Use unquoted values and percent-encode URL credentials. Keep provider keys exclusively on the server.
3. Install the environment's `fullchain.pem` and `privkey.pem` in `TLS_CERT_DIR`. Configure automated certificate renewal and reload the edge after renewal. Place private provider CA certificates in `TRUST_CA_DIR` when required. Use `sslmode=verify-full` and the provider CA with `sslrootcert=/etc/operate/ca/postgres.pem`. For Redis use `rediss://`, `ssl_cert_reqs=required`, and `ssl_check_hostname=true`. Include `ssl_ca_certs=/etc/operate/ca/redis.pem` if required.
4. Set `FRONTEND_ORIGIN` to the exact HTTPS origin. The frontend image calls `/api/v1` and `/ws/v1` on that origin. Production disables cross-origin API access. The API issues Secure, HttpOnly, SameSite=Lax, host-prefixed session cookies and origin-bound CSRF proofs. The edge overwrites forwarded client IP, forwards WebSockets, disables response buffering for API streams, and restricts database and readiness probes to internal callers.
5. Provision the private S3 bucket, verified SMTP sender, and Redis permissions for the exact operations required by the API, worker and scheduler. Avoid public Internet access to data services. Disable external model tracing and restrict worker outbound traffic to approved destinations. Configure provider budgets and rate caps before enabling paid AI.

Never print resolved Compose configuration, process environments, or secret-manager values in CI logs. Keep the API, worker and scheduler isolated from the migration job.

## Vercel frontend with a separate API

Deploy the FastAPI service before deploying the frontend. Use an HTTPS service origin and apply the database migrations with the separate migration login. Verify the API's health and readiness checks on the backend host. Configure the API's `FRONTEND_ORIGIN` as the exact public Vercel origin and keep its production settings and secrets on the API host.

In Vercel, set the project root to `frontend`, set `NEXT_PUBLIC_API_BASE_URL=/`, and set `OPERATE_API_UPSTREAM` to the HTTPS API origin. Redeploy after changing these values. The Next.js rewrite forwards `/api/v1` requests to FastAPI, so the browser receives session cookies and sends CSRF requests on the frontend origin. Once the site is deployed, check `/api/v1/health` on the Vercel domain and test sign-in with a dedicated test account. The reference deployment's edge proxy still handles WebSocket connections. [Vercel rewrites](https://vercel.com/docs/routing/rewrites)

For a Render API service, choose the Docker runtime with `backend` as the root directory and use its `Dockerfile` and default startup command. Set `PORT=8000` to match the container and use `/api/v1/health/ready` for the HTTP health check. Add the API settings through the hosting dashboard, with the Vercel URL as `FRONTEND_ORIGIN`. Run migrations and apply the runtime grants separately before starting the web service. Render's Free web service limits apply to previews, including cold starts, restrictions on common SMTP ports, and unavailable one-off jobs. [Render Docker setup](https://render.com/docs/docker) · [Render health checks](https://render.com/docs/health-checks) · [Free service limits](https://render.com/docs/free)

## Database roles and migrations

Use a dedicated schema-owning Alembic login with `BYPASSRLS` or the managed provider's authorized superuser equivalent. Existing migrations backfill forced-RLS tables and install security-definer triggers and narrow queue functions that retain the migration owner's privileges. Choose a managed PostgreSQL configuration that allows this role, and ask the provider administrator to enable pgvector if the role cannot install it. Keep the migrator's credentials in the one-shot release job. Rotate or disable its login after releases where supported while retaining function ownership. Runtime logins must be non-owners without superuser, role creation, role-owner membership, or RLS bypass. Prevent runtime roles and other applications from creating objects in the `public` schema.

Provision `operate_api`, `operate_worker_business`, `operate_agent_control`, `operate_intelligence_worker`, `operate_document_worker`, `operate_meeting_worker`, `operate_rag_worker`, and `operate_integration_worker` as separate restricted login roles in each environment. Keep the specialized names used by RLS. Unused feature roles can remain `NOLOGIN` until enabled. Set passwords with your provider or secret manager, outside SQL files. Apply [the runtime grants](../deploy/grants.sql) with `psql -X -v ON_ERROR_STOP=1 -f deploy/grants.sql` against the newly migrated database using the schema owner. Set explicit database CONNECT permissions on dedicated instances and restrict access to the checkpoint schema. Review existing grants and inherited roles before applying the reference grants to an existing database.

The API and business worker use tenant RLS. The API can record a human decision. The business worker can read decisions and run registered actions for the recorded reviewer. Production workers reject database logins with decision-table write permissions, including column-level grants. The checkpoint role only advances the durable queue and checkpoint tables. The scheduler has broker credentials and no database credentials. Worker SQL access is part of the trusted execution boundary. Keep it private and exclude arbitrary SQL or user-supplied task execution.

## Release procedure

[Verification CI](../.github/workflows/ci.yml) builds and tests pull requests and main using disposable databases and provider fixtures. The manually dispatched [image release workflow](../.github/workflows/release.yml) requires verification to pass on main before publishing backend and frontend images to GHCR. Configure its `image-release` GitHub environment with required reviewers and a main-only deployment policy. Publish from a protected branch and allow dedicated hosts to pull only the required packages. Use both registry digests from the workflow summary, and promote the same pair from staging to production.

Use a checkout matching the release revision and a protected release file on the target host.

```sh
operate_compose() {
  docker compose --env-file /etc/operate/staging/release.env -f deploy/compose.yaml "$@"
}

operate_compose --profile release pull frontend api worker scheduler edge migrate
operate_compose --profile release run --rm migrate
# Apply deploy/grants.sql separately as the schema owner where needed.
operate_compose up -d --wait --wait-timeout 180
```

Before a schema-changing release, record the restore point, the previous image digests, and the current Alembic revision. Quiesce ingress and stop Beat, wait for in-flight work, then stop workers and API writers before migrating. Run one migration job per environment. Production PostgreSQL transactions use an advisory migration lock and a short lock-acquisition timeout. The readiness probe requires all Alembic heads expected by the image, so the procedure schedules downtime for schema-changing upgrades. Plan maintenance for index builds and other blocking DDL.

Check HTTPS redirect and headers, frontend and API liveness, internal API readiness, a scoped sign-in, WebSocket delivery, a private document round trip, one worker job, and approval lifecycle with a second account. In staging, verify a paused agent remains paused after restarting the API and worker. Approve as an independent reviewer, then verify a single execution receipt. Smoke-test only providers authorized for that environment.

### Rollback

- If the database revision matches the previous image, redeploy the previous digest pair, keeping the matching Compose and configuration version.
- For schema changes, stop writes and workers. Review migration compatibility and irreversible transformations. Prefer a verified forward repair when the previous image cannot use the new revision. Use an Alembic downgrade only after a staging rehearsal confirms data preservation. Otherwise restore into a new database and reconcile writes since the restore point before switching connections.
- Keep the previous artifact digests and release configuration until rollback and restore exercises pass. Leave the failed release and its database available for isolated investigation when possible.

## Health and observability

| Signal | Collection and alert |
| --- | --- |
| Frontend and API liveness | `/healthz` and `/api/v1/health` are public synthetic checks. Alert on repeated failures and TLS expiry. |
| API readiness | `/api/v1/health/ready` checks PostgreSQL, the expected Alembic heads, pgvector, and Redis. API connection pools enforce production database role checks. Monitor within the private network. |
| PostgreSQL and Redis | Monitor CPU, storage, replication lag, connection saturation, locks, evictions and failovers with the managed service. Readiness does not validate S3 or provider authority. Exercise those with scoped canaries. |
| Workers and scheduler | Worker probe checks Celery ping. Beat checks its process and emits `job_dispatched`. Alert on heartbeat gaps, increasing queue age, failed or exhausted jobs and Redis broker pressure. Keep one scheduler per environment. |
| Errors and logging | Ship container stdout and stderr to your restricted collector. Group `request_failed`, `frontend_request_failed`, `approval_execution_failed`, job failures, and readiness errors by environment and release. Correlate API errors with `X-Request-ID`. Raw API exception values, request bodies, and edge paths and query strings are excluded from application telemetry. Test collector redaction and access controls with synthetic sensitive values. |
| AI usage and cost | Aggregate `ai_provider_attempt` by operation, model, provider, and outcome. Sum input/output tokens and estimated USD from configured rates, count missing usage separately, and report failed attempts. Embeddings record provider-reported OpenAI token counts when available. Transcription and providers without reported usage have unknown cost in application logs. Reconcile estimates against provider invoices. |
| Workflow integrity | Alert on retry exhaustion, stuck leases, duplicate receipt anomalies, and unusual approval volume. Watch worker logs for checkpoint failures. Business approval and execution history stays in PostgreSQL. |

The application exposes structured monitoring events. Configure the external log sink, alert routing, retention, and incident owners in your chosen platform. Keep per-provider hard limits and billing alerts enabled. Application estimates and per-feature rate and token bounds do not enforce an aggregate spending ceiling.

## Backup and recovery

- Enable managed encrypted PostgreSQL backups and point-in-time recovery. Confirm coverage for public tables, approval decisions, execution receipts, and the entire `agent_checkpoints` schema in a single consistent backup. Record recovery point and recovery time objectives and verify them during rehearsal.
- Use a restricted backup identity with verified read access to all intended tables. Forced RLS must not silently omit data. Managed snapshots are preferred. For a logical recovery drill, use the matching PostgreSQL client's `pg_dump --format=custom --no-owner --no-acl` with connection values from protected client configuration. Store the encrypted archive under separate backup access controls.
- Version S3 objects and retain object versions for at least the selected database restore window. Preserve the release digest pair, restore time, database revision, object versions, account and integration keys, and policy needed to recreate roles. Do not commit backups or secrets. Redis carries transient notifications and wake-ups. Treat the PostgreSQL outbox, queues, and checkpoints as authoritative for replay.
- Restore into an isolated database and recovery bucket with workers, scheduler, provider egress and email suppressed. Provision pgvector, restore the consistent database, reinstate grants, and reconcile object versions. Verify tenant and document access, representative approval and execution records, checkpoint reads and pending jobs before allowing external effects.
- Bring up the matching release. Safety-check pending and expired approvals, leases, notification jobs, and external integrations before restarting workers and Beat. Replayed execution must use the persisted decision and receipt. Record observed recovery time and any data loss after the restore point.

Before public rollout, complete a staging restore and deployment, configure the collector and alerts, exercise real provider and managed-service credentials, and address the remaining gates in the [security audit](SECURITY_AUDIT.md).
