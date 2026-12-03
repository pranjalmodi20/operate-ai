import type { Metadata } from "next";

import { Connectivity } from "@/components/connectivity";
import { Brand } from "@/components/ui/brand";

export const metadata: Metadata = { title: "Connectivity" };

export default function ConnectivityPage() {
  return (
    <>
      <header className="border-b bg-card">
        <div className="mx-auto flex h-16 max-w-4xl items-center px-5 sm:px-8">
          <Brand />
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
