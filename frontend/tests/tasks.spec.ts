import { randomUUID } from "node:crypto";

import { expect, type Page, test } from "@playwright/test";

import { post } from "./support";

async function setup(page: Page) {
  const name = "Task Test Operator";
  const registration = await post(page, "auth/register", {
    name,
    email: `tasks-${randomUUID()}@example.com`,
    password: "Disposable Playwright task account",
  });
  expect(registration.status()).toBe(201);
  const workspace = await post(page, "workspaces", { name: "Task Test Workspace" });
  expect(workspace.status()).toBe(201);
  const { id: organization } = await workspace.json();
  const project = await post(page, `workspaces/${organization}/projects`, {
    name: "Editorial release",
    description: "Prepare a release",
    start_date: "2026-01-01",
    deadline: "2026-12-31",
  });
  expect(project.status()).toBe(201);
  const { id } = await project.json();
  const projectPath = `/workspaces/${organization}/projects/${id}`;
  return { projectPath, organization, name };
}

test("creates an assigned task, manages detail items, and shows it in My Tasks and Calendar", async ({
  page,
}) => {
  const { projectPath, organization, name } = await setup(page);
  const day = await page.evaluate(() => {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-15`;
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(projectPath + "?tab=tasks");
  await page.getByRole("button", { name: "New task" }).click();
  const create = page.getByRole("dialog", { name: "Create task" });
  await create.getByLabel("Task title").fill("Write release notes");
  await create.getByLabel("Status").selectOption("todo");
  await create.getByLabel("Priority").selectOption("high");
  await create.getByLabel("Due date").fill(day);
  await create.getByLabel("Estimated effort (minutes)").fill("45");
  await create.getByLabel(name).check();
  await create.getByRole("button", { name: "Create task" }).click();

  const detail = page.getByRole("dialog", { name: "Write release notes" });
  await expect(detail).toBeVisible();
  await expect(detail.getByText("45 min")).toBeVisible();
  await expect(detail.getByText(name, { exact: true }).first()).toBeVisible();
  await detail.getByLabel("New subtask").fill("Gather changes");
  await detail.getByRole("button", { name: "Add subtask" }).click();
  const subtask = detail.getByRole("checkbox", { name: "Complete Gather changes" });
  await subtask.check();
  await expect(subtask).toBeChecked();
  await detail.getByLabel("Add a comment").fill("Please include the API changes.");
  await detail.getByRole("button", { name: "Post comment" }).click();
  await expect(detail.getByText("Please include the API changes.", { exact: true })).toBeVisible();
  await detail.getByLabel("Choose a file (up to 5 MiB)").setInputFiles({
    name: "release.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Release notes"),
  });
  await detail.getByRole("button", { name: "Upload attachment" }).click();
  const downloadButton = detail.getByRole("button", { name: "Download release.txt" });
  await expect(downloadButton).toBeVisible();
  const downloadEvent = page.waitForEvent("download");
  await downloadButton.click();
  expect((await downloadEvent).suggestedFilename()).toBe("release.txt");

  await detail.getByRole("button", { name: "Close" }).click();
  await page.getByRole("button", { name: "List", exact: true }).click();
  const table = page.getByRole("table", { name: "Tasks" });
  await expect(table).toContainText("Write release notes");
  await page.getByLabel("Filter by priority").selectOption("urgent");
  await expect(page.getByText("No tasks match these filters.")).toBeVisible();

  await page.goto(`/workspaces/${organization}/my-tasks`);
  await expect(page.getByRole("link", { name: "Write release notes" })).toBeVisible();
  await page.goto(`/workspaces/${organization}/calendar`);
  await expect(page.getByRole("heading", { name: "Calendar" })).toBeVisible();
  await page.getByRole("link", { name: "Write release notes" }).click();
  await expect(page.getByRole("dialog", { name: "Write release notes" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await detail.getByRole("button", { name: "Edit task" }).click();
  await detail.getByLabel("Task title").fill("Publish release notes");
  await detail.getByLabel("Completion (%)").fill("40");
  await detail.getByRole("button", { name: "Save task" }).click();
  const changed = page.getByRole("dialog", { name: "Publish release notes" });
  await expect(changed.getByText("40% complete")).toBeVisible();
  await changed.getByRole("button", { name: "Delete task" }).click();
  await changed.getByRole("button", { name: "Confirm delete" }).click();
  await expect(changed).toBeHidden();
  await page.goto(`/workspaces/${organization}/my-tasks`);
  await expect(page.getByText("No assigned tasks match these filters.")).toBeVisible();
});

test("moves a card by drag and drop and rolls back an optimistic move when rejected", async ({
  page,
}) => {
  const { projectPath } = await setup(page);
  const seeded = await post(page, projectPath.slice(1) + "/tasks", {
    title: "Approve checklist",
    status: "todo",
  });
  expect(seeded.status()).toBe(201);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(projectPath + "?tab=tasks");
  const board = page.getByRole("region", { name: "Kanban board" });
  const original = board.getByRole("region", { name: "To Do", exact: true });
  const progress = board.getByRole("region", { name: "In Progress", exact: true });
  await expect(original.getByRole("button", { name: "Approve checklist" })).toBeVisible();
  await original.locator("li").dragTo(progress);
  await expect(progress.getByRole("button", { name: "Approve checklist" })).toBeVisible();
  await expect(page.getByText("Moved Approve checklist to In Progress.")).toBeVisible();

  let finish = () => {};
  const release = new Promise<void>((resolve) => {
    finish = resolve;
  });
  const route = "**/tasks/*/status";
  await page.route(route, async (route) => {
    if (route.request().method() !== "PATCH") {
      await route.continue();
      return;
    }
    await release;
    await route.fulfill({
      status: 409,
      headers: {
        "access-control-allow-origin": process.env.PLAYWRIGHT_BASE_URL ?? "http://127.0.0.1:3000",
        "access-control-allow-credentials": "true",
      },
      json: { error: { code: "project_version_conflict" } },
    });
  });
  try {
    await progress.getByLabel("Move Approve checklist").selectOption("done");
    await expect(board.getByRole("region", { name: "Done", exact: true })).toContainText(
      "Approve checklist",
    );
  } finally {
    finish();
  }
  await expect(
    page.getByRole("region", { name: "Project tasks" }).getByRole("alert"),
  ).toContainText("This item changed");
  await expect(progress.getByRole("button", { name: "Approve checklist" })).toBeVisible();
  await page.unroute(route);
  await progress.getByLabel("Move Approve checklist").selectOption("done");
  await expect(page.getByText("Moved Approve checklist to Done.")).toBeVisible();
  const tabs = page.getByRole("navigation", { name: "Project navigation" });
  await tabs.getByRole("link", { name: "Overview" }).click();
  await expect(page.getByText("1 of 1 tasks done · 100% overall")).toBeVisible();
});
