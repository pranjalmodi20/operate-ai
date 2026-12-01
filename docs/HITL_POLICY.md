# Operate AI human-in-the-loop policy

## Authority and scope

A model can read authorized context, produce analysis, and submit a typed proposal. Only the approval service can record a human decision, and only the proposal executor can apply an approved AI-generated change. Normal human actions use their own authorized API endpoints. Copying a proposal ID into a normal edit request grants no extra permission.

| Action class | Authorization |
| --- | --- |
| Read-only AI action | Answer a question, summarize authorized context, identify a blocker, or explain a risk. May run within the initiating user's scope without review. |
| Internal AI change eligible for review | Create projects, milestones, or tasks from a plan, update task status, assignment, or dates, or add or remove task dependencies. Requires explicit approval by an active workspace owner or admin who did not initiate the proposal. |
| AI action outside the eligible set | Workspace ownership, membership, permissions, secret access, deletion or archival, external sharing or notification, cross-tenant transfer, and other unregistered actions are denied. Human administrators use separately authorized endpoints where available. |

A workspace without an independent eligible reviewer can inspect the draft and use the ordinary human editing tools. It cannot execute the proposal through the approval service until an eligible reviewer is available.

## Proposal contents

Persist the workspace, submitting run and initiator, action schema version, exact typed operations and target identifiers, affected record versions or explicit creation preconditions, evidence references, expected effect, expiry, and policy version. Display a sanitized before-and-after diff, rationale, provenance, and deadline. Compute a digest over a canonical representation of the immutable review payload. An edit creates a new proposal and cancels the old proposal if it is still pending and the caller is authorized to cancel it.

## Lifecycle

| Current state | Next state | Trigger and checks |
| --- | --- | --- |
| `pending` | `approved` or `rejected` | An independent, currently authorized human submits the reviewed digest and a decision. Rejection requires a reason. |
| `pending` | `cancelled` | The initiator or an active workspace owner or admin cancels it before a decision. |
| `pending`, `approved`, or `executing` | `expired` | The proposal passes its expiry before execution applies changes. |
| `pending`, `approved`, or `executing` | `stale` | A policy, permission, evidence, or target precondition fails. A new proposal and review are required. |
| `approved` | `executing` | An execution job obtains a lease using a conditional update. |
| `executing` | `executed` or `failed` | The business transaction commits with its receipt, or a permanent failure or exhausted retry budget is recorded after rollback. |

Rejection, cancellation, expiry, staleness, execution, and permanent failure are terminal. For transient failures, the lease expires or is released so another worker can retry the same approved intent while it remains valid. Approval does not extend expiry.

## Decision and execution guards

1. At decision time, verify user session, CSRF, workspace scope, current role, independence from the initiator, pending state, digest, expiry, and applicable policy. Record the decision and enqueue approved work through the transactional outbox.
2. At execution time, reload the proposal, decision, and policy. Verify that the initiator remains an active member authorized to request the change and that the reviewer retains approval authority. Verify the exact digest, evidence and target preconditions, and lease. Coordinate locks with membership, policy, and project writes so validation holds through commit.
3. Route each action through its exact allowlisted domain operation. Validate referenced IDs and final domain invariants, including dependency acyclicity. Roll back the batch if any operation fails.
4. Record the final state, immutable execution receipt, audit event, and notification entries atomically with the business changes. Duplicate deliveries return the existing outcome. Each approval authorizes at most one committed batch.

## Audit and release gates

Capture proposal submission, human decisions, state transitions, execution results, and authorization failures where appropriate. Restrict audit access to workspace owners and admins and record minimal metadata for denied decisions.

Before enabling AI-assisted writes, verify role revocation, self-approval denial, expiry, replay, concurrent decisions, stale targets, malformed payloads, transactional rollback, and cross-tenant rejection. Verify that model output and worker replay cannot bypass approval through any normal mutation endpoint.

See the [API contracts](API_CONTRACTS.md) for review endpoints and conflict responses.
