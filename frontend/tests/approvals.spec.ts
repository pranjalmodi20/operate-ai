import { randomUUID } from "node:crypto";

import { expect, type Page, test } from "@playwright/test";

import { inviteManager, post } from "./support";

async function register(page: Page, name: string) {
  const email = `approval-${randomUUID()}@example.com`;
  const response = await post(page, "auth/register", {
    name,
    email,
    password: "Disposable approval browser account",
  });
  expect(response.status()).toBe(201);
  return email;
}

async function projectFixture(page: Page) {
  await register(page, "Approval Owner");
  const workspace = await post(page, "workspaces", { name: "Approval workflow" });
  expect(workspace.status()).toBe(201);
  const { id: organization } = await workspace.json();
  const parent = `workspaces/${organization}`;
  const created = await post(page, `${parent}/projects`, {
    name: "Product launch",
    start_date: "2026-12-01",
    deadline: "2026-12-31",
  });
  expect(created.status()).toBe(201);
  const { id: project } = await created.json();
  const path = `${parent}/projects/${project}`;
  const createdTask = await post(page, `${path}/tasks`, { title: "Review the handoff" });
  expect(createdTask.status()).toBe(201);
  const { id: task } = await createdTask.json();
  return { organization, project, task, path, parent };
}

async function propose(page: Page, path: string, task: string) {
  const response = await post(page, `${path}/approvals`, {
    action_type: "task_priority",
    target_id: task,
    payload: { priority: "high" },
    reasoning: "Review sooner to protect the launch date.",
    evidence: [{ kind: "task", id: task }],
  });
  expect(response.status()).toBe(201);
}

test("shows proposal evidence and lets the requester cancel their own unapproved request", async ({
  page,
}) => {
  const { organization, path, task } = await projectFixture(page);
  await propose(page, path, task);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/workspaces/${organization}/approval-center`);
  await expect(page.getByRole("heading", { name: "Approval Center" })).toBeVisible();
  await page.getByRole("button", { name: "Change task priority" }).click();
  const panel = page.getByRole("dialog", { name: "Change task priority" });
  await expect(panel.getByRole("heading", { name: "Original state" })).toBeVisible();
  await expect(panel.getByRole("heading", { name: "Proposed state" })).toBeVisible();
  await expect(panel.getByText("Review sooner to protect the launch date.")).toBeVisible();
  await expect(panel.getByRole("link", { name: "Review the handoff" }).first()).toBeVisible();
  await expect(panel.getByRole("button", { name: "Approve", exact: true })).toHaveCount(0);
  await expect(panel.getByRole("region", { name: "Execution" })).toContainText("Not started");
  await panel.getByRole("button", { name: "Cancel request" }).click();
  await panel.getByRole("button", { name: "Confirm cancel request" }).click();
  await expect(panel.getByText("Request cancelled.", { exact: true })).toBeVisible();
  await panel.getByRole("button", { name: "Close" }).click();
  await page.getByLabel("Filter by status").selectOption("pending");
  await expect(page.getByText("No approval requests")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("an independent reviewer requests changes, modifies a proposal, and executes the reviewed revision", async ({
  page: owner,
  browser,
}) => {
  const mailbox = process.env.PLAYWRIGHT_MAILPIT_URL;
  test.skip(!mailbox, "Set PLAYWRIGHT_MAILPIT_URL for the invitation-based reviewer fixture.");
  await register(owner, "Independent Approval Owner");
  const workspace = await post(owner, "workspaces", { name: "Independent review" });
  expect(workspace.status()).toBe(201);
  const { id: organization } = await workspace.json();
  const parent = `workspaces/${organization}`;
  const managerContext = await browser.newContext();
  try {
    const manager = await managerContext.newPage();
    const email = await register(manager, "Independent Proposal Requester");
    await inviteManager(owner, manager, parent, email, mailbox!);
    const created = await post(manager, `${parent}/projects`, {
      name: "Launch review",
      start_date: "2026-12-01",
      deadline: "2026-12-31",
    });
    expect(created.status()).toBe(201);
    const { id: project } = await created.json();
    const path = `${parent}/projects/${project}`;
    const createdTask = await post(manager, `${path}/tasks`, { title: "Check launch readiness" });
    expect(createdTask.status()).toBe(201);
    const { id: task } = await createdTask.json();
    await propose(manager, path, task);

    await owner.goto(`/workspaces/${organization}/approval-center`);
    await owner.getByRole("button", { name: "Change task priority" }).click();
    const panel = owner.getByRole("dialog", { name: "Change task priority" });
    await panel.getByRole("button", { name: "Request changes", exact: true }).click();
    await panel.getByLabel("Reason", { exact: true }).fill("Raise the priority to urgent.");
    await panel.getByRole("button", { name: "Confirm request changes" }).click();
    await expect(panel.getByText("Changes requested.", { exact: true })).toBeVisible();
    await panel.getByRole("button", { name: "Modify", exact: true }).click();
    await panel.getByRole("combobox", { name: "Priority", exact: true }).selectOption("urgent");
    await panel.getByRole("button", { name: "Save revision" }).click();
    await expect(panel.getByText("Revision 2", { exact: true })).toBeVisible();
    await panel.getByRole("button", { name: "Approve", exact: true }).click();
    await panel.getByRole("button", { name: "Confirm approve" }).click();
    await expect(panel.getByRole("region", { name: "Execution" })).toContainText("Executed");
    const taskLink = panel.getByRole("link", { name: "Check launch readiness" }).first();
    await taskLink.click();
    await expect(owner.getByRole("dialog", { name: "Check launch readiness" })).toContainText(
      "Urgent priority",
    );
  } finally {
    await managerContext.close();
  }
});
