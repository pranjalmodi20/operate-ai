"use client";

import { AtSign, Plus, SendHorizontal, Users } from "lucide-react";
import { useCallback, useRef, useState, type FormEvent } from "react";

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
import { useAction, useLoad } from "@/components/workspaces/requests";
import { chat, chatError, type ChannelDetail } from "@/lib/chat";
import { projects } from "@/lib/projects";
import { workspaces, type Workspace } from "@/lib/workspaces";

const selectClass = "min-h-10 w-full rounded-md border bg-background px-3 text-sm";

export function ConversationControls({
  workspace,
  onOpen,
}: {
  workspace: Workspace;
  onOpen: (id: string) => void;
}) {
  const [dialog, setDialog] = useState<"channel" | "direct" | null>(null);
  return (
    <Dialog
      open={dialog !== null}
      onOpenChange={(open) => {
        if (!open) setDialog(null);
      }}
    >
      <div className="grid grid-cols-2 gap-2">
        <Button onClick={() => setDialog("channel")} variant="secondary">
          <Plus aria-hidden="true" /> Channel
        </Button>
        <Button onClick={() => setDialog("direct")} variant="secondary">
          <Users aria-hidden="true" /> New DM
        </Button>
      </div>
      {dialog && (
        <ConversationForm
          key={dialog}
          workspace={workspace}
          mode={dialog}
          onOpen={(id) => {
            setDialog(null);
            onOpen(id);
          }}
        />
      )}
    </Dialog>
  );
}

function ConversationForm({
  workspace,
  mode,
  onOpen,
}: {
  workspace: Workspace;
  mode: "channel" | "direct";
  onOpen: (id: string) => void;
}) {
  const [name, setName] = useState("");
  const [project, setProject] = useState("");
  const [projectQuery, setProjectQuery] = useState("");
  const [personQuery, setPersonQuery] = useState("");
  const [selection, setSelection] = useState<string[]>([]);
  const [privateChannel, setPrivate] = useState(false);
  const ownWorkspace = workspace.role !== "member";
  const pickMembers = mode === "direct" || privateChannel;
  const action = useAction(chatError);
  const people = useLoad(
    useCallback(async () => {
      if (!pickMembers) return [];
      const page = await workspaces.members(workspace.id, personQuery, undefined, 50);
      return page.items.filter((person) => person.id !== workspace.membership_id);
    }, [workspace.id, workspace.membership_id, personQuery, pickMembers]),
    chatError,
  );
  const projectList = useLoad(
    useCallback(async () => {
      if (mode !== "channel") return [];
      const result = await projects.list(workspace.id, {
        q: projectQuery,
        status: "",
        priority: "",
        archive: "",
        sort: "name_asc",
        page: 1,
      });
      return result.items;
    }, [workspace.id, mode, projectQuery]),
    chatError,
  );

  function submit(event: FormEvent) {
    event.preventDefault();
    void action.perform(async () => {
      const result =
        mode === "direct"
          ? await chat.direct(workspace.id, selection[0])
          : await chat.create(workspace.id, {
              name,
              private: privateChannel,
              project_id: project || null,
              membership_ids: privateChannel ? selection : [],
            });
      onOpen(result.id);
    });
  }

  return (
    <DialogContent className="p-5 sm:p-6">
      <DialogTitle className="pr-8 text-xl font-semibold">
        {mode === "direct" ? "New direct message" : "Create a channel"}
      </DialogTitle>
      <DialogDescription className="mt-1 text-sm text-muted-foreground">
        {mode === "direct"
          ? "Choose someone in this workspace."
          : "Choose who can access the conversation."}
      </DialogDescription>
      <form className="mt-5 grid gap-4" onSubmit={submit}>
        {mode === "channel" && (
          <>
            <label className="grid gap-1.5 text-sm font-medium">
              Channel name
              <Input
                required
                maxLength={120}
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            </label>
            <label className="grid gap-1.5 text-sm font-medium">
              Find a project
              <Input
                value={projectQuery}
                maxLength={120}
                onChange={(event) => setProjectQuery(event.target.value)}
                placeholder="Search by project name"
              />
            </label>
            <label className="grid gap-1.5 text-sm font-medium">
              Channel scope
              <select
                className={selectClass}
                value={project}
                onChange={(event) => setProject(event.target.value)}
              >
                {ownWorkspace ? (
                  <option value="">Workspace</option>
                ) : (
                  <option value="">Choose a project you manage</option>
                )}
                {projectList.data?.map((item) => (
                  <option value={item.id} key={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
            {projectList.error && <Feedback error message={projectList.error} />}
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={privateChannel}
                onChange={(event) => setPrivate(event.target.checked)}
              />{" "}
              Require an invitation
            </label>
            {privateChannel && project && (
              <p className="text-xs text-muted-foreground">
                Invite workspace owners and members who already have access to the project.
              </p>
            )}
          </>
        )}
        {pickMembers && (
          <fieldset className="grid gap-2">
            <legend className="mb-1.5 text-sm font-medium">
              {mode === "direct" ? "Recipient" : "Invite members"}
            </legend>
            <Input
              aria-label="Find workspace members"
              placeholder="Search by name"
              maxLength={120}
              value={personQuery}
              onChange={(event) => setPersonQuery(event.target.value)}
            />
            {people.error && <Feedback error message={people.error} />}
            {!people.data && !people.error && (
              <p role="status" className="text-sm text-muted-foreground">
                Loading people…
              </p>
            )}
            {people.data?.length === 0 && (
              <p className="text-sm text-muted-foreground">No people found.</p>
            )}
            <div className="grid max-h-40 gap-2 overflow-y-auto">
              {people.data?.map((person) => (
                <label key={person.id} className="flex items-center gap-2 text-sm">
                  <input
                    type={mode === "direct" ? "radio" : "checkbox"}
                    name="recipient"
                    checked={selection.includes(person.id)}
                    disabled={
                      mode === "channel" && selection.length >= 50 && !selection.includes(person.id)
                    }
                    onChange={(event) =>
                      setSelection(
                        mode === "direct"
                          ? [person.id]
                          : event.target.checked
                            ? [...selection, person.id]
                            : selection.filter((id) => id !== person.id),
                      )
                    }
                  />
                  {person.name}
                </label>
              ))}
            </div>
            {privateChannel && selection.length > 0 && (
              <span className="text-xs text-muted-foreground">{selection.length} selected</span>
            )}
          </fieldset>
        )}
        {action.error && <Feedback error message={action.error} />}
        <Button
          type="submit"
          disabled={
            action.busy ||
            (mode === "direct" ? !selection.length : !name.trim() || (!ownWorkspace && !project))
          }
        >
          {action.busy ? "Saving…" : mode === "direct" ? "Open conversation" : "Create channel"}
        </Button>
      </form>
    </DialogContent>
  );
}

export function ManageChannel({
  workspace,
  channel,
}: {
  workspace: Workspace;
  channel: ChannelDetail;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button aria-label="Manage channel members" variant="ghost" size="icon">
          <Users aria-hidden="true" />
        </Button>
      </DialogTrigger>
      {open && <MemberForm workspace={workspace} channel={channel} />}
    </Dialog>
  );
}

function MemberForm({ workspace, channel }: { workspace: Workspace; channel: ChannelDetail }) {
  const [query, setQuery] = useState("");
  const [result, setResult] = useState("");
  const action = useAction(chatError);
  const people = useLoad(
    useCallback(async () => {
      const [available, included] = await Promise.all([
        workspaces.members(workspace.id, query, undefined, 50),
        chat.people(workspace.id, channel.id, query),
      ]);
      const includedIds = new Set(included.map((item) => item.membership_id));
      return available.items
        .filter((item) => item.id !== workspace.membership_id)
        .map((item) => ({ ...item, included: includedIds.has(item.id) }));
    }, [channel.id, query, workspace.id, workspace.membership_id]),
    chatError,
  );

  return (
    <DialogContent className="grid gap-4 p-5 sm:p-6">
      <DialogTitle className="pr-8 text-lg font-semibold">Channel members</DialogTitle>
      <DialogDescription className="text-sm text-muted-foreground">
        Members of a private project channel also need access to its project.
      </DialogDescription>
      <Input
        aria-label="Find members"
        placeholder="Search by name"
        maxLength={120}
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      {people.error && <Feedback error message={people.error} />}
      {action.error && <Feedback error message={action.error} />}
      {result && <Feedback message={result} />}
      {!people.data && !people.error && <p role="status">Loading people…</p>}
      {people.data?.length === 0 && (
        <p className="text-sm text-muted-foreground">No people found.</p>
      )}
      <ul className="max-h-64 divide-y overflow-y-auto">
        {people.data?.map((person) => (
          <li className="flex items-center justify-between gap-2 py-2 text-sm" key={person.id}>
            <span>{person.name}</span>
            <Button
              size="small"
              variant="secondary"
              disabled={action.busy}
              onClick={() => {
                setResult("");
                void action.perform(async () => {
                  await chat.members(workspace.id, channel.id, person.id, !person.included);
                  people.refresh();
                  setResult(person.included ? "Member removed." : "Member added.");
                });
              }}
            >
              {person.included ? "Remove" : "Add"}
              <span className="sr-only"> {person.name}</span>
            </Button>
          </li>
        ))}
      </ul>
    </DialogContent>
  );
}

export function Composer({
  label,
  workspace,
  channel,
  onSend,
  initial = "",
  cancel,
}: {
  label: string;
  workspace: string;
  channel: string;
  onSend: (body: string, nonce: string) => Promise<void>;
  initial?: string;
  cancel?: () => void;
}) {
  const [body, setBody] = useState(initial);
  const [mentioning, setMentioning] = useState(false);
  const [query, setQuery] = useState("");
  const textarea = useRef<HTMLTextAreaElement>(null);
  const nonce = useRef<string | undefined>(undefined);
  const action = useAction(chatError);
  const people = useLoad(
    useCallback(
      () => (mentioning ? chat.people(workspace, channel, query) : Promise.resolve([])),
      [workspace, channel, mentioning, query],
    ),
    chatError,
  );

  function change(value: string) {
    nonce.current = undefined;
    setBody(value);
  }

  return (
    <form
      className="grid gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (!body.trim() || action.busy) return;
        nonce.current ??= crypto.randomUUID();
        const id = nonce.current;
        void action.perform(async () => {
          await onSend(body.trim(), id);
          change("");
          setMentioning(false);
          textarea.current?.focus();
        });
      }}
    >
      <textarea
        ref={textarea}
        className="min-h-20 w-full resize-y rounded-lg border bg-background px-3 py-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
        aria-label={label}
        placeholder={label}
        value={body}
        maxLength={8000}
        required
        disabled={action.busy}
        onChange={(event) => change(event.target.value)}
      />
      {mentioning && (
        <div className="grid gap-2 rounded-lg border p-2">
          <Input
            aria-label="Search people to mention"
            value={query}
            maxLength={120}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Find people in this conversation"
            autoFocus
          />
          {people.error && <Feedback error message={people.error} />}
          {people.data?.length === 0 && (
            <p className="text-xs text-muted-foreground">No matching people.</p>
          )}
          <ul className="max-h-28 overflow-y-auto">
            {people.data?.map((person) => (
              <li key={person.id}>
                <Button
                  type="button"
                  size="small"
                  variant="ghost"
                  className="w-full justify-start"
                  onClick={() => {
                    const start = textarea.current?.selectionStart ?? body.length;
                    const end = textarea.current?.selectionEnd ?? start;
                    const token = `<@${person.id}> `;
                    if (body.length - (end - start) + token.length > 8000) return;
                    change(body.slice(0, start) + token + body.slice(end));
                    setMentioning(false);
                    requestAnimationFrame(() => {
                      textarea.current?.focus();
                      textarea.current?.setSelectionRange(
                        start + token.length,
                        start + token.length,
                      );
                    });
                  }}
                >
                  @{person.name}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
      {action.error && <Feedback error message={action.error} />}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label="Mention someone"
          aria-expanded={mentioning}
          onClick={() => setMentioning(!mentioning)}
        >
          <AtSign aria-hidden="true" />
        </Button>
        <div className="flex gap-2">
          {cancel && (
            <Button type="button" variant="secondary" disabled={action.busy} onClick={cancel}>
              Cancel
            </Button>
          )}
          <Button type="submit" disabled={action.busy || !body.trim()}>
            <SendHorizontal aria-hidden="true" />{" "}
            {action.busy ? "Saving…" : cancel ? "Save edit" : "Send"}
          </Button>
        </div>
      </div>
    </form>
  );
}
