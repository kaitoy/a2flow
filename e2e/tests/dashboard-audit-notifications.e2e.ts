import { test } from "@e2e-dev/web";
import type { Screen } from "e2e";
import { expect } from "e2e";
import { Api } from "./support/api.ts";
import { filterList } from "./support/list.ts";
import { waitForMail } from "./support/mail.ts";
import { createUser } from "./support/seed.ts";
import { createCast, generateWorkflow } from "./support/workflow.ts";

/**
 * The Dashboard, Audit Logs and notifications, as the manual describes them:
 * - website/docs/guides/dashboard.md — the tiles and panels, and the look the
 *   toolbar switch remembers.
 * - website/docs/guides/audit-logs.md — who may open it, and the Emails tab
 *   (a delivered message, who may delete it).
 * - website/docs/guides/notifications.md — the bell's unread list and Mark all
 *   read, the Notifications page and deleting there, and email delivery.
 */

/** Returns the list row whose text matches `text`. */
function row(screen: Screen, text: string | RegExp) {
  return screen.getByTestId("data-table-row").filter({ hasText: text });
}

test("the Dashboard shows its five tiles and four panels, and remembers the look", async ({
  app,
  screen,
  browser,
}) => {
  const requester = await createUser(await Api.admin(), { roles: ["requester"] });
  await requester.api.signIn(browser);
  await app.open("/dashboard");
  await expect(screen.getByTestId("dashboard-tile")).toHaveCount(5, { timeout: 30_000 });
  await expect(screen.getByTestId("dashboard-panel")).toHaveCount(4);

  const toggle = screen.getByTestId("dashboard-look-toggle");
  const before = await toggle.getAttribute("aria-label");
  await toggle.click();
  await expect(toggle).not.toHaveAttribute("aria-label", before ?? "");
  const after = await toggle.getAttribute("aria-label");
  await browser.reload();
  await expect(screen.getByTestId("dashboard-look-toggle")).toHaveAttribute(
    "aria-label",
    after ?? "",
    { timeout: 30_000 }
  );
});

test("every Audit Logs tab refuses anyone but an Admin", async ({ app, screen, browser }) => {
  const admin = await Api.admin();
  const developer = await createUser(admin, { roles: ["developer"] });
  const tabs = ["tool-invocations", "impersonations", "tool-certificates", "outbound-emails"];
  await developer.api.signIn(browser);
  for (const tab of tabs) {
    await app.open(`/audit/${tab}`);
    await expect(screen.getByTestId("access-denied")).toBeVisible({ timeout: 15_000 });
  }
  await admin.signIn(browser);
  for (const tab of tabs) {
    await app.open(`/audit/${tab}`);
    await expect(screen.getByTestId("user-menu-button")).toBeVisible({ timeout: 15_000 });
    await expect(screen.getByTestId("access-denied")).toHaveCount(0);
  }
});

test(
  "a notification reaches the bell, the Notifications page and the mailbox",
  { timeout: 300_000 },
  async ({ app, screen, browser }) => {
    const admin = await Api.admin();
    const cast = await createCast();
    // Unverified addresses are skipped by email delivery.
    await admin.call("PATCH", `/users/${cast.developer.id}`, { emailVerified: true });
    const workflow = await generateWorkflow(cast);
    const email = `${cast.developer.username}@example.com`;

    // The bell lists it unread until Mark all read.
    await cast.developer.api.signIn(browser);
    await app.open(`/workflows/${workflow.id}`);
    await expect(screen.getByTestId("notification-bell-badge")).toBeVisible({ timeout: 30_000 });
    await screen.getByTestId("notification-bell").click();
    await expect(screen.getByTestId("notification-item").first()).toBeVisible();
    await screen.getByTestId("notification-mark-all-read").click();
    await expect(screen.getByTestId("notification-bell-badge")).toHaveCount(0, {
      timeout: 15_000,
    });

    // The Notifications page keeps it, read, and is where it is deleted.
    await cast.developer.api.signIn(browser);
    await app.open("/notifications");
    const listed = row(screen, "workflow_draft_ready");
    await expect(listed).toHaveCount(1, { timeout: 15_000 });
    await listed.getByTestId("notification-delete").click();
    await screen.getByTestId("confirm-dialog-confirm").click();
    await expect(listed).toHaveCount(0, { timeout: 15_000 });

    // It was also mailed, and the message stays in Audit Logs → Emails as sent,
    // even though its notification is gone.
    await waitForMail(email, 60_000);
    await admin.signIn(browser);
    await app.open("/audit/outbound-emails");
    await filterList(screen, "toEmail", email);
    await expect(row(screen, email)).toContainText(/sent/i, { timeout: 30_000 });

    // A Super Admin can delete a sent row; an Admin cannot.
    const emails = await admin.call<{ id: string; toEmail: string }[]>(
      "GET",
      "/outbound-emails?limit=200"
    );
    const sent = emails.find((e) => e.toEmail === email);
    expect((await admin.raw("DELETE", `/outbound-emails/${sent?.id}`)).status).toBe(403);
    const defaultId = (await admin.call<{ user: { tenantId: string } }>("GET", "/auth/me")).user
      .tenantId;
    const root = (await Api.root()).inTenant(defaultId);
    expect((await root.raw("DELETE", `/outbound-emails/${sent?.id}`)).status).toBe(200);
  }
);
