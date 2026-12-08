import {
  Activity,
  Bell,
  CalendarDays,
  ChartNoAxesColumnIncreasing,
  ClipboardCheck,
  FolderKanban,
  LayoutGrid,
  ListTodo,
  MessageCircle,
  NotebookText,
  Plug,
  Settings,
  Sparkles,
  UsersRound,
  Video,
  WandSparkles,
} from "lucide-react";

import type { SectionSlug } from "@/lib/workspace-navigation";

export const sectionIcons = {
  "": LayoutGrid,
  projects: FolderKanban,
  "my-tasks": ListTodo,
  calendar: CalendarDays,
  team: UsersRound,
  messages: MessageCircle,
  documents: NotebookText,
  meetings: Video,
  "ai-assistant": Sparkles,
  "ai-insights": WandSparkles,
  "approval-center": ClipboardCheck,
  "agent-activity": Activity,
  reports: ChartNoAxesColumnIncreasing,
  notifications: Bell,
  integrations: Plug,
  settings: Settings,
} satisfies Record<SectionSlug, typeof LayoutGrid>;
