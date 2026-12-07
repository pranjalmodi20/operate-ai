import { WorkspaceReports } from "@/components/monitoring/workspace-monitoring";

export default async function ReportsPage({
  searchParams,
}: {
  searchParams: Promise<{ kind?: string; report?: string }>;
}) {
  const params = await searchParams;
  const kind = params.kind === "weekly" ? "weekly" : "daily";
  const id = typeof params.report === "string" ? params.report : undefined;
  return <WorkspaceReports key={kind + (id ?? "")} initialKind={kind} initialReport={id} />;
}
