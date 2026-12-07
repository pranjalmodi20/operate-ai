import { randomUUID } from "node:crypto";

import { expect, type Page, test } from "@playwright/test";

import { post } from "./support";

async function seedWorkspace(page: Page) {
  const account = await post(page, "auth/register", {
    name: "Shell Test Operator",
    email: `shell-${randomUUID()}@example.com`,
    password: "Disposable Playwright shell account",
  });
  expect(account.status()).toBe(201);

  const create = async (name: string) => {
    const response = await post(page, "workspaces", { name });
    expect(response.status()).toBe(201);
    return (await response.json()) as { id: string; name: string };
  };
  return { alpha: await create("Shell Design Lab"), beta: await create("Shell Operations") };
}

test("landing shows live destinations and fits mobile, tablet, and desktop", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "A shared workspace for your team.",
  );
  await expect(page.getByRole("link", { name: "Create a workspace" })).toHaveAttribute(
    "href",
    "/signup",
  );
  await expect(page.getByRole("heading", { name: "What you can do today" })).toBeVisible();
  await expect(page.getByText("Interface preview")).toBeVisible();
  for (const width of [390, 820, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
  }
});

test("workspace shell supports keyboard search, notifications, switching, and mobile navigation", async ({
  page,
}) => {
  const { alpha, beta } = await seedWorkspace(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/workspaces/${alpha.id}`);
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Workspace team members" })).toContainText(
    "Shell Test Operator",
  );
  const navigation = page.getByRole("navigation", { name: "Workspace navigation" });
  for (const label of [
    "Overview",
    "Projects",
    "My Tasks",
    "Calendar",
    "Team",
    "Messages",
    "Documents",
    "Meetings",
    "AI Assistant",
    "AI Insights",
    "Approval Center",
    "Reports",
    "Settings",
  ]) {
    await expect(navigation.getByRole("link", { name: label, exact: true })).toBeVisible();
  }

  await page.keyboard.press("Control+k");
  const search = page.getByRole("dialog", { name: "Global search" });
  const field = search.getByRole("searchbox");
  await expect(field).toBeFocused();
  await field.fill("Shell Test Operator");
  await expect(search.getByRole("link", { name: /Shell Test Operator/ })).toBeVisible();
  await field.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("region", { name: "Member details" })).toContainText(
    "Shell Test Operator",
  );

  await page.getByRole("button", { name: "Open global search" }).click();
  await search.getByRole("searchbox").fill("z-no-match-for-shell");
  await expect(search.getByText("No results found.")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(search).toBeHidden();
  await expect(page.getByRole("button", { name: "Open global search" })).toBeFocused();

  await navigation.getByRole("link", { name: "Reports", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Reports" })).toBeVisible();
  await expect(page.getByText("No project reports yet")).toBeVisible();
  await page.getByRole("button", { name: "Notifications" }).click();
  await expect(page.getByText("No pending invitations")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Open account menu" }).click();
  await expect(page.getByRole("menuitem", { name: "Account settings" })).toBeVisible();
  await page.keyboard.press("Escape");

  await page.getByRole("button", { name: "Switch workspace" }).click();
  await page.getByRole("menuitem", { name: beta.name }).click();
  await expect(page).toHaveURL(`/workspaces/${beta.id}`);
  await expect(page.getByRole("heading", { name: beta.name })).toBeVisible();

  for (const width of [820, 390]) {
    await page.setViewportSize({ width, height: 844 });
    await page.getByRole("button", { name: "Open workspace navigation" }).click();
    const drawer = page.getByRole("dialog", { name: "Workspace navigation" });
    await drawer
      .getByRole("link", { name: width === 820 ? "Reports" : "Team", exact: true })
      .click();
    await expect(drawer).toBeHidden();
    await expect(
      page.getByRole("heading", { name: width === 820 ? "Reports" : "Team members" }),
    ).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
  }
});

test("workspace shows a skeleton while loading and access errors for an unavailable workspace", async ({
  page,
}) => {
  await seedWorkspace(page);
  const unavailable = randomUUID();
  let finishRequest: () => void = () => {};
  const ready = new Promise<void>((resolve) => {
    finishRequest = resolve;
  });
  await page.route(`**/api/v1/workspaces/${unavailable}`, async (route) => {
    await ready;
    await route.continue();
  });
  await page.goto(`/workspaces/${unavailable}`);
  try {
    await expect(page.getByRole("status", { name: "Loading workspace" })).toBeVisible();
  } finally {
    finishRequest();
  }
  await expect(page.getByRole("heading", { name: "Workspace unavailable" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
});
