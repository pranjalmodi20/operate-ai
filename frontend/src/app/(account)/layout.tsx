import Link from "next/link";
import type { ReactNode } from "react";

export default function AccountLayout({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
      <header className="flex items-center border-b bg-card px-6 py-5 lg:items-start lg:border-r lg:border-b-0 lg:bg-[radial-gradient(ellipse_at_bottom_left,#33513a,transparent_65%)] lg:p-10">
        <Link
          href="/"
          className="inline-flex items-center gap-3 rounded-md text-base font-semibold focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ring"
        >
          <span aria-hidden="true" className="size-3 rounded-sm bg-primary" />
          Operate AI
        </Link>
      </header>
      <main className="grid justify-items-center px-6 py-12 sm:px-10 lg:place-items-center">
        {children}
      </main>
    </div>
  );
}
