-- 0017_integrations (debea9c890188bcd5b2479aa34ae0e7134459529).
-- Apply as the schema owner in a single transaction after the target and ACL review.
GRANT CONNECT ON DATABASE operate_neon_compat TO operate_api;
GRANT USAGE ON SCHEMA public TO operate_api;

GRANT SELECT, INSERT ON public.users, public.sessions, public.refresh_tokens,
  public.email_challenges, public.auth_rate_limits TO operate_api;
GRANT UPDATE (name, password_hash, updated_at) ON public.users TO operate_api;
GRANT UPDATE (access_digest, access_expires_at, revoked_at) ON public.sessions TO operate_api;
GRANT UPDATE (used_at) ON public.refresh_tokens, public.email_challenges TO operate_api;
GRANT UPDATE (count, expires_at) ON public.auth_rate_limits TO operate_api;

GRANT SELECT, INSERT ON public.organizations, public.organization_settings,
  public.organization_invitations TO operate_api;
-- SELECT FOR UPDATE requires an UPDATE privilege. The API does not rename organizations.
GRANT UPDATE (name) ON public.organizations TO operate_api;
GRANT UPDATE (description, timezone) ON public.organization_settings TO operate_api;
GRANT UPDATE (decided_at, status) ON public.organization_invitations TO operate_api;
GRANT SELECT, INSERT, DELETE ON public.organization_memberships, public.member_availability,
  public.member_skills TO operate_api;
GRANT UPDATE (role) ON public.organization_memberships TO operate_api;
GRANT UPDATE (weekly_hours) ON public.member_availability TO operate_api;
GRANT INSERT ON public.organization_audit_events TO operate_api;
GRANT SELECT (id, created_at) ON public.organization_audit_events TO operate_api;

GRANT SELECT, INSERT, UPDATE ON public.projects, public.tasks TO operate_api;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.project_members, public.milestones,
  public.subtasks TO operate_api;
GRANT SELECT, INSERT, DELETE ON public.task_assignees, public.task_dependencies,
  public.task_attachments TO operate_api;
GRANT SELECT, INSERT ON public.project_activity_logs, public.task_activity,
  public.task_comments TO operate_api;

-- 0009 invoker triggers write the event columns. Availability and calendar triggers
-- also read task_assignees and projects respectively.
GRANT INSERT (organization_id, project_id, event_type, subject_id)
  ON public.domain_events TO operate_api;
-- Intelligence readiness probes read the event metadata only.
GRANT SELECT (id, organization_id, project_id, processed_at, dead_at)
  ON public.domain_events TO operate_api;
GRANT EXECUTE ON FUNCTION public.lock_intelligence_project(uuid, uuid),
  public.emit_intelligence_event(uuid, uuid, text, uuid) TO operate_api;
-- 0013/0015/0016 definer triggers write indexing, monitor and prediction queues.
-- Their owner supplies queue and sequence privileges.
GRANT SELECT ON public.project_health, public.prediction_snapshots,
  public.prediction_outcomes TO operate_api;

GRANT SELECT, INSERT, UPDATE ON public.approval_requests, public.approval_executions,
  public.planning_runs TO operate_api;
GRANT SELECT, INSERT ON public.approval_audit_logs, public.approval_revisions,
  public.approval_decisions TO operate_api;

GRANT SELECT, INSERT, UPDATE ON public.chat_channels, public.chat_messages,
  public.chat_threads, public.chat_notifications, public.chat_read_receipts TO operate_api;
GRANT SELECT, INSERT, DELETE ON public.chat_channel_members, public.chat_mentions,
  public.chat_reactions TO operate_api;
GRANT SELECT, INSERT ON public.chat_events TO operate_api;

GRANT SELECT, INSERT, UPDATE ON public.documents, public.document_versions,
  public.document_jobs TO operate_api;
GRANT SELECT, INSERT, DELETE ON public.document_grants TO operate_api;
GRANT SELECT, INSERT ON public.document_events TO operate_api;
GRANT SELECT ON public.document_text TO operate_api;

GRANT SELECT, INSERT ON public.meetings, public.meeting_participants, public.meeting_jobs,
  public.meeting_transcripts TO operate_api;
GRANT INSERT ON public.meeting_recordings TO operate_api;
GRANT SELECT ON public.meeting_summaries, public.meeting_decisions, public.meeting_actions
  TO operate_api;
GRANT UPDATE (approval_id) ON public.meeting_actions TO operate_api;

-- RLS visibility functions run as the caller. They read organization_memberships,
-- projects, project_members, tasks, chat_channels, chat_channel_members, documents,
-- document_grants, meetings and meeting_participants using the grants above.
GRANT EXECUTE ON FUNCTION public.rag_can_read(uuid, uuid, text, uuid, uuid),
  public.monitor_notice_visible(uuid, uuid, text, uuid) TO operate_api;
GRANT SELECT ON public.rag_sources, public.rag_chunks TO operate_api;
GRANT SELECT, INSERT ON public.rag_threads, public.rag_turns, public.agent_runs TO operate_api;
GRANT INSERT ON public.agent_jobs TO operate_api;

GRANT SELECT ON public.monitor_preferences, public.monitor_jobs, public.monitor_insights,
  public.monitor_reports, public.monitor_usage, public.monitor_snapshots, public.monitor_notices
  TO operate_api;
GRANT INSERT, UPDATE ON public.monitor_preferences TO operate_api;
GRANT UPDATE (approval_id) ON public.monitor_insights TO operate_api;
GRANT SELECT, INSERT ON public.monitor_receipts TO operate_api;

-- Integration connection/status routes are registered even without a configured provider.
GRANT SELECT, INSERT, DELETE ON public.integration_connections TO operate_api;
GRANT UPDATE (account_label, scopes, credentials, expires_at, status)
  ON public.integration_connections TO operate_api;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.integration_sources TO operate_api;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.integration_items TO operate_api;
GRANT SELECT, INSERT, DELETE ON public.integration_oauth_attempts TO operate_api;
