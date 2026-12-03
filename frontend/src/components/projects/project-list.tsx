"use client";

import { ArrowLeft, ArrowRight, FolderKanban, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useCallback, useState } from "react";

import { Feedback } from "@/components/auth/fields";
import { ProjectForm, selectClass } from "@/components/projects/project-form";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table } from "@/components/ui/table";
import { useAction, useLoad } from "@/components/workspaces/requests";
import { useWorkspace } from "@/components/workspaces/workspace-shell";
import { plannerPath } from "@/lib/planning";
import {
  formatProjectDate,
  priorities,
  projectError,
  type ProjectFilters,
  projectPath,
  projects,
  projectStatuses,
} from "@/lib/projects";

const initialFilters: ProjectFilters = {
  q: "",
  status: "",
  priority: "",
  archive: "active",
  sort: "updated_desc",
  page: 1,
};

function CreateProject({ workspaceId }: { workspaceId: string }) {
  const router = useRouter();
  const action = useAction(projectError);
  const [open, setOpen] = useState(false);

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="primary">
          <Plus aria-hidden="true" /> New project
        </Button>
      </DialogTrigger>
      <DialogContent className="p-5 sm:p-7">
        <DialogTitle className="pr-8 text-xl font-semibold">Create project</DialogTitle>
        <DialogDescription className="mt-1 mb-5 text-sm text-muted-foreground">
          Set the timeline, priority, and starting status.
        </DialogDescription>
        <ProjectForm
          pending={action.busy}
          error={action.error}
          action="Create project"
          onSubmit={(data) =>
            void action.perform(async () => {
              const project = await projects.create(workspaceId, data);
              setOpen(false);
              router.push(projectPath(workspaceId, project.id));
            })
          }
        />
      </DialogContent>
    </Dialog>
  );
}

function ProjectResults({
  workspaceId,
  filters,
  onPage,
}: {
  workspaceId: string;
  filters: ProjectFilters;
  onPage: (page: number) => void;
}) {
  const load = useCallback(() => projects.list(workspaceId, filters), [workspaceId, filters]);
  const request = useLoad(load);
  if (request.error) {
    return (
      <div className="grid justify-items-start gap-3 p-5">
        <Feedback error message={request.error} />
        <Button onClick={request.reload}>Retry projects</Button>
      </div>
    );
  }
  if (!request.data)
    return (
      <div className="grid gap-3 p-5" role="status" aria-label="Loading projects">
        <Skeleton className="h-9 w-full" />
        <Skeleton className="h-9 w-full" />
        <Skeleton className="h-9 w-full" />
      </div>
    );
  const { items, total, page, page_size } = request.data;
  const first = total > 0 && items.length ? (page - 1) * page_size + 1 : 0;
  return (
    <>
      {items.length ? (
        <Table aria-label="Projects">
          <thead>
            <tr>
              <th scope="col">Project</th>
              <th scope="col">Status</th>
              <th scope="col" className="hidden sm:table-cell">
                Priority
              </th>
              <th scope="col" className="hidden md:table-cell">
                Deadline
              </th>
            </tr>
          </thead>
          <tbody>
            {items.map((project) => (
              <tr key={project.id} className="hover:bg-secondary/40">
                <td>
                  <Link
                    href={projectPath(workspaceId, project.id)}
                    className="block rounded text-sm font-semibold wrap-anywhere hover:text-primary"
                  >
                    {project.name}
                  </Link>
                  <div className="mt-1 text-xs wrap-anywhere text-muted-foreground">
                    {project.owner_name}
                  </div>
                </td>
                <td>
                  <Badge
                    variant={
                      project.status === "completed" && !project.archived_at
                        ? "success"
                        : "secondary"
                    }
                  >
                    {project.archived_at ? "Archived" : projectStatuses[project.status]}
                  </Badge>
                </td>
                <td className="hidden sm:table-cell">{priorities[project.priority]}</td>
                <td className="hidden whitespace-nowrap md:table-cell">
                  {formatProjectDate(project.deadline)}
                </td>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : (
        <EmptyState
          icon={<FolderKanban />}
          title="No projects found"
          description={
            filters.q || filters.status || filters.priority || filters.archive !== "active"
              ? "Try changing your search or filters."
              : "Projects that you have access to will appear here."
          }
        />
      )}
      {total > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-t px-5 py-3">
          <p className="text-xs text-muted-foreground">
            {first ? `${first}–${first + items.length - 1} of ${total}` : `${total} projects`}
          </p>
          <div className="flex gap-2">
            <Button size="small" disabled={page === 1} onClick={() => onPage(page - 1)}>
              <ArrowLeft aria-hidden="true" /> Previous
            </Button>
            <Button
              size="small"
              disabled={page * page_size >= total}
              onClick={() => onPage(page + 1)}
            >
              Next <ArrowRight aria-hidden="true" />
            </Button>
          </div>
        </div>
      )}
    </>
  );
}

export function ProjectList() {
  const { workspace } = useWorkspace();
  const [filters, setFilters] = useState(initialFilters);
  const canCreate = workspace.role === "owner" || workspace.role === "manager";

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setFilters({
      q: String(fields.get("q")).trim(),
      status: String(fields.get("status")),
      priority: String(fields.get("priority")),
      archive: String(fields.get("archive")),
      sort: String(fields.get("sort")),
      page: 1,
    });
  }

  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold tracking-[-0.055em] sm:text-[2.55rem]">Projects</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Find and manage the projects you have access to.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link
            href={plannerPath(workspace.id)}
            className={buttonVariants({ variant: "secondary" })}
          >
            Plan with AI
          </Link>
          {canCreate && <CreateProject workspaceId={workspace.id} />}
        </div>
      </div>
      <Card>
        <form
          onSubmit={search}
          className="grid items-end gap-3 border-b p-5 sm:grid-cols-2 xl:grid-cols-[minmax(11rem,1fr)_repeat(4,minmax(7rem,0.6fr))_auto]"
        >
          <label className="grid gap-1.5 text-xs font-semibold">
            Search projects
            <Input name="q" type="search" placeholder="Name or description" maxLength={120} />
          </label>
          <label className="grid gap-1.5 text-xs font-semibold">
            Status
            <select name="status" className={selectClass}>
              <option value="">All statuses</option>
              {Object.entries(projectStatuses).map(([id, label]) => (
                <option key={id} value={id}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="grid gap-1.5 text-xs font-semibold">
            Priority
            <select name="priority" className={selectClass}>
              <option value="">All priorities</option>
              {Object.entries(priorities).map(([id, label]) => (
                <option key={id} value={id}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="grid gap-1.5 text-xs font-semibold">
            Visibility
            <select name="archive" className={selectClass}>
              <option value="active">Open projects</option>
              <option value="archived">Archived projects</option>
              <option value="all">All projects</option>
            </select>
          </label>
          <label className="grid gap-1.5 text-xs font-semibold">
            Sort by
            <select name="sort" className={selectClass}>
              <option value="updated_desc">Recently updated</option>
              <option value="name_asc">Name A–Z</option>
              <option value="deadline_asc">Earliest deadline</option>
              <option value="deadline_desc">Latest deadline</option>
            </select>
          </label>
          <Button type="submit">
            <Search aria-hidden="true" /> Apply filters
          </Button>
        </form>
        <ProjectResults
          workspaceId={workspace.id}
          filters={filters}
          key={JSON.stringify(filters)}
          onPage={(page) => setFilters((before) => ({ ...before, page }))}
        />
      </Card>
    </div>
  );
}
