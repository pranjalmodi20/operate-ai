-- Optional tenant-scoped DATABASE_URL for the selected revision's Celery worker.
-- Provision operate_worker_business separately as a restricted non-owner.
-- This role executes approved actions but cannot record human decisions.
GRANT USAGE ON SCHEMA public TO operate_worker_business;
GRANT SELECT ON public.users, public.organizations, public.organization_memberships,
  public.organization_settings, public.member_availability, public.member_skills
  TO operate_worker_business;
GRANT UPDATE (id) ON public.organizations TO operate_worker_business;

GRANT SELECT, INSERT, UPDATE ON public.projects, public.tasks TO operate_worker_business;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.project_members, public.milestones,
  public.subtasks TO operate_worker_business;
GRANT SELECT, INSERT, DELETE ON public.task_assignees, public.task_dependencies
  TO operate_worker_business;
GRANT SELECT, DELETE ON public.task_attachments TO operate_worker_business;
GRANT SELECT ON public.task_comments TO operate_worker_business;
GRANT SELECT, INSERT ON public.project_activity_logs, public.task_activity
  TO operate_worker_business;
GRANT INSERT (organization_id, project_id, event_type, subject_id) ON public.domain_events
  TO operate_worker_business;
-- Intelligence readiness probes read the event metadata only.
GRANT SELECT (id, organization_id, project_id, processed_at, dead_at)
  ON public.domain_events TO operate_worker_business;
GRANT EXECUTE ON FUNCTION public.lock_intelligence_project(uuid, uuid),
  public.emit_intelligence_event(uuid, uuid, text, uuid) TO operate_worker_business;
GRANT SELECT ON public.project_health, public.prediction_outcomes, public.prediction_snapshots
  TO operate_worker_business;

GRANT SELECT, INSERT, UPDATE ON public.approval_requests, public.approval_executions,
  public.planning_runs TO operate_worker_business;
GRANT SELECT, INSERT ON public.approval_audit_logs, public.approval_revisions
  TO operate_worker_business;
GRANT SELECT ON public.approval_decisions TO operate_worker_business;
GRANT SELECT ON public.chat_channels, public.chat_channel_members, public.chat_messages,
  public.documents, public.document_versions, public.document_grants, public.document_text,
  public.meetings, public.meeting_participants, public.meeting_transcripts, public.meeting_summaries,
  public.meeting_decisions, public.meeting_jobs, public.meeting_actions, public.rag_sources,
  public.rag_chunks TO operate_worker_business;
GRANT UPDATE (approval_id) ON public.meeting_actions TO operate_worker_business;
GRANT EXECUTE ON FUNCTION public.rag_can_read(uuid, uuid, text, uuid, uuid),
  public.monitor_notice_visible(uuid, uuid, text, uuid) TO operate_worker_business;
GRANT SELECT, UPDATE ON public.agent_runs TO operate_worker_business;
GRANT SELECT ON public.monitor_preferences, public.monitor_jobs, public.monitor_insights,
  public.monitor_reports, public.monitor_usage, public.monitor_snapshots, public.monitor_notices
  TO operate_worker_business;
GRANT UPDATE (approval_id) ON public.monitor_insights TO operate_worker_business;
GRANT SELECT, UPDATE ON public.integration_connections, public.integration_sources
  TO operate_worker_business;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.integration_items TO operate_worker_business;
