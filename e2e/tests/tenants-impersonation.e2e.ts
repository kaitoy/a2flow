import { test } from "@e2e-dev/web";
import type { Screen } from "e2e";
import { describe, expect } from "e2e";
import { Api, uniq } from "./support/api.ts";
import { filterList } from "./support/list.ts";
import { waitForMail } from "./support/mail.ts";
import { createGroup, createTag, createTenant, createUser } from "./support/seed.ts";

/**
 * Tenants, acting as a tenant, impersonation and System Settings, as the manual
 * describes them:
 * - website/docs/guides/users-and-groups.md — "Tenants".
 * - website/docs/concepts/tenants.md — "Acting as a tenant" and "All tenants".
 * - website/docs/concepts/impersonation.md — who can impersonate whom, starting
 *   and stopping, stale impersonations, and the audit trail.
 * - website/docs/guides/system-settings.md — who may open it, the global Vault
 *   address, the tenant limit, and "Send test email".
 */

/** Returns the list row whose text matches `text`. */
function row(screen: Screen, text: string) {
  return screen.getByTestId("data-table-row").filter({ hasText: text });
}

/** Returns the toast whose text matches `text`. */
function toast(screen: Screen, text: RegExp) {
  return screen.getByTestId("toast").filter({ hasText: text });
}

describe("tenant records", () => {
  test("a Super Admin creates a tenant; its Name must be kebab-case", async ({
    app,
    screen,
    browser,
  }) => {
    await (await Api.root()).signIn(browser);
    await app.open("/tenants/new");
    const name = uniq("e2e-ui-tenant");
    await screen.getByTestId("tenant-display-name").fill(`E2E ${name}`);
    await screen.getByTestId("tenant-name").fill("Not Kebab Case");
    await screen.getByTestId("tenant-save").click();
    await expect(screen.getByTestId("form-field-error-name")).toBeVisible({ timeout: 15_000 });

    await screen.getByTestId("tenant-name").fill(name);
    // The corrected field clears its error as it is typed in, so Save is not moved
    // out from under the pointer and saves at the first click.
    await expect(screen.getByTestId("form-field-error-name")).toHaveCount(0);
    await screen.getByTestId("tenant-save").click();
    await filterList(screen, "name", name);
    await expect(row(screen, name)).toBeVisible({ timeout: 15_000 });
  });

  test("Display Name is unique", async () => {
    const root = await Api.root();
    const tenant = await createTenant();
    const duplicate = await root.raw("POST", "/tenants", {
      name: uniq("e2e-dup"),
      displayName: tenant.displayName,
    });
    expect(duplicate.status).toBe(409);
  });

  test("a tenant with users cannot be deleted; an empty one can", async ({
    app,
    screen,
    browser,
  }) => {
    const root = await Api.root();
    const occupied = await createTenant();
    const empty = await root.call<{ id: string }>("POST", "/tenants", {
      name: uniq("e2e-empty"),
      displayName: uniq("E2E empty"),
    });
    await root.signIn(browser);

    await app.open(`/tenants/${occupied.id}`);
    await screen.getByTestId("tenant-delete").click();
    await screen.getByTestId("confirm-dialog-confirm").click();
    await expect(toast(screen, /./)).toBeVisible({ timeout: 15_000 });
    expect((await root.raw("GET", `/tenants/${occupied.id}`)).status).toBe(200);

    await app.open(`/tenants/${empty.id}`);
    await screen.getByTestId("tenant-delete").click();
    await screen.getByTestId("confirm-dialog-confirm").click();
    await expect(screen.getByTestId("admin-page-header-add")).toBeVisible({ timeout: 15_000 });
    expect((await root.raw("GET", `/tenants/${empty.id}`)).status).toBe(404);
  });

  test("clearing Enabled signs the tenant's users out and keeps them out", async ({
    app,
    screen,
    browser,
  }) => {
    const tenant = await createTenant();
    await (await Api.root()).signIn(browser);
    await app.open(`/tenants/${tenant.id}`);
    await screen.getByTestId("tenant-enabled").uncheck();
    await screen.getByTestId("tenant-save").click();
    await expect(toast(screen, /updated/i)).toBeVisible({ timeout: 15_000 });

    expect((await tenant.admin.api.raw("GET", "/auth/me")).status).toBe(401);
    const login = await Api.login(tenant.admin.username, "e2e-user-pass-123", tenant.name).catch(
      (e) => e
    );
    expect(login instanceof Error).toBe(true);
  });

  test("Tenants and System Settings refuse everyone but a Super Admin", async ({
    app,
    screen,
    browser,
  }) => {
    const admin = await Api.admin();
    expect((await admin.raw("GET", "/system-settings")).status).toBe(403);
    expect((await admin.raw("POST", "/tenants", { name: uniq("x"), displayName: uniq("x") })).status).toBe(403);
    await admin.signIn(browser);
    await app.open("/system-settings");
    await expect(screen.getByTestId("access-denied")).toBeVisible({ timeout: 15_000 });
  });
});

describe("acting as a tenant", () => {
  test("the switcher picks the tenant a Super Admin acts in, and remembers it", async ({
    app,
    screen,
    browser,
  }) => {
    const tenant = await createTenant();
    const tag = await createTag(tenant.admin.api);
    const defaultTag = await createTag(await Api.admin());
    await (await Api.root()).signIn(browser);

    await app.open("/tags");
    await screen.getByTestId("tenant-switcher").click();
    await screen.getByTestId(`tenant-switcher-option-${tenant.id}`).click();
    await filterList(screen, "name", tag.name);
    await expect(row(screen, tag.name)).toBeVisible({ timeout: 15_000 });
    await filterList(screen, "name", defaultTag.name);
    await expect(row(screen, defaultTag.name)).toHaveCount(0);

    await browser.reload();
    await filterList(screen, "name", tag.name);
    await expect(row(screen, tag.name)).toBeVisible({ timeout: 15_000 });
  });

  test("All tenants reads every tenant with a Tenant column, and refuses writes", async ({
    app,
    screen,
    browser,
  }) => {
    const root = await Api.root();
    const tenant = await createTenant();
    const tag = await createTag(tenant.admin.api);
    const defaultTag = await createTag(await Api.admin());
    await root.signIn(browser);

    await app.open("/tags");
    await screen.getByTestId("tenant-switcher").click();
    await screen.getByTestId("tenant-switcher-option-__all__").click();
    await filterList(screen, "name", tag.name);
    await expect(row(screen, tag.name)).toContainText(tenant.displayName, { timeout: 15_000 });
    await filterList(screen, "name", defaultTag.name);
    await expect(row(screen, defaultTag.name)).toContainText("Default", { timeout: 15_000 });
    // Read-only: no Add button, and a detail page without Save or Delete.
    await expect(screen.getByTestId("admin-page-header-add")).toHaveCount(0);
    await row(screen, defaultTag.name).getByTestId("tag-link").click();
    await expect(screen.getByTestId("tag-name")).toHaveCount(0, { timeout: 15_000 });
    await expect(screen.getByTestId("tag-save")).toHaveCount(0);
    await expect(screen.getByTestId("tag-delete")).toHaveCount(0);

    const all = root.inTenant("__all__");
    expect((await all.raw("POST", "/tags", { name: uniq("e2e-tag") })).status).toBe(403);
    // With no tenant selected at all, tenant-scoped requests are refused.
    expect((await root.raw("GET", "/tags")).status).toBe(403);
  });

  test("a tenant user's X-Tenant-Id is ignored", async () => {
    const tenant = await createTenant();
    const defaultTag = await createTag(await Api.admin());
    const defaultId = (await (await Api.admin()).call<{ user: { tenantId: string } }>("GET", "/auth/me"))
      .user.tenantId;
    const tags = await tenant.admin.api
      .inTenant(defaultId)
      .call<{ name: string }[]>("GET", "/tags?limit=1000");
    expect(tags.map((t) => t.name)).not.toContain(defaultTag.name);
  });
});

describe("impersonation", () => {
  test("is offered only where the table allows it", async ({ app, screen, browser }) => {
    const admin = await Api.admin();
    const requester = await createUser(admin, { roles: ["requester"] });
    const otherAdmin = await createUser(admin, { roles: ["admin"] });
    const groupAdmin = await createUser(admin);
    await createGroup(admin, { roles: ["admin"], memberIds: [groupAdmin.id] });

    await admin.signIn(browser);
    await app.open("/users");
    await filterList(screen, "username", requester.username);
    await expect(row(screen, requester.username).getByTestId("user-impersonate")).toBeVisible({
      timeout: 15_000,
    });
    for (const target of [otherAdmin, groupAdmin]) {
      await filterList(screen, "username", target.username);
      await expect(row(screen, target.username)).toBeVisible({ timeout: 15_000 });
      await expect(row(screen, target.username).getByTestId("user-impersonate")).toHaveCount(0);
    }

    // A Super Admin may act as an Admin.
    await (await Api.root()).signIn(browser);
    await app.open("/users");
    await screen.getByTestId("tenant-switcher").click();
    const defaultId = (await admin.call<{ user: { tenantId: string } }>("GET", "/auth/me")).user
      .tenantId;
    await screen.getByTestId(`tenant-switcher-option-${defaultId}`).click();
    await filterList(screen, "username", otherAdmin.username);
    await expect(row(screen, otherAdmin.username).getByTestId("user-impersonate")).toBeVisible({
      timeout: 15_000,
    });
  });

  test("the server refuses the targets the manual lists", async () => {
    const admin = await Api.admin();
    const status = async (api: Api, targetUserId: string) =>
      (await api.raw("POST", "/auth/impersonate", { targetUserId })).status;

    const otherAdmin = await createUser(admin, { roles: ["admin"] });
    const groupAdmin = await createUser(admin);
    await createGroup(admin, { roles: ["admin"], memberIds: [groupAdmin.id] });
    const disabled = await createUser(admin);
    await admin.call("PATCH", `/users/${disabled.id}`, { enabled: false });
    const elsewhere = await createTenant();
    const me = (await admin.call<{ user: { id: string } }>("GET", "/auth/me")).user;

    expect(await status(admin, otherAdmin.id)).toBe(403);
    expect(await status(admin, groupAdmin.id)).toBe(403);
    expect(await status(admin, disabled.id)).not.toBe(200);
    expect(await status(admin, me.id)).not.toBe(200);
    // Another tenant's user does not exist, as far as an Admin can tell.
    expect(await status(admin, elsewhere.admin.id)).toBe(404);
    // A non-admin is refused outright.
    const requester = await createUser(admin, { roles: ["requester"] });
    const target = await createUser(admin);
    expect(await status(requester.api, target.id)).toBe(403);
  });

  test("acts with the target's roles until stopped, and is in the audit trail", async ({
    app,
    screen,
    browser,
  }) => {
    const admin = await Api.admin();
    const requester = await createUser(admin, { roles: ["requester"] });
    await admin.signIn(browser);
    await app.open("/users");
    await filterList(screen, "username", requester.username);
    await row(screen, requester.username).getByTestId("user-impersonate").click();
    await screen.getByTestId("confirm-dialog-confirm").click();

    // The chip upper-cases the name with CSS.
    await expect(screen.getByTestId("impersonation-indicator")).toContainText(
      new RegExp(requester.username, "i"),
      { timeout: 15_000 }
    );
    // A Requester's view: no Audit Logs, no Users.
    await expect(screen.getByTestId("admin-nav-workflows")).toBeVisible();
    await expect(screen.getByTestId("admin-nav-audit")).toHaveCount(0);
    await expect(screen.getByTestId("admin-nav-users")).toHaveCount(0);

    await app.open("/audit/impersonations");
    await expect(screen.getByTestId("access-denied")).toBeVisible({ timeout: 15_000 });

    await screen.getByTestId("impersonation-stop").click();
    await expect(screen.getByTestId("impersonation-indicator")).toBeHidden({ timeout: 15_000 });
    await app.open("/audit/impersonations");
    await expect(row(screen, requester.username)).toContainText(/ended/i, { timeout: 15_000 });
  });

  test("a new impersonation closes the open one", async ({ app, screen, browser }) => {
    const admin = await Api.admin();
    const first = await createUser(admin);
    const second = await createUser(admin);
    await admin.call("POST", "/auth/impersonate", { targetUserId: first.id });
    await admin.call("POST", "/auth/impersonate", { targetUserId: second.id });

    await admin.signIn(browser);
    await app.open("/audit/impersonations");
    await expect(row(screen, first.username)).toContainText(/ended/i, { timeout: 15_000 });
    await expect(row(screen, second.username)).toContainText(/active/i);
    await admin.call("DELETE", "/auth/impersonate");
  });

  test("falls back to the real user once it is no longer valid", async () => {
    const admin = await Api.admin();
    const requester = await createUser(admin, { roles: ["requester"] });
    await admin.call("POST", "/auth/impersonate", { targetUserId: requester.id });
    const acting = admin.actingAs(requester.id);
    const before = await acting.call<{ user: { id: string } }>("GET", "/auth/me");
    expect(before.user.id).toBe(requester.id);

    await admin.call("PATCH", `/users/${requester.id}`, { enabled: false });
    const after = await acting.call<{ user: { username: string } }>("GET", "/auth/me");
    expect(after.user.username).toBe("admin");
  });
});

describe("System Settings", () => {
  test("the global Vault address must start with http:// or https://", async ({
    app,
    screen,
    browser,
  }) => {
    await (await Api.root()).signIn(browser);
    await app.open("/system-settings");
    await screen.getByTestId("system-settings-vault-addr").fill("vault.example.com");
    await screen.getByTestId("system-settings-save").click();
    await expect(
      screen.getByTestId("form-field-error-vaultAddr").or(toast(screen, /vault/i))
    ).toBeVisible({ timeout: 15_000 });
    const settings = await (await Api.root()).call<{ vaultAddr: string | null }>(
      "GET",
      "/system-settings"
    );
    expect(settings.vaultAddr).toBeNull();
  });

  test("switching email on without a host is refused", async () => {
    const refused = await (await Api.root()).raw("PATCH", "/system-settings", {
      smtpEnabled: true,
      smtpHost: null,
    });
    expect(refused.status).toBe(422);
  });

  test("Send test email delivers to the signed-in Super Admin", async ({ app, screen, browser }) => {
    await (await Api.root()).signIn(browser);
    await app.open("/system-settings");
    await screen.getByTestId("system-settings-test-email").click();
    await expect(toast(screen, /sent/i)).toBeVisible({ timeout: 15_000 });
    await waitForMail("root@example.com");
  });

  // ponytail: the limit is deployment-wide, so a test creating a tenant at the
  // same moment (sign-up, createTenant) could hit it; the window is kept to a few
  // requests. Run it alone if it ever flakes locally — CI runs one worker.
  test("the tenant limit refuses new tenants and hides Create an account", async ({
    app,
    screen,
  }) => {
    const root = await Api.root();
    const tenants = await root.raw("GET", "/tenants?limit=1");
    const total = ((await tenants.json()) as { meta: { total?: number } }).meta.total;
    const count =
      total ?? (await root.call<unknown[]>("GET", "/tenants?limit=1000")).length;
    await root.call("PATCH", "/system-settings", { maxTenants: count });
    try {
      const refused = await root.raw("POST", "/tenants", {
        name: uniq("e2e-over"),
        displayName: uniq("E2E over"),
      });
      expect(refused.status).toBe(409);
      await app.open("/login");
      await expect(screen.getByTestId("login-submit")).toBeVisible({ timeout: 15_000 });
      await expect(screen.getByTestId("login-signup")).toHaveCount(0);
    } finally {
      await root.call("PATCH", "/system-settings", { maxTenants: null });
    }
  });
});
