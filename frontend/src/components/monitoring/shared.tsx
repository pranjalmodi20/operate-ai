import { FolderOpen } from "lucide-react";
import Link from "next/link";

import { Feedback } from "@/components/auth/fields";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { type useLoad } from "@/components/workspaces/requests";
import { approvalPath } from "@/lib/approvals";
import { type Highlight, type Reference, type Severity } from "@/lib/monitoring";
import { projectPath } from "@/lib/projects";
import { taskLink } from "@/lib/tasks";

export const label = (value: string) => value.replaceAll("_", " ");
export const stamp = (value: string) => new Date(value).toLocaleString();

export function SeverityBadge({ severity }: { severity: Severity }) {
  return (
    <Badge className="capitalize" variant={severity === "high" ? "destructive" : "secondary"}>
      {severity === "info" ? "Update" : severity}
    </Badge>
  );
}

export function ResourceLinks({
  workspace,
  project,
  resources,
}: {
  workspace: string;
  project: string;
  resources: Reference[];
}) {
  const destinations = {
    project: (id: string) => projectPath(workspace, id),
    task: (id: string) => taskLink(workspace, project, id),
    milestone: () => projectPath(workspace, project) + "?tab=milestones",
    approval: (id: string) => approvalPath(workspace, id),
  };
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm text-primary">
      {resources.map(({ kind, id }) => (
        <li key={kind + id}>
          <Link className="underline-offset-4 hover:underline" href={destinations[kind](id)}>
            {kind === "project"
              ? "Project"
              : `${kind[0].toUpperCase() + kind.slice(1)} ${id.slice(0, 8)}`}
          </Link>
        </li>
      ))}
    </ul>
  );
}

export function Evidence({
  item,
  workspace,
  project,
}: {
  item: Highlight;
  workspace: string;
  project: string;
}) {
  const entries = Object.entries(item.evidence);
  return (
    <div className="grid gap-2">
      {entries.length > 0 && (
        <dl className="grid gap-1 rounded-xl bg-muted/50 p-3 text-xs sm:grid-cols-2">
          {entries.map(([key, value]) => (
            <div key={key} className="min-w-0">
              <dt className="capitalize text-muted-foreground">{label(key)}</dt>
              <dd className="wrap-anywhere font-medium">
                {Array.isArray(value)
                  ? value.map((item) => item.slice(0, 8)).join(", ") || "None"
                  : (value ?? "Unavailable")}
              </dd>
            </div>
          ))}
        </dl>
      )}
      <ResourceLinks workspace={workspace} project={project} resources={item.resources} />
      {item.recommendation && (
        <p className="text-sm">
          {item.recommendation}{" "}
          {item.sensitive && (
            <span className="text-muted-foreground">Task creation requires approval.</span>
          )}
        </p>
      )}
    </div>
  );
}

export function LoadState<T>({
  request,
  title,
}: {
  request: ReturnType<typeof useLoad<T>>;
  title: string;
}) {
  if (request.error)
    return (
      <div className="grid gap-2">
        <Feedback error message={request.error} />
        <Button className="w-fit" onClick={request.reload}>
          Retry
        </Button>
      </div>
    );
  if (request.data === undefined)
    return (
      <div role="status" aria-label={`Loading ${title}`}>
        <Skeleton className="h-20 w-full" />
      </div>
    );
  return null;
}

export function NoItems({ title, description }: { title: string; description: string }) {
  return (
    <Card>
      <EmptyState icon={<FolderOpen />} title={title} description={description} />
    </Card>
  );
}

export function Pages({
  page,
  more,
  setPage,
}: {
  page: number;
  more: boolean;
  setPage: (value: number) => void;
}) {
  if (page === 1 && !more) return null;
  return (
    <nav aria-label="Pagination" className="flex flex-wrap items-center gap-2">
      <Button size="small" disabled={page === 1} onClick={() => setPage(page - 1)}>
        Previous page
      </Button>
      <span className="text-xs text-muted-foreground">Page {page}</span>
      <Button size="small" disabled={!more} onClick={() => setPage(page + 1)}>
        Next page
      </Button>
    </nav>
  );
}
