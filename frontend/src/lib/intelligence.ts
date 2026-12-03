import { ApiError } from "@/lib/api";
import { projectError } from "@/lib/projects";
import { type TaskStatus } from "@/lib/tasks";
import { endpoint, read } from "@/lib/workspaces";

export type GraphTask = {
  id: string;
  title: string;
  status: TaskStatus;
  layer: number;
  blocked_by: string[];
  critical: boolean;
  slack_minutes: number | null;
  estimated_finish: string | null;
};
export type Risk = {
  code: string;
  severity: "warning" | "high";
  summary: string;
  explanation: string;
  task_ids: string[];
  milestone_ids: string[];
  metrics: Record<string, string | number | null>;
};
export type Report = {
  health: "critical" | "at_risk" | "on_track" | "no_data";
  estimated_completion_date: string | null;
  forecast_minutes: number;
  critical_path: string[];
  blocked_tasks: string[];
  topological_order: string[];
  milestones_completed: number;
  milestones_total: number;
  tasks: GraphTask[];
  edges: { source: string; target: string }[];
  risks: Risk[];
  milestones: { id: string; name: string; status: string; due_date: string }[];
  as_of: string;
  source: "snapshot" | "live";
  calculated_at: string;
  worker_failed: boolean;
  refresh_pending: boolean;
};
export type Impact = {
  task_id: string;
  delay_workdays: number;
  prerequisites: string[];
  dependents: string[];
  upstream: string[];
  downstream: string[];
  baseline_completion: string | null;
  delayed_completion: string | null;
  project_delay_minutes: number;
  affected: {
    task_id: string;
    delay_minutes: number;
    baseline_finish: string | null;
    delayed_finish: string | null;
  }[];
};

function projectEndpoint(workspace: string, project: string) {
  return `${endpoint(workspace)}/projects/${encodeURIComponent(project)}/intelligence` as const;
}

export function insightsPath(workspace: string, project: string) {
  return `/workspaces/${encodeURIComponent(workspace)}/ai-insights?project=${encodeURIComponent(project)}`;
}

export const intelligenceApi = {
  report: (workspace: string, project: string) => read<Report>(projectEndpoint(workspace, project)),
  impact: (workspace: string, project: string, task: string, delay: number) =>
    read<Impact>(
      `${projectEndpoint(workspace, project)}/tasks/${encodeURIComponent(task)}/impact?delay_workdays=${delay}`,
    ),
};

export function intelligenceError(error: unknown) {
  if (error instanceof ApiError && error.code === "intelligence_invalid_graph") {
    return "Dependencies are inconsistent. Review the project’s prerequisite links.";
  }
  return projectError(error);
}

export function workingTime(minutes: number) {
  const amount = Math.abs(minutes);
  const days = Math.floor(amount / 480);
  const hours = Math.floor((amount % 480) / 60);
  const rest = amount % 60;
  const units = [days ? `${days}d` : "", hours ? `${hours}h` : "", rest ? `${rest}m` : ""].filter(
    Boolean,
  );
  return (minutes < 0 ? "−" : "") + (units.join(" ") || "0h");
}
