import "@xyflow/react/dist/style.css";

import { Insights } from "@/components/intelligence/insights";

export default async function InsightsPage({
  searchParams,
}: {
  searchParams: Promise<{ project?: string | string[] }>;
}) {
  const { project } = await searchParams;
  return (
    <Insights
      key={String(project ?? "")}
      initialProject={typeof project === "string" ? project : undefined}
    />
  );
}
