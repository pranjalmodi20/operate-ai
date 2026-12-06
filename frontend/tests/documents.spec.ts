import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";
import { post } from "./support";

test("uploads, processes, previews, versions, downloads and deletes a project document", async ({
  page,
}) => {
  const login = await post(page, "auth/register", {
    name: "Document Tester",
    email: `documents-${randomUUID()}@example.com`,
    password: "Disposable document browser account",
  });
  expect(login.status()).toBe(201);
  const workspace = await post(page, "workspaces", { name: "Documentation" });
  expect(workspace.status()).toBe(201);
  const { id: organization } = await workspace.json();
  const project = await post(page, `workspaces/${organization}/projects`, {
    name: "Release guide",
    start_date: "2026-12-06",
    deadline: "2026-12-31",
  });
  expect(project.status()).toBe(201);
  const { id: projectId } = await project.json();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/workspaces/${organization}/documents?project=${projectId}`);
  await expect(page.getByRole("heading", { name: "Documents" })).toBeVisible();
  await expect(page.getByText("No matching documents")).toBeVisible();
  await page.getByRole("button", { name: "Upload document" }).click();
  const upload = page.getByRole("dialog", { name: "Upload document" });
  await upload.getByLabel("File", { exact: true }).setInputFiles({
    name: "release-guide.md",
    mimeType: "text/markdown",
    buffer: Buffer.from("# Release notes\n<img src=x onerror=alert(1)>"),
  });
  await expect(upload.getByRole("combobox", { name: "Collection" })).toHaveValue(projectId);
  await upload.getByRole("button", { name: "Upload document" }).click();
  const details = page.getByRole("dialog", { name: "release-guide.md" });
  await expect(details.getByText("Version 1 · release-guide.md")).toBeVisible();
  await details.getByRole("button", { name: "Text preview version 1" }).click({ timeout: 18000 });
  const preview = page.getByRole("dialog", { name: "Text preview" });
  await expect(preview.getByText("<img src=x onerror=alert(1)>", { exact: true })).toBeVisible();
  await expect(preview.locator("img")).toHaveCount(0);
  await preview.getByRole("button", { name: "Close", exact: true }).click();
  await details.getByRole("button", { name: "New version" }).click();
  const next = page.getByRole("dialog", { name: "Upload new version" });
  await next.getByLabel("File", { exact: true }).setInputFiles({
    name: "release-guide.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Updated release notes"),
  });
  await next.getByRole("button", { name: "Upload new version" }).click();
  await expect(details.getByText("Version 2 · release-guide.txt")).toBeVisible();
  const download = page.waitForEvent("download");
  await details.getByRole("button", { name: "Download version 1", exact: true }).click();
  expect((await download).suggestedFilename()).toBe("release-guide.md");
  await details.getByRole("button", { name: "Close", exact: true }).click();
  await page.getByLabel("Search documents").fill("non-matching file");
  await expect(page.getByText("No matching documents")).toBeVisible();
  await page.getByLabel("Search documents").fill("release-guide");
  await page.getByRole("button", { name: /release-guide.md/ }).click();
  await details.getByRole("button", { name: "Delete document", exact: true }).click();
  await page
    .getByRole("dialog", { name: "Delete document?" })
    .getByRole("button", { name: "Delete document", exact: true })
    .click();
  await expect(page.getByText("Document deleted. Its files are queued for removal.")).toBeVisible();
  await expect(page.getByText("No matching documents")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
