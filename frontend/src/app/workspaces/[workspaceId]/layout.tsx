import type { ReactNode } from "react";

import { WorkspaceShell } from "@/components/workspaces/workspace-shell";

export default async function WorkspaceScopeLayout({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<{ workspaceId: string }>;
}) {
  const { workspaceId } = await params;
  return (
    <WorkspaceShell key={workspaceId} id={workspaceId}>
      {children}
    </WorkspaceShell>
  );
}
