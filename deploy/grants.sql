-- Apply as the schema owner after Alembic. Provision login credentials separately.
\set ON_ERROR_STOP on
BEGIN;

REVOKE CREATE ON SCHEMA public FROM PUBLIC;

GRANT USAGE ON SCHEMA public TO operate_api, operate_worker_business,
  operate_agent_control, operate_intelligence_worker, operate_document_worker,
  operate_meeting_worker, operate_rag_worker, operate_integration_worker;
GRANT SELECT ON alembic_version TO operate_api;

-- Tenant RLS remains active. The business worker has no session, identity mutation,
-- workspace membership mutation, or reviewer decision grant.
GRANT SELECT, INSERT, UPDATE, DELETE ON users, sessions, refresh_tokens, email_challenges,
  auth_rate_limits, organizations, organization_memberships, organization_invitations,
  organization_settings, member_availability, member_skills TO operate_api;
GRANT SELECT, INSERT ON organization_audit_events TO operate_api;
GRANT SELECT ON users, organizations, organization_memberships, organization_settings,
  member_availability, member_skills TO operate_worker_business;
GRANT UPDATE (id) ON organizations TO operate_worker_business;

GRANT SELECT, INSERT, UPDATE, DELETE ON projects, project_members, milestones, tasks,
  subtasks, task_assignees, task_dependencies TO operate_api, operate_worker_business;
GRANT SELECT, INSERT, UPDATE, DELETE ON task_attachments, task_comments TO operate_api;
GRANT SELECT ON task_comments TO operate_worker_business;
GRANT SELECT, INSERT ON project_activity_logs, task_activity, domain_events
  TO operate_api, operate_worker_business;
GRANT SELECT ON project_health, prediction_outcomes TO operate_api, operate_worker_business;
GRANT SELECT ON prediction_snapshots TO operate_api;

GRANT SELECT, INSERT, UPDATE ON approval_requests, approval_executions, planning_runs
  TO operate_api, operate_worker_business;
GRANT SELECT, INSERT ON approval_audit_logs, approval_revisions
  TO operate_api, operate_worker_business;
GRANT SELECT, INSERT ON approval_decisions TO operate_api;
GRANT SELECT ON approval_decisions TO operate_worker_business;

GRANT SELECT, INSERT, UPDATE, DELETE ON chat_channels, chat_channel_members, chat_messages,
  chat_threads, chat_mentions, chat_reactions, chat_read_receipts, chat_notifications TO operate_api;
GRANT SELECT, INSERT ON chat_events TO operate_api;
GRANT SELECT ON chat_channels, chat_channel_members, chat_messages TO operate_worker_business;
GRANT SELECT, INSERT, UPDATE, DELETE ON documents, document_versions, document_grants TO operate_api;
GRANT SELECT, INSERT ON document_events TO operate_api;
GRANT SELECT, INSERT, UPDATE ON document_jobs TO operate_api;
GRANT SELECT ON document_text TO operate_api;
GRANT SELECT ON documents, document_versions, document_grants, document_text TO operate_worker_business;

GRANT SELECT, INSERT, UPDATE, DELETE ON meetings, meeting_participants, meeting_recordings,
  meeting_transcripts, meeting_summaries, meeting_decisions, meeting_jobs, meeting_actions TO operate_api;
GRANT SELECT ON meetings, meeting_participants, meeting_transcripts, meeting_summaries,
  meeting_decisions, meeting_jobs TO operate_worker_business;
GRANT UPDATE (id) ON meetings TO operate_worker_business;
GRANT SELECT, UPDATE ON meeting_actions TO operate_worker_business;
GRANT SELECT ON rag_sources, rag_chunks TO operate_api, operate_worker_business;
GRANT SELECT, INSERT, UPDATE, DELETE ON rag_threads, rag_turns TO operate_api, operate_worker_business;

GRANT SELECT, INSERT ON agent_runs TO operate_api;
GRANT INSERT ON agent_jobs TO operate_api;
GRANT SELECT, UPDATE ON agent_runs TO operate_worker_business;
GRANT USAGE ON SCHEMA agent_checkpoints TO operate_agent_control;
GRANT SELECT, UPDATE (done, lease, attempts, available_at) ON agent_jobs TO operate_agent_control;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA agent_checkpoints TO operate_agent_control;

GRANT SELECT ON monitor_preferences, monitor_jobs, monitor_insights, monitor_reports,
  monitor_usage, monitor_snapshots, monitor_notices TO operate_api, operate_worker_business;
GRANT INSERT, UPDATE ON monitor_preferences TO operate_api;
GRANT UPDATE (approval_id) ON monitor_insights TO operate_api, operate_worker_business;
GRANT SELECT, INSERT ON monitor_receipts TO operate_api;

GRANT SELECT, INSERT, UPDATE, DELETE ON integration_connections,
  integration_sources, integration_items TO operate_api, operate_worker_business;
GRANT SELECT, INSERT, DELETE ON integration_oauth_attempts TO operate_api;
GRANT EXECUTE ON FUNCTION public.queue_github_delivery(uuid, bigint, bigint) TO operate_api;
GRANT EXECUTE ON FUNCTION public.integration_due_sources() TO operate_integration_worker;
GRANT EXECUTE ON FUNCTION public.defer_integration_source(uuid) TO operate_integration_worker;

GRANT SELECT ON projects, tasks, subtasks, task_assignees, task_dependencies, milestones,
  organization_settings, member_availability, prediction_schedule, prediction_outcomes,
  monitor_preferences TO operate_intelligence_worker;
GRANT SELECT (id, organization_id, user_id, role) ON organization_memberships
  TO operate_intelligence_worker;
GRANT SELECT (organization_id, project_id, membership_id, role) ON project_members
  TO operate_intelligence_worker;
GRANT SELECT (id, organization_id, project_id, status, created_at, expires_at)
  ON approval_requests TO operate_intelligence_worker;
GRANT SELECT, INSERT, UPDATE ON domain_events, project_health, monitor_jobs, monitor_insights,
  monitor_reports, monitor_usage TO operate_intelligence_worker;
GRANT SELECT, INSERT ON monitor_snapshots, monitor_notices, prediction_snapshots
  TO operate_intelligence_worker;
GRANT UPDATE (next_daily, next_weekly) ON monitor_preferences TO operate_intelligence_worker;
GRANT UPDATE (next_at) ON prediction_schedule TO operate_intelligence_worker;

GRANT SELECT, UPDATE (id) ON documents TO operate_document_worker;
GRANT SELECT, UPDATE ON document_jobs, document_versions TO operate_document_worker;
GRANT SELECT, INSERT, DELETE ON document_text TO operate_document_worker;
GRANT SELECT, INSERT ON document_events TO operate_document_worker;
GRANT SELECT ON organization_memberships, project_members, projects, document_grants
  TO operate_document_worker;

GRANT SELECT, UPDATE ON meeting_jobs TO operate_meeting_worker;
GRANT SELECT, DELETE ON meeting_recordings TO operate_meeting_worker;
GRANT SELECT, INSERT ON meeting_transcripts, meeting_summaries, meeting_decisions, meeting_actions
  TO operate_meeting_worker;
GRANT SELECT ON meetings, meeting_participants, organization_memberships, projects,
  project_members TO operate_meeting_worker;

GRANT SELECT, UPDATE ON rag_sources TO operate_rag_worker;
GRANT SELECT, INSERT, DELETE ON rag_chunks TO operate_rag_worker;
GRANT SELECT ON projects, project_members, organization_memberships, tasks, task_comments,
  chat_messages, chat_channels, chat_channel_members, documents, document_versions, document_text,
  document_grants, meetings, meeting_transcripts, meeting_participants TO operate_rag_worker;

COMMIT;
