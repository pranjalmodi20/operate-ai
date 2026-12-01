import type { Metadata } from "next";

import { AccountForm } from "@/components/auth/account-form";

export const metadata: Metadata = { title: "Reset password" };

export default function Page() {
  return <AccountForm mode="reset" />;
}
