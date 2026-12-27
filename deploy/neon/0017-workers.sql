-- 0017_integrations optional worker ACLs. Apply only the block for an enabled
-- worker, in a transaction as the schema owner. Bootstrap logins separately.
-- The exact role names below are referenced by RLS. No runtime role owns objects.
-- Grant database CONNECT separately to enabled roles when PUBLIC CONNECT is absent.

-- Documents. Parent-row locking needs a column UPDATE privilege. Child
-- policies reference documents, project membership and document grants.
GRANT USAGE ON SCHEMA public TO operate_document_worker;
GRANT SELECT, UPDATE (id) ON public.documents TO operate_document_worker;
GRANT SELECT, UPDATE ON public.document_jobs, public.document_versions
  TO operate_document_worker;
GRANT SELECT, INSERT, DELETE ON public.document_text TO operate_document_worker;
GRANT INSERT ON public.document_events TO operate_document_worker;
GRANT SELECT (id, created_at) ON public.document_events TO operate_document_worker;
GRANT SELECT ON public.organization_memberships, public.project_members, public.projects,
  public.document_grants TO operate_document_worker;

-- Intelligence, scheduled monitoring and prediction capture. Preserve the
-- projection used by visibility policies and the forced-RLS membership fence.
GRANT USAGE ON SCHEMA public TO operate_intelligence_worker;
GRANT SELECT ON public.projects, public.tasks, public.subtasks, public.task_assignees,
  public.task_dependencies, public.milestones, public.organization_settings,
  public.member_availability, public.prediction_schedule, public.prediction_outcomes,
  public.monitor_preferences TO operate_intelligence_worker;
GRANT SELECT (id, organization_id, user_id, role) ON public.organization_memberships
  TO operate_intelligence_worker;
GRANT SELECT (organization_id, project_id, membership_id, role) ON public.project_members
  TO operate_intelligence_worker;
GRANT SELECT (id, organization_id, project_id, status, created_at, expires_at)
  ON public.approval_requests TO operate_intelligence_worker;
GRANT SELECT, INSERT, UPDATE ON public.domain_events, public.project_health, public.monitor_jobs,
  public.monitor_insights, public.monitor_reports, public.monitor_usage TO operate_intelligence_worker;
GRANT SELECT, INSERT ON public.monitor_snapshots, public.monitor_notices,
  public.prediction_snapshots TO operate_intelligence_worker;
GRANT UPDATE (next_daily, next_weekly) ON public.monitor_preferences TO operate_intelligence_worker;
GRANT UPDATE (next_at) ON public.prediction_schedule TO operate_intelligence_worker;
GRANT EXECUTE ON FUNCTION public.lock_intelligence_project(uuid, uuid),
  public.monitor_notice_visible(uuid, uuid, text, uuid) TO operate_intelligence_worker;

-- Meeting analysis. Ingest is handled by the API. Analysis claims a job,
-- writes results, and deletes the transient recording.
GRANT USAGE ON SCHEMA public TO operate_meeting_worker;
GRANT SELECT, UPDATE ON public.meeting_jobs TO operate_meeting_worker;
GRANT SELECT, DELETE ON public.meeting_recordings TO operate_meeting_worker;
GRANT SELECT, INSERT ON public.meeting_transcripts, public.meeting_summaries,
  public.meeting_decisions, public.meeting_actions TO operate_meeting_worker;
GRANT SELECT ON public.meetings, public.meeting_participants, public.organization_memberships,
  public.projects, public.project_members TO operate_meeting_worker;

-- Retrieval indexer. Source-reading grants are required by RLS predicates and
-- source loading. The worker updates the index only.
GRANT USAGE ON SCHEMA public TO operate_rag_worker;
GRANT SELECT, UPDATE ON public.rag_sources TO operate_rag_worker;
GRANT SELECT, INSERT, DELETE ON public.rag_chunks TO operate_rag_worker;
GRANT SELECT ON public.projects, public.project_members, public.organization_memberships,
  public.tasks, public.task_comments, public.chat_messages, public.chat_channels,
  public.chat_channel_members, public.documents, public.document_versions, public.document_text,
  public.document_grants, public.meetings, public.meeting_transcripts, public.meeting_participants
  TO operate_rag_worker;
GRANT EXECUTE ON FUNCTION public.rag_can_read(uuid, uuid, text, uuid, uuid)
  TO operate_rag_worker;

-- Agent control. LangGraph uses these three precreated checkpoint relations.
-- The checkpoint schema migration ledger is owned by the migrator.
GRANT USAGE ON SCHEMA public, agent_checkpoints TO operate_agent_control;
GRANT SELECT, UPDATE (done, lease, attempts, available_at) ON public.agent_jobs
  TO operate_agent_control;
GRANT SELECT, INSERT, UPDATE ON agent_checkpoints.checkpoints,
  agent_checkpoints.checkpoint_writes TO operate_agent_control;
GRANT SELECT, INSERT ON agent_checkpoints.checkpoint_blobs TO operate_agent_control;

-- Integration scheduler. Due-source lookup and deferral are SECURITY DEFINER.
GRANT USAGE ON SCHEMA public TO operate_integration_worker;
GRANT EXECUTE ON FUNCTION public.integration_due_sources(),
  public.defer_integration_source(uuid) TO operate_integration_worker;
