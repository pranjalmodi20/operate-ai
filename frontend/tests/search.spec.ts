import { randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";

import { post } from "./support";

test("opens a matching task from workspace search on mobile", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const signup = await post(page, "auth/register", {
    name: "Workspace Search Operator",
    email: `search-${randomUUID()}@example.com`,
    password: "Disposable workspace search account",
  });
  expect(signup.status()).toBe(201);
  const workspace = await post(page, "workspaces", { name: "Search Test Workspace" });
  expect(workspace.status()).toBe(201);
  const { id } = (await workspace.json()) as { id: string };
  const project = await post(page, `workspaces/${id}/projects`, {
    name: "Search Test Project",
    start_date: "2026-12-01",
    deadline: "2026-12-31",
  });
  expect(project.status()).toBe(201);
  const { id: projectId } = (await project.json()) as { id: string };
  const task = await post(page, `workspaces/${id}/projects/${projectId}/tasks`, {
    title: "Locate the quartz sample",
  });
  expect(task.status()).toBe(201);
  const { id: taskId } = (await task.json()) as { id: string };

  await page.goto(`/workspaces/${id}/projects`);
  await page.getByRole("button", { name: "Open global search" }).click();
  const search = page.getByRole("dialog", { name: "Global search" });
  await search.getByRole("searchbox").fill("quartz");
  await expect(search.getByRole("link", { name: /Locate the quartz sample/ })).toBeVisible();
  await search.getByRole("searchbox").press("Enter");
  await expect(page).toHaveURL(new RegExp(`tab=tasks&task=${taskId}$`));
  await expect(
    page.getByRole("dialog").getByRole("heading", { name: "Locate the quartz sample" }),
  ).toBeVisible();
});
