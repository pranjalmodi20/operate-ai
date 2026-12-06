# Workspace documents

Open **Documents** from a workspace or **Project documents** from a project. Upload a PDF, DOCX, UTF-8 TXT, or Markdown file up to 10 MiB. The library supports file-name search, collection, type, and processing-status filters. Download individual versions or open the extracted text preview when it is ready.

Workspace members can upload to workspace collections. Project owners and editors can upload to active project collections. Workspace-level documents are visible to workspace members by default. Project collections additionally require current project access. Enable **Restrict access** on upload to limit reads to the uploader and members explicitly granted access. A grant never overrides missing project or workspace access. For visible workspace files, the uploader, workspace owners, and workspace managers can manage versions and deletion. For visible project files, eligible project owners and editors can manage them. Archived project files remain readable to authorized users.

## Local storage and processing

1. Apply `alembic upgrade head` from `backend/`.
2. Start PostgreSQL and Redis with `docker compose up -d --wait postgres redis` or use native instances.
3. Start the API and run the worker and scheduler from `backend/` in separate terminals.

```sh
celery -A app.workers.celery_app:app worker --loglevel=INFO
celery -A app.workers.celery_app:app beat --loglevel=INFO
```

The development default stores objects in the ignored `backend/.document-storage/` directory. Use the same `DOCUMENT_LOCAL_PATH` for API and worker, preferably an absolute path if the processes start from different directories. Keep this path outside anything served by Next.js or a web server. PostgreSQL stores metadata, permission grants, extracted text, events, and durable jobs.

Uploads reserve the version and cleanup job before writing bytes. Storage failures or API interruption can leave a temporary reservation that queued cleanup resolves after five minutes. Downloads check current access, fetch by an opaque key and verify the stored length and SHA-256 before returning a private attachment. Deletion hides all versions immediately. The worker removes the original objects and extracted text in the background. It retries transient failures, and terminal purge failures require operator attention. The document and event metadata remain available for retention and index invalidation.

## S3 deployment

Set `DOCUMENT_STORAGE=s3`, `DOCUMENT_S3_BUCKET`, and `DOCUMENT_S3_REGION`. Set `DOCUMENT_S3_ENDPOINT` for an S3-compatible service. Production requires HTTPS for custom endpoints. Provide AWS credentials through a deployment identity or the SDK credential chain. Configure bucket-level public access blocking and encryption. Restrict the API to `s3:PutObject` and `s3:GetObject` for the `documents/` prefix, and the worker to `s3:GetObject` and `s3:DeleteObject`. Use a dedicated unversioned bucket if job completion must mean removal of the stored copy. With bucket versioning, delete markers hide the key and storage retention policies govern noncurrent copies. No API returns an object-store URL.

Set `DOCUMENT_DATABASE_URL` to the separate PostgreSQL login named `operate_document_worker` in production. Provision it without superuser, ownership, or `BYPASSRLS`. Grant schema usage, `SELECT, UPDATE(id)` on `documents` for row locking, `SELECT, UPDATE` on `document_jobs` and `document_versions`, `SELECT, INSERT, DELETE` on `document_text`, `SELECT, INSERT` on `document_events`, and `SELECT` on `organization_memberships`, `project_members`, `projects`, and `document_grants` for RLS policy dependencies. Worker policies deny reads of these dependencies. The scoped worker role can claim jobs across workspaces and bind to the selected document for version and text operations. The API role needs separate normal CRUD grants and must lack worker identity.

## Extraction and event contracts

PDF uses the embedded text layer with page numbers. DOCX uses Word paragraphs. TXT and Markdown use line numbers. The worker does no OCR and serves previews as inert plain text. Extraction is bounded to 300 PDF pages, 2,000 source locations, 250,000 text characters, and a separate parser process with CPU and wall-clock limits. The preview returns an excerpt. Download the original to see complete content.

The append-only `document_events` stream publishes `version_uploaded`, `version_ready`, `permissions_updated`, and `document_deleted` in the transaction that changes state. Future RAG consumers should deduplicate event IDs, remove entries on delete and supersession, check the current document version before indexing, and revalidate access at retrieval. Extracted text is untrusted data. Phase 11 does not create embeddings or invoke a model.
