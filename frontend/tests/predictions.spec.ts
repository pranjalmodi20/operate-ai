import { randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";

import { post } from "./support";

function dayFromNow(offset: number) {
  return new Date(Date.now() + offset * 86_400_000).toISOString().slice(0, 10);
}

test("shows real rule-based delay signals without inventing a model probability", async ({
  page,
}) => {
  const registered = await post(page, "auth/register", {
    name: "Forecast Reviewer",
    email: `prediction-${randomUUID()}@example.com`,
    password: "Disposable task prediction account",
  });
  expect(registered.status()).toBe(201);
  const workspace = await post(page, "workspaces", { name: "Delivery forecast workspace" });
  expect(workspace.status()).toBe(201);
  const { id: workspaceId } = await workspace.json();
  const prefix = `workspaces/${workspaceId}`;
  const project = await post(page, `${prefix}/projects`, {
    name: "Release forecast",
    start_date: dayFromNow(-1),
    deadline: dayFromNow(20),
  });
  expect(project.status()).toBe(201);
  const { id: projectId } = await project.json();
  const projectTasks = `${prefix}/projects/${projectId}/tasks`;
  const upstream = await post(page, projectTasks, {
    title: "Validate handoff",
    estimated_minutes: 90,
  });
  expect(upstream.status()).toBe(201);
  const { id: source } = await upstream.json();
  const downstream = await post(page, projectTasks, {
    title: "Complete handoff",
    due_date: dayFromNow(3),
    estimated_minutes: 120,
    dependency_ids: [source],
  });
  expect(downstream.status()).toBe(201);

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/${prefix}/ai-insights?project=${projectId}`);
  const predictions = page.getByRole("region", { name: "Task delay predictions" });
  await expect(predictions.getByText(/Rule-based signals are active/)).toBeVisible();
  await expect(predictions.getByRole("link", { name: "Complete handoff" })).toBeVisible();
  await expect(predictions.getByText("Rule flagged", { exact: true })).toBeVisible();
  await expect(predictions.getByText(/estimated delay risk/)).toHaveCount(0);
  await expect(predictions.getByText(/Calculated/)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
