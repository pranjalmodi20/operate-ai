"use client";

import Link from "next/link";
import { type FormEvent, useCallback, useRef, useState } from "react";

import { Feedback, Field } from "@/components/auth/fields";
import { TaskForm } from "@/components/tasks/task-form";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { useAction, useLoad } from "@/components/workspaces/requests";
import { formatProjectDate, type ProjectDetails, priorities } from "@/lib/projects";
import {
  type Attachment,
  type Subtask,
  type TaskDetails,
  type TaskFields,
  type TaskStatus,
  taskApi,
  taskError,
  taskLink,
  taskStatuses,
} from "@/lib/tasks";

const activityLabels: Record<string, string> = {
  "task.created": "created the task",
  "task.updated": "updated task details",
  "status.changed": "changed status",
  "assignee.added": "assigned",
  "assignee.removed": "unassigned",
  "dependency.added": "added prerequisite",
  "dependency.removed": "removed prerequisite",
  "subtask.added": "added subtask",
  "subtask.updated": "updated subtask",
  "subtask.removed": "removed subtask",
  "comment.added": "posted a comment",
  "attachment.added": "attached a file",
  "attachment.removed": "removed an attachment",
};

function statusLabel(value: string | null) {
  return value ? (taskStatuses[value as TaskStatus] ?? value) : "";
}

function PanelBody({
  project,
  task,
  writable,
  onUpdate,
  onDelete,
}: {
  project: ProjectDetails;
  task: TaskDetails;
  writable: boolean;
  onUpdate: (patch?: Partial<TaskDetails>, refreshBoard?: boolean) => void;
  onDelete: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [preview, setPreview] = useState<TaskDetails>();
  const [savedMessage, setSavedMessage] = useState("");
  const [comment, setComment] = useState("");
  const [newSubtask, setNewSubtask] = useState("");
  const action = useAction(taskError);
  const lock = useRef(false);
  const data = preview ?? task;
  const { organization_id: org, id: projectId } = project;
  const taskId = task.id;

  function mutate<T>(
    request: () => Promise<T>,
    optimistic?: TaskDetails,
    after?: (saved: T) => void,
  ) {
    if (lock.current) return;
    lock.current = true;
    setSavedMessage("");
    setPreview(optimistic);
    void action.perform(async () => {
      try {
        const saved = await request();
        after?.(saved);
      } finally {
        setPreview(undefined);
        lock.current = false;
      }
    });
  }

  function save(fields: TaskFields) {
    mutate(
      () => taskApi.update(org, projectId, taskId, { ...fields, version: task.version }),
      {
        ...task,
        ...fields,
        completion_percentage: fields.completion_percentage ?? task.completion_percentage,
      },
      (saved) => {
        setEditing(false);
        setSavedMessage("Task saved.");
        onUpdate(
          {
            ...saved,
            assignee_ids: fields.assignee_ids,
            dependencies: task.dependencies.filter(({ id }) => fields.dependency_ids.includes(id)),
          },
          true,
        );
      },
    );
  }

  function saveSubtask(subtask: Subtask, title: string, completed: boolean) {
    if (!title) return;
    const subtasks = task.subtasks.map((item) =>
      item.id === subtask.id ? { ...item, title, completed } : item,
    );
    mutate(
      () => taskApi.subtask(org, projectId, taskId, { title, completed }, subtask.id),
      { ...task, subtasks },
      (saved) =>
        onUpdate({ subtasks: task.subtasks.map((item) => (item.id === saved.id ? saved : item)) }),
    );
  }

  function addSubtask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const title = newSubtask.trim();
    if (!title) return;
    mutate(
      () => taskApi.subtask(org, projectId, taskId, { title, completed: false }),
      { ...task, subtasks: [...task.subtasks, { id: "pending", title, completed: false }] },
      (saved) => {
        setNewSubtask("");
        onUpdate({ subtasks: [...task.subtasks, saved] });
      },
    );
  }

  function postComment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = comment.trim();
    if (!body) return;
    mutate(
      () => taskApi.comment(org, projectId, taskId, body),
      undefined,
      (saved) => {
        setComment("");
        setSavedMessage("Comment posted.");
        onUpdate({ comments: [saved, ...task.comments].slice(0, 50) });
      },
    );
  }

  function download(attachment: Attachment) {
    mutate(async () => {
      const file = await taskApi.attachment(org, projectId, taskId, attachment.id);
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = attachment.filename;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  }

  if (editing)
    return (
      <>
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-semibold">Edit task</h3>
          <Button onClick={() => setEditing(false)} disabled={action.busy}>
            Cancel
          </Button>
        </div>
        <TaskForm
          project={project}
          task={task}
          error={action.error}
          pending={action.busy}
          onSave={save}
        />
      </>
    );

  return (
    <div className="grid gap-5">
      <div className="flex flex-wrap items-center gap-2">
        <Badge>{taskStatuses[data.status]}</Badge>
        <Badge>{priorities[data.priority]} priority</Badge>
        <Badge>{data.completion_percentage}% complete</Badge>
        {writable && (
          <Button
            size="small"
            className="ml-auto"
            disabled={action.busy}
            onClick={() => setEditing(true)}
          >
            Edit task
          </Button>
        )}
      </div>
      <p className="text-sm wrap-anywhere whitespace-pre-wrap text-muted-foreground">
        {data.description || "No description."}
      </p>
      <dl className="grid grid-cols-2 gap-3 rounded-xl border p-3 text-sm">
        {[
          ["Start", data.start_date && formatProjectDate(data.start_date)],
          ["Due", data.due_date && formatProjectDate(data.due_date)],
          ["Effort", data.estimated_minutes ? `${data.estimated_minutes} min` : null],
          [
            "Assignees",
            project.members
              .filter(({ membership_id }) => data.assignee_ids.includes(membership_id))
              .map(({ name }) => name)
              .join(", "),
          ],
        ].map(([name, value]) => (
          <div key={name} className="min-w-0">
            <dt className="text-xs text-muted-foreground">{name}</dt>
            <dd className="wrap-anywhere">{value || "—"}</dd>
          </div>
        ))}
      </dl>
      {action.error && <Feedback error message={action.error} />}
      {savedMessage && <Feedback message={savedMessage} />}
      <section className="grid gap-2 border-t pt-4" aria-label="Prerequisites">
        <h3 className="font-semibold">Prerequisites</h3>
        {data.dependencies.length ? (
          <ul className="grid gap-2">
            {data.dependencies.map(({ id, title }) => (
              <li key={id}>
                <Link
                  className="text-sm wrap-anywhere text-primary underline"
                  href={taskLink(org, projectId, id)}
                >
                  {title}
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No prerequisites.</p>
        )}
      </section>
      <section className="grid gap-2 border-t pt-4" aria-label="Subtasks">
        <h3 className="font-semibold">Subtasks</h3>
        {data.subtasks.length ? (
          <ul className="grid gap-2">
            {data.subtasks.map((item) => (
              <li key={item.id} className="flex items-center gap-2">
                <input
                  type="checkbox"
                  aria-label={`Complete ${item.title}`}
                  className="accent-primary"
                  checked={item.completed}
                  disabled={!writable || action.busy}
                  onChange={(event) => saveSubtask(item, item.title, event.target.checked)}
                />
                {writable ? (
                  <form
                    className="flex min-w-0 flex-1 flex-wrap gap-2"
                    onSubmit={(event) => {
                      event.preventDefault();
                      saveSubtask(
                        item,
                        String(new FormData(event.currentTarget).get("title")).trim(),
                        item.completed,
                      );
                    }}
                  >
                    <input
                      key={item.title}
                      aria-label={`Subtask title for ${item.title}`}
                      name="title"
                      defaultValue={item.title}
                      maxLength={120}
                      required
                      className="min-w-24 flex-1 rounded-md border bg-card px-2 py-1 text-sm"
                    />
                    <Button size="small" type="submit" disabled={action.busy}>
                      Save
                    </Button>
                    <Button
                      size="small"
                      aria-label={`Remove subtask ${item.title}`}
                      disabled={action.busy}
                      onClick={() =>
                        mutate(
                          () => taskApi.removeSubtask(org, projectId, taskId, item.id),
                          { ...task, subtasks: task.subtasks.filter(({ id }) => id !== item.id) },
                          () =>
                            onUpdate({
                              subtasks: task.subtasks.filter(({ id }) => id !== item.id),
                            }),
                        )
                      }
                    >
                      Remove
                    </Button>
                  </form>
                ) : (
                  <span className="text-sm wrap-anywhere">{item.title}</span>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No subtasks yet.</p>
        )}
        {writable && (
          <form onSubmit={addSubtask} className="flex flex-wrap items-end gap-2">
            <Field
              label="New subtask"
              name="subtask"
              maxLength={120}
              value={newSubtask}
              onChange={(event) => setNewSubtask(event.target.value)}
              required
            />
            <Button type="submit" disabled={action.busy}>
              Add subtask
            </Button>
          </form>
        )}
      </section>
      <section className="grid gap-3 border-t pt-4" aria-label="Comments">
        <h3 className="font-semibold">Comments</h3>
        {data.comments.length ? (
          <ul className="grid gap-3">
            {data.comments.map((item) => (
              <li key={item.id} className="text-sm wrap-anywhere">
                <b>{item.author_name}</b>{" "}
                <time className="text-xs text-muted-foreground" dateTime={item.created_at}>
                  {formatProjectDate(item.created_at)}
                </time>
                <p className="whitespace-pre-wrap">{item.body}</p>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No comments yet.</p>
        )}
        {writable && (
          <form onSubmit={postComment} className="grid justify-items-start gap-2">
            <label className="grid w-full gap-1 text-sm">
              Add a comment
              <textarea
                className="rounded-lg border bg-card px-3 py-2"
                value={comment}
                onChange={(event) => setComment(event.target.value)}
                rows={2}
                maxLength={5000}
                required
              />
            </label>
            <Button type="submit" disabled={action.busy}>
              Post comment
            </Button>
          </form>
        )}
      </section>
      <section className="grid gap-2 border-t pt-4" aria-label="Attachments">
        <h3 className="font-semibold">Attachments</h3>
        {data.attachments.length ? (
          <ul className="grid gap-2">
            {data.attachments.map((item) => (
              <li key={item.id} className="flex flex-wrap items-center gap-2 text-sm">
                <Button size="small" disabled={action.busy} onClick={() => download(item)}>
                  Download {item.filename}
                </Button>
                <span className="text-xs text-muted-foreground">
                  {Math.max(1, Math.ceil(item.size / 1024))} KB
                </span>
                {writable && (
                  <Button
                    size="small"
                    variant="ghost"
                    disabled={action.busy}
                    aria-label={`Remove attachment ${item.filename}`}
                    onClick={() =>
                      mutate(
                        () => taskApi.removeAttachment(org, projectId, taskId, item.id),
                        {
                          ...task,
                          attachments: task.attachments.filter(({ id }) => id !== item.id),
                        },
                        () =>
                          onUpdate({
                            attachments: task.attachments.filter(({ id }) => id !== item.id),
                          }),
                      )
                    }
                  >
                    Remove
                  </Button>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No attachments yet.</p>
        )}
        {writable && (
          <form
            className="flex flex-wrap items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              const form = event.currentTarget;
              const file = new FormData(form).get("file");
              if (!(file instanceof File) || !file.name) return;
              mutate(
                () => taskApi.attach(org, projectId, taskId, file),
                undefined,
                (saved) => {
                  form.reset();
                  setSavedMessage("Attachment uploaded.");
                  onUpdate({ attachments: [...task.attachments, saved] });
                },
              );
            }}
          >
            <Field label="Choose a file (up to 5 MiB)" name="file" type="file" required />
            <Button type="submit" disabled={action.busy}>
              Upload attachment
            </Button>
          </form>
        )}
      </section>
      <section className="grid gap-2 border-t pt-4" aria-label="Task activity">
        <h3 className="font-semibold">Task activity</h3>
        <ul className="grid gap-2 text-sm">
          {data.activity.map((event) => (
            <li key={event.id} className="wrap-anywhere">
              <b>{event.actor_name}</b> {activityLabels[event.action] ?? "updated the task"}{" "}
              {event.action === "status.changed"
                ? `from ${statusLabel(event.previous_value)} to ${statusLabel(event.next_value)}`
                : (event.next_value ?? event.previous_value)}
              <time className="ml-2 text-xs text-muted-foreground" dateTime={event.created_at}>
                {formatProjectDate(event.created_at)}
              </time>
            </li>
          ))}
        </ul>
      </section>
      {writable && (
        <div className="flex flex-wrap items-center gap-2 border-t pt-4">
          {confirming ? (
            <>
              <p className="text-sm">Remove this task from the project and calendar?</p>
              <Button
                variant="danger"
                disabled={action.busy}
                onClick={() =>
                  mutate(() => taskApi.remove(org, projectId, task), undefined, onDelete)
                }
              >
                Confirm delete
              </Button>
              <Button disabled={action.busy} onClick={() => setConfirming(false)}>
                Cancel
              </Button>
            </>
          ) : (
            <Button variant="danger" disabled={action.busy} onClick={() => setConfirming(true)}>
              Delete task
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

export function TaskPanel({
  project,
  id,
  editable,
  onClose,
  onChange,
}: {
  project: ProjectDetails;
  id: string;
  editable: boolean;
  onClose: () => void;
  onChange: () => void;
}) {
  const load = useCallback(
    () => taskApi.details(project.organization_id, project.id, id),
    [project.organization_id, project.id, id],
  );
  const resource = useLoad(load);
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogContent drawer className="right-0 left-auto w-full max-w-xl border-r-0 p-5 sm:p-7">
        <DialogTitle className="pr-9 text-2xl font-semibold wrap-anywhere">
          {resource.data?.title ?? "Task details"}
        </DialogTitle>
        <DialogDescription className="mt-1 mb-5 text-sm text-muted-foreground">
          {project.name}
        </DialogDescription>
        {resource.error ? (
          <div className="grid justify-items-start gap-2">
            <Feedback error message={resource.error} />
            <Button onClick={resource.reload}>Retry task</Button>
          </div>
        ) : !resource.data ? (
          <div role="status" aria-label="Loading task">
            <Skeleton className="h-36" />
          </div>
        ) : (
          <PanelBody
            project={project}
            task={resource.data}
            writable={editable}
            onUpdate={(patch, refreshBoard) => {
              if (patch) resource.setData((previous) => previous && { ...previous, ...patch });
              resource.refresh();
              if (refreshBoard) onChange();
            }}
            onDelete={() => {
              onClose();
              onChange();
            }}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}
