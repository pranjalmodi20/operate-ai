import { ProjectPlanner } from "@/components/planning/project-planner";

export default async function PlanProjectPage({
  searchParams,
}: {
  searchParams: Promise<{ run?: string | string[] }>;
}) {
  const { run } = await searchParams;
  return (
    <ProjectPlanner key={String(run ?? "")} runId={typeof run === "string" ? run : undefined} />
  );
}
