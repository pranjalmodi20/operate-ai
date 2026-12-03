import { randomUUID } from "node:crypto";

import { expect, type Page, test } from "@playwright/test";

import { inviteManager, post } from "./support";

async function register(page: Page, name: string) {
  const email = `planning-${randomUUID()}@example.com`;
  const response = await post(page, "auth/register", {
    name,
    email,
    password: "Disposable planner browser account",
  });
  expect(response.status()).toBe(201);
  return email;
}

async function workspace(page: Page) {
  await register(page, "Planner Requester");
  const response = await post(page, "workspaces", { name: "Planner workshop" });
  expect(response.status()).toBe(201);
  return (await response.json()).id as string;
}

test("asks for missing essentials without calling a model", async ({ page }) => {
  const id = await workspace(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/workspaces/${id}/projects`);
  await page.getByRole("link", { name: "Plan with AI" }).click();
  await page.getByLabel("What should this project deliver?").fill("Prepare a launch checklist.");
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "Generate draft" }).click();
  await expect(page.getByRole("heading", { name: "Clarification needed" })).toBeVisible();
  await expect(page.getByText("What is the hard project deadline?")).toBeVisible();
  await expect(page.getByRole("button", { name: "Submit for approval" })).toHaveCount(0);
  await page.getByRole("button", { name: "Edit brief" }).click();
  await expect(page.getByLabel("What should this project deliver?")).toHaveValue(
    "Prepare a launch checklist.",
  );
  await page.goto(`/workspaces/${id}/projects/plan`);
  await expect(page.getByRole("heading", { name: "Recent planning runs" })).toBeVisible();
  await page.getByRole("link", { name: /Planning run ·/ }).click();
  await expect(page.getByRole("heading", { name: "Clarification needed" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("saves the edited draft and publishes only through an independent manager", async ({
  page,
  browser,
}) => {
  const mailbox = process.env.PLAYWRIGHT_MAILPIT_URL;
  test.skip(
    !mailbox || process.env.PLAYWRIGHT_MOCK_PLANNER !== "1",
    "Requires isolated SMTP and mocked provider.",
  );
  const id = await workspace(page);
  const context = await browser.newContext();
  try {
    const manager = await context.newPage();
    const email = await register(manager, "Planner Reviewer");
    await inviteManager(page, manager, `workspaces/${id}`, email, mailbox!);
    await page.goto(`/workspaces/${id}/projects/plan`);
    await page
      .getByLabel("What should this project deliver?")
      .fill("Prepare the launch checklist and review every entry.");
    await page.getByLabel("Project start date").fill("2026-12-07");
    await page.getByLabel("Project deadline").fill("2026-12-11");
    await page.getByLabel("Team size").fill("1");
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByLabel("Business requirements").fill("Assign and review every checklist entry.");
    await page.getByRole("button", { name: "Generate draft" }).click();
    await expect(page.getByLabel("Project name")).toHaveValue("Launch readiness");
    await page.getByLabel("Project name").fill("Reviewed checklist project");
    await page.getByRole("button", { name: "Save and preview dependencies" }).click();
    await expect(page.getByRole("heading", { name: "Dependency preview" })).toBeVisible();
    await expect(page.getByText("After Prepare launch checklist")).toBeVisible();
    await page.getByRole("button", { name: "Submit for approval" }).click();
    await expect(page.getByRole("heading", { name: "Human approval" })).toBeVisible();
    await expect(page.getByText("Not started", { exact: true })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("heading", { name: "Human approval" })).toBeVisible();

    const approval = await page
      .getByRole("link", { name: "Open approval request" })
      .getAttribute("href");
    expect(approval).toBeTruthy();
    await manager.goto(new URL(approval!, page.url()).toString());
    const review = manager.getByRole("dialog", { name: "Publish new AI project" });
    await expect(review.getByText(/Reviewed checklist project/).first()).toBeVisible();
    await review.getByRole("button", { name: "Approve", exact: true }).click();
    await review.getByRole("button", { name: "Confirm approve" }).click();
    await expect(review.getByRole("region", { name: "Execution" })).toContainText("Executed");

    await page.getByRole("button", { name: "Refresh status" }).click();
    await page.getByRole("button", { name: "View execution result" }).click();
    await page.getByRole("link", { name: "Open project" }).click();
    await expect(page.getByRole("heading", { name: "Reviewed checklist project" })).toBeVisible();
    await expect(page.getByText("0 of 2 tasks done", { exact: false })).toBeVisible();
  } finally {
    await context.close();
  }
});
