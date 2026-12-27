import { ApiError, apiResponse } from "@/lib/api";
import { authorized, requestCsrfToken } from "@/lib/auth";
import { endpoint, read, workspaceError, write } from "@/lib/workspaces";

export type Thread = { id: string; title: string | null; project_id: string | null };
export type Citation = {
  id: string;
  label: string;
  locator: string;
  source_type: "document" | "message" | "meeting" | "project" | "task" | "comment";
  source_id: string;
};
export type Part = { text: string; citation: Citation | null; generated?: boolean };
export type Kind = "answer" | "facts" | "matches" | "insufficient" | "withdrawn" | "disabled";
export type Turn = { id: string; question: string; kind: Kind; parts: Part[] };
type StreamEvent =
  | { type: "status" | "error"; message: string }
  | ({ type: "part"; kind: Kind } & Part)
  | { type: "done"; id: string };

function base(workspace: string) {
  return `${endpoint(workspace)}/assistant` as const;
}

export function assistantError(error: unknown) {
  return error instanceof ApiError && error.detail ? error.detail : workspaceError(error);
}

export const assistant = {
  threads: (workspace: string, page: number) =>
    read<{ items: Thread[]; has_more: boolean }>(`${base(workspace)}/threads?page=${page}`),
  create: (workspace: string, project_id: string | null) =>
    write<Thread>(`${base(workspace)}/threads`, { project_id }),
  history: (workspace: string, thread: string, page: number) =>
    read<{ items: Turn[]; has_more: boolean }>(`${base(workspace)}/threads/${thread}?page=${page}`),
  index: (workspace: string, project?: string) =>
    read<{ enabled: boolean; ready: number; indexing: number; failed: number }>(
      `${base(workspace)}/index${project ? `?project_id=${encodeURIComponent(project)}` : ""}`,
    ),
  preview: (workspace: string, id: string) =>
    read<Citation & { content: string }>(`${base(workspace)}/sources/${id}`),
  ask: (workspace: string, thread: string, question: string, signal: AbortSignal) =>
    authorized(async () => {
      const csrf = await requestCsrfToken();
      return apiResponse(`${base(workspace)}/threads/${thread}/ask`, {
        method: "POST",
        credentials: "include",
        headers: { "X-CSRF-Token": csrf, "Content-Type": "application/json" },
        body: JSON.stringify({ question }),
        timeoutMs: 60000,
        signal,
      });
    }),
};

export async function consumeStream(response: Response, update: (event: StreamEvent) => void) {
  if (!response.body) throw new Error("The response stream is unavailable.");
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  let complete = false;
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      for (const line of lines) {
        if (!line) continue;
        const event = JSON.parse(line) as StreamEvent;
        if (event.type === "error") throw new ApiError(503, undefined, null, event.message);
        if (event.type === "done") complete = true;
        update(event);
      }
    }
    if (!complete)
      throw new ApiError(503, undefined, null, "The response was interrupted. Try again.");
  } finally {
    await reader.cancel();
  }
}
