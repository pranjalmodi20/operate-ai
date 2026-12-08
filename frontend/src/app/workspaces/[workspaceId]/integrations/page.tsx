import { WorkspaceIntegrations } from "@/components/workspaces/workspace-integrations";

export default async function IntegrationsPage({
  searchParams,
}: {
  searchParams: Promise<{ github?: string | string[] }>;
}) {
  const { github } = await searchParams;
  return <WorkspaceIntegrations outcome={typeof github === "string" ? github : undefined} />;
}
