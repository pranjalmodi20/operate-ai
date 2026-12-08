import { endpoint, read, write } from "@/lib/workspaces";

export type Provider = {
  provider: string;
  label: string;
  status: string;
  account: string | null;
  scopes: Record<string, string>;
  can_disconnect: boolean;
};

export type Mapping = {
  id: string;
  project_id: string;
  project_name: string;
  status: string;
  last_sync: string | null;
};

export type Preview = {
  repository: string;
  synced_at: string;
  pull_requests: {
    number: number;
    title: string;
    state: "open" | "closed";
    draft: boolean;
    updated_at: string;
    url: string;
  }[];
};

type Repository = { id: number; installation_id: number; full_name: string; private: boolean };

function base(workspace: string) {
  return `${endpoint(workspace)}/integrations` as const;
}

function source(workspace: string, mapping: Mapping) {
  return `${base(workspace)}/projects/${mapping.project_id}/github/${mapping.id}` as const;
}

export const integrations = {
  overview: (workspace: string) =>
    read<{ providers: Provider[]; mappings: Mapping[] }>(base(workspace)),
  connect: (workspace: string) =>
    write<{ authorize_url: string }>(`${base(workspace)}/github/authorize`),
  disconnect: (workspace: string) => write<void>(`${base(workspace)}/github`, undefined, "DELETE"),
  repos: (workspace: string) =>
    read<{ items: Repository[] }>(`${base(workspace)}/github/repositories`),
  map: (workspace: string, project: string, repo: Repository) =>
    write<{ id: string }>(`${base(workspace)}/github/mappings`, {
      project_id: project,
      repository_id: repo.id,
      installation_id: repo.installation_id,
    }),
  preview: (workspace: string, mapping: Mapping) => read<Preview>(source(workspace, mapping)),
  sync: (workspace: string, mapping: Mapping) => write<void>(`${source(workspace, mapping)}/sync`),
  remove: (workspace: string, mapping: Mapping) =>
    write<void>(source(workspace, mapping), undefined, "DELETE"),
};
