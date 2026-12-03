"use client";

import { type FormEvent, useState } from "react";

import { Feedback, Field } from "@/components/auth/fields";
import { Button } from "@/components/ui/button";
import {
  type Priority,
  type ProjectInput,
  type ProjectStatus,
  priorities,
  projectStatuses,
} from "@/lib/projects";

export const selectClass =
  "min-h-10 w-full rounded-lg border border-input bg-card px-3 py-2 text-sm text-foreground focus-visible:border-primary";

export function ProjectForm({
  initial,
  pending,
  error,
  action,
  onSubmit,
  children,
}: {
  initial?: ProjectInput;
  pending: boolean;
  error?: string;
  action: string;
  onSubmit: (data: ProjectInput, fields: FormData) => void;
  children?: React.ReactNode;
}) {
  const [validation, setValidation] = useState("");

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const start = String(fields.get("start_date"));
    const end = String(fields.get("deadline"));
    if (start > end) {
      setValidation("Deadline must be on or after the start date.");
      return;
    }
    setValidation("");
    onSubmit(
      {
        name: String(fields.get("name")).trim(),
        description: String(fields.get("description")).trim(),
        start_date: start,
        deadline: end,
        priority: fields.get("priority") as Priority,
        status: fields.get("status") as ProjectStatus,
      },
      fields,
    );
  }
  return (
    <form onSubmit={submit} className="grid gap-4">
      <Field
        label="Project name"
        name="name"
        defaultValue={initial?.name}
        maxLength={120}
        required
      />
      <label className="grid gap-2 text-sm font-medium">
        Description
        <textarea
          name="description"
          defaultValue={initial?.description}
          rows={3}
          maxLength={5000}
          className="w-full rounded-lg border border-input bg-card px-3 py-2 text-base sm:text-sm"
        />
      </label>
      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        <Field
          label="Start date"
          name="start_date"
          type="date"
          defaultValue={initial?.start_date}
          required
        />
        <Field
          label="Deadline"
          name="deadline"
          type="date"
          defaultValue={initial?.deadline}
          required
        />
        <label className="grid gap-2 text-sm font-medium">
          Priority
          <select
            name="priority"
            className={selectClass}
            defaultValue={initial?.priority ?? "normal"}
          >
            {Object.entries(priorities).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="grid gap-2 text-sm font-medium">
          Status
          <select name="status" className={selectClass} defaultValue={initial?.status ?? "planned"}>
            {Object.entries(projectStatuses).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </div>
      {children}
      {(validation || error) && <Feedback error message={validation || error || ""} />}
      <div className="flex justify-end">
        <Button type="submit" variant="primary" disabled={pending}>
          {pending ? "Saving…" : action}
        </Button>
      </div>
    </form>
  );
}
