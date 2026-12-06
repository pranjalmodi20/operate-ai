import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";
import { post } from "./support";

test("reviews a timestamped meeting and submits a task proposal without creating a task", async ({
  page,
}) => {
  test.skip(
    !process.env.PLAYWRIGHT_MOCK_MEETINGS,
    "Start the test server and meeting worker with the synthetic provider.",
  );
  const registered = await post(page, "auth/register", {
    name: "Meeting Organizer",
    email: `meeting-${randomUUID()}@example.com`,
    password: "Disposable meeting browser account",
  });
  expect(registered.status()).toBe(201);
  const created = await post(page, "workspaces", { name: "Meeting workspace" });
  expect(created.status()).toBe(201);
  const { id: workspace } = await created.json();
  const project = await post(page, `workspaces/${workspace}/projects`, {
    name: "Rollout",
    start_date: "2026-12-06",
    deadline: "2027-01-31",
  });
  expect(project.status()).toBe(201);
  const { id: projectId } = await project.json();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/workspaces/${workspace}/meetings`);
  await expect(page.getByText("No meetings yet")).toBeVisible();
  await page.getByRole("button", { name: "New meeting" }).click();
  const createDialog = page.getByRole("dialog", { name: "New meeting" });
  await createDialog.getByRole("textbox", { name: "Meeting title" }).fill("Rollout discussion");
  await createDialog
    .getByRole("combobox", { name: "Project", exact: true })
    .selectOption(projectId);
  await createDialog.getByRole("button", { name: "Create meeting" }).click();

  const meeting = page.getByRole("dialog", { name: "Rollout discussion" });
  const source = "We agreed that Casey would prepare the rollout notes.";
  await meeting.getByLabel("Meeting file").setInputFiles({
    name: "meeting.txt",
    mimeType: "text/plain",
    buffer: Buffer.from(`[00:08] ${source}`),
  });
  const upload = meeting.getByRole("button", { name: "Upload and process" });
  await expect(upload).toBeDisabled();
  await meeting.getByRole("checkbox", { name: /authorized to share/ }).check();
  await upload.click();
  await expect(meeting.getByText("Ready for review", { exact: true })).toBeVisible({
    timeout: 18000,
  });
  await meeting.getByText("Transcript", { exact: true }).click();
  await expect(meeting.getByText(source, { exact: true })).toBeVisible();
  await expect(meeting.getByRole("heading", { name: "Explicit decisions" })).toBeVisible();
  await expect(meeting.getByRole("heading", { name: "AI-inferred interpretations" })).toBeVisible();
  await meeting.getByRole("button", { name: "Review proposed task" }).click();
  await meeting.getByRole("textbox", { name: "Task title" }).fill("Reviewed rollout task");
  const submit = meeting.getByRole("button", { name: "Send for approval" });
  await expect(submit).toBeDisabled();
  await meeting.getByRole("checkbox", { name: /Share this title/ }).check();
  await submit.click();
  await meeting.getByRole("link", { name: "Open approval request" }).click();
  const approval = page.getByRole("dialog", { name: "Create task" });
  await expect(approval.getByText("Reviewed rollout task", { exact: true })).toBeVisible();
  await expect(approval.getByRole("button", { name: "Approve", exact: true })).toHaveCount(0);
  await expect(approval.getByRole("region", { name: "Execution" })).toContainText("Not started");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
