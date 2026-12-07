import { endpoint, read, write } from "@/lib/workspaces";

export type Severity = "info" | "warning" | "high";
export type Audience = "none" | "project_managers" | "project_members";
export type Period = "daily" | "weekly";

export type Preferences = {
  enabled: boolean;
  events: boolean;
  daily: boolean;
  weekly: boolean;
  hour: number;
  weekday: number;
  audience: Audience;
  minimum_severity: Severity;
  cooldown_hours: number;
  ai_summaries: boolean;
  auto_propose: boolean;
};

export type PreferenceView = {
  preferences: Preferences;
  timezone: string;
  can_edit: boolean;
  can_view_operations: boolean;
  next_daily: string | null;
  next_weekly: string | null;
};

export type Reference = { kind: "project" | "task" | "milestone" | "approval"; id: string };
export type Highlight = {
  code: string;
  title: string;
  severity: Severity;
  evidence: Record<string, number | string | string[] | null>;
  resources: Reference[];
  recommendation: string | null;
  sensitive: boolean;
};
export type Insight = Highlight & {
  id: string;
  explanation: string;
  created_at: string;
  last_seen: string;
  resolved_at: string | null;
  approval_id: string | null;
};

export type Metrics = {
  health: "critical" | "at_risk" | "on_track" | "no_data";
  as_of: string;
  estimated_completion_date: string | null;
  forecast_minutes: number;
  critical_path: string[];
  blocked_tasks: string[];
  milestones_completed: number;
  milestones_total: number;
  total_tasks: number;
  completed_tasks: number;
  progress: number;
  unresolved_approvals: number;
};

export type Snapshot = { id: string; captured_at: string; metrics: Metrics };
export type Report = {
  id: string;
  project_id: string;
  project_name: string;
  kind: Period;
  period_start: string;
  period_end: string;
  created_at: string;
  content: {
    metrics: Metrics;
    highlights: Highlight[];
    progress_delta: number | null;
    resources: Reference[];
    severity: Severity;
    timezone: string;
    summary: string;
    summary_mode: "deterministic" | "ai_prioritized";
    recommended_highlight?: number;
    recommendation?: string | null;
  };
};

export type Notice = {
  id: string;
  subject_id: string;
  kind: "risk" | "update" | Period;
  project_id: string;
  project_name: string;
  title: string;
  created_at: string;
  read_at: string | null;
};

export type Page<T> = { items: T[]; has_more: boolean };
type Operations = {
  job_counts: Record<string, number>;
  errors: Page<{
    id: string;
    kind: string;
    status: string;
    error: string;
    attempts: number;
    updated_at: string;
  }>;
  usage: Page<{
    job_id: string;
    attempt: number;
    provider: string;
    model: string;
    status: string;
    input_tokens: number | null;
    output_tokens: number | null;
    estimated_usd: string | number | null;
    created_at: string;
  }>;
};

function projectRoot(workspace: string, project: string) {
  return `${endpoint(workspace)}/projects/${encodeURIComponent(project)}/monitoring` as const;
}

export const monitoring = {
  preferences: (workspace: string, project: string) =>
    read<PreferenceView>(`${projectRoot(workspace, project)}/preferences`),
  save: (workspace: string, project: string, preferences: Preferences) =>
    write<PreferenceView>(`${projectRoot(workspace, project)}/preferences`, preferences, "PATCH"),
  feed: (
    workspace: string,
    project: string,
    page: number,
    severity: Severity | "",
    insight?: string,
  ) =>
    read<Page<Insight>>(
      `${projectRoot(workspace, project)}/insights?${new URLSearchParams({
        page: String(page),
        ...(severity && { severity }),
        ...(insight && { insight_id: insight }),
      })}`,
    ),
  history: (workspace: string, project: string, page: number) =>
    read<Page<Snapshot>>(`${projectRoot(workspace, project)}/history?page=${page}`),
  reports: (workspace: string, page: number, kind: Period, report?: string) =>
    read<Page<Report>>(
      `${endpoint(workspace)}/monitoring/reports?${new URLSearchParams({
        page: String(page),
        kind,
        ...(report && { report_id: report }),
      })}`,
    ),
  inbox: (workspace: string, page = 1) =>
    read<Page<Notice> & { unread: number }>(
      `${endpoint(workspace)}/monitoring/notifications?page=${page}`,
    ),
  markRead: (workspace: string, id: string) =>
    write<void>(`${endpoint(workspace)}/monitoring/notifications/${encodeURIComponent(id)}/read`),
  operations: (workspace: string, project: string, page: number) =>
    read<Operations>(`${projectRoot(workspace, project)}/operations?page=${page}`),
};
