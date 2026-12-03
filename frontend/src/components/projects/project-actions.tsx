"use client";

import { type FormEvent, useState } from "react";

import { Feedback, Field } from "@/components/auth/fields";
import { selectClass } from "@/components/projects/project-form";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { useAction } from "@/components/workspaces/requests";
import {
  type Milestone,
  type MilestoneInput,
  type MilestoneStatus,
  milestoneStatuses,
  projectError,
  type Project,
} from "@/lib/projects";

export function ConfirmProjectAction({
  title,
  description,
  label,
  onConfirm,
  destructive = false,
}: {
  title: string;
  description: string;
  label: string;
  onConfirm: () => Promise<void>;
  destructive?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const action = useAction(projectError);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="small" variant={destructive ? "danger" : "secondary"}>
          {label}
        </Button>
      </DialogTrigger>
      <DialogContent className="p-5 sm:p-7">
        <DialogTitle className="pr-8 text-lg font-semibold">{title}</DialogTitle>
        <DialogDescription className="mt-2 text-sm leading-6 wrap-anywhere text-muted-foreground">
          {description}
        </DialogDescription>
        {action.error && (
          <div className="mt-4">
            <Feedback error message={action.error} />
          </div>
        )}
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          <DialogClose asChild>
            <Button disabled={action.busy} variant="ghost">
              Cancel
            </Button>
          </DialogClose>
          <Button
            variant={destructive ? "danger" : "primary"}
            disabled={action.busy}
            onClick={() =>
              void action.perform(async () => {
                await onConfirm();
                setOpen(false);
              })
            }
          >
            {label}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function MilestoneDialog({
  project,
  milestone,
  onSave,
}: {
  project: Project;
  milestone?: Milestone;
  onSave: (data: MilestoneInput) => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const action = useAction(projectError);
  const title = milestone ? "Edit milestone" : "Add milestone";

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    void action.perform(async () => {
      await onSave({
        name: String(fields.get("name")).trim(),
        description: String(fields.get("description")).trim(),
        due_date: String(fields.get("due_date")),
        status: fields.get("status") as MilestoneStatus,
      });
      setOpen(false);
    });
  }
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant={milestone ? "ghost" : "primary"} size={milestone ? "small" : "default"}>
          {title}
        </Button>
      </DialogTrigger>
      <DialogContent className="p-5 sm:p-7">
        <DialogTitle className="pr-8 text-lg font-semibold">{title}</DialogTitle>
        <DialogDescription className="mt-1 mb-5 text-sm text-muted-foreground">
          Choose a target date within the project timeline.
        </DialogDescription>
        <form onSubmit={submit} className="grid gap-4">
          <Field
            name="name"
            label="Milestone name"
            maxLength={120}
            defaultValue={milestone?.name}
            required
          />
          <label className="grid gap-2 text-sm font-medium">
            Description
            <textarea
              name="description"
              maxLength={5000}
              defaultValue={milestone?.description}
              rows={2}
              className="rounded-lg border border-input bg-card px-3 py-2 text-base sm:text-sm"
            />
          </label>
          <Field
            name="due_date"
            label="Due date"
            type="date"
            min={project.start_date}
            max={project.deadline}
            defaultValue={milestone?.due_date}
            required
          />
          <label className="grid gap-2 text-sm font-medium">
            Milestone status
            <select
              name="status"
              className={selectClass}
              defaultValue={milestone?.status ?? "planned"}
            >
              {Object.entries(milestoneStatuses).map(([id, label]) => (
                <option key={id} value={id}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          {action.error && <Feedback error message={action.error} />}
          <div className="flex justify-end">
            <Button type="submit" variant="primary" disabled={action.busy}>
              Save milestone
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
