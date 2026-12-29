# Workspace retrieval and Assistant

Open **AI Assistant** and create a private conversation in workspace or project context. The Assistant uses live database queries for supported task counts, project and task deadlines, and completion percentages. Workspace-level counts cover active projects you can access. For one project, select it when starting the conversation.

Questions about unstructured knowledge use the index. Answers include validated exact excerpts with citations. A configured answer model can also produce a labeled synthesis when verified excerpts come from at least two distinct sources. Open the citations to check the synthesis against the source material. When supporting evidence is absent or invalid, the Assistant says it lacks enough information. Conversation history belongs to its author. Each question is evaluated within the conversation's selected context.

## Sources and access

The index supports ready document text, organization and project channel messages, meeting transcripts, project and task descriptions, and task comments. Private channels require current channel membership. Direct messages are excluded from the corpus. Project context returns only sources associated with that project. Meetings and restricted documents also require their own access rules.

PostgreSQL enforces workspace, project, and source-specific visibility before keyword and vector ranking. The same constraints apply to preview and history. Answers are revalidated before streaming. A history turn stores references and offsets for its excerpts and the generated synthesis when available. If any cited chunk is superseded or access is revoked, the excerpts and synthesis are withheld. A synthesis also requires continued access to every chunk supplied to the model. Structured answers in history recalculate their values under current access.

## Ingestion and embeddings

Apply `alembic upgrade head`, start Redis, and run the existing Celery Worker and Beat services. Set `RAG_ENABLED=true` on deployments whose provider and retention policies authorize using the indexed sources. Source triggers enqueue metadata and advance a revision in the same transaction as the source write. The worker claims a lease, loads that source, normalizes and splits text, and publishes its chunks if the revision and lease still match. Updates and deletes immediately remove older revisions from retrieval. The worker removes stale chunk rows when it processes the source. Access grants and removals take effect at query time.

Configure `RAG_EMBEDDING_PROVIDER=openai` or `gemini` with `RAG_EMBEDDING_MODEL` and the corresponding server-side key. Embeddings have 1,536 dimensions. Use a model that supports that output dimension. The configured provider, model, and dimensions identify an embedding space. Changing these settings triggers reindexing. Keep all API and worker instances on the same space and monitor the index status when switching. Old-space rows are excluded from queries. [OpenAI embeddings](https://developers.openai.com/api/docs/guides/embeddings) · [Gemini embeddings](https://aistudio.google.com/api-reference/embeddings) · [pgvector](https://github.com/pgvector/pgvector)

Without an embedding provider, the worker builds a PostgreSQL keyword index. Retrieval fuses the ranks of keyword results and exact cosine-distance results when vectors are available. Keyword-only mode and embedding-provider fallback use the bounded keyword query directly. Visibility is enforced inside the database query in either mode. Without an answer model, the UI labels results as matching excerpts. Enable the existing `AI_PROVIDER` and `AI_MODEL` to use evidence selection. Questions and excerpts are provider inputs. Enable private source processing only when authorized for those providers.

The model selects excerpts from numbered sources and has no tools or mutation capabilities. The backend validates cited numbers and exact excerpt text against the retrieved set. It validates the synthesis format and checks its supporting excerpts before returning the complete response as plain text. The synthesis is model-generated prose whose interpretation users can check against the verified excerpts.

## Production worker role

Set `RAG_DATABASE_URL` to the dedicated `operate_rag_worker` PostgreSQL login. Provision the role without table ownership, superuser, or `BYPASSRLS`. Grant schema usage and these privileges.

| Privilege | Tables |
| --- | --- |
| SELECT, UPDATE | `rag_sources` |
| SELECT, INSERT, DELETE | `rag_chunks` |
| SELECT | `projects`, `project_members`, `organization_memberships`, `tasks`, `task_comments`, `chat_messages`, `chat_channels`, `chat_channel_members`, `documents`, `document_versions`, `document_text`, `document_grants`, `meetings`, `meeting_transcripts`, `meeting_participants` |

Worker read policies bind to a claimed source. After a source exhausts its retries, changing the source or embedding space schedules a new attempt. An operator can also reset a failed source’s state and attempt count in the queue after resolving the provider issue. Keep the API login separate and unprivileged. The migration owner must own the source tables to install policies and triggers. The trigger owner writes the RAG queue through a fixed-search-path function. PostgreSQL RLS governs normal API reads.

## Evaluation and limits

Run `pytest tests/test_rag.py` against disposable migrated PostgreSQL with pgvector. The fixture dataset at `backend/tests/evaluation/workspace_rag.json` covers lexical and semantic relevance, grounded answers, missing knowledge, prompt injection and cross-tenant exclusion. Synthetic providers exercise authorization and output validation without sending real workspace content. The Playwright Assistant scenario uses a real worker with a synthetic answer provider.

Cosine ranking is exact within the authorized candidate set. Measure query performance and retrieval quality on representative data before tuning thresholds or introducing approximate indexing. Threads retain questions and evidence pointers. Changes to sharing policies, retention, and quality targets should be evaluated with tenant-specific data before rollout.
