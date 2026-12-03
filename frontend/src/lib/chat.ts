import { ApiError, websocketUrl } from "@/lib/api";
import { workspacePath } from "@/lib/workspace-navigation";
import { endpoint, read, workspaceError, write } from "@/lib/workspaces";

export type Channel = {
  id: string;
  kind: "organization" | "project" | "direct";
  name: string;
  private: boolean;
  project_id: string | null;
  unread: number;
};
export type ChannelDetail = Channel & { can_manage: boolean; writable: boolean };
export type Person = { id: string; name: string; membership_id: string };
export type Reaction = "like" | "celebrate" | "thanks";
export type Message = {
  id: string;
  author_id: string;
  author_name: string;
  body: string;
  sequence: number;
  version: number;
  created_at: string;
  edited_at: string | null;
  deleted_at: string | null;
  mention_users: Pick<Person, "id" | "name">[];
  reply_count: number;
  seen_by_peer: boolean;
  reactions: { kind: Reaction; count: number; mine: boolean }[];
};
export type Notification = {
  id: string;
  channel_id: string;
  author_name: string;
  channel_name: string;
  thread_root_id: string | null;
  message_id: string;
  kind: "mention" | "direct" | "reply";
  read_at: string | null;
};
type ChannelPage = { items: Channel[]; next_cursor: string | null };
type MessagePage = { items: Message[]; next_before: number | null };
type ChannelInput = {
  name: string;
  project_id: string | null;
  private: boolean;
  membership_ids: string[];
};

function base(workspace: string) {
  return `${endpoint(workspace)}/chat` as const;
}

function channel(workspace: string, id: string) {
  return `${base(workspace)}/channels/${encodeURIComponent(id)}` as const;
}

function item(workspace: string, id: string, message: string) {
  return `${channel(workspace, id)}/messages/${encodeURIComponent(message)}` as const;
}

export function chatPath(workspace: string, channelId?: string, root?: string, message?: string) {
  const params = new URLSearchParams();
  if (channelId) params.set("channel", channelId);
  if (root) params.set("thread", root);
  if (message) params.set("message", message);
  return `${workspacePath(workspace, "messages")}${params.size ? `?${params}` : ""}`;
}

export function chatError(error: unknown) {
  return error instanceof ApiError && error.detail ? error.detail : workspaceError(error);
}

export const chat = {
  socket: (workspace: string) =>
    websocketUrl(`/ws/v1/workspaces/${encodeURIComponent(workspace)}/chat`),
  channels: (workspace: string, cursor?: string) =>
    read<ChannelPage>(
      `${base(workspace)}/channels${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`,
    ),
  create: (workspace: string, data: ChannelInput) =>
    write<Channel>(`${base(workspace)}/channels`, data),
  direct: (workspace: string, membership_id: string) =>
    write<ChannelDetail>(`${base(workspace)}/direct`, { membership_id }),
  details: (workspace: string, id: string) => read<ChannelDetail>(channel(workspace, id)),
  people: (workspace: string, id: string, query = "") =>
    read<Person[]>(`${channel(workspace, id)}/people?q=${encodeURIComponent(query)}`),
  members: (workspace: string, id: string, member: string, add: boolean) =>
    write<void>(
      `${channel(workspace, id)}/members/${encodeURIComponent(member)}`,
      undefined,
      add ? "PATCH" : "DELETE",
    ),
  history: (workspace: string, id: string, root?: string, before?: number) => {
    const params = new URLSearchParams({ limit: "25" });
    if (root) params.set("root", root);
    if (before) params.set("before", String(before));
    return read<MessagePage>(`${channel(workspace, id)}/messages?${params}`);
  },
  message: (workspace: string, id: string, message: string) =>
    read<Message>(item(workspace, id, message)),
  send: (workspace: string, id: string, body: string, client_id: string, thread_root_id?: string) =>
    write<Message>(`${channel(workspace, id)}/messages`, { body, client_id, thread_root_id }),
  edit: (workspace: string, id: string, message: Message, body: string) =>
    write<Message>(item(workspace, id, message.id), { body, version: message.version }, "PATCH"),
  remove: (workspace: string, id: string, message: Message) =>
    write<Message>(
      `${item(workspace, id, message.id)}?version=${message.version}`,
      undefined,
      "DELETE",
    ),
  react: (workspace: string, id: string, message: string, kind: Reaction, enabled: boolean) =>
    write<Message>(`${item(workspace, id, message)}/reaction`, { kind, enabled }, "PATCH"),
  markRead: (workspace: string, id: string, sequence: number) =>
    write<{ sequence: number }>(`${channel(workspace, id)}/read`, { sequence }, "PATCH"),
  notifications: (workspace: string) => read<Notification[]>(`${base(workspace)}/notifications`),
};
