import { ApiError } from "@/lib/api";
import type { Part } from "@/lib/assistant";
import { endpoint, read, workspaceError, write } from "@/lib/workspaces";

export const workflows = {
  auto: "Automatic routing",
  planning: "Planning Agent",
  monitoring: "Monitoring Agent",
  risk: "Risk Agent",
  knowledge: "Knowledge Agent",
  meeting: "Meeting Agent",
  reporting: "Reporting Agent",
} as const;

export const statuses = {
  queued: "Queued",
  running: "Running",
  waiting_source: "Waiting for meeting analysis",
  waiting_approval: "Waiting for approval",
  completed: "Completed",
  rejected: "Rejected",
  cancelled: "Cancelled",
  expired: "Expired",
  failed: "Failed",
} as const;

export type Workflow = keyof typeof workflows;
export type Run = {
  id: string;
  workflow: Exclude<Workflow, "auto">;
  status: keyof typeof statuses;
  project_id: string | null;
  meeting_id: string | null;
  approval_id: string | null;
  error_code: string | null;
  created_at: string;
  updated_at: string;
};

export type Details = Run & {
  usage_bound: number;
  tools: { tool: string; summary: string }[];
  evidence: { kind: string; id: string }[];
  result: {
    summary?: string;
    project_name?: string;
    health?: string;
    deadline?: string;
    forecast?: string | null;
    completion_percentage?: number;
    risks?: { summary: string; explanation: string }[];
    planning_id?: string;
    questions?: string[];
    meeting_id?: string;
    milestones_complete?: number;
    milestones_total?: number;
    workload_alerts?: number;
    meeting?: {
      title: string;
      summary: string;
      decisions: { text: string; classification: "explicit" | "inferred" }[];
      actions: { title: string; description: string }[];
    };
    github?:
      | { unavailable: true }
      | { repository: string; synced_at: string; open: number; closed: number; drafts: number };
    answer?: { kind: string; parts: Part[] };
  };
  proposal: { kind: "publish_plan" | "mitigate_risk" | "meeting_task"; target: string } | null;
  approval_status: string | null;
  execution: {
    status: string;
    revision: number | null;
    error_code: string | null;
    result: Record<string, string | string[]> | null;
  } | null;
};

function base(workspace: string) {
  return `${endpoint(workspace)}/agents/runs` as const;
}

export function agentError(error: unknown) {
  return error instanceof ApiError && error.detail ? error.detail : workspaceError(error);
}

export const agents = {
  list: (workspace: string, page: number) =>
    read<{ items: Run[]; has_more: boolean }>(`${base(workspace)}?page=${page}`),
  detail: (workspace: string, id: string) => read<Details>(`${base(workspace)}/${id}`),
  launch: (workspace: string, data: object) => write<Run>(base(workspace), data),
};
