import type { Metadata } from "next";

import { AccountForm } from "@/components/auth/account-form";

export const metadata: Metadata = { title: "Request a password reset" };

export default function Page() {
  return <AccountForm mode="forgot" />;
}
