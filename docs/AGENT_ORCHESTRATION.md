# Agent orchestration

Open **Agent Activity** to start a workflow and follow its tools, evidence, approval status, and execution result. A run belongs to its initiating user and still requires current access to its project and meeting. Reviewers make decisions in the existing Approval Center.

| Workflow | Capabilities |
| --- | --- |
| Planning | Generate a draft from a typed brief or validate and save a revision of an owned draft. A complete draft can enter publication approval. |
| Monitoring | Read current task counts, progress and dependency blockers from an authorized project. |
| Risk | Use the existing dependency and workload assessment. On request, propose one unassigned mitigation task and attach available project and task evidence. |
| Knowledge | Route supported structured questions to SQL and retrieve authorized workspace evidence for other questions. |
| Meeting | Wait for the existing consented meeting analysis, then surface decisions and proposed actions. When requested, route an organizer-reviewed item to task approval. |
| Reporting | Produce a project summary with completion, milestones, deadlines, forecast and risk evidence. |

Automatic routing uses typed planning and meeting references first. For a selected project, risk, report, and progress phrases choose their respective workflows. Other questions go to knowledge. The graph uses a finite set of typed tools. Models receive only the approved prompt and the tool inputs required for the current task.

## Approval and restart behavior

The graph checkpoints each step. Proposal submission uses the centralized validation service and stores the approval ID alongside the run in the same transaction. A replay reuses that record. The interrupt stores the approval reference and pauses without holding a worker slot. A periodic worker wakes the run when the recorded approval has a terminal decision. Pending approvals and approvals with changes requested remain paused.

The resume signal carries no decision or payload. The resumed node rereads the approval record and its current revision, verifies the recorded reviewer and project roles, then calls the centralized executor. A reviewed modification becomes the executed payload only after its own digest receives approval. Rejection, cancellation, and expiry finish without applying the proposal. Execution receipts make retries safe even when a worker goes down between committing a mutation and saving the next checkpoint.

Approvals originating outside this orchestration keep their existing synchronous execution behavior. A meeting action that already has an approval keeps that approval and its current execution state. [Human-in-the-loop policy](HITL_POLICY.md)

## Operations

Apply `alembic upgrade head` and run Redis, Celery Worker and Celery Beat. The Agent worker claims a durable PostgreSQL queue row every three seconds when capacity is available. Queued work can recover after worker or broker restart. Processing waits are bounded to 15 minutes for a meeting source and one day for a new approval request.

The graph is acyclic, with a recursion limit of nine. Celery applies a 70-second soft and 85-second hard limit to each worker invocation. A worker lease expires after 110 seconds. Unexpected failures use bounded backoff and up to three attempts. The planner can make two bounded provider calls per invocation. Planning and knowledge reserve a cumulative model budget per run before calling a provider. Set `AGENT_TOKEN_BUDGET` to change the default bound of 24,000. The reserved total is an estimate based on input bytes, prompt overhead and maximum output, with conservative charges after interrupted calls. External calls can repeat after a crash, while publication and task creation use transactional receipts.

In production, provision an unprivileged PostgreSQL login named `operate_agent_control` in the same database and set `AGENT_CONTROL_DATABASE_URL`. Grant usage on the `public` and `agent_checkpoints` schemas. Grant `SELECT` and column-level `UPDATE(done, lease, attempts, available_at)` on `public.agent_jobs`, plus `SELECT, INSERT, UPDATE` on checkpoint tables. The API and business worker use the tenant application role and need the application tables granted. The business worker reestablishes the persisted user's current scope for tools and the recorded reviewer’s scope for execution. Keep the API role outside the checkpoint schema.

The migration installs the checkpoint schema for the pinned LangGraph adapter. Preserve that schema and control queue in backups for restart recovery. Finish or cancel active runs before downgrading. Review new graph versions for compatibility with paused checkpoints. The Activity API returns concise summaries and resource evidence. Checkpoints contain internal control state and require restricted access. [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence) · [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)

## Verification

Run `pytest tests/test_agents.py` with `TEST_DATABASE_URL` pointing to migrated disposable PostgreSQL. The integration suite tests a fresh worker connection, a committed action followed by interruption, a modified and then approved proposal, rejection, and source authorization. Run `npm run test:e2e -- tests/agents.spec.ts` with the test worker running, `PLAYWRIGHT_AGENT_WORKER=1`, and `PLAYWRIGHT_MAILPIT_URL` set to a test mailbox. The browser workflow uses deterministic risk analysis.
