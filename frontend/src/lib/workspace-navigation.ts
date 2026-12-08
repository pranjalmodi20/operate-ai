export const workspaceSections = [
  { slug: "", label: "Overview", group: "Workspace", available: true, description: "" },
  {
    slug: "projects",
    label: "Projects",
    group: "Workspace",
    available: true,
    description: "",
  },
  {
    slug: "my-tasks",
    label: "My Tasks",
    group: "Workspace",
    available: true,
    description: "",
  },
  {
    slug: "calendar",
    label: "Calendar",
    group: "Workspace",
    available: true,
    description: "",
  },
  { slug: "team", label: "Team", group: "Workspace", available: true, description: "" },
  {
    slug: "messages",
    label: "Messages",
    group: "Collaborate",
    available: true,
    description: "",
  },
  {
    slug: "documents",
    label: "Documents",
    group: "Collaborate",
    available: true,
    description: "",
  },
  {
    slug: "meetings",
    label: "Meetings",
    group: "Collaborate",
    available: true,
    description: "",
  },
  {
    slug: "ai-assistant",
    label: "AI Assistant",
    group: "Intelligence",
    available: true,
    description: "",
  },
  {
    slug: "ai-insights",
    label: "AI Insights",
    group: "Intelligence",
    available: true,
    description: "",
  },
  {
    slug: "approval-center",
    label: "Approval Center",
    group: "Intelligence",
    available: true,
    description: "",
  },
  {
    slug: "agent-activity",
    label: "Agent Activity",
    group: "Intelligence",
    available: true,
    description: "",
  },
  {
    slug: "reports",
    label: "Reports",
    group: "Manage",
    available: true,
    description: "",
  },
  {
    slug: "notifications",
    label: "Notification center",
    group: "Manage",
    available: true,
    description: "",
  },
  {
    slug: "integrations",
    label: "Integrations",
    group: "Manage",
    available: true,
    description: "",
  },
  { slug: "settings", label: "Settings", group: "Manage", available: true, description: "" },
] as const;

export type WorkspaceSection = (typeof workspaceSections)[number];
export type SectionSlug = WorkspaceSection["slug"];

export function workspacePath(id: string, section: SectionSlug = "") {
  return `/workspaces/${encodeURIComponent(id)}${section ? `/${section}` : ""}`;
}

export function sectionForSlug(slug: string) {
  return workspaceSections.find((section) => section.slug === slug);
}

export function matchesSearch(label: string, query: string) {
  return label.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase());
}
