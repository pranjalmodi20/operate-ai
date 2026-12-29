import { expect, type Page } from "@playwright/test";

const api = process.env.PLAYWRIGHT_API_URL ?? "http://127.0.0.1:8000";
const origin = process.env.PLAYWRIGHT_BASE_URL ?? "http://127.0.0.1:3000";

export async function post(page: Page, path: string, data: object) {
  const csrf = await page.request.get(`${api}/api/v1/auth/csrf`, { headers: { Origin: origin } });
  expect(csrf.ok()).toBeTruthy();
  const { csrf_token } = await csrf.json();
  return page.request.post(`${api}/api/v1/${path}`, {
    data,
    headers: { Origin: origin, "X-CSRF-Token": csrf_token },
  });
}

export async function inviteTeammate(
  owner: Page,
  teammate: Page,
  parent: string,
  email: string,
  mailbox: string,
  role: "manager" | "member",
) {
  const invitation = await post(owner, `${parent}/invitations`, { email, role });
  expect(invitation.status()).toBe(201);

  let messageId: string | undefined;
  await expect
    .poll(async () => {
      const response = await owner.request.get(`${mailbox}/api/v1/messages`);
      if (!response.ok()) return false;
      const data = (await response.json()) as {
        messages?: { ID: string; To: { Address: string }[] }[];
      };
      messageId = data.messages?.find((message) =>
        message.To.some(({ Address }) => Address === email),
      )?.ID;
      return Boolean(messageId);
    })
    .toBe(true);
  const delivered = await owner.request.get(`${mailbox}/api/v1/message/${messageId}`);
  expect(delivered.ok()).toBeTruthy();
  const message = (await delivered.json()) as { Text: string };
  const token = message.Text.match(/#token=([A-Za-z0-9_-]{43})/)?.[1];
  if (!token) throw new Error("Invitation message did not contain a redemption link.");
  const joined = await post(teammate, "workspace-invitations/redeem", {
    token,
    decision: "accept",
  });
  expect(joined.status()).toBe(200);
}

export function inviteManager(
  owner: Page,
  manager: Page,
  parent: string,
  email: string,
  mailbox: string,
) {
  return inviteTeammate(owner, manager, parent, email, mailbox, "manager");
}
