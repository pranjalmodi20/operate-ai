"use client";

import Link from "next/link";

import { useWorkspace } from "@/components/workspaces/workspace-shell";

export default function WorkspaceDashboard() {
  const { workspace } = useWorkspace();
  return (
    <>
      <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Workspace dashboard</h1>
      {workspace.settings.description && (
        <p className="mt-3 text-sm break-words text-muted-foreground">
          {workspace.settings.description}
        </p>
      )}
      <dl className="mt-8 grid gap-4 sm:grid-cols-2">
        <div className="rounded-xl border bg-card p-6">
          <dt className="text-sm text-muted-foreground">Team members</dt>
          <dd className="mt-2 text-4xl font-semibold tabular-nums">{workspace.member_count}</dd>
          <Link
            href={`/workspaces/${workspace.id}/team`}
            className="mt-4 inline-block text-sm font-medium text-primary hover:underline"
          >
            View team
          </Link>
        </div>
        <div className="rounded-xl border bg-card p-6">
          <dt className="text-sm text-muted-foreground">Workspace time zone</dt>
          <dd className="mt-2 text-2xl font-semibold break-words">{workspace.settings.timezone}</dd>
          <Link
            href={`/workspaces/${workspace.id}/settings`}
            className="mt-4 inline-block text-sm font-medium text-primary hover:underline"
          >
            View settings
          </Link>
        </div>
      </dl>
    </>
  );
}
