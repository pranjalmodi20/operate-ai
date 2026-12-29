# Operate AI human-in-the-loop policy

## Authority

The agent integration boundary accepts scoped reads and typed proposal submissions. The approval service takes decisions from authenticated humans using their own browser sessions and CSRF protection. Ordinary human edits continue to use the existing project and task APIs. An approval ID does not grant permission on those endpoints.

A proposal is tied to a workspace and an initiating human account. Project actions are scoped to an existing project. AI proposals for a new project use workspace scope because the project is created only after review. Review requires a current workspace Owner or Manager who has effective Owner or Editor access to the project. Project rescheduling, project priority changes, and project archiving require effective project Owner access. Workspace Owners have that access across their workspace. The initiator cannot review their own proposal. A workspace member who owns a project can submit a proposal but cannot exercise the workspace reviewer role.

Authorized project readers can inspect requests and execution results for that project. For new-project proposals, those reads are limited to the requester and workspace Owners and Managers. A reviewer can modify an open proposal. The initiator can submit a revision after changes are requested, and the initiator or an eligible reviewer can cancel an open request.

## Registered actions

| Class | Registered operations |
| --- | --- |
| Requires approval | Publish a new project and its delivery plan, publish milestones and tasks to an existing project, create a proposed task, reassign tasks, change task deadlines or priority, change task prerequisites, reschedule a project, change project priority, delete tasks or milestones, and archive or restore projects. |
| Authorized without approval | Read-only analysis, risk detection, internal report generation, and routine notifications within the initiating user's authorized scope. Notification capability is limited to permitted internal recipients and routine delivery. |
| Outside the catalog | Workspace membership and permissions, arbitrary code or SQL, external sharing, secrets, cross-tenant operations, and other unregistered actions. |

The action registry defines a strict payload schema, required project access, expected effect, target type, and a specific domain handler. It rejects extra fields. Evidence references for existing projects resolve within that project. A new-project proposal instead binds an immutable review revision to its validated planning run and roster. Provider-backed planning uses this action through its dedicated draft submission endpoint.

## Revisions and decisions

The request retains its agent label, initiating account, target, status, expiry, and timestamps. Each immutable revision stores the validated proposed payload, original state, reasoning, affected resource references and versions, evidence, policy version, and resource version. A canonical SHA-256 digest binds this content to the request and expiry.

| Current status | Available transitions |
| --- | --- |
| Pending | An independent reviewer can approve, reject, or request changes. Rejection and change requests require a reason. An eligible reviewer can save a new revision and leave the request pending. The initiator or an eligible reviewer can cancel it. |
| Changes requested | The initiator or an eligible reviewer can save a new revision and return to Pending. The initiator or an eligible reviewer can cancel it. |
| Pending or Changes requested after expiry | Expired. The queue and detail compute expiry at read time. An authorized attempted mutation records the expiry and returns a conflict. |
| Approved | Run the separately tracked execution. If expiry is reached before execution, record Expired and a failed execution receipt. |
| Rejected, Expired, or Cancelled | Closed to new decisions. |

Every decision references the exact digest that was reviewed. Saving a revision never approves it. Revisions keep the original expiry. The manual submission API uses the server-assigned label **Manual proposal**. Future internal agent integrations call the scoped submission service with their trusted label and the initiating human account.

## Execution and audit

Execution states are **Not started**, **Executing**, **Executed**, and **Failed**. Ordinary approval requests run their handlers in the review transaction. For a deferred agent request, the review transaction records the decision and the workflow worker executes in a later transaction. The workspace write lock serializes review and execution with project, task, and membership changes. An execution row is unique per approval. Replaying the same approved digest through the same reviewer returns the existing receipt.

The executor revalidates reviewer independence, current reviewer and requester access, approval state and expiry, policy version, and the approved digest. It parses the payload again and compares the current target, referenced resource versions, evidence, and applicable project composition with the reviewed snapshot. The handler uses the existing domain service and all its invariants.

A savepoint encloses the business changes. A handler failure or stale resource rolls back the changes and records a safe failure code. Successful changes, execution result, and audit entries commit together. A failed execution is terminal. Stale or failed proposals require a new review request.

Revisions, decisions, and audit entries are append-only for the runtime database role. The audit includes submission, revision, decisions, cancellation, expiry, and execution outcome. Logs retain safe event metadata. They do not contain raw payloads, reasoning, or credentials.

See the [API contracts](API_CONTRACTS.md#approval-infrastructure) for the review endpoints and fields.

## Meeting action items

Meeting analysis produces private suggestions. The organizer must review and explicitly share task text to create a standard `task_create` approval in the linked project. Private transcript evidence stays in Meetings. The independent reviewer and execution constraints for that action still apply. Submission is idempotent per meeting action. Suggested owners and dates are not carried into the submitted payload. [Meeting action review](MEETING_INTELLIGENCE.md)

## Agent interruptions and deferred execution

Agent-originated proposals persist an approval request and then interrupt the checkpointed workflow. The Approval Center authenticates reviewers, verifies the active revision digest, and records the decision. An approval for a deferred request makes the existing workflow eligible to resume on the worker. Pending and changes-requested approvals remain paused. Clients have no resume route.

The resumed node reloads the approval and its recorded reviewer and requires the current tenant and project scope. It applies the ordinary policy, digest, staleness, and execution receipt checks. Approval is authoritative for the reviewed revision, including revisions modified in the Approval Center. Rejection, cancellation, and expiry stop the workflow without applying the proposal. The centralized receipt prevents repeated execution on a worker replay. [Agent orchestration](AGENT_ORCHESTRATION.md)

## Automated monitoring recommendations

Authorized scheduled and event-driven analysis, deterministic reports, and configured internal notices operate as read-only monitoring. Opt-in blocked-task follow-ups submit one typed `task_create` proposal per finding using a currently authorized human delegation, with live project evidence. The monitor never acts as reviewer. Independent review and the normal execution checks govern task creation. Timing changes, reassignment, priorities, dependency edits, rescheduling, and deletion remain subject to their existing approval policies. [Monitoring behavior](PROACTIVE_MONITORING.md#ai-and-approval-boundaries)

## Task delay predictions

Delay estimates and their supporting factors are read-only decision support. The service does not reassign people, move deadlines, or apply scheduling changes. Any sensitive corrective action proposed from a prediction follows the same typed approval and independent human review requirements. [Model use and limitations](TASK_DELAY_PREDICTION.md)

## External integration actions

Phase 17 exposes authorized GitHub read operations. The repository connector has no registered external business mutations. Future writes require typed approved payloads, an independent reviewer, credential and external resource revalidation, provider-side idempotency where available, and a recorded execution receipt. External text cannot authorize an action. [Integration access and synchronization](EXTERNAL_INTEGRATIONS.md#access-and-synchronization)
