"use client";

import { Bell, Check, ChevronsUpDown, Inbox, Layers, LogOut, Settings2 } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useState } from "react";

import { leaveSession, useAuth } from "@/components/auth/auth-state";
import { useChatRealtime } from "@/components/chat/chat-realtime";
import { Feedback } from "@/components/auth/fields";
import { Avatar, avatarInitials } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import {
  Dropdown,
  DropdownContent,
  DropdownItem,
  DropdownLabel,
  DropdownSeparator,
  DropdownTrigger,
} from "@/components/ui/dropdown";
import { Skeleton } from "@/components/ui/skeleton";
import { useAction, useLoad } from "@/components/workspaces/requests";
import { workspacePath } from "@/lib/workspace-navigation";
import { roleName, type Workspace, workspaces } from "@/lib/workspaces";
import { authApi } from "@/lib/auth";
import { chat, chatError, chatPath } from "@/lib/chat";
import { monitoring } from "@/lib/monitoring";

export function WorkspaceSwitcher({
  workspace,
  memberships,
  onNavigate,
}: {
  workspace: Workspace;
  memberships: Workspace[];
  onNavigate?: () => void;
}) {
  return (
    <Dropdown>
      <DropdownTrigger asChild>
        <Button className="min-h-13 w-full justify-start gap-2.5 p-2 font-normal">
          <Avatar name={workspace.name} className="size-8" />
          <span className="min-w-0 flex-1 text-left">
            <span className="block truncate text-xs font-semibold text-foreground">
              {workspace.name}
            </span>
            <span className="block truncate text-[11px] text-muted-foreground">
              {roleName[workspace.role]}
            </span>
          </span>
          <span className="sr-only">Switch workspace</span>
          <ChevronsUpDown aria-hidden="true" className="size-3.5 text-muted-foreground" />
        </Button>
      </DropdownTrigger>
      <DropdownContent align="start" className="w-58">
        <DropdownLabel className="px-2.5 py-1.5 text-xs font-semibold text-muted-foreground">
          Your workspaces
        </DropdownLabel>
        {memberships.map((org) => (
          <DropdownItem key={org.id} asChild onSelect={onNavigate}>
            <Link
              href={workspacePath(org.id)}
              aria-current={workspace.id === org.id ? "true" : undefined}
            >
              <Avatar name={org.name} className="size-6 rounded-md text-[10px]" />
              <span className="min-w-0 flex-1 truncate">
                {org.id === workspace.id ? workspace.name : org.name}
              </span>
              {org.id === workspace.id && <Check aria-hidden="true" className="text-primary" />}
            </Link>
          </DropdownItem>
        ))}
        <DropdownSeparator />
        <DropdownItem asChild onSelect={onNavigate}>
          <Link href="/workspaces">
            <Layers aria-hidden="true" /> Manage workspaces
          </Link>
        </DropdownItem>
      </DropdownContent>
    </Dropdown>
  );
}

export function ProfileMenu() {
  const { user } = useAuth();
  const action = useAction();
  return (
    <>
      <Dropdown>
        <DropdownTrigger asChild>
          <Button
            variant="ghost"
            size="icon"
            aria-label={`${avatarInitials(user.name)}, Open account menu`}
            className="rounded-xl"
          >
            <Avatar name={user.name} className="rounded-full" />
          </Button>
        </DropdownTrigger>
        <DropdownContent align="end" className="w-64 max-w-[calc(100vw-1.25rem)]">
          <DropdownLabel className="px-3 py-2.5">
            <span className="block text-sm font-semibold break-words">{user.name}</span>
            <span className="mt-0.5 block text-xs break-all text-muted-foreground">
              {user.email}
            </span>
          </DropdownLabel>
          <DropdownSeparator />
          <DropdownItem asChild>
            <Link href="/settings">
              <Settings2 aria-hidden="true" /> Account settings
            </Link>
          </DropdownItem>
          <DropdownItem asChild>
            <Link href="/workspaces">
              <Layers aria-hidden="true" /> All workspaces
            </Link>
          </DropdownItem>
          <DropdownSeparator />
          <DropdownItem
            disabled={action.busy}
            onSelect={() =>
              void action.perform(async () => {
                await authApi.logout();
                leaveSession();
              })
            }
          >
            <LogOut aria-hidden="true" /> Sign out
          </DropdownItem>
        </DropdownContent>
      </Dropdown>
      {action.error && (
        <div className="fixed right-4 bottom-4 z-40 max-w-[calc(100%-2rem)] rounded-xl border bg-card px-4 py-3 shadow-lg">
          <Feedback error message={action.error} />
        </div>
      )}
    </>
  );
}

function NotificationList() {
  const request = useLoad(workspaces.incoming);
  if (request.error) {
    return (
      <div className="grid gap-2 px-3 py-3">
        <Feedback message={request.error} error />
        <DropdownItem
          onSelect={(event) => {
            event.preventDefault();
            request.reload();
          }}
        >
          Retry notifications
        </DropdownItem>
      </div>
    );
  }
  if (!request.data) {
    return (
      <div role="status" aria-label="Loading notifications" className="grid gap-2 px-3 py-4">
        <Skeleton className="h-4 w-36" />
        <Skeleton className="h-3 w-48" />
      </div>
    );
  }
  if (!request.data.length) {
    return (
      <div className="px-3 py-5 text-center">
        <Inbox aria-hidden="true" className="mx-auto mb-2 size-5 text-primary" />
        <p className="text-sm font-medium">No pending invitations</p>
        <p className="mt-1 text-xs text-muted-foreground">
          Workspace invitations can also be opened from email.
        </p>
      </div>
    );
  }
  return (
    <>
      {request.data.map((invite) => (
        <DropdownItem key={invite.id} asChild>
          <Link href="/workspaces">
            <Inbox aria-hidden="true" className="text-primary" />
            <span className="min-w-0">
              <span className="block truncate font-medium">{invite.organization_name}</span>
              <span className="block text-xs text-muted-foreground">
                Workspace invitation · {roleName[invite.role]}
              </span>
            </span>
          </Link>
        </DropdownItem>
      ))}
    </>
  );
}

export function NotificationMenu({ workspace }: { workspace?: string }) {
  const [open, setOpen] = useState(false);
  const { revision } = useChatRealtime();
  const messages = useLoad(
    useCallback(() => {
      void revision;
      return workspace ? chat.notifications(workspace) : Promise.resolve([]);
    }, [workspace, revision]),
    chatError,
  );
  const pathname = usePathname();
  const projectNotices = useLoad(
    useCallback(() => {
      void pathname;
      void open;
      return workspace ? monitoring.inbox(workspace) : Promise.resolve(null);
    }, [workspace, open, pathname]),
  );
  const unread = messages.data?.some((message) => !message.read_at);
  const projectUnread = projectNotices.data?.unread ?? 0;
  const descriptions = {
    mention: "mentioned you",
    reply: "replied to your message",
    direct: "sent you a message",
  };
  return (
    <Dropdown open={open} onOpenChange={setOpen}>
      <DropdownTrigger asChild>
        <Button variant="ghost" size="icon" aria-label="Notifications" className="relative">
          <Bell aria-hidden="true" />
          {(unread || projectUnread > 0) && (
            <span
              aria-label={unread ? "Unread message notifications" : "Unread project notifications"}
              className="absolute top-1.5 right-1.5 size-2 rounded-full bg-primary ring-2 ring-background"
            />
          )}
        </Button>
      </DropdownTrigger>
      <DropdownContent align="end" className="w-72 max-w-[calc(100vw-1.25rem)]">
        <DropdownLabel className="px-3 py-2 text-sm font-semibold">Notifications</DropdownLabel>
        <DropdownSeparator />
        {workspace && (
          <DropdownItem asChild>
            <Link href={workspacePath(workspace, "notifications")}>
              <Bell aria-hidden="true" />
              Notification center{projectUnread > 0 ? ` · ${projectUnread} unread` : ""}
            </Link>
          </DropdownItem>
        )}
        {open && (
          <>
            {workspace && (
              <>
                <DropdownLabel className="px-3 text-xs text-muted-foreground">
                  Messages
                </DropdownLabel>
                {messages.error && (
                  <DropdownItem
                    onSelect={(event) => {
                      event.preventDefault();
                      messages.refresh();
                    }}
                  >
                    Retry message notifications
                  </DropdownItem>
                )}
                {!messages.data && !messages.error && (
                  <Skeleton
                    className="mx-3 my-2 h-4 w-36"
                    aria-label="Loading message notifications"
                  />
                )}
                {messages.data?.length === 0 && (
                  <p className="px-3 py-2 text-sm text-muted-foreground">
                    No message notifications.
                  </p>
                )}
                <div className="max-h-60 overflow-y-auto">
                  {messages.data?.map((message) => (
                    <DropdownItem key={message.id} asChild>
                      <Link
                        href={chatPath(
                          workspace,
                          message.channel_id,
                          message.thread_root_id ?? undefined,
                          message.message_id,
                        )}
                      >
                        <span
                          className={`block min-w-0 ${message.read_at ? "text-muted-foreground" : "font-semibold"}`}
                        >
                          <span className="block wrap-anywhere">
                            {message.author_name} {descriptions[message.kind]}
                          </span>
                          <span className="block truncate text-xs text-muted-foreground">
                            {message.channel_name}
                          </span>
                        </span>
                      </Link>
                    </DropdownItem>
                  ))}
                </div>
                <DropdownSeparator />
              </>
            )}
            <NotificationList />
          </>
        )}
      </DropdownContent>
    </Dropdown>
  );
}
