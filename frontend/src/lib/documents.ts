import { ApiError, apiResponse } from "@/lib/api";
import { authorized, fileMutation } from "@/lib/auth";
import { endpoint, read, workspaceError, write } from "@/lib/workspaces";

export const kinds = { pdf: "PDF", docx: "DOCX", txt: "Plain text", md: "Markdown" } as const;
export const statuses = {
  uploading: "Receiving file",
  queued: "Queued for processing",
  ready: "Ready",
  failed: "Processing failed",
} as const;
export type Version = {
  id: string;
  number: number;
  filename: string;
  kind: keyof typeof kinds;
  size: number;
  status: keyof typeof statuses;
  downloadable: boolean;
  error_code: string | null;
  created_at: string;
};
type DocumentInfo = {
  id: string;
  title: string;
  project_id: string | null;
  restricted: boolean;
  updated_at: string;
};
export type DocumentRow = DocumentInfo & { latest: Version };
export type DocumentDetails = DocumentInfo & {
  manageable: boolean;
  versions: Version[];
  next_before: number | null;
};
export type Preview = {
  sources: { kind: "page" | "paragraph" | "line"; number: number; text: string }[];
  truncated: boolean;
};

function collection(workspace: string) {
  return `${endpoint(workspace)}/documents` as const;
}

function item(workspace: string, document: string) {
  return `${collection(workspace)}/${encodeURIComponent(document)}` as const;
}

export function documentError(error: unknown) {
  return error instanceof ApiError && error.detail ? error.detail : workspaceError(error);
}

export const documents = {
  list(workspace: string, filters: Record<string, string>, cursor?: string) {
    const params = new URLSearchParams(Object.entries(filters).filter(([, value]) => value));
    if (cursor) params.set("cursor", cursor);
    return read<{ items: DocumentRow[]; next_cursor: string | null }>(
      `${collection(workspace)}?${params}`,
    );
  },
  details: (workspace: string, document: string, before?: number) =>
    read<DocumentDetails>(`${item(workspace, document)}${before ? `?before=${before}` : ""}`),
  upload(
    workspace: string,
    file: File,
    project: string,
    restricted: boolean,
    progress: (percent: number) => void,
  ) {
    const params = new URLSearchParams({ filename: file.name, restricted: String(restricted) });
    if (project) params.set("project_id", project);
    return fileMutation<DocumentRow>(`${collection(workspace)}?${params}`, file, progress);
  },
  uploadVersion(
    workspace: string,
    document: string,
    file: File,
    progress: (percent: number) => void,
  ) {
    return fileMutation<DocumentRow>(
      `${item(workspace, document)}/versions?filename=${encodeURIComponent(file.name)}`,
      file,
      progress,
    );
  },
  download: (workspace: string, document: string, version: Version) =>
    authorized(async () => {
      const response = await apiResponse(
        `${item(workspace, document)}/versions/${version.id}/download`,
        {
          credentials: "include",
          timeoutMs: 30_000,
        },
      );
      const url = URL.createObjectURL(await response.blob());
      const link = window.document.createElement("a");
      link.href = url;
      link.download = version.filename;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 5000);
    }),
  preview: (workspace: string, document: string, version: string) =>
    read<Preview>(`${item(workspace, document)}/versions/${version}/preview`),
  remove: (workspace: string, document: string) =>
    write<void>(item(workspace, document), undefined, "DELETE"),
  permissions: (workspace: string, document: string) =>
    read<string[]>(`${item(workspace, document)}/permissions`),
  share: (workspace: string, document: string, member: string, allowed: boolean) =>
    write<void>(`${item(workspace, document)}/permissions/${member}`, { allowed }, "PATCH"),
};
