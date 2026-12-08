"use client";

import Link from "next/link";

import { type FormEvent, useState } from "react";

import { Feedback, Field, Submit } from "@/components/auth/fields";
import { useAction } from "@/components/workspaces/requests";
import { useWorkspace } from "@/components/workspaces/workspace-shell";
import { workspaces } from "@/lib/workspaces";

export function WorkspaceSettings() {
  const { workspace, applySettings } = useWorkspace();
  const action = useAction();
  const [saved, setSaved] = useState(false);
  const settings = workspace.settings;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setSaved(false);
    void action.perform(async () => {
      applySettings(
        await workspaces.updateSettings(workspace.id, {
          name: String(fields.get("name")),
          description: String(fields.get("description")),
          timezone: String(fields.get("timezone")),
        }),
      );
      setSaved(true);
    });
  }

  return (
    <>
      <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Workspace settings</h1>
      <Link
        className="mt-3 inline-block text-sm text-primary hover:underline"
        href={`/workspaces/${workspace.id}/integrations`}
      >
        Manage integrations
      </Link>
      <section
        aria-labelledby="workspace-details"
        className="mt-6 max-w-2xl rounded-xl border bg-card p-5 sm:p-7"
      >
        <h2 id="workspace-details" className="text-lg font-semibold">
          Workspace details
        </h2>
        {workspace.role === "owner" ? (
          <form onSubmit={submit} className="mt-5 grid gap-5">
            <Field
              label="Workspace name"
              name="name"
              maxLength={120}
              defaultValue={settings.name}
              required
            />
            <label className="grid gap-2 text-sm font-medium">
              Description
              <textarea
                name="description"
                rows={4}
                maxLength={500}
                defaultValue={settings.description}
                className="w-full min-w-0 rounded-md border bg-background px-3 py-2.5 text-base outline-none focus-visible:ring-2 focus-visible:ring-ring"
              />
            </label>
            <Field
              label="Time zone"
              name="timezone"
              maxLength={64}
              defaultValue={settings.timezone}
              placeholder="e.g. Asia/Kolkata"
              required
            />
            <p className="-mt-3 text-xs text-muted-foreground">
              Use an IANA time zone such as Europe/London or UTC.
            </p>
            {action.error && <Feedback message={action.error} error />}
            {saved && <Feedback message="Workspace settings saved." />}
            <Submit pending={action.busy}>Save settings</Submit>
          </form>
        ) : (
          <dl className="mt-5 grid gap-4 text-sm">
            <div>
              <dt className="text-muted-foreground">Name</dt>
              <dd className="break-words">{settings.name}</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Description</dt>
              <dd className="break-words">{settings.description || "No description added"}</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Time zone</dt>
              <dd className="break-words">{settings.timezone}</dd>
            </div>
          </dl>
        )}
      </section>
    </>
  );
}
