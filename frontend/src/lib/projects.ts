import { ApiError } from "@/lib/api";
import { workspacePath } from "@/lib/workspace-navigation";
import { endpoint, read, workspaceError, write } from "@/lib/workspaces";

export const priorities = { low: "Low", normal: "Normal", high: "High", urgent: "Urgent" } as const;
export const projectStatuses = {
  planned: "Planned",
  active: "Active",
  on_hold: "On hold",
  completed: "Completed",
} as const;
export const milestoneStatuses = {
  planned: "Planned",
  in_progress: "In progress",
  completed: "Completed",
} as const;
export const projectRoles = { owner: "Owner", editor: "Editor", viewer: "Viewer" } as const;

export type Priority = keyof typeof priorities;
export type ProjectStatus = keyof typeof projectStatuses;
export type MilestoneStatus = keyof typeof milestoneStatuses;
export type ProjectRole = keyof typeof projectRoles;
export type AssignableProjectRole = Exclude<ProjectRole, "owner">;

export type ProjectInput = {
  name: string;
  description: string;
  start_date: string;
  deadline: string;
  priority: Priority;
  status: ProjectStatus;
};

export type Project = ProjectInput & {
  id: string;
  organization_id: string;
  owner_membership_id: string;
  owner_name: string;
  archived_at: string | null;
  version: number;
  created_at: string;
  updated_at: string;
};

export type ProjectMember = {
  membership_id: string;
  name: string;
  email: string;
  role: ProjectRole;
};
export type MilestoneInput = {
  name: string;
  description: string;
  due_date: string;
  status: MilestoneStatus;
};
export type Milestone = MilestoneInput & {
  id: string;
  version: number;
  updated_at: string;
  created_at: string;
};
export type ProjectActivity = {
  id: string;
  actor_name: string;
  action: string;
  target_name: string;
  occurred_at: string;
};
export type ProjectDetails = Project & {
  task_progress: { total: number; completed: number; percentage: number };
  access: ProjectRole;
  members: ProjectMember[];
  milestones: Milestone[];
  activity: ProjectActivity[];
};
export type ProjectFilters = {
  q: string;
  status: string;
  priority: string;
  archive: string;
  sort: string;
  page: number;
};
type ProjectPage = { items: Project[]; total: number; page: number; page_size: number };

function collection(workspaceId: string) {
  return `${endpoint(workspaceId)}/projects` as const;
}

function item(workspaceId: string, id: string) {
  return `${collection(workspaceId)}/${encodeURIComponent(id)}` as const;
}

export function projectPath(workspaceId: string, id?: string) {
  const base = workspacePath(workspaceId, "projects");
  return id ? `${base}/${encodeURIComponent(id)}` : base;
}

export const projects = {
  list: (workspaceId: string, filters: ProjectFilters) => {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value !== "") query.set(key, String(value));
    }
    return read<ProjectPage>(`${collection(workspaceId)}?${query}`);
  },
  create: (workspaceId: string, data: ProjectInput) =>
    write<Project>(collection(workspaceId), data),
  details: (workspaceId: string, id: string) => read<ProjectDetails>(item(workspaceId, id)),
  update: (
    workspaceId: string,
    id: string,
    data: ProjectInput & { version: number; owner_membership_id?: string },
  ) => write<Project>(item(workspaceId, id), data, "PATCH"),
  archive: (workspaceId: string, id: string, version: number, archived: boolean) =>
    write<Project>(`${item(workspaceId, id)}/archive`, { version, archived }, "PATCH"),
  saveMember: (
    workspaceId: string,
    id: string,
    membershipId: string,
    role: AssignableProjectRole,
  ) =>
    write<ProjectMember>(
      `${item(workspaceId, id)}/members/${encodeURIComponent(membershipId)}`,
      { role },
      "PATCH",
    ),
  removeMember: (workspaceId: string, id: string, membershipId: string) =>
    write<void>(
      `${item(workspaceId, id)}/members/${encodeURIComponent(membershipId)}`,
      undefined,
      "DELETE",
    ),
  addMilestone: (workspaceId: string, id: string, data: MilestoneInput) =>
    write<Milestone>(`${item(workspaceId, id)}/milestones`, data),
  updateMilestone: (
    workspaceId: string,
    id: string,
    milestone: string,
    data: MilestoneInput & { version: number },
  ) =>
    write<Milestone>(
      `${item(workspaceId, id)}/milestones/${encodeURIComponent(milestone)}`,
      data,
      "PATCH",
    ),
  removeMilestone: (workspaceId: string, id: string, milestone: Milestone) =>
    write<void>(
      `${item(workspaceId, id)}/milestones/${encodeURIComponent(milestone.id)}?version=${milestone.version}`,
      undefined,
      "DELETE",
    ),
};

const messages: Record<string, string> = {
  project_archived: "Restore this project before making changes.",
  project_version_conflict: "This item changed. Reload the project before saving.",
  milestones_outside_project_dates:
    "The project dates must include all existing milestone deadlines.",
  milestone_outside_project_dates: "Choose a date within the project timeline.",
  owner_must_be_project_member: "Add this person to the project before transferring ownership.",
};

export function projectError(error: unknown) {
  return (
    (error instanceof ApiError && error.code ? messages[error.code] : undefined) ??
    workspaceError(error)
  );
}

export function formatProjectDate(value: string) {
  return new Intl.DateTimeFormat("en", { dateStyle: "medium", timeZone: "UTC" }).format(
    new Date(value),
  );
}
