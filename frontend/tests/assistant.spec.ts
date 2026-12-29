import { randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";

import { post } from "./support";

test("streams a grounded answer and reopens its authorized source from chat history", async ({
  page,
}) => {
  test.skip(
    !process.env.PLAYWRIGHT_MOCK_RAG,
    "Start the Assistant fixture and scoped indexing worker.",
  );
  const registration = await post(page, "auth/register", {
    name: "Knowledge Tester",
    email: `assistant-${randomUUID()}@example.com`,
    password: "Disposable workspace knowledge account",
  });
  expect(registration.status()).toBe(201);
  const workspace = await post(page, "workspaces", { name: "Knowledge hub" });
  expect(workspace.status()).toBe(201);
  const { id: organization } = await workspace.json();
  const statement = "The Aster deployment handbook contains the release checklist.";
  const project = await post(page, `workspaces/${organization}/projects`, {
    name: "Aster release",
    start_date: "2026-12-06",
    deadline: "2027-01-31",
    description: statement,
  });
  expect(project.status()).toBe(201);
  const { id: projectId } = await project.json();

  await page.setViewportSize({ width: 390, height: 844 });
  const url = `/workspaces/${organization}/ai-assistant`;
  await page.goto(url);
  await expect(page.getByRole("heading", { name: "AI Assistant" })).toBeVisible();
  await page.getByRole("button", { name: "New conversation" }).click();
  const dialog = page.getByRole("dialog", { name: "New conversation" });
  await dialog.getByRole("combobox", { name: "Context" }).selectOption(projectId);
  await dialog.getByRole("button", { name: "Start conversation", exact: true }).click();
  await expect(page.getByText(/1 indexed · 0 pending/)).toBeVisible({ timeout: 15000 });
  await page.getByRole("button", { name: "How many tasks are complete?" }).click();
  await page.getByRole("button", { name: "Send question" }).click();
  await expect(page.getByText("Aster release · 0 completed tasks.")).toBeVisible();

  const ask = page.getByRole("textbox", { name: "Ask a workspace question" });
  await ask.fill("Where is the Aster release checklist?");
  await page.getByRole("button", { name: "Send question" }).click();
  await expect(page.getByText(statement, { exact: true })).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "Aster release · Project description" }).click();
  const source = page.getByRole("dialog", { name: "Source preview" });
  await expect(source.getByText(statement)).toBeVisible();
  await source.getByRole("button", { name: "Close", exact: true }).click();
  await page.reload();
  await page.getByRole("button", { name: "How many tasks are complete?", exact: true }).click();
  await expect(page.getByText(statement, { exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
