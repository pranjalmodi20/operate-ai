# Operate AI product requirements

## Product vision

Operate AI gives teams one workspace to plan projects, coordinate delivery, and make decisions using their own project history and documents. Teams can turn a brief into a proposed plan, see dependencies and blockers, ask questions with workspace citations, and review evidence-backed risks and corrective actions. People retain control over sensitive changes.

## Users and roles

| Role | Primary responsibilities |
| --- | --- |
| Owner | Manage workspace governance, ownership, and membership. Review eligible proposals. Every workspace has one owner. |
| Manager | Manage workspace operations, member and viewer access, and sourced documents. Review eligible proposals. |
| Member | Manage ordinary project work, collaborate, upload workspace documents, ask questions, and request AI assistance. |
| Viewer | Read workspace content, receive permitted updates, and ask read-only workspace questions. |

Role and resource rules are defined in the [API contracts](API_CONTRACTS.md) and the [approval policy](HITL_POLICY.md).

## Product scope and acceptance

| Capability | Expected behavior |
| --- | --- |
| Workspace and collaboration | Account holders join multiple workspaces through invitations. Projects have an owner, members, a timeline, a lifecycle, milestones, and an activity feed. Project dashboards show milestone completion and upcoming dates from committed records. Teams manage tasks and assignments through a board, list, My Tasks, and Calendar. Teams collaborate in workspace and project channels and direct messages, with threaded replies, reactions, mentions, unread counts, and in-app notifications. Channel access follows current workspace and project permissions. |
| Brief to plan | An authenticated member submits a natural language brief and receives a structured draft with milestones, tasks, acceptance criteria, suggested ordering, and explicit assumptions. Existing projects or assignments referenced by the draft must resolve within the workspace. Reviewers can see the proposed changes before they appear in the project plan. |
| Dependencies and blockers | Teams can add task dependencies, see unresolved prerequisites, and trace downstream impact. Dependency insertion rejects cycles. A blocker view identifies the unresolved prerequisites and affected tasks. |
| Workspace Q&A | Answers use current, authorized project records and indexed documents. Citations lead to source records or file sections the caller can still access. The experience reports missing evidence, partial indexing, and provider errors. |
| Risks and prediction | Teams can see why a project was flagged, including available signals such as overdue work, dependency bottlenecks, and workload. Task delay predictions carry their deadline window, calculation time, model version, and supporting factors. A workspace without a qualified model continues to see rule-based signals. A project with insufficient evidence shows a limited or unavailable assessment. |
| Proactive monitoring and reports | Project owners choose when to analyze work and who receives in-app notices. Project readers receive evidence-backed risk updates, health history, and verified daily and weekly reports. Repeated alerts follow a cooldown, and sensitive proposals require independent approval. |
| Corrective actions | Workspace members receive recommendations with supporting evidence and expected effects. Eligible changes enter a review queue with before-and-after values. Rejected, stale, or expired changes require a new proposal before execution. |
| Files and ingestion | Authorized users can upload private workspace files within configurable format and size limits. The UI shows verification, indexing, ready, and failure states. Removal or access revocation takes effect for retrieval and future download authorizations. |
| External integrations | A signed-in user maps repositories they can access to authorized workspace projects. Pull-request previews and agent reads verify current provider access. Google Drive, Google Calendar, and Slack provide private read-only previews under the connecting user's provider permissions. External business writes are outside this release. |
| Governance | Workspace Owners and Managers can review approval and audit history within their authorized scope. Tenant data and role enforcement apply equally to interactive requests, jobs, events, and AI tools. |

## User journeys

1. An owner creates a workspace, invites colleagues, and sees an empty project list until the team starts planning.
2. A member submits a launch brief. An independent Owner or Manager reviews the generated plan and explicitly approves its exact changes. The project appears after execution succeeds.
3. A task slips. The dependency view identifies blocked successors and the risk view shows supporting signals. A member requests a corrective proposal, which an eligible reviewer can approve or reject.
4. A viewer asks why a milestone is blocked. The answer cites accessible tasks and documents or reports that the workspace lacks sufficient evidence.

## Experience and quality

- Make operation outcomes visible with meaningful loading, empty, success, and error states, keyboard access, focus management, readable contrast, and layouts that work on narrow screens.
- Make approval data legible. Show scope, consequences, evidence, expiry, reviewer decision, and execution result.
- Track AI quality through plan validation failures, citation correctness and coverage, and recommendation outcomes. Track system health through request latency, queue age, job failure rates, and provider usage.
- Establish release targets from representative workloads and stakeholder review. Publish the measurement method and results with each relevant phase.

## Initial release boundaries

Workspace Owners can manage all projects in their workspace. Workspace Managers can create projects. Other project access comes from explicit assignments as Owner, Editor, or Viewer. Guest access, external AI actions, cross-tenant learning, custom roles, and billing are outside the initial release. Ownership, workspace membership, and destructive administrative operations use dedicated human endpoints.

See the [development roadmap](DEVELOPMENT_ROADMAP.md) for release sequencing and gates.
