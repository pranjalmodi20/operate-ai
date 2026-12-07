import "@xyflow/react/dist/style.css";

import { Insights } from "@/components/intelligence/insights";

export default async function InsightsPage({
  searchParams,
}: {
  searchParams: Promise<{ project?: string | string[]; insight?: string | string[] }>;
}) {
  const { project, insight } = await searchParams;
  return (
    <Insights
      key={String(project ?? "") + String(insight ?? "")}
      initialProject={typeof project === "string" ? project : undefined}
      initialInsight={typeof insight === "string" ? insight : undefined}
    />
  );
}
