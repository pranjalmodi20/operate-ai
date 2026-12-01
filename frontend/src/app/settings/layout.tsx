import type { Metadata } from "next";
import type { ReactNode } from "react";

import { AuthProvider } from "@/components/auth/auth-state";
import { requireBrowserSession } from "@/lib/session-guard";

export const metadata: Metadata = { title: "Account settings" };

export default async function SettingsLayout({ children }: { children: ReactNode }) {
  await requireBrowserSession();
  return <AuthProvider>{children}</AuthProvider>;
}
