# Event-driven project intelligence

Open **AI Insights** in the workspace or **Project insights** from a project. Select a task in the dependency graph or the task dropdown to trace prerequisites, dependents, and the effect of a hypothetical delay. Schedule risks link to the tasks and milestones that support them. Reports show whether they use a stored background calculation or a current calculation from committed data.

## Scheduling assumptions

- Edges point from prerequisite to dependent and use finish-to-start semantics. Tasks are sorted topologically across all connected components. An unfinished direct prerequisite blocks its open dependent. Done tasks satisfy their outgoing edges. Traversal still includes historical edges through Done tasks.
- The forecast starts on the first workday on or after the later of the project start and the current date in the workspace time zone. Workdays are Monday through Friday with 480 minutes each. Task start dates are earliest starts. Weekend starts roll forward, and weekend due dates have their cutoff at the end of the preceding workday. Holidays, shifts, and individual time off are outside this calendar.
- Remaining task effort is estimated minutes multiplied by the unfinished percentage and rounded up. Missing estimates use one full workday before that adjustment and generate a risk signal. Done tasks have zero remaining effort. A project with no open work has no forecast completion date.
- A forward pass estimates earliest starts and finishes. A backward pass uses the project deadline and applicable task due dates to estimate slack. Negative slack signals a date conflict. The critical path is one deterministic chain controlling the forecast finish. The graph also highlights tasks with zero float against that finish.
- Tasks may run in parallel across and within connected components. Workload checks split a task's remaining minutes equally across assignees and compare their weekly totals with availability recorded in the workspace. Unknown availability is excluded from over-capacity checks. The forecast does not level resources or incorporate commitments in other projects.
- A delay simulation extends one open task by the selected number of workdays and recalculates the graph without saving changes. Downstream schedules that actually move are shown separately from all reachable tasks. Open milestone timing and completion are measured separately from task dependencies.
- Health is **Critical** when any high-severity rule fires and **At risk** when there are warning rules only. Overdue work, negative or tight slack, a late forecast, blocked tasks, missing estimates, unfinished milestones, and workload each carry explicit evidence.

The calculations use NetworkX and deterministic rules. The dashboard performs analysis and simulation. Any later AI-generated corrective proposal must use the existing typed approval registry and its independent review flow.

## Background processing

PostgreSQL captures task, assignment, dependency, milestone, project, and availability changes in `domain_events` in the same transaction as the business data. This includes human edits and approved actions. Celery Beat sends a generic drain task through Redis every five seconds. Redis carries neither project data nor a tenant selector. The worker takes the scope from a locked outbox row.

`FOR UPDATE SKIP LOCKED` coordinates multiple workers. A project-specific transaction lock synchronizes calculations with event-producing writes. The worker commits the snapshot, any newly observed `TASK_BLOCKED` events, and the processed receipt together. Duplicate wakeups recalculate only unprocessed, available rows. Failures roll back partial results and retry with bounded exponential backoff. After six failures, the row records a terminal retry state and a safe error code. A later successful recomputation supersedes older stalled snapshots. Review unresolved events before requeueing them.

Insights calculate live until a current snapshot is available. A new local calendar day also triggers a live read when the last snapshot is from an earlier date. Background recomputation is triggered by events. Calendar rollover alone does not enqueue work.

## Local setup

Apply the migration and start the local Redis broker from the repository root.

```sh
docker compose up -d --wait postgres redis
```

From `backend/`, install the pinned dependencies, apply migrations, and run the worker and scheduler in separate terminals.

```sh
python -m pip install -r requirements-dev.txt
alembic upgrade head
celery -A app.workers.celery_app:app worker --loglevel=INFO
celery -A app.workers.celery_app:app beat --loglevel=INFO
```

`REDIS_URL` defaults to the loopback development broker. Use authenticated Redis over TLS in production. Set `INTELLIGENCE_DATABASE_URL` using a separate login named `operate_intelligence_worker`. Provision credentials outside the repository. Example grants, run by a database administrator after migration:

```sql
CREATE ROLE operate_intelligence_worker LOGIN NOSUPERUSER NOBYPASSRLS;
GRANT USAGE ON SCHEMA public TO operate_intelligence_worker;
GRANT SELECT ON projects, tasks, task_assignees, task_dependencies, milestones,
  organization_settings, member_availability TO operate_intelligence_worker;
GRANT SELECT (id, organization_id, user_id, role) ON organization_memberships
  TO operate_intelligence_worker;
GRANT SELECT (organization_id, project_id, membership_id, role) ON project_members
  TO operate_intelligence_worker;
GRANT SELECT, INSERT, UPDATE ON domain_events, project_health TO operate_intelligence_worker;
```

The membership column grants let PostgreSQL check the shared project policies. Restrictive RLS rules keep membership rows hidden from the worker. The API runtime role needs project-scoped SELECT on `project_health` plus SELECT and trigger INSERT on `domain_events`. It has no event-claim or snapshot-write authority. Set production worker credentials separately from application and migration credentials.

[NetworkX DAG algorithms](https://networkx.org/documentation/stable/reference/algorithms/dag.html) · [Celery Redis broker](https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html) · [React Flow](https://reactflow.dev/learn)
