"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import type { FormEvent } from "react";

import { useAuth } from "@/components/auth/auth-state";
import { Feedback, Field, Submit } from "@/components/auth/fields";
import { Brand } from "@/components/ui/brand";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ProfileMenu, NotificationMenu } from "@/components/workspaces/workspace-menus";
import { useAction, useLoad } from "@/components/workspaces/requests";
import { type Decision, type Invitation, roleName, workspaces } from "@/lib/workspaces";

export function WorkspaceHome() {
  const { user } = useAuth();
  const router = useRouter();
  const memberships = useLoad(workspaces.list);
  const inbox = useLoad(workspaces.incoming);
  const create = useAction();
  const decision = useAction();

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const name = String(new FormData(event.currentTarget).get("name"));
    void create.perform(async () => {
      const workspace = await workspaces.create(name);
      router.push(`/workspaces/${workspace.id}/team?setup=1`);
    });
  }

  function decide(invitation: Invitation, action: Decision) {
    void decision.perform(async () => {
      const result = await workspaces.decide(invitation.id, action);
      if (action === "accept") router.push(`/workspaces/${result.organization_id}`);
      else inbox.reload();
    });
  }

  return (
    <>
      <header className="border-b bg-card">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-6 py-5">
          <Brand />
          <div className="flex items-center gap-2">
            <NotificationMenu />
            <ProfileMenu />
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-10 sm:py-16">
        <h1 className="text-3xl font-semibold tracking-tight sm:text-5xl">Your workspaces</h1>
        <p className="mt-3 text-sm text-muted-foreground sm:text-base">
          Create a workspace for your team or join one by invitation.
        </p>
        {memberships.error && (
          <div className="mt-6 flex flex-wrap items-center gap-3">
            <Feedback message={memberships.error} error />
            <Button onClick={memberships.reload}>Retry workspace list</Button>
          </div>
        )}
        {!memberships.data && !memberships.error && (
          <div
            className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-3"
            role="status"
            aria-label="Loading workspaces"
          >
            <Skeleton className="h-23 w-full" />
            <Skeleton className="h-23 w-full" />
          </div>
        )}
        {!!memberships.data?.length && (
          <ul
            className="mt-8 grid gap-3 sm:grid-cols-2 lg:grid-cols-3"
            aria-label="Workspace memberships"
          >
            {memberships.data.map((workspace) => (
              <li key={workspace.id}>
                <Link
                  href={`/workspaces/${workspace.id}`}
                  className="flex h-full flex-col gap-2 rounded-xl border bg-card p-5 hover:border-primary focus-visible:outline-2 focus-visible:outline-ring"
                >
                  <span className="break-words font-semibold">{workspace.name}</span>
                  <span className="text-sm text-muted-foreground">{roleName[workspace.role]}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
        <div className="mt-8 grid gap-5 lg:grid-cols-2">
          <section aria-labelledby="create-title" className="rounded-xl border bg-card p-5 sm:p-7">
            <h2 id="create-title" className="text-xl font-semibold">
              Create a workspace
            </h2>
            <form onSubmit={submit} className="mt-5 grid gap-4">
              <Field
                name="name"
                label="Workspace name"
                placeholder="e.g. Product Design"
                maxLength={120}
                required
              />
              {create.error && <Feedback message={create.error} error />}
              <Submit pending={create.busy}>Create workspace</Submit>
            </form>
          </section>
          <section
            aria-labelledby="join-title"
            className="min-w-0 rounded-xl border bg-card p-5 sm:p-7"
          >
            <h2 id="join-title" className="text-xl font-semibold">
              Join a workspace
            </h2>
            {inbox.error ? (
              <div className="mt-4 grid justify-items-start gap-3">
                <Feedback message={inbox.error} error />
                <Button onClick={inbox.reload}>Retry invitations</Button>
              </div>
            ) : !inbox.data ? (
              <p className="mt-4 text-sm text-muted-foreground" role="status">
                Checking invitations…
              </p>
            ) : inbox.data.length === 0 ? (
              <p className="mt-4 text-sm break-words text-muted-foreground">
                {user.email_verified_at
                  ? `No pending invitations for ${user.email}. Ask a workspace owner or manager to invite you.`
                  : `Open the invitation link sent to ${user.email} to join a workspace.`}
              </p>
            ) : (
              <ul className="mt-4 divide-y divide-border">
                {inbox.data.map((invitation) => (
                  <li
                    key={invitation.id}
                    className="flex flex-wrap items-center justify-between gap-3 py-3"
                  >
                    <div className="min-w-0">
                      <p className="break-words font-medium">{invitation.organization_name}</p>
                      <p className="text-sm text-muted-foreground">{roleName[invitation.role]}</p>
                    </div>
                    <div className="flex gap-2">
                      <Button
                        disabled={decision.busy}
                        onClick={() => decide(invitation, "decline")}
                      >
                        Decline
                      </Button>
                      <Button disabled={decision.busy} onClick={() => decide(invitation, "accept")}>
                        Accept
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {decision.error && <Feedback message={decision.error} error />}
          </section>
        </div>
      </main>
    </>
  );
}
