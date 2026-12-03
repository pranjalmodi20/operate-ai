import { randomUUID } from "node:crypto";

import { expect, type Page, test } from "@playwright/test";

import { post } from "./support";

const details = {
  description: "Deliver the design brief",
  start_date: "2026-12-01",
  deadline: "2026-12-31",
};

async function workspace(page: Page) {
  const signup = await post(page, "auth/register", {
    name: "Project Test Operator",
    email: `project-${randomUUID()}@example.com`,
    password: "Disposable Playwright project account",
  });
  expect(signup.status()).toBe(201);
  const response = await post(page, "workspaces", { name: "Project Test Workspace" });
  expect(response.status()).toBe(201);
  const { id } = (await response.json()) as { id: string };
  return `/workspaces/${id}/projects`;
}

test("creates a project, manages milestones and settings, and archives and restores it", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const path = await workspace(page);
  await page.goto(path);
  await expect(page.getByText("No projects found")).toBeVisible();
  await page.getByRole("button", { name: "New project" }).click();
  const create = page.getByRole("dialog", { name: "Create project" });
  await create.getByLabel("Project name").fill("Launch guide");
  await create.getByLabel("Description").fill(details.description);
  await create.getByLabel("Start date").fill(details.start_date);
  await create.getByLabel("Deadline").fill(details.deadline);
  await create.getByRole("button", { name: "Create project" }).click();
  await expect(page.getByRole("heading", { name: "Launch guide" })).toBeVisible();
  await expect(page.getByText(details.description)).toBeVisible();
  const tabs = page.getByRole("navigation", { name: "Project navigation" });
  await tabs.getByRole("link", { name: "Members" }).click();
  await expect(page.getByRole("table", { name: "Project members" })).toContainText(
    "Project Test Operator",
  );
  await expect(page.getByRole("table", { name: "Project members" })).toContainText("Owner");
  await tabs.getByRole("link", { name: "Milestones" }).click();
  await page.getByRole("button", { name: "Add milestone" }).click();
  const add = page.getByRole("dialog", { name: "Add milestone" });
  await add.getByLabel("Milestone name").fill("Publish the guide");
  await add.getByLabel("Due date").fill("2026-12-20");
  await add.getByRole("button", { name: "Save milestone" }).click();
  await expect(page.getByRole("heading", { name: "Publish the guide" })).toBeVisible();
  await page.getByRole("button", { name: "Edit milestone" }).click();
  const edit = page.getByRole("dialog", { name: "Edit milestone" });
  await edit.getByLabel("Milestone status").selectOption("completed");
  await edit.getByRole("button", { name: "Save milestone" }).click();
  await expect(page.getByText("Milestone updated.")).toBeVisible();
  await tabs.getByRole("link", { name: "Overview" }).click();
  await expect(page.getByText("1 / 1")).toBeVisible();
  await expect(page.getByText(/updated a milestone/)).toBeVisible();
  await tabs.getByRole("link", { name: "Settings" }).click();
  await page.getByLabel("Project name").fill("Launch handbook");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("heading", { name: "Launch handbook" })).toBeVisible();

  await page.getByRole("button", { name: "Archive project" }).click();
  await page
    .getByRole("dialog", { name: "Archive project" })
    .getByRole("button", { name: "Archive project" })
    .click();
  await expect(page.getByText("Project archived.")).toBeVisible();
  await page.getByRole("link", { name: "All projects" }).click();
  await expect(page.getByText("No projects found")).toBeVisible();
  await page.getByLabel("Visibility").selectOption("archived");
  await page.getByRole("button", { name: "Apply filters" }).click();
  await page.getByRole("link", { name: "Launch handbook" }).click();
  await tabs.getByRole("link", { name: "Settings" }).click();
  await page.getByRole("button", { name: "Restore project" }).click();
  await page
    .getByRole("dialog", { name: "Restore project" })
    .getByRole("button", { name: "Restore project" })
    .click();
  await expect(page.getByText("Project restored.")).toBeVisible();
  await expect(page.getByLabel("Project name")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("queries, filters, sorts, and paginates real workspace projects", async ({ page }) => {
  const path = await workspace(page);
  for (let index = 1; index <= 11; index++) {
    const response = await post(page, path.slice(1), {
      ...details,
      name: `Release ${String(index).padStart(2, "0")}`,
      status: index === 11 ? "active" : "planned",
      priority: index === 11 ? "urgent" : "normal",
    });
    expect(response.status()).toBe(201);
  }
  await page.goto(path);
  await page.getByLabel("Sort by").selectOption("name_asc");
  await page.getByRole("button", { name: "Apply filters" }).click();
  const table = page.getByRole("table", { name: "Projects" });
  await expect(table.getByRole("row").nth(1)).toContainText("Release 01");
  await expect(page.getByText("1–10 of 11")).toBeVisible();
  await page.getByRole("button", { name: "Next" }).click();
  await expect(table.getByRole("row").nth(1)).toContainText("Release 11");
  await expect(page.getByText("11–11 of 11")).toBeVisible();
  await page.getByRole("button", { name: "Previous" }).click();
  await expect(page.getByText("1–10 of 11")).toBeVisible();
  await page.getByLabel("Search projects").fill("design brief");
  await page.getByLabel("Status").selectOption("active");
  await page.getByLabel("Priority").selectOption("urgent");
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(page.getByText("1–1 of 1")).toBeVisible();
  await expect(table.getByRole("link", { name: "Release 11" })).toBeVisible();
  await page.getByLabel("Search projects").fill("unknown");
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(page.getByText("No projects found")).toBeVisible();
});
