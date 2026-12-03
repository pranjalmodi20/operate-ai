import { ApprovalCenter } from "@/components/approvals/approval-center";

export default async function ApprovalCenterPage({
  searchParams,
}: {
  searchParams: Promise<{ approval?: string | string[] }>;
}) {
  const { approval } = await searchParams;
  return (
    <ApprovalCenter
      key={String(approval ?? "")}
      initial={typeof approval === "string" ? approval : undefined}
    />
  );
}
