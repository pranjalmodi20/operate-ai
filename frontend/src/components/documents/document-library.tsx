"use client";

import { Download, FileText, Lock, Upload, Users } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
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
  documents,
  documentError,
  kinds,
  statuses,
  type DocumentDetails,
  type Version,
} from "@/lib/documents";
import { projects } from "@/lib/projects";
import { workspaces } from "@/lib/workspaces";

const selectClass = "min-h-10 w-full rounded-lg border bg-background px-2.5 text-sm";
const projectFilters = {
  q: "",
  status: "",
  priority: "",
  archive: "all",
  sort: "name_asc",
  page: 1,
};

function useRefreshTick() {
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (window.document.visibilityState === "visible") setTick((value) => value + 1);
    }, 4500);
    return () => window.clearInterval(timer);
  }, []);
  return tick;
}

export function DocumentLibrary({
  initialCollection,
  initialDocument,
}: {
  initialCollection: string;
  initialDocument?: string;
}) {
  const { workspace } = useWorkspace();
  const [q, setQuery] = useState("");
  const [collection, setCollection] = useState(initialCollection);
  const [kind, setKind] = useState("");
  const [status, setStatus] = useState("");
  const [cursor, setCursor] = useState<string>();
  const [selected, setSelected] = useState(initialDocument);
  const [upload, setUpload] = useState(false);
  const [notice, setNotice] = useState("");
  const tick = useRefreshTick();
  const projectList = useLoad(
    useCallback(async () => {
      const first = await projects.list(workspace.id, projectFilters);
      const items = [...first.items];
      for (let page = 2; items.length < first.total; page += 1) {
        const next = await projects.list(workspace.id, { ...projectFilters, page });
        if (!next.items.length) break;
        items.push(...next.items);
      }
      return items;
    }, [workspace.id]),
    documentError,
  );
  const list = useLoad(
    useCallback(() => {
      void tick;
      return documents.list(workspace.id, { q, collection, kind, status }, cursor);
    }, [workspace.id, q, collection, kind, status, cursor, tick]),
    documentError,
  );

  return (
    <section className="grid gap-5">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">Documents</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Files and version history across your workspace and projects.
          </p>
        </div>
        <Dialog open={upload} onOpenChange={setUpload}>
          <DialogTrigger asChild>
            <Button>
              <Upload aria-hidden="true" /> Upload document
            </Button>
          </DialogTrigger>
          {upload && (
            <UploadDialog
              workspace={workspace.id}
              initialProject={collection === "workspace" ? "" : collection}
              onSaved={(id) => {
                setUpload(false);
                setNotice("Document uploaded. Text extraction is queued.");
                setSelected(id);
                list.refresh();
              }}
            />
          )}
        </Dialog>
      </header>
      {notice && <Feedback message={notice} />}
      <div className="grid gap-3 rounded-xl border bg-card p-3 sm:grid-cols-2 xl:grid-cols-[2fr_1.3fr_1fr_1fr]">
        <label className="grid min-w-0 gap-1 text-xs font-medium">
          Search documents
          <Input
            type="search"
            placeholder="Search file names"
            maxLength={120}
            value={q}
            onChange={(event) => {
              setQuery(event.target.value);
              setCursor(undefined);
            }}
          />
        </label>
        <label className="grid min-w-0 gap-1 text-xs font-medium">
          Collection
          <select
            value={collection}
            className={selectClass}
            onChange={(event) => {
              setCollection(event.target.value);
              setCursor(undefined);
            }}
          >
            <option value="">All collections</option>
            <option value="workspace">Workspace files</option>
            {collection &&
              collection !== "workspace" &&
              !projectList.data?.some((project) => project.id === collection) && (
                <option value={collection}>Selected project</option>
              )}
            {projectList.data?.map((project) => (
              <option key={project.id} value={project.id}>
                {project.name}
              </option>
            ))}
          </select>
        </label>
        <label className="grid gap-1 text-xs font-medium">
          File type
          <select
            value={kind}
            className={selectClass}
            onChange={(event) => {
              setKind(event.target.value);
              setCursor(undefined);
            }}
          >
            <option value="">All types</option>
            {Object.entries(kinds).map(([key, name]) => (
              <option key={key} value={key}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label className="grid gap-1 text-xs font-medium">
          Processing status
          <select
            value={status}
            className={selectClass}
            onChange={(event) => {
              setStatus(event.target.value);
              setCursor(undefined);
            }}
          >
            <option value="">All statuses</option>
            {Object.entries(statuses).map(([key, name]) => (
              <option key={key} value={key}>
                {name}
              </option>
            ))}
          </select>
        </label>
      </div>
      {projectList.error && <Feedback error message={projectList.error} />}
      {list.error && (
        <div className="grid gap-2">
          <Feedback error message={list.error} />
          <Button className="w-fit" variant="secondary" onClick={list.reload}>
            Retry documents
          </Button>
        </div>
      )}
      {!list.data && !list.error && (
        <div role="status" aria-label="Loading documents" className="grid gap-2">
          <Skeleton className="h-14" />
          <Skeleton className="h-14" />
        </div>
      )}
      {list.data && !list.error && (
        <div className="overflow-hidden rounded-xl border bg-card">
          {list.data.items.length === 0 && (
            <div className="grid justify-items-center gap-1 p-8 text-center">
              <FileText aria-hidden="true" className="mb-2 text-primary" />
              <h2 className="font-semibold">
                {q || kind || collection || status ? "No matching documents" : "No documents yet"}
              </h2>
              <p className="text-sm text-muted-foreground">
                {q || kind || collection || status
                  ? "Try a different search or filter."
                  : "Upload a PDF, DOCX, text, or Markdown file to get started."}
              </p>
            </div>
          )}
          <ul aria-label="Document library" className="divide-y">
            {list.data.items.map((doc) => (
              <li key={doc.id}>
                <button
                  type="button"
                  className="grid w-full min-w-0 grid-cols-[auto_minmax(0,1fr)] items-center gap-3 px-4 py-3 text-left hover:bg-muted/60 focus-visible:outline-2 focus-visible:outline-primary sm:grid-cols-[auto_minmax(0,1fr)_auto]"
                  onClick={() => setSelected(doc.id)}
                >
                  <FileText aria-hidden="true" className="size-5 text-primary" />
                  <span className="min-w-0">
                    <span className="flex items-center gap-1.5 text-sm font-medium">
                      <span className="truncate">{doc.title}</span>
                      {doc.restricted && (
                        <Lock
                          aria-label="Restricted access"
                          className="size-3 shrink-0 text-muted-foreground"
                        />
                      )}
                    </span>
                    <span className="block truncate text-xs text-muted-foreground">
                      {doc.project_id
                        ? (projectList.data?.find((project) => project.id === doc.project_id)
                            ?.name ?? "Project collection")
                        : "Workspace files"}{" "}
                      · {kinds[doc.latest.kind]} · Version {doc.latest.number}
                    </span>
                  </span>
                  <span className="col-start-2 w-fit sm:col-start-auto">
                    <Status version={doc.latest} />
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {(cursor || list.data.next_cursor) && (
            <div className="flex justify-end gap-2 border-t p-3">
              {cursor && (
                <Button variant="secondary" size="small" onClick={() => setCursor(undefined)}>
                  First page
                </Button>
              )}
              {list.data.next_cursor && (
                <Button
                  variant="secondary"
                  size="small"
                  onClick={() => setCursor(list.data!.next_cursor!)}
                >
                  Next page
                </Button>
              )}
            </div>
          )}
        </div>
      )}
      <Dialog
        open={Boolean(selected)}
        onOpenChange={(open) => {
          if (!open) setSelected(undefined);
        }}
      >
        {selected && (
          <DocumentPanel
            key={selected}
            workspace={workspace.id}
            id={selected}
            onChange={list.refresh}
            onRemove={() => {
              setSelected(undefined);
              setNotice("Document deleted. Its files are queued for removal.");
              list.refresh();
            }}
          />
        )}
      </Dialog>
    </section>
  );
}

function Status({ version }: { version: Version }) {
  return (
    <span
      className={`inline-block rounded-full border px-2 py-0.5 text-xs ${version.status === "failed" ? "text-destructive" : "text-muted-foreground"}`}
    >
      {statuses[version.status]}
    </span>
  );
}

function UploadDialog({
  workspace,
  initialProject = "",
  document,
  onSaved,
}: {
  workspace: string;
  initialProject?: string;
  document?: string;
  onSaved: (id: string) => void;
}) {
  const [project, setProject] = useState(initialProject);
  const [query, setQuery] = useState("");
  const [restricted, setRestricted] = useState(false);
  const [file, setFile] = useState<File>();
  const [progress, setProgress] = useState(0);
  const [validation, setValidation] = useState("");
  const action = useAction(documentError);
  const choices = useLoad(
    useCallback(async () => {
      if (document) return [];
      const page = await projects.list(workspace, {
        ...projectFilters,
        q: query,
        archive: "active",
      });
      return page.items;
    }, [workspace, query, document]),
    documentError,
  );
  const heading = document ? "Upload new version" : "Upload document";

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!file || action.busy) return;
    if (!file.size || file.size > 10 * 1024 * 1024) {
      setValidation("Choose a non-empty file of up to 10 MiB.");
      return;
    }
    setValidation("");
    setProgress(0);
    void action.perform(async () => {
      const saved = document
        ? await documents.uploadVersion(workspace, document, file, setProgress)
        : await documents.upload(workspace, file, project, restricted, setProgress);
      onSaved(saved.id);
    });
  }

  return (
    <DialogContent
      className="p-5 sm:p-6"
      onEscapeKeyDown={(event) => {
        if (action.busy) event.preventDefault();
      }}
      onInteractOutside={(event) => {
        if (action.busy) event.preventDefault();
      }}
    >
      <DialogTitle className="pr-8 text-lg font-semibold">{heading}</DialogTitle>
      <DialogDescription className="mt-1 text-sm text-muted-foreground">
        PDF, DOCX, TXT, and Markdown files up to 10 MiB.
      </DialogDescription>
      <form onSubmit={submit} className="mt-5 grid gap-4">
        <label className="grid gap-1 text-sm font-medium">
          File
          <Input
            type="file"
            required
            accept=".pdf,.docx,.txt,.md,.markdown"
            disabled={action.busy}
            onChange={(event) => setFile(event.target.files?.[0])}
          />
        </label>
        {!document && (
          <>
            <label className="grid gap-1 text-sm font-medium">
              Find a project
              <Input
                maxLength={120}
                disabled={action.busy}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search project names"
              />
            </label>
            <label className="grid gap-1 text-sm font-medium">
              Collection
              <select
                className={selectClass}
                disabled={action.busy}
                value={project}
                onChange={(event) => setProject(event.target.value)}
              >
                <option value="">Workspace files</option>
                {project && !choices.data?.some((item) => item.id === project) && (
                  <option value={project}>Selected project</option>
                )}
                {choices.data?.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
            {choices.error && <Feedback error message={choices.error} />}
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                disabled={action.busy}
                checked={restricted}
                onChange={(event) => setRestricted(event.target.checked)}
              />{" "}
              Restrict access to people you share with
            </label>
          </>
        )}
        {action.busy && (
          <div className="grid gap-1" role="status">
            <label htmlFor="document-upload-progress" className="text-sm">
              {progress < 100 ? `Uploading ${progress}%` : "Saving document…"}
            </label>
            <progress
              id="document-upload-progress"
              className="h-2 w-full accent-primary"
              value={progress}
              max={100}
            />
          </div>
        )}
        {(validation || action.error) && <Feedback error message={validation || action.error} />}
        <Button type="submit" disabled={!file || action.busy}>
          {heading}
        </Button>
      </form>
    </DialogContent>
  );
}

function DocumentPanel({
  workspace,
  id,
  onChange,
  onRemove,
}: {
  workspace: string;
  id: string;
  onChange: () => void;
  onRemove: () => void;
}) {
  const tick = useRefreshTick();
  const [before, setBefore] = useState<number>();
  const [mode, setMode] = useState<"upload" | "share" | "delete">();
  const [preview, setPreview] = useState<Version>();
  const [notice, setNotice] = useState("");
  const action = useAction(documentError);
  const request = useLoad(
    useCallback(() => {
      void tick;
      return documents.details(workspace, id, before);
    }, [workspace, id, before, tick]),
    documentError,
  );
  const doc = request.error ? undefined : request.data;

  return (
    <DialogContent className="max-w-3xl p-5 sm:p-6">
      <DialogTitle className="pr-8 text-lg font-semibold break-words">
        {doc?.title ?? "Document details"}
      </DialogTitle>
      <DialogDescription className="mt-1 text-sm text-muted-foreground">
        {doc?.restricted ? "Restricted access · " : ""}Version history and text previews
      </DialogDescription>
      {request.error && (
        <div className="mt-4 grid gap-2">
          <Feedback error message={request.error} />
          <Button variant="secondary" onClick={request.reload}>
            Retry details
          </Button>
        </div>
      )}
      {!doc && !request.error && (
        <Skeleton className="mt-4 h-28" aria-label="Loading version history" />
      )}
      {doc && (
        <>
          {notice && (
            <div className="mt-3">
              <Feedback message={notice} />
            </div>
          )}
          {action.error && (
            <div className="mt-3">
              <Feedback error message={action.error} />
            </div>
          )}
          {doc.manageable && (
            <div className="my-4 flex flex-wrap gap-2">
              <Button variant="secondary" size="small" onClick={() => setMode("upload")}>
                <Upload aria-hidden="true" /> New version
              </Button>
              {doc.restricted && (
                <Button variant="secondary" size="small" onClick={() => setMode("share")}>
                  <Users aria-hidden="true" /> Manage access
                </Button>
              )}
              <Button variant="ghost" size="small" onClick={() => setMode("delete")}>
                Delete document
              </Button>
            </div>
          )}
          <ul className="mt-4 divide-y rounded-xl border" aria-label="Document versions">
            {doc.versions.map((version) => (
              <li
                key={version.id}
                className="flex flex-wrap items-center justify-between gap-2 p-3"
              >
                <div className="min-w-0">
                  <p className="text-sm font-medium break-words">
                    Version {version.number} · {version.filename}
                  </p>
                  <div className="mt-1 flex flex-wrap items-center gap-2">
                    <Status version={version} />
                    <span className="text-xs text-muted-foreground">
                      {Math.ceil(version.size / 1024)} KiB
                    </span>
                  </div>
                  {version.status === "failed" && (
                    <p className="mt-1 text-xs text-muted-foreground">
                      {version.error_code === "upload_interrupted"
                        ? "Upload interrupted. Try uploading a new version."
                        : "A text preview could not be generated for this file."}
                    </p>
                  )}
                </div>
                <div className="flex flex-wrap gap-1">
                  {version.status === "ready" && (
                    <Button variant="secondary" size="small" onClick={() => setPreview(version)}>
                      Text preview<span className="sr-only"> version {version.number}</span>
                    </Button>
                  )}
                  {version.downloadable && (
                    <Button
                      variant="ghost"
                      size="small"
                      disabled={action.busy}
                      onClick={() =>
                        void action.perform(() => documents.download(workspace, id, version))
                      }
                    >
                      <Download aria-hidden="true" /> Download
                      <span className="sr-only"> version {version.number}</span>
                    </Button>
                  )}
                </div>
              </li>
            ))}
          </ul>
          <div className="mt-3 flex gap-2">
            {before && (
              <Button variant="secondary" size="small" onClick={() => setBefore(undefined)}>
                Newest versions
              </Button>
            )}
            {doc.next_before && (
              <Button
                variant="secondary"
                size="small"
                onClick={() => setBefore(doc.next_before ?? undefined)}
              >
                Older versions
              </Button>
            )}
          </div>
          <Dialog
            open={Boolean(preview)}
            onOpenChange={(open) => {
              if (!open) setPreview(undefined);
            }}
          >
            {preview && (
              <TextPreview key={preview.id} workspace={workspace} id={id} version={preview} />
            )}
          </Dialog>
          <Dialog
            open={Boolean(mode)}
            onOpenChange={(open) => {
              if (!open) setMode(undefined);
            }}
          >
            {mode === "upload" && (
              <UploadDialog
                workspace={workspace}
                document={id}
                onSaved={() => {
                  setMode(undefined);
                  setBefore(undefined);
                  request.refresh();
                  onChange();
                  setNotice("New version uploaded. Text extraction is queued.");
                }}
              />
            )}
            {mode === "share" && <ShareDialog workspace={workspace} doc={doc} />}
            {mode === "delete" && (
              <DialogContent className="grid gap-3 p-5">
                <DialogTitle className="pr-8 font-semibold">Delete document?</DialogTitle>
                <DialogDescription className="text-sm text-muted-foreground">
                  This removes access to all versions and queues permanent file removal.
                </DialogDescription>
                {action.error && <Feedback error message={action.error} />}
                <Button
                  variant="danger"
                  className="w-fit"
                  disabled={action.busy}
                  onClick={() =>
                    void action.perform(async () => {
                      await documents.remove(workspace, id);
                      onRemove();
                    })
                  }
                >
                  Delete document
                </Button>
              </DialogContent>
            )}
          </Dialog>
        </>
      )}
    </DialogContent>
  );
}

function TextPreview({
  workspace,
  id,
  version,
}: {
  workspace: string;
  id: string;
  version: Version;
}) {
  const data = useLoad(
    useCallback(() => documents.preview(workspace, id, version.id), [workspace, id, version.id]),
    documentError,
  );
  return (
    <DialogContent className="grid gap-3 p-5">
      <DialogTitle className="pr-8 font-semibold">Text preview</DialogTitle>
      <DialogDescription className="text-sm text-muted-foreground">
        {version.filename} · Version {version.number}
      </DialogDescription>
      {data.error && (
        <>
          <Feedback error message={data.error} />
          <Button className="w-fit" variant="secondary" onClick={data.reload}>
            Retry preview
          </Button>
        </>
      )}
      {!data.data && !data.error && <Skeleton className="h-24" aria-label="Loading preview" />}
      {data.data?.sources.length === 0 && (
        <p className="text-sm text-muted-foreground">This version has no extractable text.</p>
      )}
      {data.data && (
        <ol className="grid gap-3">
          {data.data.sources.map((source) => (
            <li key={`${source.kind}-${source.number}`} className="rounded-lg border p-3">
              <span className="text-xs font-medium capitalize text-muted-foreground">
                {source.kind} {source.number}
              </span>
              <p className="mt-1 text-sm wrap-anywhere whitespace-pre-wrap">{source.text}</p>
            </li>
          ))}
        </ol>
      )}
      {data.data?.truncated && (
        <p className="text-xs text-muted-foreground">
          Download the file to view the complete document.
        </p>
      )}
    </DialogContent>
  );
}

function ShareDialog({ workspace, doc }: { workspace: string; doc: DocumentDetails }) {
  const [q, setQuery] = useState("");
  const [notice, setNotice] = useState("");
  const action = useAction(documentError);
  const members = useLoad(
    useCallback(async () => {
      const [people, grants] = await Promise.all([
        workspaces.members(workspace, q, undefined, 50),
        documents.permissions(workspace, doc.id),
      ]);
      return people.items.map((person) => ({ ...person, allowed: grants.includes(person.id) }));
    }, [workspace, doc.id, q]),
    documentError,
  );
  return (
    <DialogContent className="grid gap-3 p-5">
      <DialogTitle className="pr-8 font-semibold">Document access</DialogTitle>
      <DialogDescription className="text-sm text-muted-foreground">
        Give a workspace member access. Members of a project collection also need access to its
        project.
      </DialogDescription>
      <Input
        aria-label="Find workspace members"
        placeholder="Search by name"
        value={q}
        maxLength={120}
        onChange={(event) => setQuery(event.target.value)}
      />
      {members.error && <Feedback error message={members.error} />}
      {action.error && <Feedback error message={action.error} />}
      {notice && <Feedback message={notice} />}
      {!members.data && !members.error && <Skeleton className="h-16" aria-label="Loading people" />}
      {members.data?.length === 0 && (
        <p className="text-sm text-muted-foreground">No matching members.</p>
      )}
      <ul className="divide-y">
        {members.data?.map((person) => (
          <li key={person.id} className="flex items-center justify-between gap-2 py-2 text-sm">
            <span className="break-words">{person.name}</span>
            <Button
              size="small"
              variant="secondary"
              disabled={action.busy}
              onClick={() =>
                void action.perform(async () => {
                  await documents.share(workspace, doc.id, person.id, !person.allowed);
                  setNotice(person.allowed ? "Access removed." : "Access granted.");
                  members.refresh();
                })
              }
            >
              {person.allowed ? "Remove access" : "Grant access"}
              <span className="sr-only"> for {person.name}</span>
            </Button>
          </li>
        ))}
      </ul>
    </DialogContent>
  );
}
