import { randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";

import { post } from "./support";

test("shows unavailable GitHub configuration and staged connectors in workspace settings", async ({
  page,
}) => {
  const registration = await post(page, "auth/register", {
    name: "Integration Owner",
    email: `integrations-${randomUUID()}@example.com`,
    password: "Disposable integration account",
  });
  expect(registration.status()).toBe(201);
  const workspace = await post(page, "workspaces", { name: "Integration workspace" });
  expect(workspace.status()).toBe(201);
  const { id } = await workspace.json();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/workspaces/${id}/settings`);
  await page.getByRole("link", { name: "Manage integrations" }).click();
  await expect(page.getByRole("heading", { name: "Integrations", exact: true })).toBeVisible();
  await expect(page.getByText("GitHub App credentials are required on the server.")).toBeVisible();
  await expect(page.getByText(/^upcoming$/i)).toHaveCount(3);
  await expect(page.getByRole("button", { name: "Connect GitHub" })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
