import { cookies } from "next/headers";
import { redirect } from "next/navigation";

const sessionCookies = [
  "__Host-operate_access",
  "__Host-operate_refresh",
  "operate_access",
  "operate_refresh",
];

export async function requireBrowserSession() {
  const jar = await cookies();
  if (!sessionCookies.some((name) => jar.has(name))) redirect("/login");
}
