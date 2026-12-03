import { randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";

import { post } from "./support";

test("shows a project dependency graph and simulates a downstream delay", async ({ page }) => {
  const registration = await post(page, "auth/register", {
    name: "Intelligence Reviewer",
    email: `insights-${randomUUID()}@example.com`,
    password: "Disposable project intelligence account",
  });
  expect(registration.status()).toBe(201);
  const workspace = await post(page, "workspaces", { name: "Intelligence workspace" });
  expect(workspace.status()).toBe(201);
  const { id: organization } = await workspace.json();
  const prefix = `workspaces/${organization}`;
  const project = await post(page, `${prefix}/projects`, {
    name: "Launch dependency review",
    start_date: "2026-12-01",
    deadline: "2026-12-31",
  });
  expect(project.status()).toBe(201);
  const { id } = await project.json();
  const path = `${prefix}/projects/${id}`;
  const plan = await post(page, `${path}/tasks`, {
    title: "Design specification",
    estimated_minutes: 480,
  });
  expect(plan.status()).toBe(201);
  const { id: source } = await plan.json();
  const build = await post(page, `${path}/tasks`, {
    title: "Implement project",
    estimated_minutes: 480,
    dependency_ids: [source],
  });
  expect(build.status()).toBe(201);

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/${prefix}/ai-insights`);
  await expect(page.getByRole("heading", { name: "AI Insights" })).toBeVisible();
  await page.getByRole("combobox", { name: "Project", exact: true }).selectOption(id);
  const diagram = page.getByRole("region", { name: "Interactive dependency graph" });
  await expect(diagram).toBeVisible();
  await expect(diagram.getByText("Design specification", { exact: true })).toBeVisible();
  await expect(diagram.getByText(/Blocked/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Critical path" })).toBeVisible();
  await expect(page.getByText("Blocked · Implement project")).toBeVisible();
  await page.getByRole("combobox", { name: "Task to analyze" }).selectOption(source);
  await page.getByLabel("Delay in workdays").fill("2");
  await page.getByRole("button", { name: "Analyze impact" }).click();
  await expect(page.getByText(/Project finish shift 2d/)).toBeVisible();
  await expect(page.getByText(/2d later/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "All downstream tasks" })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
