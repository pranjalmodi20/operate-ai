"use client";

import { CircleAlert } from "lucide-react";
import Link from "next/link";

import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";

export default function WorkspaceError({ reset }: { reset: () => void }) {
  return (
    <main className="mx-auto max-w-2xl px-5 py-14">
      <h1 className="sr-only">Workspace error</h1>
      <Card>
        <EmptyState
          icon={<CircleAlert />}
          title="The workspace didn’t load"
          description="Try loading the page again or return to your workspace list."
          action={
            <div className="flex flex-wrap justify-center gap-2">
              <Button onClick={reset}>Try again</Button>
              <Link href="/workspaces" className={buttonVariants({ variant: "ghost" })}>
                All workspaces
              </Link>
            </div>
          }
        />
      </Card>
    </main>
  );
}
