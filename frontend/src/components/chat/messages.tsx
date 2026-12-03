"use client";

import {
  ArrowLeft,
  Check,
  Hash,
  Lock,
  MessageCircle,
  MessagesSquare,
  Pencil,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { useAuth } from "@/components/auth/auth-state";
import { Feedback } from "@/components/auth/fields";
import { Avatar } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { useAction, useLoad } from "@/components/workspaces/requests";
import { useWorkspace } from "@/components/workspaces/workspace-shell";
import {
  chat,
  chatError,
  chatPath,
  type Channel,
  type ChannelDetail,
  type Message,
  type Reaction,
} from "@/lib/chat";
import type { Workspace } from "@/lib/workspaces";

import { Composer, ConversationControls, ManageChannel } from "./chat-controls";
import { useChatRealtime } from "./chat-realtime";

const groups = [
  { kind: "organization", title: "Workspace channels" },
  { kind: "project", title: "Project channels" },
  { kind: "direct", title: "Direct messages" },
] as const;
const reactions: { id: Reaction; icon: string; label: string }[] = [
  { id: "like", icon: "👍", label: "Like" },
  { id: "celebrate", icon: "🎉", label: "Celebrate" },
  { id: "thanks", icon: "🙏", label: "Thanks" },
];

function ChannelIcon({ channel }: { channel: Channel }) {
  const Icon = channel.kind === "direct" ? MessageCircle : channel.private ? Lock : Hash;
  return <Icon aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" />;
}

export function Messages({
  channelId,
  root,
  focus,
}: {
  channelId?: string;
  root?: string;
  focus?: string;
}) {
  const { workspace } = useWorkspace();
  const router = useRouter();
  const { live, revision } = useChatRealtime();
  const [pages, setPages] = useState(1);
  const channelList = useLoad(
    useCallback(async () => {
      void revision;
      const result = await chat.channels(workspace.id);
      for (let index = 1; index < pages && result.next_cursor; index += 1) {
        const next = await chat.channels(workspace.id, result.next_cursor);
        result.items.push(...next.items);
        result.next_cursor = next.next_cursor;
      }
      return result;
    }, [workspace.id, revision, pages]),
    chatError,
  );

  return (
    <section className="grid gap-4">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-3xl font-semibold tracking-tight">Messages</h1>
        <span
          className="inline-flex items-center gap-1.5 rounded-full border bg-card px-2.5 py-1 text-xs text-muted-foreground"
          role="status"
        >
          <span
            className={`size-2 rounded-full ${live ? "bg-emerald-500" : "bg-amber-500"}`}
            aria-hidden="true"
          />
          {live ? "Live" : "Connecting"}
        </span>
      </header>
      <div className="grid min-h-[65dvh] min-w-0 overflow-hidden rounded-2xl border bg-card md:grid-cols-[minmax(13rem,17rem)_minmax(0,1fr)]">
        <aside
          aria-label="Conversations"
          className={`min-w-0 flex-col gap-5 border-border bg-muted/30 p-3 sm:p-4 md:flex md:border-r ${channelId ? "hidden" : "flex"}`}
        >
          <ConversationControls
            workspace={workspace}
            onOpen={(id) => {
              channelList.refresh();
              router.push(chatPath(workspace.id, id));
            }}
          />
          {channelList.error && (
            <div className="grid gap-2">
              <Feedback error message={channelList.error} />
              <Button variant="secondary" onClick={channelList.reload}>
                Retry conversations
              </Button>
            </div>
          )}
          {!channelList.data && !channelList.error && (
            <Skeleton className="h-24" aria-label="Loading conversations" />
          )}
          <nav aria-label="Message channels" className="grid gap-5">
            {groups.map((group) => {
              const entries = channelList.data?.items
                .filter((channel) => channel.kind === group.kind)
                .sort((a, b) => a.name.localeCompare(b.name));
              return (
                <section key={group.kind} aria-label={group.title}>
                  <h2 className="px-2 text-xs font-medium text-muted-foreground">{group.title}</h2>
                  {entries?.length === 0 && (
                    <p className="px-2 py-2 text-xs text-muted-foreground">No conversations yet.</p>
                  )}
                  <ul className="mt-1 grid gap-0.5">
                    {entries?.map((channel) => (
                      <li key={channel.id}>
                        <Link
                          href={chatPath(workspace.id, channel.id)}
                          aria-current={channelId === channel.id ? "page" : undefined}
                          className="flex min-h-9 min-w-0 items-center gap-2 rounded-lg px-2 text-sm hover:bg-muted aria-[current=page]:bg-primary/10 aria-[current=page]:text-primary"
                        >
                          <ChannelIcon channel={channel} />
                          <span
                            className={`min-w-0 flex-1 truncate ${channel.unread ? "font-semibold" : ""}`}
                          >
                            {channel.name}
                          </span>
                          {channel.unread > 0 && (
                            <span
                              className="rounded-md bg-primary px-1.5 py-0.5 text-[11px] text-primary-foreground"
                              aria-label={`${channel.unread} unread messages`}
                            >
                              {channel.unread > 99 ? "99+" : channel.unread}
                            </span>
                          )}
                        </Link>
                      </li>
                    ))}
                  </ul>
                </section>
              );
            })}
          </nav>
          {channelList.data?.next_cursor && (
            <Button variant="ghost" onClick={() => setPages(pages + 1)}>
              More conversations
            </Button>
          )}
        </aside>
        {channelId ? (
          <Conversation
            key={channelId}
            workspace={workspace}
            id={channelId}
            root={root}
            focus={focus}
            onChange={channelList.refresh}
          />
        ) : (
          <div className="hidden place-content-center justify-items-center border-l-0 p-6 text-center md:grid">
            <div className="mb-3 rounded-xl bg-primary/10 p-3 text-primary">
              <MessagesSquare aria-hidden="true" className="size-6" />
            </div>
            <h2 className="font-semibold">Open a conversation</h2>
            <p className="mt-1 max-w-xs text-sm text-muted-foreground">
              Choose a channel or start a direct message.
            </p>
          </div>
        )}
      </div>
    </section>
  );
}

function Conversation({
  workspace,
  id,
  root,
  focus,
  onChange,
}: {
  workspace: Workspace;
  id: string;
  root?: string;
  focus?: string;
  onChange: () => void;
}) {
  const router = useRouter();
  const { revision, frame } = useChatRealtime();
  const detail = useLoad(
    useCallback(() => {
      void revision;
      return chat.details(workspace.id, id);
    }, [workspace.id, id, revision]),
    chatError,
  );
  const [changes, setChanges] = useState(0);
  const [seenThrough, setSeenThrough] = useState(0);
  const readAction = useAction(chatError);

  function updated() {
    setChanges((previous) => previous + 1);
    onChange();
  }

  function back() {
    router.replace(chatPath(workspace.id, id));
  }

  const channel = detail.data;
  const changeKey = `${revision}:${changes}`;

  return (
    <div className="flex min-h-96 min-w-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b px-3 py-3 sm:px-5">
        <Link
          aria-label="Back to conversations"
          href={chatPath(workspace.id)}
          className="rounded-lg p-2 hover:bg-muted md:hidden"
        >
          <ArrowLeft aria-hidden="true" className="size-4" />
        </Link>
        {channel && !detail.error && (
          <>
            <ChannelIcon channel={channel} />
            <div className="min-w-0 flex-1">
              <h2 className="truncate text-sm font-semibold">{channel.name}</h2>
              <p className="text-xs text-muted-foreground">
                {channel.kind === "direct"
                  ? "Direct message"
                  : channel.kind === "project"
                    ? "Project channel"
                    : "Workspace channel"}
                {channel.kind !== "direct" && channel.private ? " · Private" : ""}
              </p>
            </div>
            <Button
              size="small"
              variant="ghost"
              disabled={readAction.busy || seenThrough === 0}
              onClick={() =>
                void readAction.perform(async () => {
                  await chat.markRead(workspace.id, id, seenThrough);
                  updated();
                })
              }
            >
              <Check aria-hidden="true" /> Mark read
            </Button>
            {channel.can_manage && channel.writable && (
              <ManageChannel workspace={workspace} channel={channel} />
            )}
          </>
        )}
      </div>
      {readAction.error && (
        <div className="p-3">
          <Feedback error message={readAction.error} />
        </div>
      )}
      {detail.error && (
        <div className="grid gap-2 p-4">
          <Feedback error message={detail.error} />
          <Button variant="secondary" className="w-fit" onClick={detail.reload}>
            Retry conversation
          </Button>
        </div>
      )}
      {!channel && !detail.error && (
        <div className="grid gap-3 p-5" role="status" aria-label="Loading conversation">
          <Skeleton className="h-10 w-3/4" />
          <Skeleton className="h-10 w-1/2" />
        </div>
      )}
      {channel && !detail.error && (
        <>
          <MessageFeed
            workspace={workspace.id}
            channel={channel}
            focus={root ? undefined : focus}
            changeKey={changeKey}
            onChange={updated}
            onRange={(sequence) => setSeenThrough((previous) => Math.max(previous, sequence))}
            onThread={(message) => router.push(chatPath(workspace.id, id, message))}
          />
          <Dialog
            open={Boolean(root)}
            onOpenChange={(open) => {
              if (!open) back();
            }}
          >
            {root && (
              <DialogContent className="flex max-h-[85dvh] flex-col">
                <div className="border-b p-4 pr-12">
                  <DialogTitle className="font-semibold">Thread</DialogTitle>
                  <DialogDescription className="text-xs text-muted-foreground">
                    Replies in {channel.name}
                  </DialogDescription>
                </div>
                <MessageFeed
                  key={root}
                  workspace={workspace.id}
                  channel={channel}
                  root={root}
                  focus={focus}
                  changeKey={`${changeKey}:${frame?.type ?? ""}`}
                  onChange={updated}
                  onRange={(sequence) => setSeenThrough((previous) => Math.max(previous, sequence))}
                />
              </DialogContent>
            )}
          </Dialog>
        </>
      )}
    </div>
  );
}

function MessageFeed({
  workspace,
  channel,
  root,
  focus,
  changeKey,
  onRange,
  onChange,
  onThread,
}: {
  workspace: string;
  channel: ChannelDetail;
  root?: string;
  focus?: string;
  changeKey: string;
  onRange: (sequence: number) => void;
  onChange: () => void;
  onThread?: (id: string) => void;
}) {
  const [pageCount, setPageCount] = useState(1);
  const box = useRef<HTMLDivElement>(null);
  const latest = useRef<number | undefined>(undefined);
  const range = useRef(onRange);
  useEffect(() => {
    range.current = onRange;
  }, [onRange]);
  const request = useLoad(
    useCallback(async () => {
      void changeKey;
      const pinned = [...new Set([root, focus].filter((id): id is string => Boolean(id)))];
      const [current, featured] = await Promise.all([
        chat.history(workspace, channel.id, root),
        Promise.all(pinned.map((id) => chat.message(workspace, channel.id, id))),
      ]);
      for (let page = 1; page < pageCount && current.next_before; page += 1) {
        const older = await chat.history(workspace, channel.id, root, current.next_before);
        current.items.unshift(...older.items);
        current.next_before = older.next_before;
      }
      const ids = new Set(current.items.map((message) => message.id));
      return { ...current, featured: featured.filter((message) => !ids.has(message.id)) };
    }, [workspace, channel.id, root, focus, pageCount, changeKey]),
    chatError,
  );

  const items = request.data?.items;
  useEffect(() => {
    if (!items || !box.current) return;
    const last = items.at(-1)?.sequence ?? 0;
    const element = box.current;
    if (
      latest.current === undefined ||
      (last > latest.current &&
        element.scrollHeight - element.scrollTop - element.clientHeight < 140)
    ) {
      element.scrollTop = element.scrollHeight;
    }
    latest.current = last;
    range.current(last);
  }, [items]);

  async function send(body: string, nonce: string) {
    await chat.send(workspace, channel.id, body, nonce, root);
    onChange();
    request.refresh();
  }

  const row = (message: Message) => (
    <MessageRow
      key={message.id}
      workspace={workspace}
      channel={channel}
      message={message}
      highlight={message.id === focus}
      onChange={() => {
        onChange();
        request.refresh();
      }}
      onThread={root ? undefined : onThread}
    />
  );

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col">
      <div
        ref={box}
        tabIndex={0}
        role="region"
        aria-label={root ? "Thread history" : "Message history"}
        className="min-h-32 flex-1 overflow-y-auto p-3 sm:p-4 md:max-h-[53dvh]"
      >
        {request.error && (
          <div className="grid gap-2">
            <Feedback error message={request.error} />
            <Button variant="secondary" onClick={request.reload}>
              Retry messages
            </Button>
          </div>
        )}
        {!request.data && !request.error && (
          <div className="grid gap-3" role="status" aria-label="Loading messages">
            <Skeleton className="h-12 w-3/4" />
            <Skeleton className="h-12 w-1/2" />
          </div>
        )}
        {!request.error && request.data && (
          <>
            {request.data.featured.map(row)}
            {request.data.next_before && (
              <Button variant="ghost" size="small" onClick={() => setPageCount(pageCount + 1)}>
                Load earlier messages
              </Button>
            )}
            {request.data.items.length === 0 && (
              <p className="p-3 text-sm text-muted-foreground">
                {root ? "No replies yet." : "No messages yet. Start the conversation."}
              </p>
            )}
            <ol className="grid gap-1" aria-label={root ? "Replies" : "Messages"}>
              {request.data.items.map((message) => (
                <li key={message.id}>{row(message)}</li>
              ))}
            </ol>
          </>
        )}
      </div>
      {request.data && !request.error && (
        <div className="border-t p-3 sm:p-4">
          {root && request.data.featured.find((message) => message.id === root)?.deleted_at ? (
            <p className="text-sm text-muted-foreground">This thread is closed to new replies.</p>
          ) : channel.writable ? (
            <Composer
              label={root ? "Write a reply" : "Write a message"}
              workspace={workspace}
              channel={channel.id}
              onSend={send}
            />
          ) : (
            <p className="text-sm text-muted-foreground">
              This project is archived. Its conversations are read-only.
            </p>
          )}
        </div>
      )}
    </div>
  );
}

function MessageRow({
  workspace,
  channel,
  message,
  highlight,
  onChange,
  onThread,
}: {
  workspace: string;
  channel: ChannelDetail;
  message: Message;
  highlight: boolean;
  onChange: () => void;
  onThread?: (message: string) => void;
}) {
  const { user } = useAuth();
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const action = useAction(chatError);
  const canEdit = channel.writable && message.author_id === user.id && !message.deleted_at;
  const posted = new Date(message.created_at);
  const names = new Map(message.mention_users.map((person) => [person.id, person.name]));
  const body = message.body.split(/(<@[\da-f-]{36}>)/gi).map((part, index) => {
    const name = names.get(part.slice(2, -1).toLowerCase());
    return name && part.startsWith("<@") ? (
      <span key={index} className="rounded bg-primary/10 px-0.5 font-medium text-primary">
        @{name}
      </span>
    ) : (
      part
    );
  });

  return (
    <article
      className={`flex min-w-0 gap-2 rounded-xl px-2 py-2.5 sm:gap-3 ${highlight ? "bg-primary/10 ring-1 ring-primary/30" : "hover:bg-muted/50"}`}
    >
      <Avatar name={message.author_name} className="size-8 shrink-0 rounded-lg text-xs" />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
          <span className="text-sm font-semibold">{message.author_name}</span>
          <time
            dateTime={message.created_at}
            title={posted.toLocaleString()}
            className="text-xs text-muted-foreground"
          >
            {posted.toLocaleDateString(undefined, { month: "short", day: "numeric" })} ·{" "}
            {posted.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}
          </time>
          {message.edited_at && !message.deleted_at && (
            <span className="text-xs text-muted-foreground">Edited</span>
          )}
          {message.seen_by_peer && !message.deleted_at && (
            <span className="text-xs text-muted-foreground">Seen</span>
          )}
        </div>
        {message.deleted_at ? (
          <p className="text-sm text-muted-foreground italic">Message deleted</p>
        ) : (
          <p className="mt-0.5 text-sm wrap-anywhere whitespace-pre-wrap">{body}</p>
        )}
        {editing && canEdit && (
          <div className="mt-2">
            <Composer
              label="Edit message text"
              initial={message.body}
              workspace={workspace}
              channel={channel.id}
              cancel={() => setEditing(false)}
              onSend={async (text) => {
                await chat.edit(workspace, channel.id, message, text);
                setEditing(false);
                onChange();
              }}
            />
          </div>
        )}
        <div className="mt-1 flex flex-wrap items-center gap-1">
          {!message.deleted_at &&
            reactions.map(({ id, icon, label }) => {
              const reaction = message.reactions.find((item) => item.kind === id);
              if (!channel.writable && !reaction) return null;
              return (
                <Button
                  key={id}
                  variant={reaction?.mine ? "secondary" : "ghost"}
                  size="small"
                  className="h-7 px-1.5 text-xs"
                  aria-label={`${label} reaction${reaction ? `, ${reaction.count}` : ""}`}
                  aria-pressed={reaction?.mine ?? false}
                  disabled={!channel.writable || action.busy}
                  onClick={() =>
                    void action.perform(async () => {
                      await chat.react(workspace, channel.id, message.id, id, !reaction?.mine);
                      onChange();
                    })
                  }
                >
                  {icon}
                  {reaction ? ` ${reaction.count}` : ""}
                </Button>
              );
            })}
          {onThread && (!message.deleted_at || message.reply_count > 0) && (
            <Button
              size="small"
              variant="ghost"
              className="h-7 text-xs"
              onClick={() => onThread(message.id)}
            >
              <MessageCircle aria-hidden="true" />{" "}
              {message.reply_count
                ? `${message.reply_count} ${message.reply_count === 1 ? "reply" : "replies"}`
                : "Reply"}
            </Button>
          )}
          {canEdit && !editing && (
            <>
              <Button
                size="small"
                variant="ghost"
                className="h-7 px-2"
                aria-label="Edit message"
                onClick={() => setEditing(true)}
              >
                <Pencil aria-hidden="true" />
              </Button>
              <Dialog open={deleting} onOpenChange={setDeleting}>
                <DialogTrigger asChild>
                  <Button
                    size="small"
                    variant="ghost"
                    className="h-7 px-2"
                    aria-label="Delete message"
                  >
                    <Trash2 aria-hidden="true" />
                  </Button>
                </DialogTrigger>
                <DialogContent className="grid gap-3 p-5">
                  <DialogTitle className="font-semibold">Delete message?</DialogTitle>
                  <DialogDescription className="text-sm text-muted-foreground">
                    The message text will be removed. Existing replies will remain available.
                  </DialogDescription>
                  {action.error && <Feedback error message={action.error} />}
                  <Button
                    className="w-fit"
                    disabled={action.busy}
                    onClick={() =>
                      void action.perform(async () => {
                        await chat.remove(workspace, channel.id, message);
                        setDeleting(false);
                        onChange();
                      })
                    }
                  >
                    Delete message
                  </Button>
                </DialogContent>
              </Dialog>
            </>
          )}
        </div>
        {action.error && !deleting && <Feedback error message={action.error} />}
      </div>
    </article>
  );
}
