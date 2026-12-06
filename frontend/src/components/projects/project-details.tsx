"use client";

import { ArrowLeft, CalendarDays, Flag, UsersRound } from "lucide-react";
import Link from "next/link";
import { useCallback, useState } from "react";

import { Feedback } from "@/components/auth/fields";
import { ConfirmProjectAction, MilestoneDialog } from "@/components/projects/project-actions";
import { ProjectForm, selectClass } from "@/components/projects/project-form";
import { ProjectPeople } from "@/components/projects/project-people";
import { ProjectTasks } from "@/components/tasks/task-views";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { useAction, useLoad } from "@/components/workspaces/requests";
import { useWorkspace } from "@/components/workspaces/workspace-shell";
import { workspacePath } from "@/lib/workspace-navigation";
import { insightsPath } from "@/lib/intelligence";
import {
  formatProjectDate,
  milestoneStatuses,
  priorities,
  type ProjectDetails,
  projectError,
  projectPath,
  projects,
  projectStatuses,
} from "@/lib/projects";

const tabs = {
  overview: "Overview",
  tasks: "Tasks",
  members: "Members",
  milestones: "Milestones",
  settings: "Settings",
} as const;
const activityLabels: Record<string, string> = {
  "project.created": "created the project",
  "project.updated": "updated project settings",
  "project.archived": "archived the project",
  "project.restored": "restored the project",
  "project.owner_changed": "transferred ownership to",
  "member.added": "added",
  "member.role_updated": "changed project access for",
  "member.removed": "removed",
  "milestone.created": "added a milestone",
  "milestone.updated": "updated a milestone",
  "milestone.removed": "removed a milestone",
};

function Overview({ project }: { project: ProjectDetails }) {
  const completed = project.milestones.filter(
    (milestone) => milestone.status === "completed",
  ).length;
  const stats = [
    {
      label: "Milestones complete",
      value: `${completed} / ${project.milestones.length}`,
      Icon: Flag,
    },
    { label: "Project members", value: project.members.length, Icon: UsersRound },
    { label: "Deadline", value: formatProjectDate(project.deadline), Icon: CalendarDays },
  ];
  const details = [
    ["Owner", project.owner_name],
    ["Priority", priorities[project.priority]],
    ["Start date", formatProjectDate(project.start_date)],
    ["Last activity", formatProjectDate(project.updated_at)],
  ];
  return (
    <div className="grid gap-5">
      <div className="grid gap-3 sm:grid-cols-3">
        {stats.map(({ label, value, Icon }) => (
          <Card key={label} className="p-5">
            <Icon className="mb-3 size-4 text-primary" aria-hidden="true" />
            <p className="text-sm text-muted-foreground">{label}</p>
            <p className="mt-1 text-xl font-semibold">{value}</p>
          </Card>
        ))}
      </div>
      <Card className="grid gap-3 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-semibold">Task progress</h2>
          <Link
            className="text-sm font-medium text-primary hover:underline"
            href={projectPath(project.organization_id, project.id) + "?tab=tasks"}
          >
            View tasks
          </Link>
        </div>
        {project.task_progress.total ? (
          <>
            <p className="text-sm text-muted-foreground">
              {project.task_progress.completed} of {project.task_progress.total} tasks done ·{" "}
              {project.task_progress.percentage}% overall
            </p>
            <progress
              aria-label="Project task progress"
              className="h-2 w-full accent-primary"
              value={project.task_progress.percentage}
              max={100}
            />
          </>
        ) : (
          <p className="text-sm text-muted-foreground">No tasks yet.</p>
        )}
      </Card>
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Card className="p-5">
          <h2 className="font-semibold">Project details</h2>
          <p className="mt-3 text-sm leading-6 wrap-anywhere whitespace-pre-wrap text-muted-foreground">
            {project.description || "No description added."}
          </p>
          <dl className="mt-5 grid gap-4 border-t pt-4 sm:grid-cols-2">
            {details.map(([label, value]) => (
              <div key={label} className="min-w-0">
                <dt className="text-xs text-muted-foreground">{label}</dt>
                <dd className="mt-1 text-sm font-medium wrap-anywhere">{value}</dd>
              </div>
            ))}
          </dl>
        </Card>
        <Card className="p-5">
          <h2 className="font-semibold">Recent activity</h2>
          {project.activity.length ? (
            <ul className="mt-2 divide-y">
              {project.activity.map((event) => (
                <li key={event.id} className="py-3 text-sm wrap-anywhere">
                  <span className="font-medium">{event.actor_name}</span>{" "}
                  {activityLabels[event.action] ?? "updated the project"}
                  <span className="block text-muted-foreground">
                    {event.target_name} ·{" "}
                    <time dateTime={event.occurred_at}>{formatProjectDate(event.occurred_at)}</time>
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-sm text-muted-foreground">No activity recorded yet.</p>
          )}
        </Card>
      </div>
    </div>
  );
}

type ProjectPanelProps = { project: ProjectDetails; onChange: (message: string) => void };

function Milestones({ project, onChange }: ProjectPanelProps) {
  const { organization_id: organization, id } = project;
  const canEdit = project.access !== "viewer" && !project.archived_at;
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b p-5">
        <h2 className="font-semibold">Milestones</h2>
        {canEdit && (
          <MilestoneDialog
            project={project}
            onSave={async (data) => {
              await projects.addMilestone(organization, id, data);
              onChange("Milestone added.");
            }}
          />
        )}
      </div>
      {project.milestones.length ? (
        <ul className="divide-y">
          {project.milestones.map((milestone) => (
            <li key={milestone.id} className="flex flex-wrap items-start justify-between gap-4 p-5">
              <div className="min-w-0 flex-1 basis-48">
                <h3 className="font-medium wrap-anywhere">{milestone.name}</h3>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <Badge variant={milestone.status === "completed" ? "success" : "secondary"}>
                    {milestoneStatuses[milestone.status]}
                  </Badge>
                  <span className="text-sm text-muted-foreground">
                    {formatProjectDate(milestone.due_date)}
                  </span>
                </div>
                {milestone.description && (
                  <p className="mt-2 text-sm wrap-anywhere whitespace-pre-wrap text-muted-foreground">
                    {milestone.description}
                  </p>
                )}
              </div>
              {canEdit && (
                <div className="flex flex-wrap gap-2">
                  <MilestoneDialog
                    project={project}
                    milestone={milestone}
                    onSave={async (data) => {
                      await projects.updateMilestone(organization, id, milestone.id, {
                        ...data,
                        version: milestone.version,
                      });
                      onChange("Milestone updated.");
                    }}
                  />
                  <ConfirmProjectAction
                    title="Remove milestone"
                    label="Remove milestone"
                    description={`Remove “${milestone.name}” from this project?`}
                    destructive
                    onConfirm={async () => {
                      await projects.removeMilestone(organization, id, milestone);
                      onChange("Milestone removed.");
                    }}
                  />
                </div>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <EmptyState
          icon={<Flag />}
          title="No milestones yet"
          description="Milestones track key dates and deliverables for this project."
        />
      )}
    </Card>
  );
}

function Settings({ project, onChange }: ProjectPanelProps) {
  const action = useAction(projectError);
  const archived = Boolean(project.archived_at);
  if (project.access !== "owner") {
    return (
      <Card className="p-5">
        <h2 className="font-semibold">Project settings</h2>
        <p className="mt-2 text-sm text-muted-foreground">
          A workspace owner or the project owner can change these settings.
        </p>
      </Card>
    );
  }
  return (
    <div className="grid gap-5">
      {!archived && (
        <Card className="grid gap-4 p-5">
          <h2 className="font-semibold">Project settings</h2>
          <ProjectForm
            initial={project}
            pending={action.busy}
            error={action.error}
            action="Save changes"
            onSubmit={(data, fields) => {
              void action.perform(async () => {
                await projects.update(project.organization_id, project.id, {
                  ...data,
                  version: project.version,
                  owner_membership_id: String(fields.get("owner")),
                });
                onChange("Project settings saved.");
              });
            }}
          >
            <label className="grid gap-2 text-sm font-medium">
              Project owner
              <select
                className={selectClass}
                name="owner"
                defaultValue={project.owner_membership_id}
              >
                {project.members.map((member) => (
                  <option key={member.membership_id} value={member.membership_id}>
                    {member.name}
                  </option>
                ))}
              </select>
            </label>
          </ProjectForm>
        </Card>
      )}
      <Card className="flex flex-wrap items-center justify-between gap-4 p-5">
        <div>
          <h2 className="font-semibold">Project archive</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            {archived
              ? "Restore this project to resume editing."
              : "Archived projects are read-only and hidden from the active list."}
          </p>
        </div>
        <ConfirmProjectAction
          title={archived ? "Restore project" : "Archive project"}
          label={archived ? "Restore project" : "Archive project"}
          description={
            archived
              ? `Restore editing for “${project.name}”?`
              : `Move “${project.name}” to the archive?`
          }
          onConfirm={async () => {
            await projects.archive(project.organization_id, project.id, project.version, !archived);
            onChange(archived ? "Project restored." : "Project archived.");
          }}
        />
      </Card>
    </div>
  );
}

export function ProjectDetail({
  projectId,
  tab,
  selectedTask,
}: {
  projectId: string;
  tab: keyof typeof tabs;
  selectedTask?: string;
}) {
  const { workspace } = useWorkspace();
  const id = workspace.id;
  const load = useCallback(() => projects.details(id, projectId), [id, projectId]);
  const resource = useLoad(load);
  const [message, setMessage] = useState("");
  const project = resource.data;

  function onChange(text: string) {
    setMessage(text);
    resource.reload();
  }

  return (
    <div className="mx-auto grid w-full max-w-6xl gap-5">
      <Link
        href={projectPath(id)}
        className="inline-flex w-fit items-center gap-2 text-sm font-medium text-primary"
      >
        <ArrowLeft className="size-4" aria-hidden="true" /> All projects
      </Link>
      {message && <Feedback message={message} />}
      {resource.error ? (
        <Card className="grid justify-items-start gap-4 p-5">
          <Feedback error message={resource.error} />
          <Button onClick={resource.reload}>Retry project</Button>
        </Card>
      ) : !project ? (
        <div className="grid gap-5" role="status" aria-label="Loading project">
          <Skeleton className="h-12 max-w-xs" />
          <Skeleton className="h-48" />
        </div>
      ) : (
        <>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <Badge>{projectStatuses[project.status]}</Badge>
              {project.archived_at && <Badge>Archived</Badge>}
            </div>
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
              <h1 className="text-3xl font-semibold tracking-tight wrap-anywhere">
                {project.name}
              </h1>
              <Link
                className="text-sm font-semibold text-primary underline"
                href={insightsPath(id, project.id)}
              >
                Project insights
              </Link>
              <Link
                className="text-sm font-semibold text-primary underline"
                href={`${workspacePath(id, "documents")}?project=${project.id}`}
              >
                Project documents
              </Link>
            </div>
          </div>
          <nav aria-label="Project navigation" className="flex flex-wrap gap-x-5 gap-y-1 border-b">
            {Object.entries(tabs).map(([key, label]) => (
              <Link
                key={key}
                href={
                  key === "overview"
                    ? projectPath(id, project.id)
                    : projectPath(id, project.id) + "?tab=" + key
                }
                aria-current={tab === key ? "page" : undefined}
                className="border-b-2 border-transparent px-1 py-2 text-sm font-medium text-muted-foreground hover:text-foreground aria-[current=page]:border-primary aria-[current=page]:text-primary"
              >
                {label}
              </Link>
            ))}
          </nav>
          {tab === "overview" && <Overview project={project} />}
          {tab === "tasks" && (
            <ProjectTasks
              project={project}
              selected={selectedTask}
              onChange={() => resource.refresh()}
            />
          )}
          {tab === "members" && <ProjectPeople project={project} onChange={onChange} />}
          {tab === "milestones" && <Milestones project={project} onChange={onChange} />}
          {tab === "settings" && <Settings project={project} onChange={onChange} />}
        </>
      )}
    </div>
  );
}
