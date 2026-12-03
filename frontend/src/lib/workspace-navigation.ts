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
    available: false,
    description: "Shared workspace files will appear here when document management is available.",
  },
  {
    slug: "meetings",
    label: "Meetings",
    group: "Collaborate",
    available: false,
    description: "Meeting schedules and notes will appear here when meetings are available.",
  },
  {
    slug: "ai-assistant",
    label: "AI Assistant",
    group: "Intelligence",
    available: false,
    description:
      "Workspace questions and AI-assisted planning will appear here when the assistant is available.",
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
    slug: "reports",
    label: "Reports",
    group: "Manage",
    available: false,
    description: "Workspace reports will appear here once reporting is available.",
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
