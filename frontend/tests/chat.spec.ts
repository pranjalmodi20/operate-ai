import { randomUUID } from "node:crypto";

import { expect, test, type Page } from "@playwright/test";

import { inviteManager, post } from "./support";

async function register(page: Page, name: string) {
  const email = `collaboration-${randomUUID()}@example.com`;
  expect(
    (
      await post(page, "auth/register", {
        name,
        email,
        password: "Disposable chat browser password",
      })
    ).status(),
  ).toBe(201);
  return email;
}

test("two teammates exchange live messages, mentions, reactions and thread replies", async ({
  page: owner,
  browser,
}, testInfo) => {
  const mailbox = process.env.PLAYWRIGHT_MAILPIT_URL;
  test.skip(!mailbox, "Set PLAYWRIGHT_MAILPIT_URL for the invitation-based collaboration fixture.");
  await register(owner, "Delivery Owner");
  const created = await post(owner, "workspaces", { name: "Delivery workspace" });
  expect(created.status()).toBe(201);
  const { id: workspace } = await created.json();
  const parent = `workspaces/${workspace}`;
  const url = `${testInfo.project.use.baseURL}/${parent}/messages`;
  const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
  try {
    const teammate = await context.newPage();
    const email = await register(teammate, "Mobile Teammate");
    await inviteManager(owner, teammate, parent, email, mailbox!);
    await owner.goto(url);
    await owner.getByRole("button", { name: "Channel", exact: true }).click();
    const dialog = owner.getByRole("dialog", { name: "Create a channel" });
    await dialog.getByLabel("Channel name").fill("Release discussion");
    await dialog.getByRole("button", { name: "Create channel" }).click();
    await expect(owner.getByRole("heading", { name: "Release discussion" })).toBeVisible();
    await teammate.goto(url);
    await teammate.getByRole("link", { name: "Release discussion" }).click();
    await expect(teammate.getByText("Live", { exact: true })).toBeVisible();
    await expect(teammate.getByText("No messages yet. Start the conversation.")).toBeVisible();

    const sent = "Please review the release checklist.";
    await owner.getByRole("textbox", { name: "Write a message" }).fill(sent);
    await owner.getByRole("button", { name: "Mention someone" }).click();
    await owner.getByRole("button", { name: "@Mobile Teammate", exact: true }).click();
    await owner.getByRole("button", { name: "Send", exact: true }).click();
    const message = teammate.getByRole("article").filter({ hasText: sent });
    await expect(message.getByText("@Mobile Teammate", { exact: true })).toBeVisible({
      timeout: 4500,
    });
    await teammate.getByRole("button", { name: "Notifications" }).click();
    await expect(
      teammate.getByRole("menuitem", { name: /Delivery Owner mentioned you/ }),
    ).toBeVisible();
    await teammate.keyboard.press("Escape");
    await message.getByRole("button", { name: "Like reaction" }).click();
    await expect(owner.getByRole("button", { name: "Like reaction, 1" })).toBeVisible({
      timeout: 4500,
    });
    await message.getByRole("button", { name: "Reply", exact: true }).click();
    const thread = teammate.getByRole("dialog", { name: "Thread" });
    await thread.getByRole("textbox", { name: "Write a reply" }).fill("The checklist is ready.");
    await thread.getByRole("button", { name: "Send", exact: true }).click();
    await expect(thread.getByText("The checklist is ready.", { exact: true })).toBeVisible();
    await thread.getByRole("button", { name: "Close", exact: true }).click();
    await teammate.getByRole("button", { name: "Mark read" }).click();
    await expect(teammate.getByLabel("Unread message notifications")).toHaveCount(0);
    await expect(owner.getByRole("button", { name: "1 reply" })).toBeVisible({ timeout: 4500 });
    await owner.getByRole("button", { name: "1 reply" }).click();
    await expect(
      owner
        .getByRole("dialog", { name: "Thread" })
        .getByText("The checklist is ready.", { exact: true }),
    ).toBeVisible();
    await owner.getByRole("button", { name: "Close", exact: true }).click();
    await owner.getByRole("button", { name: "Edit message", exact: true }).click();
    await owner
      .getByRole("textbox", { name: "Edit message text" })
      .fill("Release checklist reviewed.");
    await owner.getByRole("button", { name: "Save edit" }).click();
    await expect(teammate.getByText("Release checklist reviewed.", { exact: true })).toBeVisible({
      timeout: 4500,
    });
    await teammate.reload();
    await expect(teammate.getByText("Release checklist reviewed.", { exact: true })).toBeVisible();
    expect(await teammate.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
    await owner.getByRole("button", { name: "Delete message", exact: true }).click();
    await owner
      .getByRole("dialog", { name: "Delete message?" })
      .getByRole("button", { name: "Delete message", exact: true })
      .click();
    await expect(teammate.getByText("Message deleted", { exact: true })).toBeVisible({
      timeout: 4500,
    });
  } finally {
    await context.close();
  }
});
