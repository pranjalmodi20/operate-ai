import { WorkspaceIntegrations } from "@/components/workspaces/workspace-integrations";

export default async function IntegrationsPage({
  searchParams,
}: {
  searchParams: Promise<{ github?: string; provider?: string; result?: string }>;
}) {
  const { github, provider, result } = await searchParams;
  return (
    <WorkspaceIntegrations
      outcome={typeof github === "string" ? github : undefined}
      externalOutcome={typeof result === "string" ? result : undefined}
      externalProvider={typeof provider === "string" ? provider : undefined}
    />
  );
}
