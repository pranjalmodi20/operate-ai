# Proactive project monitoring

Open **AI Insights**, select a project, and choose **Monitoring settings**. A project owner or workspace Owner can enable monitoring, choose event analysis and the daily or weekly schedule, and set the notification audience and alert cooldown. Projects start with monitoring disabled. Notifications, AI prioritization, and automatic approval proposals are each opt-in.

## Scheduling and evidence

- A Celery Beat job runs every 10 seconds and admits due work from PostgreSQL. Enabling monitoring queues a baseline. When event analysis is enabled, committed project and task events and changes to project approval status queue additional analysis in the same database transaction as the event.
- Daily briefs use the local calendar date at the configured hour. Weekly reports cover the seven dates ending on the selected weekday. Settings use an IANA time zone copied from the workspace when preferences are saved. Save them again after a workspace time-zone change. A missed schedule catches up to the most recent eligible slot. Report metrics describe the actual capture date, which can differ from the scheduled period after downtime.
- The worker reads current committed tasks, dependencies, milestones, availability, and actionable approvals. It reuses the project graph forecast and work-calendar assumptions. Workload signals compare known availability against forecast effort within the project. Progress is the mean task completion value. A report shows the change from the earliest available snapshot in its period, when one exists. [Dependency scheduling assumptions](PROJECT_INTELLIGENCE.md)
- Findings cover overdue tasks, dependency blocks, milestone risks, forecast slack, workload exceeding availability, and unresolved approvals. Critical path and progress changes compare consecutive snapshots. Each finding carries timestamped evidence and affected resource references. Workspace readers need current access to each project. Existing project APIs enforce authorization again when someone follows a resource link.
- The first observed risk creates a finding. A stable fingerprint groups repeated observations, and currently absent risks resolve. In-app risk reminders share a project-configured cooldown of 1 to 168 hours per fingerprint. Captured daily and weekly reports produce one notice each for the chosen audience. Recipients must currently have project access and meet the audience rules. The managers audience includes workspace Owners and workspace Managers with project owner or editor access. Read receipts are per account. Delivery stays within the workspace notification center.

## AI and approval boundaries

The daily and weekly reports are assembled from deterministic metrics. When AI prioritization is enabled and there are supporting findings, the configured OpenAI or Gemini provider can select an emphasis and a recommendation from a validated list. The provider receives numeric metrics and risk categories. Task titles, descriptions, project identifiers, comments, transcripts, and credentials are excluded from prompt data. The application renders verified facts and uses the deterministic report if provider output is unavailable or invalid.

The only automatic sensitive proposal in this phase is a typed follow-up task for a verified dependency block, when the project owner enables the option. Each finding can produce one approval request. The worker acts under the currently authorized human who configured the project and rechecks the live blocker before submitting. An independent workspace Owner or Manager with sufficient project access must review the request. The existing approval execution service creates the task. Disabling automatic proposals stops future submissions. Pending requests can be cancelled in the Approval Center. [Human-in-the-loop policy](HITL_POLICY.md)

## Operation and recovery

Apply revision `0015_monitoring` with `alembic upgrade head`, start Redis, and restart the Celery worker and Beat so both load `operate_ai.monitor_projects`. Use one Beat scheduler under normal operation. Database uniqueness, row locks and leases protect against duplicate dispatch. [Local worker commands](PROJECT_INTELLIGENCE.md#local-setup)

In production add these database grants to the existing intelligence worker and restricted API role. Run them as a database administrator after applying the migration. The example API role name stands for the configured `DATABASE_URL` login.

```sql
GRANT SELECT ON monitor_preferences TO operate_intelligence_worker;
GRANT UPDATE (next_daily, next_weekly) ON monitor_preferences TO operate_intelligence_worker;
GRANT SELECT, INSERT, UPDATE ON monitor_jobs, monitor_insights, monitor_reports,
  monitor_usage TO operate_intelligence_worker;
GRANT SELECT, INSERT ON monitor_snapshots, monitor_notices TO operate_intelligence_worker;
GRANT SELECT (id, organization_id, project_id, status, created_at, expires_at)
  ON approval_requests TO operate_intelligence_worker;

GRANT SELECT ON monitor_preferences, monitor_jobs, monitor_insights, monitor_reports,
  monitor_usage, monitor_snapshots, monitor_notices, monitor_receipts TO operate_api;
GRANT INSERT, UPDATE ON monitor_preferences TO operate_api;
GRANT UPDATE (approval_id) ON monitor_insights TO operate_api;
GRANT INSERT ON monitor_receipts TO operate_api;
```

The queue retries failed analysis with backoff and terminates after five attempts. An interrupted job returns after its two-minute lease. **Jobs and usage** shows retry errors, terminal failures, provider-attempt status, token usage and estimated cost for project owners and authorized Managers. Cost uses the configured `AI_INPUT_USD_PER_MILLION` and `AI_OUTPUT_USD_PER_MILLION` rates and provider-reported tokens. An interrupted provider attempt can remain reserved with its charge unknown. The report is persisted before an optional bounded provider call. Review structured worker logs for `monitoring_job_failed`, `monitoring_retry_exhausted`, and `monitoring_summary_interrupted`. The service retains project findings, reports and job history; review retention and workload limits before production rollout.

Run `pytest -q tests/test_monitoring.py` with a migrated disposable database via `TEST_DATABASE_URL`. The tests use real PostgreSQL authorization and synthetic provider replies. Set `PLAYWRIGHT_MONITORING_WORKER=1` for the monitoring browser test when the disposable test stack has Celery Worker and Beat running.
