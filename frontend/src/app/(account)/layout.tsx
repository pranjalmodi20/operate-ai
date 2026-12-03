import type { ReactNode } from "react";

import { Brand } from "@/components/ui/brand";

export default function AccountLayout({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
      <header className="flex items-center border-b bg-card px-6 py-5 lg:items-start lg:border-r lg:border-b-0 lg:bg-[radial-gradient(ellipse_at_bottom_left,#eee3ff,transparent_70%)] lg:p-10">
        <Brand className="text-lg" />
      </header>
      <main className="grid justify-items-center px-6 py-12 sm:px-10 lg:place-items-center">
        {children}
      </main>
    </div>
  );
}
