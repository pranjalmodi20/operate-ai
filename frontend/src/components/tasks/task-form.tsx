"use client";

import { type FormEvent, useCallback, useState } from "react";

import { Feedback, Field } from "@/components/auth/fields";
import { selectClass } from "@/components/projects/project-form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useLoad } from "@/components/workspaces/requests";
import { type Priority, type ProjectDetails, priorities } from "@/lib/projects";
import {
  type TaskDetails,
  type TaskFields,
  type TaskStatus,
  taskApi,
  taskStatuses,
} from "@/lib/tasks";

function DependencyPicker({
  project,
  taskId,
  selected,
  toggle,
}: {
  project: ProjectDetails;
  taskId?: string;
  selected: Map<string, string>;
  toggle: (id: string, title: string) => void;
}) {
  const [query, setQuery] = useState("");
  return (
    <fieldset className="grid gap-2 rounded-xl border p-3">
      <legend className="px-1 text-sm font-medium">Prerequisites</legend>
      <p className="text-xs text-muted-foreground">
        Select tasks in this project that should precede this task.
      </p>
      <label className="grid gap-1 text-sm">
        Search prerequisites
        <Input
          type="search"
          value={query}
          maxLength={120}
          onChange={(event) => setQuery(event.target.value)}
        />
      </label>
      {selected.size > 0 && (
        <div className="flex flex-wrap gap-2">
          {Array.from(selected, ([id, title]) => (
            <Button
              key={id}
              type="button"
              size="small"
              onClick={() => toggle(id, title)}
              aria-label={`Remove prerequisite ${title}`}
            >
              {title} ×
            </Button>
          ))}
        </div>
      )}
      <DependencyResults
        key={query}
        project={project}
        taskId={taskId}
        query={query}
        selected={selected}
        toggle={toggle}
      />
    </fieldset>
  );
}

function DependencyResults({
  project,
  taskId,
  query,
  selected,
  toggle,
}: {
  project: ProjectDetails;
  taskId?: string;
  query: string;
  selected: Map<string, string>;
  toggle: (id: string, title: string) => void;
}) {
  const load = useCallback(
    () => taskApi.options(project.organization_id, project.id, query.trim()),
    [project.organization_id, project.id, query],
  );
  const resource = useLoad(load);
  const options = resource.data?.filter(({ id }) => id !== taskId);
  if (resource.error)
    return (
      <div>
        <Feedback error message={resource.error} />
        <Button type="button" onClick={resource.reload}>
          Retry prerequisites
        </Button>
      </div>
    );
  if (!options)
    return (
      <p role="status" className="text-xs text-muted-foreground">
        Loading prerequisites…
      </p>
    );
  if (!options.length)
    return <p className="text-xs text-muted-foreground">No matching prerequisites.</p>;
  return (
    <div className="grid max-h-32 gap-1 overflow-y-auto">
      {options.map(({ id, title }) => (
        <label key={id} className="flex items-start gap-2 text-sm wrap-anywhere">
          <input
            type="checkbox"
            className="mt-1 accent-primary"
            checked={selected.has(id)}
            onChange={() => toggle(id, title)}
          />
          {title}
        </label>
      ))}
    </div>
  );
}

export function TaskForm({
  project,
  task,
  pending,
  error,
  onSave,
}: {
  project: ProjectDetails;
  task?: TaskDetails;
  pending: boolean;
  error?: string;
  onSave: (data: TaskFields) => void;
}) {
  const [status, setStatus] = useState<TaskStatus>(task?.status ?? "backlog");
  const [percent, setPercent] = useState(
    String(task?.completion_percentage === 100 ? 0 : (task?.completion_percentage ?? 0)),
  );
  const [dependencies, setDependencies] = useState(
    () => new Map(task?.dependencies.map(({ id, title }) => [id, title])),
  );
  const [validation, setValidation] = useState("");

  function toggle(id: string, title: string) {
    setDependencies((previous) => {
      const next = new Map(previous);
      if (next.has(id)) next.delete(id);
      else next.set(id, title);
      return next;
    });
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const start = String(form.get("start_date"));
    const end = String(form.get("due_date"));
    const effort = form.get("estimated_minutes");
    const assignees = form.getAll("assignee").map(String);
    const title = String(form.get("title")).trim();
    if (
      !title ||
      (start && end && start > end) ||
      assignees.length > 50 ||
      dependencies.size > 50
    ) {
      setValidation(
        !title
          ? "Enter a task title."
          : start && end && start > end
            ? "Due date must be on or after the start date."
            : "Choose at most 50 assignees and 50 prerequisites.",
      );
      return;
    }
    setValidation("");
    onSave({
      title,
      description: String(form.get("description")).trim(),
      status,
      priority: form.get("priority") as Priority,
      estimated_minutes: effort ? Number(effort) : null,
      start_date: start || null,
      due_date: end || null,
      completion_percentage: status === "done" ? 100 : Number(percent),
      assignee_ids: assignees,
      dependency_ids: Array.from(dependencies.keys()),
    });
  }

  return (
    <form onSubmit={submit} className="grid gap-3">
      <Field label="Task title" name="title" defaultValue={task?.title} required maxLength={120} />
      <label className="grid gap-1 text-sm font-medium">
        Description
        <textarea
          name="description"
          rows={3}
          maxLength={5000}
          defaultValue={task?.description}
          className="rounded-lg border border-input bg-card px-3 py-2 text-base sm:text-sm"
        />
      </label>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="grid gap-1 text-sm font-medium">
          Status
          <select
            className={selectClass}
            value={status}
            onChange={(event) => setStatus(event.target.value as TaskStatus)}
          >
            {Object.entries(taskStatuses).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="grid gap-1 text-sm font-medium">
          Priority
          <select className={selectClass} name="priority" defaultValue={task?.priority ?? "normal"}>
            {Object.entries(priorities).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <Field
          label="Start date"
          name="start_date"
          type="date"
          defaultValue={task?.start_date ?? undefined}
        />
        <Field
          label="Due date"
          name="due_date"
          type="date"
          defaultValue={task?.due_date ?? undefined}
        />
        <Field
          label="Estimated effort (minutes)"
          name="estimated_minutes"
          type="number"
          min={1}
          max={100000}
          defaultValue={task?.estimated_minutes ?? undefined}
        />
        <Field
          label="Completion (%)"
          name="completion"
          type="number"
          min={0}
          max={status === "done" ? 100 : 99}
          disabled={status === "done"}
          value={status === "done" ? "100" : percent}
          onChange={(event) => setPercent(event.target.value)}
        />
      </div>
      <fieldset className="grid gap-1 rounded-xl border p-3">
        <legend className="px-1 text-sm font-medium">Assignees</legend>
        <div className="grid max-h-32 gap-1 overflow-y-auto">
          {project.members.map(({ membership_id, name }) => (
            <label key={membership_id} className="flex items-start gap-2 text-sm wrap-anywhere">
              <input
                type="checkbox"
                name="assignee"
                value={membership_id}
                className="mt-1 accent-primary"
                defaultChecked={task?.assignee_ids.includes(membership_id)}
              />
              {name}
            </label>
          ))}
        </div>
      </fieldset>
      <DependencyPicker
        project={project}
        taskId={task?.id}
        selected={dependencies}
        toggle={toggle}
      />
      {(validation || error) && <Feedback error message={validation || error || ""} />}
      <div className="flex justify-end">
        <Button type="submit" variant="primary" disabled={pending}>
          {pending ? "Saving…" : task ? "Save task" : "Create task"}
        </Button>
      </div>
    </form>
  );
}
