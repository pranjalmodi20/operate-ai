"use client";

import { ArrowUpRight, Layers, Search, UserRound } from "lucide-react";
import Link from "next/link";
import { type KeyboardEvent, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { sectionIcons } from "@/components/workspaces/section-icons";
import { chatPath } from "@/lib/chat";
import { projectPath } from "@/lib/projects";
import { taskLink } from "@/lib/tasks";
import { matchesSearch, workspacePath, workspaceSections } from "@/lib/workspace-navigation";
import { type Member, type Workspace, read, workspaceError, workspaces } from "@/lib/workspaces";

type SearchResponse = {
  projects: { id: string; name: string }[];
  tasks: { id: string; project_id: string; title: string; project_name: string }[];
  documents: { id: string; title: string }[];
  messages: {
    id: string;
    channel_id: string;
    thread_root_id: string | null;
    name: string;
    excerpt: string;
  }[];
};

function searchLinks(workspace: string, data: SearchResponse) {
  return [
    ...data.projects.map(({ id, name }) => ({
      label: name,
      type: "Project",
      href: projectPath(workspace, id),
    })),
    ...data.tasks.map(({ id, project_id, title, project_name }) => ({
      label: title,
      type: `Task · ${project_name}`,
      href: taskLink(workspace, project_id, id),
    })),
    ...data.documents.map(({ id, title }) => ({
      label: title,
      type: "Document",
      href: `${workspacePath(workspace, "documents")}?document=${encodeURIComponent(id)}`,
    })),
    ...data.messages.map(({ id, channel_id, thread_root_id, name, excerpt }) => ({
      label: excerpt,
      type: `Message · ${name}`,
      href: chatPath(workspace, channel_id, thread_root_id ?? undefined, id),
    })),
  ];
}

export function WorkspaceSearch({
  workspace,
  memberships,
}: {
  workspace: Workspace;
  memberships: Workspace[];
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [remote, setRemote] = useState<{ term: string; members: Member[]; error?: string }>();
  const [content, setContent] = useState<{ term: string; data?: SearchResponse; error?: string }>();
  const results = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const term = query.trim();

  function changeVisibility(visible: boolean) {
    setOpen(visible);
    if (!visible) {
      setQuery("");
      setRemote(undefined);
      setContent(undefined);
    }
  }

  useEffect(() => {
    function handleShortcut(event: globalThis.KeyboardEvent) {
      if (
        !event.isComposing &&
        (event.metaKey || event.ctrlKey) &&
        event.key.toLowerCase() === "k"
      ) {
        event.preventDefault();
        setOpen(true);
      }
    }
    window.addEventListener("keydown", handleShortcut);
    return () => window.removeEventListener("keydown", handleShortcut);
  }, []);

  useEffect(() => {
    if (!open || term.length < 2) return;
    let active = true;
    const timer = window.setTimeout(() => {
      void workspaces.members(workspace.id, term, undefined, 6).then(
        (data) => {
          if (active) setRemote({ term, members: data.items });
        },
        (error: unknown) => {
          if (active) setRemote({ term, members: [], error: workspaceError(error) });
        },
      );
      void read<SearchResponse>(
        `/api/v1/workspaces/${encodeURIComponent(workspace.id)}/search?q=${encodeURIComponent(term)}`,
      ).then(
        (data) => {
          if (active) setContent({ term, data });
        },
        (error: unknown) => {
          if (active) setContent({ term, error: workspaceError(error) });
        },
      );
    }, 180);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [open, term, workspace.id]);

  const destinations = workspaceSections
    .filter((section) => matchesSearch(section.label, term))
    .slice(0, term ? 13 : 5);
  const matchingWorkspaces = term ? memberships.filter((org) => matchesSearch(org.name, term)) : [];
  const memberResult = term.length >= 2 && remote?.term === term ? remote : undefined;
  const members = memberResult?.members ?? [];
  const searching = term.length >= 2 && !memberResult;
  const contentResult = term.length >= 2 && content?.term === term ? content : undefined;
  const searchingContent = term.length >= 2 && !contentResult;
  const contentLinks = contentResult?.data ? searchLinks(workspace.id, contentResult.data) : [];
  const noResults =
    destinations.length === 0 &&
    matchingWorkspaces.length === 0 &&
    members.length === 0 &&
    contentLinks.length === 0;

  function navigateResults(event: KeyboardEvent) {
    if (event.nativeEvent.isComposing || !["ArrowDown", "ArrowUp", "Enter"].includes(event.key))
      return;
    const links = Array.from(
      results.current?.querySelectorAll<HTMLAnchorElement>("[data-search-result]") ?? [],
    );
    if (links.length === 0) return;
    if (event.key === "Enter") {
      if (event.target === input.current) {
        event.preventDefault();
        links[0].click();
      }
      return;
    }
    const index = links.indexOf(document.activeElement as HTMLAnchorElement);
    if (event.target !== input.current && index === -1) return;
    event.preventDefault();
    if (event.key === "ArrowDown") links[(index + 1) % links.length].focus();
    else if (index === 0) input.current?.focus();
    else links[index < 0 ? links.length - 1 : index - 1].focus();
  }

  const resultClass =
    "flex items-center gap-3 rounded-lg px-3 py-2 text-sm hover:bg-secondary focus-visible:bg-accent [&>svg]:size-4 [&>svg]:shrink-0 [&>svg]:text-primary";

  return (
    <Dialog open={open} onOpenChange={changeVisibility}>
      <DialogTrigger asChild>
        <Button
          aria-label="Search ⌘ K, Open global search"
          aria-keyshortcuts="Meta+K Control+K"
          className="size-10 px-0 lg:size-auto lg:min-h-9 lg:justify-start lg:gap-2 lg:px-3"
        >
          <Search aria-hidden="true" />
          <span className="hidden text-muted-foreground lg:inline">Search</span>
          <kbd
            aria-hidden="true"
            className="ml-4 hidden rounded border bg-secondary px-1.5 text-[10px] font-medium text-muted-foreground lg:inline"
          >
            ⌘ K
          </kbd>
        </Button>
      </DialogTrigger>
      <DialogContent
        onKeyDown={navigateResults}
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          input.current?.focus();
        }}
      >
        <div className="border-b p-4 pt-5">
          <DialogTitle className="pr-9 font-semibold">Global search</DialogTitle>
          <DialogDescription className="mt-1 pr-9 text-xs text-muted-foreground">
            Find work and people in {workspace.name}, or jump to another workspace.
          </DialogDescription>
          <Input
            ref={input}
            aria-label="Search"
            type="search"
            value={query}
            maxLength={120}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search projects, tasks, documents, messages…"
            className="mt-4"
          />
        </div>
        <div ref={results} className="grid gap-3 p-3">
          {destinations.length > 0 && (
            <section aria-label="Pages">
              <p className="px-3 py-1 text-xs font-semibold text-muted-foreground">Pages</p>
              {destinations.map((section) => {
                const Icon = sectionIcons[section.slug];
                return (
                  <Link
                    key={section.slug}
                    data-search-result
                    href={workspacePath(workspace.id, section.slug)}
                    className={resultClass}
                    onClick={() => changeVisibility(false)}
                  >
                    <Icon aria-hidden="true" />
                    <span>{section.label}</span>
                    {!section.available && (
                      <span className="ml-auto text-xs text-muted-foreground">Upcoming</span>
                    )}
                  </Link>
                );
              })}
            </section>
          )}
          {matchingWorkspaces.length > 0 && (
            <section aria-label="Workspaces">
              <p className="px-3 py-1 text-xs font-semibold text-muted-foreground">Workspaces</p>
              {matchingWorkspaces.map((org) => (
                <Link
                  key={org.id}
                  data-search-result
                  href={workspacePath(org.id)}
                  className={resultClass}
                  onClick={() => changeVisibility(false)}
                >
                  <Layers aria-hidden="true" />
                  <span className="truncate">{org.name}</span>
                  <ArrowUpRight aria-hidden="true" className="ml-auto" />
                </Link>
              ))}
            </section>
          )}
          {(searching || memberResult?.error || members.length > 0) && (
            <section aria-label="Team members">
              <p className="px-3 py-1 text-xs font-semibold text-muted-foreground">Team members</p>
              {searching && (
                <div role="status" aria-label="Searching team members" className="px-3 py-2">
                  <Skeleton className="h-4 w-40" />
                </div>
              )}
              {memberResult?.error && (
                <p role="status" className="px-3 py-2 text-sm text-destructive">
                  Team search unavailable. {memberResult.error}
                </p>
              )}
              {members.map((member) => (
                <Link
                  key={member.id}
                  data-search-result
                  href={`${workspacePath(workspace.id, "team")}?member=${encodeURIComponent(member.id)}`}
                  className={resultClass}
                  onClick={() => changeVisibility(false)}
                >
                  <UserRound aria-hidden="true" />
                  <span className="min-w-0 truncate">{member.name}</span>
                  <span className="ml-auto hidden min-w-0 truncate text-xs text-muted-foreground sm:inline">
                    {member.email}
                  </span>
                </Link>
              ))}
            </section>
          )}
          {(searchingContent || contentResult?.error || contentLinks.length > 0) && (
            <section aria-label="Workspace content">
              <p className="px-3 py-1 text-xs font-semibold text-muted-foreground">
                Workspace content
              </p>
              {searchingContent && (
                <div role="status" aria-label="Searching workspace content" className="px-3 py-2">
                  <Skeleton className="h-4 w-40" />
                </div>
              )}
              {contentResult?.error && (
                <p role="status" className="px-3 py-2 text-sm text-destructive">
                  Workspace search unavailable. {contentResult.error}
                </p>
              )}
              {contentLinks.map(({ href, label, type }) => (
                <Link
                  key={href}
                  href={href}
                  data-search-result
                  className={resultClass}
                  onClick={() => changeVisibility(false)}
                >
                  <Search aria-hidden="true" />
                  <span className="min-w-0 truncate">
                    <span className="block truncate">{label}</span>
                    <span className="block truncate text-xs text-muted-foreground">{type}</span>
                  </span>
                </Link>
              ))}
            </section>
          )}
          {noResults &&
            !searching &&
            !searchingContent &&
            !memberResult?.error &&
            !contentResult?.error && (
              <p role="status" className="p-5 text-center text-sm text-muted-foreground">
                No results found.
              </p>
            )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
