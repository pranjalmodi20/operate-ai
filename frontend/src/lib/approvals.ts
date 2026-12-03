import { ApiError } from "@/lib/api";
import { endpoint, read, write } from "@/lib/workspaces";
import { projectError } from "@/lib/projects";

export const approvalStatuses = {
  pending: "Pending",
  approved: "Approved",
  rejected: "Rejected",
  changes_requested: "Changes requested",
  expired: "Expired",
  cancelled: "Cancelled",
} as const;

export const executionStatuses = {
  not_started: "Not started",
  executing: "Executing",
  executed: "Executed",
  failed: "Failed",
} as const;

const actionTitles: Record<string, string> = {
  workspace_plan_publish: "Publish new AI project",
  project_plan_publish: "Publish project plan",
  task_create: "Create task",
  task_reassign: "Reassign task",
  task_deadline: "Change task deadline",
  task_priority: "Change task priority",
  task_dependencies: "Change task dependencies",
  project_reschedule: "Reschedule project",
  project_priority: "Change project priority",
  task_delete: "Delete task",
  milestone_delete: "Delete milestone",
  project_archive: "Change project archive status",
};

export function approvalTitle(action: string) {
  return actionTitles[action] ?? action.replaceAll("_", " ");
}

type Json = string | number | boolean | null | Json[] | { [key: string]: Json };
export type Payload = Record<string, Json>;
export type ApprovalStatus = keyof typeof approvalStatuses;
type ExecutionStatus = keyof typeof executionStatuses;

export type ApprovalSummary = {
  id: string;
  organization_id: string;
  project_id: string | null;
  project_name: string;
  agent_name: string;
  action_type: string;
  status: ApprovalStatus;
  execution_status: ExecutionStatus;
  current_revision: number;
  expires_at: string;
  created_at: string;
  updated_at: string;
};

export type ResourceReference = {
  id: string;
  kind: "project" | "task" | "milestone" | "project_member" | "planning_draft";
  label: string;
  version?: number;
};
export type ApprovalDetail = ApprovalSummary & {
  target_id: string;
  consequence: string;
  revision: {
    revision: number;
    digest: string;
    payload: Payload;
    original_state: Payload;
    reasoning: string;
    evidence: ResourceReference[];
    affected_resources: ResourceReference[];
    resource_version: number;
    policy_version: number;
  };
  decisions: {
    revision: number;
    reviewer_name: string;
    kind: ApprovalStatus;
    reason: string | null;
    created_at: string;
  }[];
  audit: { id: string; event: string; code: string | null; revision: number; created_at: string }[];
  execution: {
    status: ExecutionStatus;
    result: Payload | null;
    error_code: string | null;
    started_at: string | null;
    finished_at: string | null;
  };
  can_review: boolean;
  can_modify: boolean;
  can_cancel: boolean;
};

function collection(workspace: string) {
  return `${endpoint(workspace)}/approvals` as const;
}

function item(workspace: string, id: string) {
  return `${collection(workspace)}/${encodeURIComponent(id)}` as const;
}

export const approvalApi = {
  list: (workspace: string, status: ApprovalStatus | "", page: number) => {
    const params = new URLSearchParams({ page: String(page) });
    if (status) params.set("status", status);
    return read<{ items: ApprovalSummary[]; has_more: boolean }>(
      `${collection(workspace)}?${params}`,
    );
  },
  detail: (workspace: string, id: string) => read<ApprovalDetail>(item(workspace, id)),
  decide: (
    row: ApprovalDetail,
    action: "approve" | "reject" | "request-changes" | "cancel",
    reason?: string,
  ) =>
    write<ApprovalDetail>(`${item(row.organization_id, row.id)}/${action}`, {
      digest: row.revision.digest,
      ...(reason && { reason }),
    }),
  revise: (row: ApprovalDetail, payload: Payload, reasoning: string) =>
    write<ApprovalDetail>(
      `${item(row.organization_id, row.id)}/revision`,
      { digest: row.revision.digest, payload, reasoning },
      "PATCH",
    ),
};

const conflicts: Record<string, string> = {
  approval_revision_conflict:
    "The reviewed revision changed. Reload the request and review it again.",
  approval_state_conflict: "This decision is unavailable in the current state. Reload the request.",
  approval_expired: "The approval request expired.",
  approval_payload_invalid: "The proposed fields are invalid for this action.",
  approval_stale: "The affected resources changed after submission. Request a fresh proposal.",
  approval_permissions_changed: "The requester’s project permissions changed before execution.",
  approval_execution_failed: "Execution failed. The proposed changes were rolled back.",
  workspace_permission_denied: "Your current role cannot take this approval action.",
};

export function executionError(code: string) {
  return (
    conflicts[code] ??
    "A project or task rule prevented execution. The proposed changes were rolled back."
  );
}

export function approvalError(error: unknown) {
  return (
    (error instanceof ApiError && error.code ? conflicts[error.code] : undefined) ??
    projectError(error)
  );
}

export function approvalPath(workspace: string, id: string) {
  return `/workspaces/${encodeURIComponent(workspace)}/approval-center?approval=${encodeURIComponent(id)}`;
}
