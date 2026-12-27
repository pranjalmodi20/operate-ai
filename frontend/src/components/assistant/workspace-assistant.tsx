"use client";

import { ArrowUp, BookOpen, MessageSquare, Plus } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Feedback } from "@/components/auth/fields";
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
import { useAction, useLoad } from "@/components/workspaces/requests";
import { useWorkspace } from "@/components/workspaces/workspace-shell";
import {
  assistant,
  assistantError,
  consumeStream,
  type Citation,
  type Thread,
  type Turn,
} from "@/lib/assistant";
import { projects } from "@/lib/projects";

const examples = [
  "How many tasks are complete?",
  "Show project deadlines",
  "What decisions came out of the latest planning meeting?",
];

export function WorkspaceAssistant() {
  const { workspace } = useWorkspace();
  const [thread, setThread] = useState<Thread>();
  const [creating, setCreating] = useState(false);
  const [page, setPage] = useState(1);
  const threads = useLoad(
    useCallback(() => assistant.threads(workspace.id, page), [workspace.id, page]),
    assistantError,
  );
  return (
    <section className="grid min-w-0 gap-4">
      <header>
        <h1 className="text-3xl font-semibold tracking-tight">AI Assistant</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Ask questions about the workspace information you can access.
        </p>
      </header>
      <div className="grid min-w-0 overflow-hidden rounded-xl border bg-card md:grid-cols-[minmax(12rem,16rem)_minmax(0,1fr)]">
        <aside
          aria-label="Chat history"
          className="grid min-w-0 content-start gap-3 border-b bg-muted/25 p-3 md:border-r md:border-b-0"
        >
          <Dialog open={creating} onOpenChange={setCreating}>
            <DialogTrigger asChild>
              <Button className="w-full">
                <Plus aria-hidden="true" /> New conversation
              </Button>
            </DialogTrigger>
            {creating && (
              <NewConversation
                workspace={workspace.id}
                onCreated={(row) => {
                  setCreating(false);
                  setThread(row);
                  setPage(1);
                  threads.refresh();
                }}
              />
            )}
          </Dialog>
          <h2 className="px-2 text-xs font-semibold text-muted-foreground">Chat history</h2>
          {threads.error && (
            <>
              <Feedback error message={threads.error} />
              <Button variant="secondary" size="small" onClick={threads.reload}>
                Retry history
              </Button>
            </>
          )}
          {!threads.data && !threads.error && (
            <Skeleton className="h-20" aria-label="Loading conversations" />
          )}
          {threads.data?.items.length === 0 && (
            <p className="px-2 text-sm text-muted-foreground">No conversations yet.</p>
          )}
          <ul className="grid max-h-48 gap-1 overflow-y-auto md:max-h-[55dvh]">
            {threads.data?.items.map((row) => (
              <li key={row.id}>
                <button
                  type="button"
                  aria-current={thread?.id === row.id ? "true" : undefined}
                  className="flex w-full items-center gap-2 rounded-md px-2 py-2 text-left text-sm hover:bg-muted aria-[current=true]:bg-primary/10 aria-[current=true]:text-primary"
                  onClick={() => setThread(row)}
                >
                  <MessageSquare className="size-4 shrink-0" aria-hidden="true" />
                  <span className="truncate">{row.title || "New conversation"}</span>
                </button>
              </li>
            ))}
          </ul>
          {(page > 1 || threads.data?.has_more) && (
            <div className="flex flex-wrap gap-1">
              {page > 1 && (
                <Button size="small" variant="ghost" onClick={() => setPage(page - 1)}>
                  Previous
                </Button>
              )}
              {threads.data?.has_more && (
                <Button size="small" variant="ghost" onClick={() => setPage(page + 1)}>
                  Next
                </Button>
              )}
            </div>
          )}
        </aside>
        {thread ? (
          <Conversation
            key={thread.id}
            workspace={workspace.id}
            thread={thread}
            onSaved={threads.refresh}
          />
        ) : (
          <div className="grid min-h-60 place-content-center justify-items-center gap-2 p-6 text-center">
            <BookOpen className="text-primary" aria-hidden="true" />
            <h2 className="font-semibold">Open or start a conversation</h2>
            <p className="max-w-xs text-sm text-muted-foreground">
              Choose a project for a focused answer or use workspace context.
            </p>
            <Button variant="secondary" onClick={() => setCreating(true)}>
              Start a conversation
            </Button>
          </div>
        )}
      </div>
    </section>
  );
}

function NewConversation({
  workspace,
  onCreated,
}: {
  workspace: string;
  onCreated: (row: Thread) => void;
}) {
  const [project, setProject] = useState("");
  const [search, setSearch] = useState("");
  const action = useAction(assistantError);
  const choices = useLoad(
    useCallback(
      () =>
        projects.list(workspace, {
          q: search,
          status: "",
          priority: "",
          archive: "all",
          sort: "name_asc",
          page: 1,
        }),
      [workspace, search],
    ),
    assistantError,
  );
  return (
    <DialogContent className="p-5 sm:p-6">
      <DialogTitle className="pr-8 font-semibold">New conversation</DialogTitle>
      <DialogDescription className="mt-1 text-sm text-muted-foreground">
        Choose the context for this conversation.
      </DialogDescription>
      <form
        className="mt-4 grid gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          void action.perform(async () =>
            onCreated(await assistant.create(workspace, project || null)),
          );
        }}
      >
        <label className="grid gap-1 text-sm">
          Find a project
          <Input
            maxLength={120}
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </label>
        <label className="grid gap-1 text-sm">
          Context
          <select
            className="min-h-10 rounded-lg border bg-background px-3"
            value={project}
            onChange={(event) => setProject(event.target.value)}
          >
            <option value="">Workspace</option>
            {project && !choices.data?.items.some((item) => item.id === project) && (
              <option value={project}>Selected project</option>
            )}
            {choices.data?.items.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
        </label>
        {choices.error && <Feedback error message={choices.error} />}
        {action.error && <Feedback error message={action.error} />}
        <Button type="submit" disabled={action.busy}>
          Start conversation
        </Button>
      </form>
    </DialogContent>
  );
}

function Conversation({
  workspace,
  thread,
  onSaved,
}: {
  workspace: string;
  thread: Thread;
  onSaved: () => void;
}) {
  const [question, setQuestion] = useState("");
  const [pages, setPages] = useState(1);
  const [pending, setPending] = useState<Turn>();
  const [status, setStatus] = useState("");
  const [citation, setCitation] = useState<Citation>();
  const action = useAction(assistantError);
  const controller = useRef<AbortController | null>(null);
  const transcript = useRef<HTMLDivElement>(null);
  const history = useLoad(
    useCallback(async () => {
      const current = await assistant.history(workspace, thread.id, 1);
      for (let page = 2; page <= pages && current.has_more; page += 1) {
        const older = await assistant.history(workspace, thread.id, page);
        current.items.unshift(...older.items);
        current.has_more = older.has_more;
      }
      return current;
    }, [workspace, thread.id, pages]),
    assistantError,
  );
  const projectId = thread.project_id;
  const context = useLoad(
    useCallback(
      () => (projectId ? projects.details(workspace, projectId) : Promise.resolve(null)),
      [workspace, projectId],
    ),
    assistantError,
  );
  const [indexTick, setIndexTick] = useState(0);
  const index = useLoad(
    useCallback(() => {
      void indexTick;
      return assistant.index(workspace, projectId ?? undefined);
    }, [workspace, projectId, indexTick]),
    assistantError,
  );
  const indexing = index.data?.indexing ?? 0;
  useEffect(() => {
    if (!indexing) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") setIndexTick((value) => value + 1);
    }, 4000);
    return () => window.clearInterval(timer);
  }, [indexing]);

  useEffect(() => () => controller.current?.abort(), []);
  useEffect(() => {
    if (pending && transcript.current)
      transcript.current.scrollTop = transcript.current.scrollHeight;
  }, [pending]);

  function submit(event: FormEvent) {
    event.preventDefault();
    const value = question.trim();
    if (value.length < 2 || action.busy) return;
    const cancel = new AbortController();
    controller.current = cancel;
    setStatus("Starting…");
    setPending({ id: "", question: value, kind: "answer", parts: [] });
    void action.perform(async () => {
      try {
        const response = await assistant.ask(workspace, thread.id, value, cancel.signal);
        await consumeStream(response, (event) => {
          if (event.type === "status") setStatus(event.message);
          if (event.type === "part") {
            const { kind, text, citation, generated } = event;
            setPending(
              (turn) =>
                turn && { ...turn, kind, parts: [...turn.parts, { text, citation, generated }] },
            );
          }
          if (event.type === "done") {
            const id = event.id;
            setPending((turn) => turn && { ...turn, id });
            setQuestion("");
            history.refresh();
            onSaved();
          }
        });
      } catch (error) {
        if (!cancel.signal.aborted) {
          setPending(undefined);
          throw error;
        }
      } finally {
        setStatus("");
      }
    });
  }

  const turns = history.error ? [] : (history.data?.items ?? []);
  return (
    <div className="flex min-w-0 flex-col">
      <div className="flex flex-wrap justify-between gap-2 border-b p-3 text-xs text-muted-foreground sm:px-5">
        <span>
          {thread.project_id ? (context.data?.name ?? "Project context") : "Workspace context"}
        </span>
        {index.data && (
          <span>
            {index.data.enabled
              ? `${index.data.ready} indexed · ${index.data.indexing} pending · ${index.data.failed} failed`
              : "Knowledge retrieval is off"}
          </span>
        )}
      </div>
      <div
        ref={transcript}
        role="region"
        aria-label="Conversation"
        tabIndex={0}
        className="min-h-52 max-h-[54dvh] flex-1 overflow-y-auto p-3 sm:p-5"
      >
        {history.error && (
          <>
            <Feedback error message={history.error} />
            <Button variant="secondary" onClick={history.reload}>
              Retry conversation
            </Button>
          </>
        )}
        {!history.data && !history.error && (
          <Skeleton className="h-24" aria-label="Loading conversation" />
        )}
        {history.data?.has_more && (
          <Button variant="ghost" size="small" onClick={() => setPages(pages + 1)}>
            Load earlier messages
          </Button>
        )}
        {turns.length === 0 && !pending && !history.error && history.data && (
          <div className="grid gap-2">
            <p className="text-sm font-medium">Suggested questions</p>
            {examples.map((example) => (
              <Button
                key={example}
                className="h-auto w-fit max-w-full justify-start whitespace-normal text-left"
                variant="secondary"
                size="small"
                onClick={() => setQuestion(example)}
              >
                {example}
              </Button>
            ))}
          </div>
        )}
        <ol className="grid gap-4">
          {turns.map((turn) => (
            <li key={turn.id}>
              <Response turn={turn} onSource={setCitation} />
            </li>
          ))}
          {pending && !history.error && !turns.some((turn) => turn.id === pending.id) && (
            <li>
              <Response turn={pending} onSource={setCitation} />
            </li>
          )}
        </ol>
        {status && (
          <p className="mt-2 text-sm text-muted-foreground" role="status">
            {status}
          </p>
        )}
      </div>
      <form className="grid gap-2 border-t p-3 sm:p-5" onSubmit={submit}>
        {action.error && <Feedback error message={action.error} />}
        <div className="flex items-end gap-2">
          <textarea
            aria-label="Ask a workspace question"
            placeholder="Ask a workspace question…"
            maxLength={1200}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            disabled={action.busy || Boolean(history.error)}
            className="min-h-11 min-w-0 flex-1 rounded-lg border bg-background px-3 py-2 text-sm focus-visible:outline-primary"
          />
          <Button
            type="submit"
            aria-label="Send question"
            size="icon"
            disabled={question.trim().length < 2 || action.busy || Boolean(history.error)}
          >
            <ArrowUp aria-hidden="true" />
          </Button>
        </div>
      </form>
      <Dialog
        open={Boolean(citation)}
        onOpenChange={(open) => {
          if (!open) setCitation(undefined);
        }}
      >
        {citation && <SourcePreview key={citation.id} workspace={workspace} citation={citation} />}
      </Dialog>
    </div>
  );
}

function Response({ turn, onSource }: { turn: Turn; onSource: (value: Citation) => void }) {
  return (
    <div className="grid gap-2">
      <p className="justify-self-end rounded-xl bg-primary/10 px-3 py-2 text-sm wrap-anywhere whitespace-pre-wrap">
        {turn.question}
      </p>
      {turn.parts.length > 0 && (
        <div className="grid gap-3 rounded-xl border p-3 text-sm" aria-live="polite">
          {turn.kind === "matches" && (
            <p className="text-xs font-semibold text-muted-foreground">Matching excerpts</p>
          )}
          {turn.kind === "facts" && (
            <p className="text-xs font-semibold text-muted-foreground">Current project data</p>
          )}
          {turn.parts.map((part, index) => (
            <div key={index} className="grid gap-1">
              {part.generated && (
                <p className="text-xs font-semibold text-muted-foreground">
                  AI synthesis · check against the excerpts below
                </p>
              )}
              <p className="wrap-anywhere whitespace-pre-wrap">{part.text}</p>
              {part.citation && (
                <Button
                  type="button"
                  size="small"
                  variant="secondary"
                  className="h-auto w-fit max-w-full justify-start whitespace-normal text-left"
                  onClick={() => onSource(part.citation!)}
                >
                  <BookOpen aria-hidden="true" /> {part.citation.label} · {part.citation.locator}
                </Button>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function SourcePreview({ workspace, citation }: { workspace: string; citation: Citation }) {
  const request = useLoad(
    useCallback(() => assistant.preview(workspace, citation.id), [workspace, citation.id]),
    assistantError,
  );
  return (
    <DialogContent className="grid gap-3 p-5">
      <DialogTitle className="pr-8 font-semibold">Source preview</DialogTitle>
      <DialogDescription className="text-sm wrap-anywhere text-muted-foreground">
        {request.data
          ? `${request.data.label} · ${request.data.locator}`
          : "Authorized source excerpt"}
      </DialogDescription>
      {request.error && <Feedback error message={request.error} />}
      {!request.data && !request.error && <Skeleton className="h-24" aria-label="Loading source" />}
      {request.data && !request.error && (
        <blockquote className="border-l-2 pl-3 text-sm wrap-anywhere whitespace-pre-wrap">
          {request.data.content}
        </blockquote>
      )}
    </DialogContent>
  );
}
