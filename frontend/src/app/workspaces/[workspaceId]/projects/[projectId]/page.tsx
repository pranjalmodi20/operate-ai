import { ProjectDetail } from "@/components/projects/project-details";

export default async function ProjectPage({
  params,
  searchParams,
}: {
  params: Promise<{ projectId: string }>;
  searchParams: Promise<{ tab?: string | string[]; task?: string | string[] }>;
}) {
  const [{ projectId }, { tab, task }] = await Promise.all([params, searchParams]);
  const section =
    tab === "tasks" || tab === "members" || tab === "milestones" || tab === "settings"
      ? tab
      : "overview";
  return (
    <ProjectDetail
      key={projectId}
      projectId={projectId}
      tab={section}
      selectedTask={typeof task === "string" ? task : undefined}
    />
  );
}
