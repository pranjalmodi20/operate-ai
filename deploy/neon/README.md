# Neon compatibility at 0017

These grants target backend commit `debea9c890188bcd5b2479aa34ae0e7134459529` and migration `0017_integrations`. The tracked checkout has a later Alembic head and a separate deployment manifest in `deploy/grants.sql`. Run this compatibility suite with the archived backend.

| Disposable target | Identifier |
| --- | --- |
| Neon project | `damp-resonance-48705389` |
| Branch | `compat-0017-secure` / `br-gentle-moon-bi4x2ytc` |
| Database | `operate_neon_compat` |
| Login roles | `operate_api` for API traffic and `operate_migrator` for migrations and grants |

## ACLs

- [API](0017-api.sql) covers the mounted routes. Review the effective table and column ACLs before applying it on an existing database. This branch received the missing privileges from that manifest in one transaction with guards for the branch ID, database, revision and role.
- [Workers](0017-workers.sql) contains separate blocks for the named RLS roles. Select only the block for each enabled worker. All the existing specialized roles on this branch are `NOLOGIN`.
- [Worker business database](0017-worker-business.sql) covers the separate tenant-scoped connection used by the agent, monitoring and integration workers. It can read human decisions and execute registered actions. Keep human decision writes exclusive to the API. The business role is absent on this branch.
- [GitHub webhook](0017-github-webhook.sql) is opt-in. The API can invoke the existing narrowly scoped definer routine only after provisioning the connector and granting this privilege. The receipts table stays private to its owner. This block was held back on Neon.

Compare `pg_roles`, `pg_auth_members`, `pg_class.relacl`, `pg_attribute.attacl`, `pg_proc.proacl` and `pg_default_acl` against the role manifest. Check effective privileges with `has_table_privilege`, `has_column_privilege` and `has_function_privilege`, including grants inherited through `PUBLIC`. Revision 0017 leaves invoker helpers executable through `PUBLIC` and the compatibility database inherits `TEMPORARY` from `PUBLIC`. The API may create session-local temporary objects. It cannot create objects in `public`. The applied delta preserves existing function and database ACLs.

The invoker event triggers depend on runtime INSERT access to the four event columns and read access to the applicable source tables. The definer triggers rely on the migration owner and its queue or sequence access. The manifest preserves the existing RLS policy definitions, trigger ownership and function settings.

## Synthetic verification

Archive `backend` from the pinned commit into a temporary directory and copy [the compatibility suite](test_0017.py) into the archived `backend/tests/test_neon_compat.py`. From the archived backend, run `python -m pytest tests/test_neon_compat.py -vv --tb=short --show-capture=no` using the backend's installed dependencies. Set `OPERATE_COMPAT_URL_FILE` to the path of an owner-readable-only runtime URL file supplied through a private terminal or secret store. The suite checks the direct Neon endpoint, database, actual session identity, role restrictions and TLS. A private Unix socket is supported for a local rehearsal. The fixtures use a per-test outer transaction, map application commits to savepoints, and roll back all synthetic rows. SMTP delivery is intercepted, document storage is temporary, and AI planning uses fixture providers. A single sequential connection per test provides rollback isolation. Separate connections are needed to validate pool reuse and concurrent behavior.

## Render environment names

| Service | Environment variables |
| --- | --- |
| API | `APP_ENV`, `LOG_LEVEL`, `FRONTEND_ORIGIN`, `CORS_ORIGINS`, `AUTH_SECRET`, `DATABASE_URL`, `REDIS_URL`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY`, `SMTP_SENDER`, `SMTP_USERNAME`, `SMTP_PASSWORD` |
| API document storage | `DOCUMENT_STORAGE`, `DOCUMENT_S3_BUCKET`, `DOCUMENT_S3_REGION`, `DOCUMENT_S3_ENDPOINT` if needed. Inject storage credentials using the configured provider's workload identity or secret store. |
| Frontend | `NEXT_PUBLIC_API_BASE_URL`  |
| One-shot Alembic job | `APP_ENV`, `DATABASE_URL` for settings validation, and `MIGRATION_DATABASE_URL` for the direct migration connection. |
| Worker, when enabled | `APP_ENV`, `LOG_LEVEL`, `FRONTEND_ORIGIN`, `AUTH_SECRET`, `DATABASE_URL`, `REDIS_URL`, `INTELLIGENCE_DATABASE_URL`, `DOCUMENT_DATABASE_URL`, `AGENT_CONTROL_DATABASE_URL`, `MEETING_DATABASE_URL`, `RAG_DATABASE_URL`, `INTEGRATION_DATABASE_URL` and the storage or feature configuration the selected queues require. |
| Optional provider features | `AI_PROVIDER`, `AI_MODEL`, `OPENAI_API_KEY` or `GEMINI_API_KEY`, `MEETING_AI_ENABLED`, `MEETING_TRANSCRIPTION`, `MEETING_TRANSCRIPTION_MODEL`, `RAG_ENABLED`, `RAG_EMBEDDING_PROVIDER`, `RAG_EMBEDDING_MODEL`, `PREDICTION_MODEL_DIRECTORY`, `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `GITHUB_WEBHOOK_SECRET`, `GITHUB_CALLBACK_URL`, `INTEGRATION_ENCRYPTION_KEY` |
| Celery Beat, when enabled | `APP_ENV`, `LOG_LEVEL`, `REDIS_URL`, and `DATABASE_URL` for settings validation. |

For a production-mode deployment, serve the frontend and browser-facing API through the same HTTPS origin. At this revision the API enables CORS middleware only in development and uses origin-bound CSRF checks. Render provides `PORT` to web services. [Render web service port binding](https://render.com/docs/web-services#port-binding)

At 0017 the API uses SQLAlchemy's own pool. The rehearsal uses a direct TLS connection with hostname verification. The worker's `DATABASE_URL` is the separate business login. In this revision, the API checks for `AGENT_CONTROL_DATABASE_URL` before accepting an agent run in production. Review that coupling before provisioning optional worker features. Keep the migration credential confined to the one-shot job.
