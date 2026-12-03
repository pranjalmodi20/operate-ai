import { ApiError, apiRequest, apiResponse } from "@/lib/api";
import { authorized, requestCsrfToken } from "@/lib/auth";
import { type Priority, projectError, projectPath } from "@/lib/projects";
import { endpoint, read, write } from "@/lib/workspaces";

export const taskStatuses = {
  backlog: "Backlog",
  todo: "To Do",
  in_progress: "In Progress",
  in_review: "In Review",
  done: "Done",
} as const;

export type TaskStatus = keyof typeof taskStatuses;

export type TaskFields = {
  title: string;
  description: string;
  status: TaskStatus;
  priority: Priority;
  estimated_minutes: number | null;
  start_date: string | null;
  due_date: string | null;
  completion_percentage: number | null;
  assignee_ids: string[];
  dependency_ids: string[];
};

export type Task = Omit<TaskFields, "assignee_ids" | "dependency_ids" | "completion_percentage"> & {
  id: string;
  project_id: string;
  completion_percentage: number;
  version: number;
  created_at: string;
  updated_at: string;
};

export type TaskListItem = Task & { project_name: string };
export type TaskFilters = {
  status?: TaskStatus | "";
  priority?: Priority | "";
  mine?: boolean;
  due_from?: string;
  due_to?: string;
  page?: number;
  page_size?: number;
};
export type TaskPage = { items: TaskListItem[]; has_more: boolean };
export type Subtask = { id: string; title: string; completed: boolean };
export type TaskOption = { id: string; title: string };
export type Comment = { id: string; author_name: string; body: string; created_at: string };
export type Attachment = { id: string; filename: string; size: number; created_at: string };
export type Activity = {
  id: string;
  actor_name: string;
  action: string;
  previous_value: string | null;
  next_value: string | null;
  subject_membership_id: string | null;
  created_at: string;
};
export type TaskDetails = TaskListItem & {
  assignee_ids: string[];
  dependencies: TaskOption[];
  subtasks: Subtask[];
  comments: Comment[];
  attachments: Attachment[];
  activity: Activity[];
};

function collection(organization: string, project?: string) {
  const base = endpoint(organization);
  return project
    ? (`${base}/projects/${encodeURIComponent(project)}/tasks` as const)
    : (`${base}/tasks` as const);
}

function item(organization: string, project: string, id: string) {
  return `${collection(organization, project)}/${encodeURIComponent(id)}` as const;
}

export function taskLink(organization: string, project: string, taskId: string) {
  return `${projectPath(organization, project)}?tab=tasks&task=${encodeURIComponent(taskId)}`;
}

export const taskApi = {
  list: (organization: string, project: string | undefined, filters: TaskFilters) => {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(filters))
      if (value !== undefined && value !== "") query.set(key, String(value));
    return read<TaskPage>(`${collection(organization, project)}?${query}`);
  },
  details: (organization: string, project: string, id: string) =>
    read<TaskDetails>(item(organization, project, id)),
  options: (organization: string, project: string, query: string) =>
    read<TaskOption[]>(
      `${collection(organization, project)}/dependency-options?q=${encodeURIComponent(query)}`,
    ),
  create: (organization: string, project: string, data: TaskFields) =>
    write<Task>(collection(organization, project), data),
  update: (
    organization: string,
    project: string,
    id: string,
    data: TaskFields & { version: number },
  ) => write<Task>(item(organization, project, id), data, "PATCH"),
  status: (organization: string, project: string, task: Task, status: TaskStatus) =>
    write<Task>(
      `${item(organization, project, task.id)}/status`,
      { status, version: task.version },
      "PATCH",
    ),
  remove: (organization: string, project: string, task: Task) =>
    write<void>(
      `${item(organization, project, task.id)}?version=${task.version}`,
      undefined,
      "DELETE",
    ),
  subtask: (
    organization: string,
    project: string,
    id: string,
    data: Omit<Subtask, "id">,
    subId?: string,
  ) =>
    write<Subtask>(
      `${item(organization, project, id)}/subtasks${subId ? `/${subId}` : ""}`,
      data,
      subId ? "PATCH" : "POST",
    ),
  removeSubtask: (organization: string, project: string, id: string, subId: string) =>
    write<void>(`${item(organization, project, id)}/subtasks/${subId}`, undefined, "DELETE"),
  comment: (organization: string, project: string, id: string, body: string) =>
    write<Comment>(`${item(organization, project, id)}/comments`, { body }),
  attach: (organization: string, project: string, id: string, file: File) =>
    authorized(async () =>
      apiRequest(
        `${item(organization, project, id)}/attachments?filename=${encodeURIComponent(file.name)}`,
        (payload) => payload as Attachment,
        {
          method: "POST",
          credentials: "include",
          body: file,
          headers: {
            "Content-Type": "application/octet-stream",
            "X-CSRF-Token": await requestCsrfToken(),
          },
        },
      ),
    ),
  attachment: (organization: string, project: string, id: string, attachmentId: string) =>
    authorized(async () => {
      const result = await apiResponse(
        `${item(organization, project, id)}/attachments/${attachmentId}`,
        { credentials: "include" },
      );
      return result.blob();
    }),
  removeAttachment: (organization: string, project: string, id: string, attachmentId: string) =>
    write<void>(
      `${item(organization, project, id)}/attachments/${attachmentId}`,
      undefined,
      "DELETE",
    ),
};

const messages: Record<string, string> = {
  task_invalid_assignee: "Choose assignees from this project’s members.",
  task_invalid_dependency: "Choose active prerequisites from this project.",
  task_dependency_self: "A task cannot depend on itself.",
  task_dependency_cycle: "This prerequisite would create a dependency cycle.",
  task_invalid_completion: "Use 100% only for tasks marked Done.",
  task_invalid_dates: "Choose an end date on or after the start date.",
  task_attachment_size: "Choose a file up to 5 MiB.",
  task_attachment_empty: "Choose a non-empty file.",
  task_attachment_name: "Choose a file with a valid filename.",
  task_attachment_limit:
    "Remove a file before adding another. Each task allows up to 10 attachments.",
};

export function taskError(error: unknown) {
  return (
    (error instanceof ApiError && error.code ? messages[error.code] : undefined) ??
    projectError(error)
  );
}
