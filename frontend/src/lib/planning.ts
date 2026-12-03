import { ApiError } from "@/lib/api";
import { authorized, cookieMutation } from "@/lib/auth";
import { type Priority, projectError } from "@/lib/projects";
import { endpoint, read, write } from "@/lib/workspaces";

export type Brief = {
  brief: string;
  start_date: string | null;
  deadline: string | null;
  team_size: number | null;
  member_ids: string[];
  business_requirements: string;
  constraints: string;
  priorities: string;
  clarifications: string;
};
export type TeamMember = {
  ref: string;
  membership_id: string;
  name: string;
  skills: string[];
  weekly_hours: number | null;
};
export type Milestone = {
  name: string;
  description: string;
  due_date: string;
  acceptance_criteria: string[];
};
export type PlannedTask = {
  key: string;
  title: string;
  description: string;
  priority: Priority;
  start_date: string;
  due_date: string;
  estimated_hours: number;
  required_skills: string[];
  assignee_ref: string | null;
  dependency_keys: string[];
  subtasks: string[];
  acceptance_criteria: string[];
};
export type Plan = {
  project_name: string;
  objectives: string[];
  requirements: string[];
  assumptions: string[];
  missing_information: string[];
  milestones: Milestone[];
  tasks: PlannedTask[];
  risks: { risk: string; mitigation: string }[];
  acceptance_criteria: string[];
};
export type Run = {
  id: string;
  approval_id: string | null;
  version: number;
  status: "running" | "clarification" | "draft" | "failed";
  input: Brief;
  team: TeamMember[];
  plan: Plan | null;
  questions: string[];
  error_code: string | null;
  provider: string | null;
  model: string | null;
  prompt_version: string;
  created_at: string;
  usage: {
    attempts: number;
    input_tokens: number | null;
    output_tokens: number | null;
    complete: boolean;
    estimated_usd: string | null;
  };
};

type RunSummary = Pick<Run, "id" | "status" | "approval_id" | "created_at"> & {
  project_name: string | null;
};

function urls(workspace: string) {
  const base = endpoint(workspace);
  return { team: `${base}/planning/team` as const, runs: `${base}/planning/runs` as const };
}
export function plannerPath(workspace: string, run?: string) {
  return `/workspaces/${encodeURIComponent(workspace)}/projects/plan${run ? `?run=${encodeURIComponent(run)}` : ""}`;
}
export const planningApi = {
  recent: (workspace: string) => read<RunSummary[]>(urls(workspace).runs),
  team: (workspace: string, query: string, cursor?: string) => {
    const params = new URLSearchParams({ q: query });
    if (cursor) params.set("cursor", cursor);
    return read<{ items: TeamMember[]; next_cursor: string | null }>(
      `${urls(workspace).team}?${params}`,
    );
  },
  run: (workspace: string, id: string) =>
    read<Run>(`${urls(workspace).runs}/${encodeURIComponent(id)}`),
  generate: (workspace: string, data: Brief) =>
    authorized(() =>
      cookieMutation(urls(workspace).runs, (result) => result as Run, data, "POST", 55000),
    ),
  save: (workspace: string, run: Run, plan: Plan) =>
    write<Run>(`${urls(workspace).runs}/${run.id}`, { plan, version: run.version }, "PATCH"),
  submit: (workspace: string, run: Run) =>
    write<{ approval_id: string }>(`${urls(workspace).runs}/${run.id}/submit`, {
      version: run.version,
    }),
};

const messages: Record<string, string> = {
  planner_provider_configuration:
    "The workspace planner needs a configured server-side provider and model.",
  planner_timeout: "The planning provider timed out. Try again when it is available.",
  planner_unavailable: "The planning provider is unavailable. Try again shortly.",
  planner_rate_limited: "The provider is rate limited. Wait before trying again.",
  planner_invalid_output:
    "The provider returned a draft that failed validation. Add constraints or simplify the request and try again.",
  planner_roster_changed: "Team skills or availability changed. Generate a fresh draft.",
  planner_invalid_roster: "Select active members from this workspace.",
  planner_version_conflict:
    "The draft was saved or submitted elsewhere. Reopen it to review the latest version.",
  rate_limited: "The workspace or account reached its planning limit. Try again later.",
};
export function planningFailure(code: string | null) {
  return (code && messages[code]) || "Planning could not be completed.";
}
export function planningError(error: unknown) {
  if (error instanceof ApiError && error.code) {
    if (error.code === "planner_invalid_plan" && error.detail) return error.detail;
    if (messages[error.code]) return messages[error.code];
  }
  return projectError(error);
}
