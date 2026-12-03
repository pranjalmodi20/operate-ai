"use client";

import {
  ArrowRight,
  ArrowUpRight,
  Globe2,
  Layers,
  Plus,
  Settings2,
  ShieldCheck,
  UsersRound,
} from "lucide-react";
import Link from "next/link";
import { useCallback } from "react";

import { Feedback } from "@/components/auth/fields";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { Table } from "@/components/ui/table";
import { useLoad } from "@/components/workspaces/requests";
import { useWorkspace } from "@/components/workspaces/workspace-shell";
import { workspacePath } from "@/lib/workspace-navigation";
import { roleName, workspaces } from "@/lib/workspaces";

function TeamPreview({ id }: { id: string }) {
  const load = useCallback(() => workspaces.members(id, "", undefined, 4), [id]);
  const request = useLoad(load);
  const team = workspacePath(id, "team");
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b px-5 py-5">
        <div>
          <h2 className="text-base font-semibold tracking-tight">Team directory</h2>
          <p className="mt-1 text-xs text-muted-foreground">People with access to this workspace</p>
        </div>
        <Link href={team} className={buttonVariants({ size: "small" })}>
          View team <ArrowUpRight aria-hidden="true" />
        </Link>
      </div>
      {request.error ? (
        <div className="grid justify-items-start gap-3 p-5">
          <Feedback error message={request.error} />
          <Button onClick={request.reload}>Retry team directory</Button>
        </div>
      ) : !request.data ? (
        <div role="status" aria-label="Loading team directory" className="grid gap-4 p-5">
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-8 w-full" />
        </div>
      ) : request.data.items.length ? (
        <Table aria-label="Workspace team members" className="table-fixed">
          <thead>
            <tr>
              <th scope="col">Name</th>
              <th scope="col" className="w-27">
                Role
              </th>
            </tr>
          </thead>
          <tbody>
            {request.data.items.map((member) => (
              <tr key={member.id} className="hover:bg-secondary/35">
                <td>
                  <Link
                    href={`${team}?member=${encodeURIComponent(member.id)}`}
                    className="flex items-center gap-3 rounded-md hover:text-primary"
                  >
                    <Avatar name={member.name} />
                    <span className="min-w-0">
                      <span className="block truncate font-semibold">{member.name}</span>
                      <span className="block truncate text-xs text-muted-foreground">
                        {member.email}
                      </span>
                    </span>
                  </Link>
                </td>
                <td>
                  <Badge>{roleName[member.role]}</Badge>
                </td>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : (
        <EmptyState
          icon={<UsersRound />}
          title="No members to show"
          description="People will appear here when they join this workspace."
        />
      )}
    </Card>
  );
}

export default function WorkspaceDashboard() {
  const { workspace } = useWorkspace();
  const canInvite = workspace.role === "owner" || workspace.role === "manager";
  const team = workspacePath(workspace.id, "team");
  const settings = workspacePath(workspace.id, "settings");
  const details = [
    { label: "Team members", value: String(workspace.member_count), icon: UsersRound },
    { label: "Your role", value: roleName[workspace.role], icon: ShieldCheck },
    { label: "Workspace time zone", value: workspace.settings.timezone, icon: Globe2 },
  ];
  const shortcuts = [
    {
      title: canInvite ? "Invite a teammate" : "Browse the team",
      href: canInvite ? `${team}#invite-title` : team,
      icon: UsersRound,
    },
    { title: "Workspace settings", href: settings, icon: Settings2 },
    { title: "All workspaces", href: "/workspaces", icon: Layers },
  ];

  return (
    <div className="grid gap-5 sm:gap-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h1 className="text-3xl font-semibold tracking-[-0.055em] sm:text-[2.55rem]">Overview</h1>
        {canInvite && (
          <Link href={`${team}#invite-title`} className={buttonVariants({ variant: "primary" })}>
            <Plus aria-hidden="true" /> Invite teammate
          </Link>
        )}
      </div>

      <section
        aria-labelledby="overview-workspace"
        className="relative isolate min-w-0 overflow-hidden rounded-2xl border border-[#e9def7] bg-[#f2eafa] p-6 sm:px-8 sm:py-8"
      >
        <div
          aria-hidden="true"
          className="dot-grid absolute inset-y-0 right-0 -z-10 hidden w-[45%] opacity-65 sm:block"
        />
        <div
          aria-hidden="true"
          className="absolute -top-20 -right-12 -z-10 size-64 rounded-full bg-[#d5bdf5]/75 blur-2xl"
        />
        <div
          aria-hidden="true"
          className="absolute top-[-5rem] right-[8%] -z-10 hidden size-62 rounded-full border-[22px] border-white/45 lg:block"
        />
        <div className="max-w-xl">
          <p className="mb-2 text-xs font-semibold text-accent-foreground">Your workspace</p>
          <h2
            id="overview-workspace"
            className="text-2xl leading-tight font-semibold tracking-[-0.05em] wrap-anywhere sm:text-[2rem]"
          >
            {workspace.name}
          </h2>
          <p className="mt-2 max-w-md text-sm leading-6 wrap-anywhere text-[#524865]">
            {workspace.settings.description ||
              "Manage your team, workspace access, and settings from one place."}
          </p>
        </div>
      </section>

      <section aria-label="Workspace details" className="grid gap-3 sm:grid-cols-3 sm:gap-4">
        {details.map(({ label, value, icon: Icon }) => (
          <Card key={label} className="flex min-w-0 items-start gap-3 p-4 sm:p-5">
            <div className="grid size-9 shrink-0 place-items-center rounded-lg bg-accent text-accent-foreground">
              <Icon aria-hidden="true" className="size-[18px]" />
            </div>
            <dl className="min-w-0">
              <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
              <dd className="mt-1 text-lg leading-tight font-semibold tracking-tight wrap-anywhere">
                {value}
              </dd>
            </dl>
          </Card>
        ))}
      </section>

      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1.65fr)_minmax(16rem,1fr)]">
        <TeamPreview id={workspace.id} />
        <Card>
          <div className="border-b px-5 py-5">
            <h2 className="text-base font-semibold tracking-tight">Quick links</h2>
          </div>
          <ul className="divide-y">
            {shortcuts.map(({ title, href, icon: Icon }) => (
              <li key={title}>
                <Link
                  href={href}
                  className="flex items-center gap-3 rounded-lg px-5 py-3.5 text-sm font-medium hover:bg-secondary/65"
                >
                  <Icon aria-hidden="true" className="size-4 text-primary" />
                  {title}
                  <ArrowRight
                    aria-hidden="true"
                    className="ml-auto size-4 shrink-0 text-muted-foreground"
                  />
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </div>
  );
}
