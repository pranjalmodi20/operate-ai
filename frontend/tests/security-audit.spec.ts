import { randomUUID } from "node:crypto";

import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

import { workspaceSections } from "../src/lib/workspace-navigation";
import { post } from "./support";

async function registerWorkspace(page: Page, name: string) {
  const registered = await post(page, "auth/register", {
    name: "Security Review Fixture",
    email: `audit-${randomUUID()}@example.com`,
    password: "Disposable audit-only password",
  });
  expect(registered.status()).toBe(201);
  const workspace = await post(page, "workspaces", { name });
  expect(workspace.status()).toBe(201);
  return (await workspace.json()) as { id: string };
}

async function auditAccessibility(page: Page, description: string) {
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(
    violations.map(({ id, impact, nodes }) => ({
      id,
      impact,
      targets: nodes.map((node) => ({ selector: node.target, html: node.html })),
    })),
    description,
  ).toEqual([]);
}

test("signs in from a fresh browser session", async ({ page, browser, baseURL }) => {
  const email = `signin-${randomUUID()}@example.com`;
  const password = "Disposable sign-in test password";
  await page.goto("/signup");
  await page.getByLabel("Full name").fill("Sign-in Fixture");
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("New password").fill(password);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/workspaces$/);

  const context = await browser.newContext({ baseURL });
  try {
    const login = await context.newPage();
    await login.goto("/login");
    await login.getByLabel("Email address").fill(email);
    await login.getByLabel("Password", { exact: true }).fill(password);
    const response = login.waitForResponse((result) => result.url().endsWith("/api/v1/auth/login"));
    await login.getByRole("button", { name: "Sign in", exact: true }).click();
    const auth = await response;
    expect(auth.status()).toBe(200);
    const browserApiOrigin =
      process.env.PLAYWRIGHT_BROWSER_API_ORIGIN ??
      process.env.PLAYWRIGHT_API_URL ??
      "http://127.0.0.1:8000";
    expect(new URL(auth.url()).origin).toBe(new URL(browserApiOrigin).origin);
    await expect(login).toHaveURL(/\/workspaces$/);
  } finally {
    await context.close();
  }
});

test("checks public accessibility and the workspace navigation links", async ({ page }) => {
  test.setTimeout(90_000);
  for (const path of ["/", "/login"]) {
    const response = await page.goto(path);
    expect(response?.status()).toBe(200);
    expect(response?.headers()["x-frame-options"]).toBe("DENY");
    expect(response?.headers()["content-security-policy"]).toContain("frame-ancestors 'none'");
    await auditAccessibility(page, path);
  }
  const { id } = await registerWorkspace(page, "Workspace navigation audit");
  const root = `/workspaces/${id}`;
  await page.goto(root);
  const menu = page.getByRole("navigation", { name: "Workspace navigation" });
  await expect(menu).toBeVisible();
  for (const entry of workspaceSections) {
    const suffix = entry.slug ? `/${entry.slug}` : "";
    const href = root + suffix;
    await expect(menu.getByRole("link", { name: entry.label, exact: true })).toHaveAttribute(
      "href",
      href,
    );
    const response = await page.goto(href);
    expect(response?.status(), entry.label).toBe(200);
    await expect(page.locator("main h1"), entry.label).toBeVisible();
    await expect(page.getByRole("heading", { name: "Workspace unavailable" })).toHaveCount(0);
    if (["", "approval-center", "documents", "ai-assistant"].includes(entry.slug)) {
      await auditAccessibility(page, entry.label);
    }
  }
});

test("signed-in users cannot open another organization's workspace or project", async ({
  page,
  browser,
  baseURL,
}) => {
  const { id } = await registerWorkspace(page, "Private audit organization");
  const response = await post(page, `workspaces/${id}/projects`, {
    name: "Private audit project",
    start_date: "2026-12-01",
    deadline: "2026-12-31",
  });
  expect(response.status()).toBe(201);
  const project = (await response.json()) as { id: string };

  const otherContext = await browser.newContext({ baseURL, viewport: { width: 390, height: 844 } });
  try {
    const other = await otherContext.newPage();
    const allowed = await registerWorkspace(other, "Independent audit organization");
    await other.goto(`/workspaces/${allowed.id}`);
    await expect(other.getByRole("heading", { name: "Overview" })).toBeVisible();
    await other.goto(`/workspaces/${id}/projects/${project.id}`);
    await expect(other.getByRole("heading", { name: "Workspace unavailable" })).toBeVisible();
    await expect(other.getByText("Private audit project", { exact: true })).toHaveCount(0);
    expect(await other.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
  } finally {
    await otherContext.close();
  }
});
