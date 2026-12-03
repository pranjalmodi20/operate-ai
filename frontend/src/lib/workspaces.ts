import { ApiError, apiRequest } from "@/lib/api";
import { authErrorMessage, authorized, cookieMutation } from "@/lib/auth";

export type Role = "owner" | "manager" | "member";
export type AssignableRole = Exclude<Role, "owner">;
export type Decision = "accept" | "decline";
export type Workspace = { id: string; name: string; role: Role; membership_id: string };
export type Settings = { name: string; description: string; timezone: string };
export type Dashboard = Workspace & { settings: Settings; member_count: number };
export type Member = { id: string; name: string; email: string; role: Role; joined_at: string };
export type MemberDetails = Member & { skills: string[]; weekly_hours: number | null };
export type MemberPage = { items: Member[]; next_cursor: string | null };
export type Invitation = {
  id: string;
  organization_id: string;
  organization_name: string;
  role: AssignableRole;
  status: string;
  expires_at: string;
};

type Path = `/api/v1/${string}`;
const root = "/api/v1/workspaces";
const invitations = "/api/v1/workspace-invitations";

export function endpoint(id: string): Path {
  return `${root}/${encodeURIComponent(id)}`;
}

export function read<T>(path: Path): Promise<T> {
  return authorized(() => apiRequest(path, (data) => data as T, { credentials: "include" }));
}

export function write<T>(path: Path, data?: object, method?: string): Promise<T> {
  return authorized(() => cookieMutation(path, (payload) => payload as T, data, method));
}

export const workspaces = {
  list: () => read<Workspace[]>(root),
  create: (name: string) => write<Workspace>(root, { name }),
  dashboard: (id: string) => read<Dashboard>(endpoint(id)),
  updateSettings: (id: string, settings: Settings) =>
    write<Settings>(`${endpoint(id)}/settings`, settings, "PATCH"),
  members: (id: string, q: string, cursor?: string, limit?: number) => {
    const params = new URLSearchParams({ q });
    if (cursor) params.set("cursor", cursor);
    if (limit) params.set("limit", String(limit));
    return read<MemberPage>(`${endpoint(id)}/members?${params}`);
  },
  member: (id: string, member: string) =>
    read<MemberDetails>(`${endpoint(id)}/members/${encodeURIComponent(member)}`),
  updateProfile: (id: string, member: string, skills: string[], weekly_hours: number | null) =>
    write<MemberDetails>(
      `${endpoint(id)}/members/${encodeURIComponent(member)}/profile`,
      {
        skills,
        weekly_hours,
      },
      "PATCH",
    ),
  updateRole: (id: string, member: string, role: AssignableRole) =>
    write<Member>(`${endpoint(id)}/members/${encodeURIComponent(member)}`, { role }, "PATCH"),
  remove: (id: string, member: string) =>
    write<void>(`${endpoint(id)}/members/${encodeURIComponent(member)}`, undefined, "DELETE"),
  invite: (id: string, email: string, role: AssignableRole) =>
    write<Invitation>(`${endpoint(id)}/invitations`, { email, role }),
  incoming: () => read<Invitation[]>(invitations),
  decide: (id: string, decision: Decision) =>
    write<Invitation>(`${invitations}/${encodeURIComponent(id)}/decision`, { decision }),
  redeem: (token: string, decision: Decision) =>
    write<Invitation>(`${invitations}/redeem`, { token, decision }),
};

export const roleName: Record<Role, string> = {
  owner: "Owner",
  manager: "Manager",
  member: "Member",
};

export function workspaceError(error: unknown) {
  if (error instanceof ApiError) {
    if (error.status === 404) return "This workspace resource is unavailable.";
    if (error.code === "workspace_permission_denied") return "Your workspace role cannot do this.";
    if (error.code === "already_a_member") return "This person is already a workspace member.";
    if (error.code === "member_owns_projects")
      return "Transfer this member’s projects before removing them.";
    if (error.code === "invitation_pending")
      return "An invitation is already pending for this address.";
  }
  return authErrorMessage(error);
}
