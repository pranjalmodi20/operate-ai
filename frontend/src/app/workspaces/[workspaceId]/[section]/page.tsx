import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { notFound } from "next/navigation";

import { buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { sectionIcons } from "@/components/workspaces/section-icons";
import { sectionForSlug, workspacePath } from "@/lib/workspace-navigation";

export default async function UpcomingModule({
  params,
}: {
  params: Promise<{ workspaceId: string; section: string }>;
}) {
  const { workspaceId, section: slug } = await params;
  const section = sectionForSlug(slug);
  if (!section || section.available) notFound();
  const Icon = sectionIcons[section.slug];

  return (
    <>
      <h1 className="text-3xl font-semibold tracking-[-0.05em] sm:text-4xl">{section.label}</h1>
      <Card className="mt-6">
        <EmptyState
          icon={<Icon />}
          title="Coming soon"
          description={section.description}
          action={
            <Link
              href={workspacePath(workspaceId)}
              className={buttonVariants({ variant: "ghost" })}
            >
              <ArrowLeft aria-hidden="true" /> Back to overview
            </Link>
          }
        />
      </Card>
    </>
  );
}
