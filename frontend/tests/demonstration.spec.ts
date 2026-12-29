import { randomBytes, randomUUID } from "node:crypto";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { inviteTeammate, post } from "./support";

// An operator can sign in to the seeded workspace, so keep its session and password out of traces.
test.use({ trace: "off" });

const api = process.env.PLAYWRIGHT_API_URL ?? "http://127.0.0.1:8000";
const origin = process.env.PLAYWRIGHT_BASE_URL ?? "http://127.0.0.1:3000";
const mailbox = process.env.PLAYWRIGHT_MAILPIT_URL;
const screenshots = process.env.OPERATE_DEMO_SCREENSHOTS;

type Task = { id: string; title: string; version: number };

async function call(
  page: Page,
  path: string,
  method = "GET",
  expected = 200,
  data?: object | Buffer,
) {
  const headers: Record<string, string> = { Origin: origin };
  if (method !== "GET") {
    const csrf = await page.request.get(`${api}/api/v1/auth/csrf`, { headers });
    expect(csrf.status()).toBe(200);
    headers["X-CSRF-Token"] = (await csrf.json()).csrf_token;
    if (Buffer.isBuffer(data)) headers["Content-Type"] = "application/octet-stream";
  }
  const response = await page.request.fetch(`${api}/api/v1/${path}`, {
    method,
    data,
    headers,
  });
  expect(response.status(), `${method} ${path}`).toBe(expected);
  return response.json();
}

async function takeScreenshot(page: Page, name: string) {
  if (screenshots) {
    await page.screenshot({ path: join(screenshots, `${name}.png`), animations: "disabled" });
  }
}

function requireLocalFixture() {
  for (const value of [api, origin, mailbox!]) {
    const url = new URL(value);
    expect(url.protocol).toBe("http:");
    expect(url.hostname).toBe("127.0.0.1");
  }
}

test("DEMO — Aster launch from brief through approved mitigation, sources and report", async ({
  page: owner,
  browser,
}) => {
  test.skip(
    !mailbox ||
      process.env.PLAYWRIGHT_MOCK_PLANNER !== "1" ||
      process.env.PLAYWRIGHT_MOCK_MEETINGS !== "1" ||
      process.env.PLAYWRIGHT_MOCK_RAG !== "1" ||
      process.env.PLAYWRIGHT_AGENT_WORKER !== "1",
    "Requires the isolated browser fixtures and background services.",
  );
  test.setTimeout(180_000);
  requireLocalFixture();
  const suffix = randomUUID().slice(0, 8);
  const password = process.env.OPERATE_DEMO_PASSWORD ?? randomBytes(24).toString("hex");
  const addresses = {
    owner: `avery.${suffix}@example.com`,
    reviewer: `jordan.${suffix}@example.com`,
    member: `casey.${suffix}@example.com`,
  };
  const reviewerContext = await browser.newContext();
  const memberContext = await browser.newContext();
  const reviewer = await reviewerContext.newPage();
  const member = await memberContext.newPage();
  try {
    const { id: workspace } =
      await test.step("Register, create a labeled workspace and invite", async () => {
        await owner.goto("/signup");
        await owner.getByLabel("Full name").fill("Avery Vale");
        await owner.getByLabel("Email address").fill(addresses.owner);
        await owner.getByLabel("New password").fill(password);
        await owner.getByRole("button", { name: "Create account" }).click();
        await expect(owner).toHaveURL(/\/workspaces$/, { timeout: 15_000 });
        const created = await call(owner, "workspaces", "POST", 201, {
          name: `DEMO — Aster Launch (${suffix})`,
        });
        const path = `workspaces/${created.id}`;
        expect((await call(owner, `${path}/projects`)).items).toHaveLength(0);
        expect(
          (
            await post(reviewer, "auth/register", {
              name: "Jordan Finch",
              email: addresses.reviewer,
              password,
            })
          ).status(),
        ).toBe(201);
        expect(
          (
            await post(member, "auth/register", {
              name: "Casey Rowan",
              email: addresses.member,
              password,
            })
          ).status(),
        ).toBe(201);
        await inviteTeammate(owner, reviewer, path, addresses.reviewer, mailbox!, "manager");
        await inviteTeammate(owner, member, path, addresses.member, mailbox!, "member");
        return created;
      });
    const ws = `workspaces/${workspace}`;

    const projectId =
      await test.step("Generate, revise and independently approve the launch plan", async () => {
        const plan = await call(owner, `${ws}/planning/runs`, "POST", 201, {
          brief:
            "Launch Aster to the pilot group. The checklist is scattered across notes. Need a named verifier, rollback instructions and a clear launch decision. Friday is hard. Support may not be ready.",
          start_date: "2026-12-07",
          deadline: "2026-12-11",
          team_size: 3,
          business_requirements:
            "Each checklist entry needs an owner and a reviewer. Publish rollback instructions before sign-off.",
          constraints: "Use fictional data only. No customer launch or provider write.",
          priorities: "Finish the checklist before deciding whether to launch.",
        });
        expect(plan.status).toBe("draft");
        const changed = await call(owner, `${ws}/planning/runs/${plan.id}`, "PATCH", 200, {
          version: plan.version,
          plan: { ...plan.plan, project_name: "Aster pilot launch" },
        });
        const { approval_id: approval } = await call(
          owner,
          `${ws}/planning/runs/${plan.id}/submit`,
          "POST",
          200,
          { version: changed.version },
        );
        const path = `${ws}/approvals/${approval}`;
        const draft = await call(owner, path);
        expect(draft.can_review).toBe(false);
        expect(draft.execution.status).toBe("not_started");
        expect((await call(owner, `${ws}/projects`)).items).toHaveLength(0);
        const reviewed = await call(reviewer, path);
        expect(reviewed.can_review).toBe(true);
        const approved = await call(reviewer, `${path}/approve`, "POST", 200, {
          digest: reviewed.revision.digest,
        });
        expect(approved.execution.status).toBe("executed");
        expect(approved.execution.result.task_ids).toHaveLength(2);
        return approved.execution.result.project_id as string;
      });

    const project = `${ws}/projects/${projectId}`;
    const taskList = async () => (await call(owner, `${project}/tasks`)).items as Task[];
    const initial = await taskList();
    const upstream = initial.find(({ title }) => title === "Prepare launch checklist")!;
    const downstream = initial.find(({ title }) => title === "Review launch checklist")!;
    expect(upstream).toBeTruthy();
    expect(downstream).toBeTruthy();

    await test.step("Add work, simulate a critical delay and inspect blockers", async () => {
      const signOff = await call(owner, `${project}/tasks`, "POST", 201, {
        title: "Record pilot launch decision",
        estimated_minutes: 180,
        dependency_ids: [downstream.id],
      });
      await call(owner, `${ws}/projects`, "POST", 201, {
        name: "Aster support handoff",
        description: "Fictional companion project for operational preparation.",
        start_date: "2026-12-07",
        deadline: "2027-01-15",
      });
      const graph = await call(owner, `${project}/intelligence`);
      expect(graph.critical_path).toContain(upstream.id);
      expect(graph.edges).toContainEqual({ source: upstream.id, target: downstream.id });
      expect(graph.blocked_tasks).toEqual(expect.arrayContaining([downstream.id, signOff.id]));
      const simulation = await call(
        owner,
        `${project}/intelligence/tasks/${upstream.id}/impact?delay_workdays=2`,
      );
      expect(simulation.downstream).toEqual(expect.arrayContaining([downstream.id, signOff.id]));
      expect(simulation.project_delay_minutes).toBeGreaterThan(0);
      expect((await taskList()).find(({ id }) => id === upstream.id)?.version).toBe(
        upstream.version,
      );
      await owner.setViewportSize({ width: 1440, height: 900 });
      await owner.goto(`/${ws}/ai-insights?project=${projectId}`);
      await expect(owner.getByRole("region", { name: "Interactive dependency graph" })).toBeVisible(
        { timeout: 20_000 },
      );
      await owner.getByRole("combobox", { name: "Task to analyze" }).selectOption(upstream.id);
      await owner.getByLabel("Delay in workdays").fill("2");
      await owner.getByRole("button", { name: "Analyze impact" }).click();
      await expect(owner.getByText(/Project finish shift/)).toBeVisible({ timeout: 15_000 });
      await takeScreenshot(owner, "aster-dependency-impact");
    });

    await test.step("Pause for review, modify the mitigation and resume through the worker", async () => {
      const { id: run } = await call(owner, `${ws}/agents/runs`, "POST", 202, {
        workflow: "risk",
        project_id: projectId,
        request_approval: true,
      });
      const runPath = `${ws}/agents/runs/${run}`;
      await expect
        .poll(async () => (await call(owner, runPath)).status, { timeout: 30_000 })
        .toBe("waiting_approval");
      const paused = await call(owner, runPath);
      const approval = `${ws}/approvals/${paused.approval_id}`;
      const before = await taskList();
      const original = await call(reviewer, approval);
      expect(original.can_review).toBe(true);
      expect(original.revision.evidence.length).toBeGreaterThan(0);
      const title = "Confirm backup reviewer and publish rollback checklist";
      const revised = await call(reviewer, `${approval}/revision`, "PATCH", 200, {
        digest: original.revision.digest,
        payload: { ...original.revision.payload, title },
      });
      expect(revised.revision.digest).not.toBe(original.revision.digest);
      expect(revised.status).toBe("pending");
      expect(revised.execution.status).toBe("not_started");
      expect((await taskList()).map(({ id }) => id)).toEqual(before.map(({ id }) => id));
      await call(reviewer, `${approval}/approve`, "POST", 200, {
        digest: revised.revision.digest,
      });
      await expect
        .poll(async () => (await call(owner, runPath)).status, { timeout: 30_000 })
        .toBe("completed");
      expect((await call(owner, approval)).execution.status).toBe("executed");
      const after = await taskList();
      expect(after).toHaveLength(before.length + 1);
      expect(after.filter((item) => item.title === title)).toHaveLength(1);
    });

    await test.step("Upload private demo documents and meeting transcripts, then verify an answer citation", async () => {
      const handbook =
        "The Aster deployment handbook requires the pilot lead to verify the rollback checklist before opening the release gate.";
      for (const [name, content] of [
        ["aster-deployment-handbook.txt", handbook],
        [
          "aster-support-runbook.txt",
          "The fictional support lead posts the handoff summary in the workspace.",
        ],
      ]) {
        await call(
          owner,
          `${ws}/documents?filename=${name}&project_id=${projectId}`,
          "POST",
          201,
          Buffer.from(content),
        );
      }
      for (const title of ["Aster readiness huddle", "Aster handoff rehearsal"]) {
        const meeting = await call(owner, `${ws}/meetings`, "POST", 201, {
          title,
          project_id: projectId,
          participant_ids: [],
        });
        await call(
          owner,
          `${ws}/meetings/${meeting.id}/source?filename=aster-transcript.txt&processing_consent=true`,
          "POST",
          202,
          Buffer.from(
            "[00:08] We agreed that Casey would prepare the rollout notes.\n[00:18] Avery will verify rollback readiness.",
          ),
        );
        await expect
          .poll(async () => (await call(owner, `${ws}/meetings/${meeting.id}`)).status, {
            timeout: 35_000,
          })
          .toBe("ready");
      }

      await owner.goto(`/${ws}/ai-assistant`);
      await owner.getByRole("button", { name: "New conversation" }).click();
      const dialog = owner.getByRole("dialog", { name: "New conversation" });
      await dialog.getByRole("combobox", { name: "Context" }).selectOption(projectId);
      await dialog.getByRole("button", { name: "Start conversation", exact: true }).click();
      await expect(owner.getByText(/\d+ indexed · 0 pending/)).toBeVisible({ timeout: 30_000 });
      await owner
        .getByRole("textbox", { name: "Ask a workspace question" })
        .fill("What does the Aster deployment handbook require before the release gate?");
      await owner.getByRole("button", { name: "Send question" }).click();
      await expect(owner.getByText(handbook, { exact: true })).toBeVisible({ timeout: 20_000 });
      await owner.getByRole("button", { name: /aster-deployment-handbook\.txt/ }).click();
      const citation = owner.getByRole("dialog", { name: "Source preview" });
      await expect(citation.getByText(handbook)).toBeVisible();
      await takeScreenshot(owner, "aster-grounded-source");
    });

    await test.step("Generate and verify the project progress report", async () => {
      const { id } = await call(owner, `${ws}/agents/runs`, "POST", 202, {
        workflow: "reporting",
        project_id: projectId,
        question: "Generate the Aster pilot progress report.",
      });
      const path = `${ws}/agents/runs/${id}`;
      await expect
        .poll(async () => (await call(owner, path)).status, { timeout: 30_000 })
        .toBe("completed");
      const report = await call(owner, path);
      const tasks = await taskList();
      expect(report.tools).toEqual(
        expect.arrayContaining([expect.objectContaining({ tool: "project_report" })]),
      );
      expect(report.result.project_name).toBe("Aster pilot launch");
      expect(report.result.summary).toContain(`0 of ${tasks.length} tasks complete`);
      expect(report.result.blocked_task_count).toBeGreaterThan(0);
    });

    if (process.env.OPERATE_DEMO_PASSWORD) {
      console.log(
        `Demo workspace: ${origin}/${ws}\nFictional login emails: ${Object.values(addresses).join(", ")}`,
      );
    }
  } finally {
    await reviewerContext.close();
    await memberContext.close();
  }
});
