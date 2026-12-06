import { randomUUID } from "node:crypto";

import { expect, test, type Page } from "@playwright/test";

import { inviteManager, post } from "./support";

async function register(page: Page, name: string) {
  const email = `agents-${randomUUID()}@example.com`;
  expect(
    (
      await post(page, "auth/register", {
        name,
        email,
        password: "Disposable agent activity password",
      })
    ).status(),
  ).toBe(201);
  return email;
}

test("a risk workflow pauses for review, resumes, and shows its execution receipt", async ({
  page: owner,
  browser,
}, testInfo) => {
  const mail = process.env.PLAYWRIGHT_MAILPIT_URL;
  test.skip(
    !mail || !process.env.PLAYWRIGHT_AGENT_WORKER,
    "Start the agent worker and invitation mailbox.",
  );
  await register(owner, "Agent Run Organizer");
  const workspace = await post(owner, "workspaces", { name: "Agent recovery" });
  expect(workspace.status()).toBe(201);
  const { id } = await workspace.json();
  const parent = `workspaces/${id}`;
  const project = await post(owner, `${parent}/projects`, {
    name: "Operations checklist",
    start_date: "2026-12-06",
    deadline: "2027-01-31",
  });
  expect(project.status()).toBe(201);
  const { id: projectId } = await project.json();
  expect(
    (
      await post(owner, `${parent}/projects/${projectId}/tasks`, {
        title: "Confirm handoff capacity",
      })
    ).status(),
  ).toBe(201);

  const context = await browser.newContext();
  try {
    const reviewer = await context.newPage();
    const email = await register(reviewer, "Independent Agent Reviewer");
    await inviteManager(owner, reviewer, parent, email, mail!);
    const api = process.env.PLAYWRIGHT_API_URL ?? "http://127.0.0.1:8000";
    const origin = testInfo.project.use.baseURL!;
    const members = await owner.request.get(`${api}/api/v1/${parent}/members`);
    const { items } = await members.json();
    const member = (items as { email: string; id: string }[]).find((item) => item.email === email)!;
    const seed = await owner.request.get(`${api}/api/v1/auth/csrf`, {
      headers: { Origin: origin },
    });
    const { csrf_token } = await seed.json();
    const setRole = await owner.request.patch(
      `${api}/api/v1/${parent}/projects/${projectId}/members/${member.id}`,
      {
        data: { role: "editor" },
        headers: { Origin: origin, "X-CSRF-Token": csrf_token },
      },
    );
    expect(setRole.status()).toBe(200);

    await owner.setViewportSize({ width: 390, height: 844 });
    await owner.goto(`/${parent}/agent-activity`);
    await expect(owner.getByRole("heading", { name: "Agent Activity" })).toBeVisible();
    await owner.getByRole("button", { name: "Start workflow" }).click();
    const start = owner.getByRole("dialog", { name: "Start workflow" });
    await start.getByRole("combobox", { name: "Workflow" }).selectOption("risk");
    await start.getByRole("combobox", { name: "Project context" }).selectOption(projectId);
    await start.getByRole("checkbox", { name: "Propose a mitigation task for approval" }).check();
    await start.getByRole("button", { name: "Start workflow" }).click();
    const run = owner.getByRole("dialog", { name: "Risk Agent" });
    await expect(run.getByText("Waiting for approval", { exact: true })).toBeVisible({
      timeout: 15000,
    });
    await expect(run.getByRole("heading", { name: "Tool actions" })).toBeVisible();
    const target = await run
      .getByRole("link", { name: "Open approval request" })
      .getAttribute("href");
    await reviewer.goto(`${origin}${target}`);
    const approval = reviewer.getByRole("dialog", { name: "Create task" });
    await approval.getByRole("button", { name: "Approve", exact: true }).click();
    await approval.getByRole("button", { name: "Confirm approve" }).click();
    await expect(run.getByRole("heading", { name: "Execution result" })).toBeVisible({
      timeout: 15000,
    });
    await expect(run.getByText(/Task created/)).toBeVisible();
    expect(await owner.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
  } finally {
    await context.close();
  }
});
