import Link from "next/link";

import { Connectivity } from "@/components/connectivity";

export default function Home() {
  return (
    <>
      <header className="border-b border-border">
        <div className="mx-auto flex h-16 max-w-4xl items-center gap-3 px-5 sm:px-8">
          <span aria-hidden="true" className="size-2.5 rounded-sm bg-primary" />
          <span className="text-sm font-semibold tracking-tight">Operate AI</span>
          <Link
            href="/workspaces"
            className="ml-auto rounded text-sm font-medium text-primary hover:underline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ring"
          >
            Workspaces
          </Link>
        </div>
      </header>
      <main className="mx-auto max-w-4xl px-5 py-12 sm:px-8 sm:py-20">
        <h1 className="text-3xl font-semibold tracking-tight sm:text-5xl">Connectivity</h1>
        <p className="mt-4 max-w-lg text-sm leading-6 text-muted-foreground sm:text-base">
          Check whether this browser can reach the API and whether the API can query PostgreSQL.
        </p>
        <Connectivity />
      </main>
    </>
  );
}
