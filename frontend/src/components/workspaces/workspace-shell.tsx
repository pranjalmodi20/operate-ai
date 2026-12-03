"use client";

import { ChatRealtime } from "@/components/chat/chat-realtime";

import { ChevronRight, Menu } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, type ReactNode, useCallback, useContext, useState } from "react";

import { Feedback } from "@/components/auth/fields";
import { Brand } from "@/components/ui/brand";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { sectionIcons } from "@/components/workspaces/section-icons";
import {
  NotificationMenu,
  ProfileMenu,
  WorkspaceSwitcher,
} from "@/components/workspaces/workspace-menus";
import { WorkspaceSearch } from "@/components/workspaces/workspace-search";
import { useLoad } from "@/components/workspaces/requests";
import { WorkspaceSkeleton } from "@/components/workspaces/workspace-skeleton";
import { sectionForSlug, workspacePath, workspaceSections } from "@/lib/workspace-navigation";
import { type Dashboard, type Settings, type Workspace, workspaces } from "@/lib/workspaces";

const CurrentWorkspace = createContext<{
  workspace: Dashboard;
  applySettings: (settings: Settings) => void;
  memberRemoved: () => void;
} | null>(null);

const groups = ["Workspace", "Collaborate", "Intelligence", "Manage"] as const;

export function useWorkspace() {
  const context = useContext(CurrentWorkspace);
  if (!context) throw new Error("Workspace context is required.");
  return context;
}

function Sidebar({
  workspace,
  memberships,
  pathname,
  onNavigate,
}: {
  workspace: Workspace;
  memberships: Workspace[];
  pathname: string;
  onNavigate?: () => void;
}) {
  return (
    <div className="flex h-full min-h-0 flex-col px-3.5 pb-4">
      <div className="flex min-h-16 items-center px-1">
        <Brand href="/workspaces" className="text-base" />
      </div>
      <div className="mb-5 mt-1">
        <WorkspaceSwitcher
          workspace={workspace}
          memberships={memberships}
          onNavigate={onNavigate}
        />
      </div>
      <nav
        aria-label="Workspace navigation"
        className="min-h-0 flex-1 space-y-4 overflow-y-auto pr-1"
      >
        {groups.map((group) => (
          <div key={group}>
            <p className="mb-1.5 px-2.5 text-[10px] font-semibold tracking-[0.11em] uppercase text-muted-foreground">
              {group}
            </p>
            <ul className="grid gap-0.5">
              {workspaceSections
                .filter((section) => section.group === group)
                .map((section) => {
                  const href = workspacePath(workspace.id, section.slug);
                  const current = pathname === href;
                  const Icon = sectionIcons[section.slug];
                  return (
                    <li key={section.slug}>
                      <Link
                        href={href}
                        onClick={onNavigate}
                        aria-current={current ? "page" : undefined}
                        className="flex min-h-9 items-center gap-2.5 rounded-lg px-2.5 text-[13px] font-medium text-secondary-foreground transition-colors hover:bg-secondary aria-[current=page]:bg-accent aria-[current=page]:font-semibold aria-[current=page]:text-accent-foreground"
                      >
                        <Icon className="size-4 shrink-0" strokeWidth={1.7} aria-hidden="true" />
                        {section.label}
                      </Link>
                    </li>
                  );
                })}
            </ul>
          </div>
        ))}
      </nav>
    </div>
  );
}

export function WorkspaceShell({ id, children }: { id: string; children: ReactNode }) {
  const pathname = usePathname();
  const [mobileOpen, setMobileOpen] = useState(false);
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
  if (!request.data) return <WorkspaceSkeleton />;

  const [current, list] = request.data;
  const workspace = {
    ...current,
    name: settings?.name ?? current.name,
    settings: settings ?? current.settings,
    member_count: Math.max(0, current.member_count - removals),
  };
  const section = sectionForSlug(
    pathname.slice(workspacePath(workspace.id).length).replace(/^\//, ""),
  );
  const memberships = list.map((org) => (org.id === workspace.id ? workspace : org));
  const closeMobile = () => setMobileOpen(false);

  return (
    <CurrentWorkspace.Provider
      value={{
        workspace,
        applySettings: setSettings,
        memberRemoved: () => setRemovals((previous) => previous + 1),
      }}
    >
      <ChatRealtime key={workspace.id} workspace={workspace.id}>
        <a
          href="#workspace-content"
          className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-lg focus:bg-card focus:p-3"
        >
          Skip to content
        </a>
        <div className="min-h-screen lg:grid lg:grid-cols-[15.25rem_minmax(0,1fr)]">
          <aside className="sticky top-0 hidden h-dvh min-w-0 border-r bg-card lg:block">
            <Sidebar workspace={workspace} memberships={memberships} pathname={pathname} />
          </aside>
          <div className="min-w-0">
            <header className="sticky top-0 z-30 border-b bg-background/95 backdrop-blur-sm">
              <div className="mx-auto flex min-h-16 max-w-[86rem] items-center justify-between gap-2 px-3 sm:px-6 xl:px-9">
                <div className="flex min-w-0 items-center gap-2 sm:gap-3">
                  <Dialog open={mobileOpen} onOpenChange={setMobileOpen}>
                    <DialogTrigger asChild>
                      <Button
                        size="icon"
                        variant="ghost"
                        aria-label="Open workspace navigation"
                        className="lg:hidden"
                      >
                        <Menu aria-hidden="true" />
                      </Button>
                    </DialogTrigger>
                    <DialogContent drawer className="overflow-hidden">
                      <DialogTitle className="sr-only">Workspace navigation</DialogTitle>
                      <DialogDescription className="sr-only">
                        Switch workspaces or choose a workspace page.
                      </DialogDescription>
                      <Sidebar
                        workspace={workspace}
                        memberships={memberships}
                        pathname={pathname}
                        onNavigate={closeMobile}
                      />
                    </DialogContent>
                  </Dialog>
                  <Link
                    href={workspacePath(workspace.id)}
                    className="min-w-0 truncate rounded-md text-sm font-semibold"
                  >
                    {workspace.name}
                  </Link>
                  <ChevronRight
                    className="hidden size-3 shrink-0 text-muted-foreground sm:block"
                    aria-hidden="true"
                  />
                  {section && (
                    <span className="hidden shrink-0 text-sm text-muted-foreground sm:inline">
                      {section.label}
                    </span>
                  )}
                </div>
                <div className="flex shrink-0 items-center gap-1 sm:gap-2">
                  <WorkspaceSearch workspace={workspace} memberships={memberships} />
                  <NotificationMenu workspace={workspace.id} />
                  <span aria-hidden="true" className="hidden h-6 w-px bg-border sm:block" />
                  <ProfileMenu />
                </div>
              </div>
            </header>
            <main
              id="workspace-content"
              tabIndex={-1}
              className="mx-auto max-w-[86rem] px-5 py-7 focus:outline-none sm:px-6 sm:py-9 xl:px-9"
            >
              {children}
            </main>
          </div>
        </div>
      </ChatRealtime>
    </CurrentWorkspace.Provider>
  );
}
