# Operate AI contributor instructions

Operate AI is a multi-tenant workspace for project delivery, collaboration, and AI-assisted decisions. See the progress log for the current implementation scope.

## Scope and workflow

1. Inspect existing files and read the relevant design documents before making changes.
2. Implement only the phase and scope the user requests. Preserve working behavior and existing data unless the phase explicitly changes them.
3. Never expose secrets, API keys, session material, or signed URLs in code, fixtures, logs, or documentation. Keep credentials server-side and use explicit configuration.
4. Use synthetic data in isolated tests. Production paths must derive responses from authorized data and configured providers.
5. Implement accessible, responsive interfaces with loading, empty, success, and error states wherever those states apply.
6. Validate input on the backend. Treat tenant IDs, roles, user input, provider output, queued messages, and uploaded content as untrusted.
7. Add an Alembic migration for every schema change. Evaluate upgrade behavior, existing data, runtime permissions, and recovery before release.
8. Add tests for new functionality, including tenant boundaries and approval enforcement where applicable. Run the relevant tests, linting, and type checks before reporting completion.
9. Update [progress](docs/PROGRESS.md) after every phase. Record implemented features, commands and actual results, known issues, and remaining work. Record skipped checks and their reasons.
10. Do not commit or push without permission. Ask before destructive or irreversible changes.

## Architectural invariants

- Keep HTTP and WebSocket adapters, domain services, persistence, AI workflows, and workers separate within a modular monolith.
- Resolve the authenticated identity and workspace membership server-side. Apply endpoint permissions and database tenant isolation to APIs, retrieval, files, workers, and real-time connections.
- Give AI workflows scoped read capabilities and the ability to submit typed proposals. Route eligible sensitive changes through the approval service and an authorized execution transaction.
- Keep audit records for security-sensitive operations and approval decisions. Redact secrets and raw user content from operational telemetry.

## Design references

- [Product requirements](docs/PRODUCT_REQUIREMENTS.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Database design](docs/DATABASE_DESIGN.md)
- [API contracts](docs/API_CONTRACTS.md)
- [Human-in-the-loop policy](docs/HITL_POLICY.md)
- [Development roadmap](docs/DEVELOPMENT_ROADMAP.md)
- [Progress](docs/PROGRESS.md)
