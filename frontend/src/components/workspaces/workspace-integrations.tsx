"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useState } from "react";

import { Feedback } from "@/components/auth/fields";
import { label, LoadState, NoItems, stamp } from "@/components/monitoring/shared";
import { selectClass } from "@/components/projects/project-form";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { useAction, useLoad } from "@/components/workspaces/requests";
import { useWorkspace } from "@/components/workspaces/workspace-shell";
import { agents } from "@/lib/agents";
import {
  integrations,
  type ExternalPreview,
  type ExternalResource,
  type Mapping,
  type Preview,
  type Provider,
} from "@/lib/integrations";
import { projectPath, projects } from "@/lib/projects";
import { workspacePath } from "@/lib/workspace-navigation";

const outcomes: Record<string, string> = {
  denied: "GitHub authorization was cancelled.",
  installation_required:
    "Install the GitHub App on an accessible repository with its required read permissions.",
  reconnect_required: "GitHub did not complete authorization. Start a new connection.",
  provider_unavailable: "GitHub was unavailable during authorization. Try again.",
  rate_limited: "GitHub rate limited authorization. Try again later.",
};

function Confirm({
  title,
  description,
  submit,
  disabled,
}: {
  title: string;
  description: string;
  submit: () => void;
  disabled: boolean;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="danger" disabled={disabled}>
          {title}
        </Button>
      </DialogTrigger>
      <DialogContent className="grid gap-3 p-5">
        <DialogTitle className="font-semibold">{title}?</DialogTitle>
        <DialogDescription className="text-sm text-muted-foreground">
          {description}
        </DialogDescription>
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => setOpen(false)}>Cancel</Button>
          <Button
            variant="danger"
            onClick={() => {
              setOpen(false);
              submit();
            }}
          >
            {title}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function MapForm({ workspace, refresh }: { workspace: string; refresh: () => void }) {
  const [page, setPage] = useState(1);
  const [project, setProject] = useState("");
  const [repo, setRepo] = useState("");
  const repositories = useLoad(useCallback(() => integrations.repos(workspace), [workspace]));
  const projectList = useLoad(
    useCallback(
      () =>
        projects.list(workspace, {
          q: "",
          page,
          status: "",
          priority: "",
          sort: "name_asc",
          archive: "active",
        }),
      [workspace, page],
    ),
  );
  const action = useAction();
  const [saved, setSaved] = useState(false);
  const selected = repositories.data?.items.find(
    (item) => `${item.installation_id}/${item.id}` === repo,
  );
  return (
    <Card className="grid gap-3 p-4 sm:p-5">
      <h2 className="font-semibold">Map a repository to a project</h2>
      <LoadState request={repositories} title="authorized repositories" />
      <LoadState request={projectList} title="projects" />
      {repositories.data?.items.length === 0 && (
        <p className="text-sm text-muted-foreground">
          No authorized repositories are available for this GitHub App.
        </p>
      )}
      <form
        className="grid gap-3 sm:grid-cols-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (project && selected)
            void action.perform(async () => {
              await integrations.map(workspace, project, selected);
              setSaved(true);
              refresh();
            });
        }}
      >
        <label className="grid gap-1 text-sm font-medium">
          GitHub repository
          <select
            className={selectClass}
            value={repo}
            onChange={(event) => {
              setRepo(event.target.value);
              setSaved(false);
            }}
            required
          >
            <option value="">Choose a repository</option>
            {repositories.data?.items.map((item) => (
              <option
                key={`${item.installation_id}/${item.id}`}
                value={`${item.installation_id}/${item.id}`}
              >
                {item.full_name}
                {item.private ? " · private" : ""}
              </option>
            ))}
          </select>
        </label>
        <label className="grid gap-1 text-sm font-medium">
          Project
          <select
            className={selectClass}
            value={project}
            onChange={(event) => {
              setProject(event.target.value);
              setSaved(false);
            }}
            required
          >
            <option value="">Choose a project</option>
            {projectList.data?.items.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
        </label>
        <div className="flex flex-wrap gap-2 sm:col-span-2">
          <Button
            size="small"
            disabled={page === 1}
            onClick={() => {
              setPage(page - 1);
              setProject("");
            }}
          >
            Previous projects
          </Button>
          <Button
            size="small"
            disabled={
              !projectList.data || page * projectList.data.page_size >= projectList.data.total
            }
            onClick={() => {
              setPage(page + 1);
              setProject("");
            }}
          >
            Next projects
          </Button>
          <Button type="submit" variant="primary" disabled={!project || !selected || action.busy}>
            Map repository
          </Button>
        </div>
      </form>
      {action.error && <Feedback error message={action.error} />}
      {saved && <Feedback message="Repository mapped. Synchronization is queued." />}
    </Card>
  );
}

function SourceCard({
  workspace,
  item,
  refresh,
}: {
  workspace: string;
  item: Mapping;
  refresh: () => void;
}) {
  const action = useAction();
  const router = useRouter();
  const [preview, setPreview] = useState<Preview>();
  return (
    <Card className="grid gap-3 p-4">
      <div className="flex flex-wrap justify-between gap-2">
        <div className="min-w-0">
          <Link
            className="wrap-anywhere font-semibold text-primary hover:underline"
            href={projectPath(workspace, item.project_id)}
          >
            {item.project_name}
          </Link>
          <p className="text-xs text-muted-foreground">
            Mapping {item.id.slice(0, 8)} ·{" "}
            {item.last_sync ? `Last sync ${stamp(item.last_sync)}` : "Awaiting first sync"}
          </p>
        </div>
        <Badge className="capitalize">{label(item.status)}</Badge>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button
          size="small"
          disabled={action.busy}
          onClick={() =>
            void action.perform(async () => {
              setPreview(undefined);
              setPreview(await integrations.preview(workspace, item));
              refresh();
            })
          }
        >
          View pull requests
        </Button>
        <Button
          size="small"
          disabled={action.busy}
          onClick={() =>
            void action.perform(async () => {
              await integrations.sync(workspace, item);
              refresh();
            })
          }
        >
          Queue sync
        </Button>
        <Button
          size="small"
          disabled={action.busy}
          onClick={() =>
            void action.perform(async () => {
              await agents.launch(workspace, {
                workflow: "knowledge",
                project_id: item.project_id,
                github_source: item.id,
              });
              router.push(workspacePath(workspace, "agent-activity"));
            })
          }
        >
          Analyse with Knowledge Agent
        </Button>
        <Confirm
          title="Remove mapping"
          disabled={action.busy}
          description="Delete this project mapping and its synchronized metadata."
          submit={() =>
            void action.perform(async () => {
              await integrations.remove(workspace, item);
              refresh();
            })
          }
        />
      </div>
      {action.error && <Feedback error message={action.error} />}
      {preview && (
        <section aria-label="Authorized pull requests">
          <h3 className="wrap-anywhere font-semibold">{preview.repository}</h3>
          <p className="text-xs text-muted-foreground">Verified {stamp(preview.synced_at)}</p>
          {preview.pull_requests.length === 0 && (
            <p className="mt-2 text-sm text-muted-foreground">No pull requests found.</p>
          )}
          <ul className="mt-2 divide-y">
            {preview.pull_requests.map((pull) => (
              <li
                className="flex flex-wrap items-center justify-between gap-2 py-2"
                key={pull.number}
              >
                <a
                  href={pull.url}
                  className="wrap-anywhere text-sm text-primary hover:underline"
                  target="_blank"
                  rel="noreferrer"
                >
                  #{pull.number} {pull.title}
                </a>
                <Badge>{pull.draft && pull.state === "open" ? "draft" : pull.state}</Badge>
              </li>
            ))}
          </ul>
        </section>
      )}
    </Card>
  );
}

const resourceLabels: Record<string, string> = {
  google_drive: "files",
  google_calendar: "calendars",
  slack: "conversations",
};

function BrowseProvider({ workspace, provider }: { workspace: string; provider: Provider }) {
  const action = useAction();
  const [view, setView] = useState<{ resource?: ExternalResource; data: ExternalPreview }>();
  const label = resourceLabels[provider.provider];
  function load(resource?: ExternalResource, cursor?: string) {
    void action.perform(async () => {
      setView(undefined);
      const data = await integrations.externalPreview(
        workspace,
        provider.provider,
        resource?.id,
        cursor,
      );
      setView({ resource, data });
    });
  }
  return (
    <section aria-label={`Private ${provider.label} preview`} className="grid gap-2 border-t pt-3">
      <div className="flex flex-wrap gap-2">
        <Button disabled={action.busy} onClick={() => load()}>
          Browse {label}
        </Button>
        {view?.data.next_cursor && (
          <Button
            disabled={action.busy}
            onClick={() => load(view.resource, view.data.next_cursor ?? undefined)}
          >
            Next page
          </Button>
        )}
      </div>
      {action.busy && (
        <p role="status" className="text-sm text-muted-foreground">
          Loading provider content…
        </p>
      )}
      {action.error && <Feedback error message={action.error} />}
      {view?.resource && (
        <h3 className="wrap-anywhere text-sm font-semibold">{view.resource.label}</h3>
      )}
      {view && view.data.items.length === 0 && (
        <p className="text-sm text-muted-foreground">
          {view.data.next_cursor ? "No items on this page." : "No items are available."}
        </p>
      )}
      {view && (
        <ul className="grid max-h-80 gap-2 overflow-y-auto">
          {view.data.items.map((item) => (
            <li key={item.id} className="grid gap-1 border-b py-2 text-sm wrap-anywhere">
              {!view.resource ? (
                <Button
                  className="h-auto justify-start text-left whitespace-normal"
                  disabled={action.busy}
                  onClick={() => load(item)}
                >
                  {item.label || item.id}
                </Button>
              ) : (
                <span className="font-medium">{item.label}</span>
              )}
              {item.description && (
                <p className="whitespace-pre-wrap text-muted-foreground">{item.description}</p>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function WorkspaceIntegrations({
  outcome,
  externalOutcome,
  externalProvider,
}: {
  outcome?: string;
  externalOutcome?: string;
  externalProvider?: string;
}) {
  const { workspace } = useWorkspace();
  const request = useLoad(useCallback(() => integrations.overview(workspace.id), [workspace.id]));
  const action = useAction();
  const connected = request.data?.providers.some(
    (provider) => provider.provider === "github" && provider.status === "connected",
  );
  const externalLabel = request.data?.providers.find(
    ({ provider }) => provider === externalProvider,
  )?.label;
  return (
    <div className="grid min-w-0 gap-4">
      <header>
        <h1 className="text-3xl font-semibold tracking-tight">Integrations</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Connect your accounts to browse authorized content or map GitHub repositories to projects.
        </p>
      </header>
      <LoadState request={request} title="integrations" />
      {outcome && outcome !== "connected" && (
        <Feedback error message={outcomes[outcome] ?? "GitHub authorization could not finish."} />
      )}
      {externalOutcome && externalLabel && (
        <Feedback
          error={externalOutcome !== "connected"}
          message={
            externalOutcome === "connected"
              ? `${externalLabel} connected.`
              : externalOutcome === "denied"
                ? `${externalLabel} authorization was cancelled.`
                : `${externalLabel} authorization could not finish. Check the requested read permissions and try again.`
          }
        />
      )}
      {action.error && <Feedback error message={action.error} />}
      <div className="grid gap-3 sm:grid-cols-2">
        {request.data?.providers.map((provider) => (
          <Card key={provider.provider} className="grid content-start gap-3 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-semibold">{provider.label}</h2>
              <Badge
                variant={provider.status === "connected" ? "success" : "secondary"}
                className="capitalize"
              >
                {label(provider.status)}
              </Badge>
            </div>
            {provider.account && <p className="wrap-anywhere text-sm">{provider.account}</p>}
            {Object.keys(provider.scopes).length > 0 && (
              <ul
                className="grid gap-1 text-xs text-muted-foreground"
                aria-label="Authorized scopes"
              >
                {Object.entries(provider.scopes).map(([scope, permission]) => (
                  <li key={scope} className="wrap-anywhere">
                    {label(scope)} · {permission}
                  </li>
                ))}
              </ul>
            )}
            <div className="flex flex-wrap gap-2">
              {provider.status === "unconfigured" && (
                <p className="text-sm text-muted-foreground">Server configuration is required.</p>
              )}
              {["disconnected", "reconnect_required"].includes(provider.status) && (
                <Button
                  variant="primary"
                  disabled={action.busy}
                  onClick={() =>
                    void action.perform(async () => {
                      const result = await integrations.connect(workspace.id, provider.provider);
                      window.location.assign(result.authorize_url);
                    })
                  }
                >
                  {provider.can_disconnect
                    ? `Reconnect ${provider.label}`
                    : `Connect ${provider.label}`}
                </Button>
              )}
              {provider.can_disconnect && (
                <Confirm
                  title={`Disconnect ${provider.label}`}
                  disabled={action.busy}
                  description={
                    provider.provider === "github"
                      ? "Delete your saved authorization, repository mappings, and synchronized metadata for this workspace."
                      : "Remove your saved authorization for this workspace."
                  }
                  submit={() =>
                    void action.perform(async () => {
                      await integrations.disconnect(workspace.id, provider.provider);
                      request.reload();
                    })
                  }
                />
              )}
            </div>
            {provider.provider !== "github" && provider.status === "connected" && (
              <BrowseProvider workspace={workspace.id} provider={provider} />
            )}
          </Card>
        ))}
      </div>
      {connected && <MapForm workspace={workspace.id} refresh={request.refresh} />}
      {request.data && (
        <section className="grid gap-3" aria-labelledby="integration-mappings">
          <h2 id="integration-mappings" className="text-lg font-semibold">
            Repository mappings
          </h2>
          {request.data.mappings.length === 0 && (
            <NoItems
              title="No repository mappings"
              description="Map an authorized repository to a project to sync pull requests."
            />
          )}
          {request.data.mappings.map((item) => (
            <SourceCard
              key={item.id}
              workspace={workspace.id}
              item={item}
              refresh={request.refresh}
            />
          ))}
        </section>
      )}
    </div>
  );
}
