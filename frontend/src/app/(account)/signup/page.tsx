import type { Metadata } from "next";

import { AccountForm } from "@/components/auth/account-form";

export const metadata: Metadata = { title: "Create an account" };

export default function Page() {
  return <AccountForm mode="signup" />;
}
