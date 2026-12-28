import { test } from "@e2e-dev/web";
import type { Screen } from "e2e";
import { describe, expect } from "e2e";
import { Api, BASE_URL, USER_PASSWORD, uniq } from "./support/api.ts";
import { createGroup, createTag, createUser } from "./support/seed.ts";
import { filterList } from "./support/list.ts";
import { linkIn, waitForMail } from "./support/mail.ts";

/**
 * Users and user groups, as website/docs/guides/users-and-groups.md describes
 * them under "Users" (roles, roles from groups, a disabled account in the
 * list, a password set on edit, email verification, deleting a user) and "User Groups" (no Super
 * Admin grant, Admin-only writes, roles taking effect on the next request).
 */

/** Returns the list row whose text matches `text`. */
function row(screen: Screen, text: string) {
  return screen.getByTestId("data-table-row").filter({ hasText: text });
}

/** Returns the toast whose text matches `text`. */
function toast(screen: Screen, text: RegExp) {
  return screen.getByTestId("toast").filter({ hasText: text });
}

describe("roles on a user", () => {
  test("Super Admin is offered only to a Super Admin, and excludes the other roles", async ({
    app,
    screen,
    browser,
  }) => {
    const admin = await Api.admin();
    const user = await createUser(admin);

    await admin.signIn(browser);
    await app.open(`/users/${user.id}`);
    await expect(screen.getByTestId("roles-developer")).toBeVisible({ timeout: 15_000 });
    await expect(screen.getByTestId("roles-super_admin")).toHaveCount(0);

    await (await Api.root()).signIn(browser);
    await app.open("/users/new");
    await expect(screen.getByTestId("roles-super_admin")).toBeVisible({ timeout: 15_000 });
    await screen.getByTestId("roles-super_admin").check();
    await expect(screen.getByTestId("roles-developer")).toBeDisabled();
    await screen.getByTestId("roles-super_admin").uncheck();
    await screen.getByTestId("roles-developer").check();
    await expect(screen.getByTestId("roles-super_admin")).toBeDisabled();
  });

  test("granting Super Admin otherwise is refused", async () => {
    const admin = await Api.admin();
    const user = await createUser(admin);
    const refused = await admin.raw("PATCH", `/users/${user.id}`, { roles: ["super_admin"] });
    expect(refused.status).toBe(403);
  });

  test("roles from groups show read-only beneath the picker", async ({ app, screen, browser }) => {
    const admin = await Api.admin();
    const user = await createUser(admin);
    await createGroup(admin, { roles: ["reviewer"], memberIds: [user.id] });
    await admin.signIn(browser);
    await app.open(`/users/${user.id}`);
    await expect(screen.getByTestId("inherited-roles")).toContainText("Reviewer", {
      timeout: 15_000,
    });
    // The picker edits direct grants only.
    await expect(screen.getByTestId("roles-reviewer")).not.toBeChecked();
  });
});

describe("user accounts", () => {
  test("a disabled account is muted in the list with a badge", async ({ app, screen, browser }) => {
    const admin = await Api.admin();
    const user = await createUser(admin);
    await admin.call("PATCH", `/users/${user.id}`, { enabled: false });
    await admin.signIn(browser);
    await app.open("/users");
    await filterList(screen, "username", user.username);
    await expect(row(screen, user.username).getByTestId("user-disabled-badge")).toBeVisible({
      timeout: 15_000,
    });
  });

  test("a new password set by an admin signs the user out and must be changed", async () => {
    const admin = await Api.admin();
    const user = await createUser(admin);
    await admin.call("PATCH", `/users/${user.id}`, { password: "reset-by-admin-123" });
    expect((await user.api.raw("GET", "/auth/me")).status).toBe(401);

    const again = await Api.login(user.username, "reset-by-admin-123", "default");
    const me = await again.call<{ user: { mustChangePassword: boolean } }>("GET", "/auth/me");
    expect(me.user.mustChangePassword).toBe(true);
    expect((await again.raw("GET", "/tags")).status).toBe(403);
  });

  test("a registered user verifies their address through the mailed link", async ({
    app,
    screen,
    browser,
  }) => {
    const admin = await Api.admin();
    const username = uniq("e2e-verify");
    const email = `${username}@example.com`;
    const user = await admin.call<{ id: string; verificationEmailQueued: boolean }>(
      "POST",
      "/users",
      { username, firstName: "E2E", lastName: "Verify", email, password: USER_PASSWORD }
    );
    expect(user.verificationEmailQueued).toBe(true);
    const verified = async () =>
      (await admin.call<{ emailVerified: boolean }>("GET", `/users/${user.id}`)).emailVerified;

    // The link needs no session, and opening it alone verifies nothing.
    const link = linkIn(await waitForMail(email), `${BASE_URL}/verify-email#`);
    const path = link.slice(BASE_URL.length);
    await app.clearState();
    await app.open(path);
    await expect(screen.getByTestId("verify-email-submit")).toBeVisible({ timeout: 15_000 });
    expect(await verified()).toBe(false);
    await screen.getByTestId("verify-email-submit").click();
    await expect(screen.getByTestId("verify-email-done")).toBeVisible({ timeout: 15_000 });
    expect(await verified()).toBe(true);

    // Changing the address on the detail page clears the flag and voids the link.
    await admin.signIn(browser);
    await app.open(`/users/${user.id}`);
    await expect(screen.getByTestId("user-email")).toHaveValue(email, { timeout: 15_000 });
    await expect(screen.getByTestId("user-send-verification-email")).toHaveCount(0);
    const moved = `moved-${email}`;
    await screen.getByTestId("user-email").fill(moved);
    await screen.getByTestId("user-save").click();
    await expect(screen.getByTestId("data-table-row").first()).toBeVisible({ timeout: 15_000 });
    expect(await verified()).toBe(false);
    await waitForMail(moved);
    await app.open(path);
    await screen.getByTestId("verify-email-submit").click();
    await expect(toast(screen, /invalid or has expired/i)).toBeVisible({ timeout: 15_000 });
    expect(await verified()).toBe(false);

    // The button sends another link.
    await app.open(`/users/${user.id}`);
    await screen.getByTestId("user-send-verification-email").click();
    await expect(toast(screen, /verification email is on its way/i)).toBeVisible({
      timeout: 15_000,
    });
  });

  test("deleting a user who owns records keeps it, disabled and hidden", async () => {
    const admin = await Api.admin();
    const owner = await createUser(admin, { roles: ["developer"] });
    await createTag(owner.api);
    const bystander = await createUser(admin);

    await admin.call("DELETE", `/users/${owner.id}`);
    await admin.call("DELETE", `/users/${bystander.id}`);

    const listed = await admin.call<{ username: string }[]>(
      "GET",
      `/users?limit=1000&q=username:like:${owner.username.slice(0, 12)}`
    );
    expect(listed.map((u) => u.username)).not.toContain(owner.username);
    const kept = await admin.call<{ enabled: boolean; deletedAt: string | null }>(
      "GET",
      `/users/${owner.id}`
    );
    expect(kept.enabled).toBe(false);
    expect(kept.deletedAt).not.toBeNull();
    expect((await admin.raw("GET", `/users/${bystander.id}`)).status).toBe(404);

    // Either way the account can no longer sign in.
    const login = await Api.login(owner.username, USER_PASSWORD, "default").catch((e) => e);
    expect(login instanceof Error).toBe(true);
  });
});

describe("user groups", () => {
  test("cannot grant Super Admin, not even from a Super Admin", async ({
    app,
    screen,
    browser,
  }) => {
    const admin = await Api.admin();
    const refused = await admin.raw("POST", "/user-groups", {
      name: uniq("e2e-group"),
      roles: ["super_admin"],
    });
    expect(refused.status).toBe(422);

    const root = await Api.root();
    const defaultId = (await admin.call<{ user: { tenantId: string } }>("GET", "/auth/me")).user
      .tenantId;
    await root.signIn(browser);
    await app.open("/user-groups/new");
    await screen.getByTestId("tenant-switcher").click();
    await screen.getByTestId(`tenant-switcher-option-${defaultId}`).click();
    await expect(screen.getByTestId("roles-developer")).toBeVisible({ timeout: 15_000 });
    await expect(screen.getByTestId("roles-super_admin")).toHaveCount(0);
  });

  test("are written by an Admin only, and read by anyone", async () => {
    const admin = await Api.admin();
    const developer = await createUser(admin, { roles: ["developer"] });
    const group = await createGroup(admin);
    expect(
      (await developer.api.raw("POST", "/user-groups", { name: uniq("e2e-group") })).status
    ).toBe(403);
    expect((await developer.api.raw("GET", `/user-groups/${group.id}`)).status).toBe(200);
  });

  test("grant their roles from the member's next request, until removed", async () => {
    const admin = await Api.admin();
    const user = await createUser(admin);
    const tag = () => user.api.raw("POST", "/tags", { name: uniq("e2e-tag") });
    expect((await tag()).status).toBe(403);

    const group = await createGroup(admin, { roles: ["developer"], memberIds: [user.id] });
    expect((await tag()).status).toBe(201);

    // Deleting the group takes the role away.
    await admin.call("DELETE", `/user-groups/${group.id}`);
    expect((await tag()).status).toBe(403);
  });
});
