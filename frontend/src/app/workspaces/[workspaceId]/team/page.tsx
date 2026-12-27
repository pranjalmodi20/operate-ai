import { WorkspaceTeam } from "@/components/workspaces/workspace-team";

export default async function TeamPage({
  searchParams,
}: {
  searchParams: Promise<{ setup?: string; member?: string | string[]; invite?: string }>;
}) {
  const { setup, member, invite } = await searchParams;
  const selectedMember =
    typeof member === "string" && /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(member)
      ? member
      : undefined;
  return (
    <WorkspaceTeam
      onboarding={setup === "1"}
      selectedMember={selectedMember}
      inviteReviewer={invite === "reviewer"}
    />
  );
}
