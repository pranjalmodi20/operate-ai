import { WorkspaceTeam } from "@/components/workspaces/workspace-team";

export default async function TeamPage({
  searchParams,
}: {
  searchParams: Promise<{ setup?: string }>;
}) {
  return <WorkspaceTeam onboarding={(await searchParams).setup === "1"} />;
}
