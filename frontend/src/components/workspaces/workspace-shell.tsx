"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, type ReactNode, useCallback, useContext, useState } from "react";

import { Feedback } from "@/components/auth/fields";
import { Button } from "@/components/ui/button";
import { useLoad } from "@/components/workspaces/requests";
import { type Dashboard, roleName, type Settings, workspaces } from "@/lib/workspaces";

const CurrentWorkspace = createContext<{
  workspace: Dashboard;
  applySettings: (settings: Settings) => void;
  memberRemoved: () => void;
} | null>(null);

export function useWorkspace() {
  const context = useContext(CurrentWorkspace);
  if (!context) throw new Error("Workspace context is required.");
  return context;
}

export function WorkspaceShell({ id, children }: { id: string; children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [settings, setSettings] = useState<Settings>();
  const [removals, setRemovals] = useState(0);
  const load = useCallback(() => Promise.all([workspaces.dashboard(id), workspaces.list()]), [id]);
  const request = useLoad(load);
  if (request.error) {
    return (
      <main className="mx-auto grid max-w-3xl justify-items-start gap-4 px-6 py-12">
        <h1 className="text-2xl font-semibold">Workspace unavailable</h1>
        <Feedback message={request.error} error />
        <div className="flex flex-wrap items-center gap-4">
          <Link href="/workspaces" className="text-sm text-primary hover:underline">
            Back to workspaces
          </Link>
          <Button onClick={request.reload}>Try again</Button>
        </div>
      </main>
    );
  }
  if (!request.data) {
    return (
      <p role="status" className="px-6 py-12 text-sm text-muted-foreground">
        Loading workspace…
      </p>
    );
  }
  const [current, list] = request.data;
  const workspace = {
    ...current,
    name: settings?.name ?? current.name,
    settings: settings ?? current.settings,
    member_count: Math.max(0, current.member_count - removals),
  };
  const base = `/workspaces/${workspace.id}`;
  const links = [
    { href: base, label: "Dashboard" },
    { href: `${base}/team`, label: "Team members" },
    { href: `${base}/settings`, label: "Workspace settings" },
  ];

  return (
    <CurrentWorkspace.Provider
      value={{
        workspace,
        applySettings: setSettings,
        memberRemoved: () => setRemovals((previous) => previous + 1),
      }}
    >
      <div className="min-h-screen md:grid md:grid-cols-[15rem_minmax(0,1fr)]">
        <aside className="min-w-0 border-b bg-card px-5 py-5 md:sticky md:top-0 md:h-screen md:border-r md:border-b-0">
          <Link href="/workspaces" className="inline-flex items-center gap-2 font-semibold">
            <span aria-hidden="true" className="size-2.5 rounded-sm bg-primary" /> Operate AI
          </Link>
          <label className="mt-5 grid gap-2 text-xs font-medium text-muted-foreground">
            Switch workspace
            <select
              value={workspace.id}
              onChange={(event) => router.push(`/workspaces/${event.target.value}`)}
              className="w-full rounded-md border bg-background px-3 py-2.5 text-sm text-foreground focus-visible:outline-2 focus-visible:outline-ring"
            >
              {list.map((organization) => (
                <option key={organization.id} value={organization.id}>
                  {organization.id === workspace.id ? workspace.name : organization.name}
                </option>
              ))}
            </select>
          </label>
          <nav aria-label="Workspace navigation" className="mt-5 flex flex-wrap gap-2 md:grid">
            {links.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                aria-current={pathname === item.href ? "page" : undefined}
                className="rounded-md px-3 py-2.5 text-sm text-muted-foreground hover:bg-accent hover:text-foreground aria-[current=page]:bg-primary/10 aria-[current=page]:text-primary"
              >
                {item.label}
              </Link>
            ))}
          </nav>
          <Link
            href="/settings"
            className="mt-4 inline-block px-3 text-sm text-muted-foreground hover:text-primary"
          >
            Account settings
          </Link>
        </aside>
        <div className="min-w-0">
          <header className="flex flex-wrap items-center justify-between gap-3 border-b px-6 py-4 lg:px-10">
            <p className="min-w-0 text-sm font-medium break-words">{workspace.name}</p>
            <span className="rounded-md border bg-card px-2.5 py-1 text-xs text-muted-foreground">
              {roleName[workspace.role]}
            </span>
          </header>
          <main className="mx-auto max-w-6xl px-6 py-8 lg:px-10 lg:py-12">{children}</main>
        </div>
      </div>
    </CurrentWorkspace.Provider>
  );
}
