import { randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";

import { post } from "./support";

test("configures monitoring and receives verified project alerts on mobile", async ({ page }) => {
  test.skip(
    process.env.PLAYWRIGHT_MONITORING_WORKER !== "1",
    "Requires Redis, Celery Worker and Beat",
  );
  test.setTimeout(60_000);

  const registration = await post(page, "auth/register", {
    name: "Monitoring Owner",
    email: `monitoring-${randomUUID()}@example.com`,
    password: "Disposable project monitoring account",
  });
  expect(registration.status()).toBe(201);
  const workspace = await post(page, "workspaces", { name: "Monitoring workspace" });
  expect(workspace.status()).toBe(201);
  const { id: organization } = await workspace.json();
  const prefix = `workspaces/${organization}`;
  const project = await post(page, `${prefix}/projects`, {
    name: "Delivery watch",
    start_date: "2026-10-01",
    deadline: "2027-01-31",
  });
  expect(project.status()).toBe(201);
  const { id } = await project.json();
  const projectPath = `${prefix}/projects/${id}`;
  const insights = `/${prefix}/ai-insights?project=${id}`;

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(insights);
  await page.getByRole("button", { name: "Monitoring settings" }).click();
  const dialog = page.getByRole("dialog", { name: "Project monitoring settings" });
  await dialog.getByLabel("Enable project monitoring").check();
  await dialog.getByLabel("In-app notifications").selectOption("project_managers");
  await dialog.getByRole("button", { name: "Save preferences" }).click();
  await expect(page.getByText("Monitoring preferences saved.")).toBeVisible();

  const task = await post(page, `${projectPath}/tasks`, {
    title: "Confirm delivery handoff",
    due_date: "2026-10-02",
    estimated_minutes: 120,
  });
  expect(task.status()).toBe(201);

  const riskTitle = "Overdue · Confirm delivery handoff";
  const riskSection = page.getByRole("region", { name: "Risk alerts and updates" });
  await expect(async () => {
    await riskSection.getByRole("button", { name: "Refresh alerts" }).click();
    await expect(riskSection.getByRole("heading", { name: riskTitle })).toBeVisible({
      timeout: 1000,
    });
  }).toPass({ timeout: 30_000, intervals: [1000, 2000] });
  const riskCard = riskSection.locator("[data-slot=card]").filter({
    has: page.getByRole("heading", { name: riskTitle, exact: true }),
  });
  await expect(riskCard.getByText("2026-10-02")).toBeVisible();
  await expect(riskCard.getByRole("link", { name: /Task/ })).toBeVisible();
  await page.getByRole("button", { name: "Health history" }).click();
  await expect(page.getByRole("cell", { name: /^critical$/i })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);

  await page.getByRole("button", { name: "Notifications", exact: true }).click();
  await page.getByRole("menuitem", { name: /Notification center/ }).click();
  await expect(page.getByRole("heading", { name: "Notification center" })).toBeVisible();
  const alert = page.getByRole("link", { name: riskTitle, exact: true });
  await expect(alert).toBeVisible();
  const card = page.locator("[data-slot=card]").filter({ has: alert });
  await card.getByRole("button", { name: "Mark as read" }).click();
  await expect(card.getByText("Read", { exact: true })).toBeVisible();
  await alert.click();
  await expect(riskSection.getByRole("heading", { name: riskTitle })).toBeVisible();

  await page.getByRole("link", { name: "Browse reports" }).click();
  await page.getByRole("button", { name: "Weekly reports" }).click();
  await expect(page.getByText("No project reports yet")).toBeVisible();
});
