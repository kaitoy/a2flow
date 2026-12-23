import { test } from "@e2e-dev/web";
import { describe, expect, type Screen } from "e2e";
import { Api, uniq } from "./support/api.ts";
import { createEchoServer, createUser, type Role } from "./support/seed.ts";

/**
 * What each role sees in the admin shell, as the manual states it:
 * - website/docs/guides/admin-ui.md — "The sections" (which roles each sidebar
 *   entry and welcome card is shown to) and "The detail screen" (read-only
 *   rendering without the write role).
 * - website/docs/concepts/authorization.md — "What the UI hides" (create forms
 *   answer with an access-denied screen) and a user with no roles.
 */

/** The admin-ui.md "The sections" table: section path → the roles shown it. Super Admin sees all. */
const SECTIONS: Record<string, Role[]> = {
  dashboard: ["admin", "developer", "requester", "approver"],
  workflows: ["developer", "reviewer", "requester", "admin"],
  "workflow-executions": ["admin", "developer", "requester", "approver"],
  approvals: ["admin", "developer", "requester", "approver"],
  "data-records": ["admin", "developer", "requester", "approver"],
  "agent-skills": ["developer", "admin", "reviewer"],
  "mcp-servers": ["developer", "admin"],
  "mcp-tool-mocks": ["developer", "admin"],
  "knowledge-bases": ["developer", "admin", "reviewer"],
  "data-schemas": ["developer", "admin"],
  secrets: ["admin", "developer"],
  users: ["admin", "developer", "reviewer"],
  "user-groups": ["admin", "developer", "reviewer"],
  tenants: [],
  tags: ["admin", "developer"],
  audit: ["admin"],
  "admin-settings": ["admin"],
  "system-settings": [],
};

/** Create forms (`/<section>/new`) and the roles that may write there (authorization.md). */
const CREATE_FORMS: Record<string, Role[]> = {
  "agent-skills": ["developer"],
  "knowledge-bases": ["developer"],
  "data-schemas": ["admin", "developer"],
  "mcp-servers": ["developer"],
  "mcp-tool-mocks": ["developer"],
  secrets: ["admin", "developer"],
  tags: ["admin", "developer"],
  users: ["admin"],
  "user-groups": ["admin"],
  tenants: [],
};

/**
 * Reports, per section in {@link SECTIONS}, whether the element `<prefix>-<section>`
 * is on the page, once the app bar has rendered.
 */
async function visibleSections(screen: Screen, prefix: string): Promise<Record<string, boolean>> {
  await expect(screen.getByTestId("user-menu-button")).toBeVisible({ timeout: 15_000 });
  const shown: Record<string, boolean> = {};
  for (const section of Object.keys(SECTIONS)) {
    shown[section] = (await screen.getByTestId(`${prefix}-${section}`).count()) > 0;
  }
  return shown;
}

/** The roles checked one by one; `null` is a user with no roles at all. */
const ROLES: (Role | null)[] = ["admin", "developer", "reviewer", "requester", "approver", null];

describe("the sidebar and welcome page follow the roles", () => {
  for (const role of ROLES) {
    test(`as ${role ?? "a user with no roles"}`, async ({ app, screen, browser }) => {
      const user = await createUser(await Api.admin(), { roles: role ? [role] : [] });
      await user.api.signIn(browser);
      await app.open("/");
      const expected = Object.fromEntries(
        Object.entries(SECTIONS).map(([section, roles]) => [
          section,
          role !== null && roles.includes(role),
        ])
      );
      expect(await visibleSections(screen, "admin-nav")).toEqual(expected);
      expect(await visibleSections(screen, "welcome-card")).toEqual(expected);
    });
  }

  test("as a Super Admin", async ({ app, screen, browser }) => {
    await (await Api.root()).signIn(browser);
    await app.open("/");
    const all = Object.fromEntries(Object.keys(SECTIONS).map((section) => [section, true]));
    expect(await visibleSections(screen, "admin-nav")).toEqual(all);
    expect(await visibleSections(screen, "welcome-card")).toEqual(all);
  });
});

describe("a create form without the write role is an access-denied screen", () => {
  for (const role of ["reviewer", "requester", "approver"] as const) {
    test(`as ${role}`, async ({ app, screen, browser }) => {
      const user = await createUser(await Api.admin(), { roles: [role] });
      await user.api.signIn(browser);
      for (const [section, writers] of Object.entries(CREATE_FORMS)) {
        if (writers.includes(role)) continue;
        await app.open(`/${section}/new`);
        await expect(screen.getByTestId("access-denied")).toBeVisible({
          timeout: 15_000,
        });
      }
    });
  }

  test("as a Developer, for the sections only an Admin writes", async ({ app, screen, browser }) => {
    const user = await createUser(await Api.admin(), { roles: ["developer"] });
    await user.api.signIn(browser);
    for (const section of ["users", "user-groups", "tenants"]) {
      await app.open(`/${section}/new`);
      await expect(screen.getByTestId("access-denied")).toBeVisible({ timeout: 15_000 });
    }
  });
});

test("Audit Logs refuses a direct link without the Admin role", async ({ app, screen, browser }) => {
  const user = await createUser(await Api.admin(), { roles: ["developer"] });
  await user.api.signIn(browser);
  await app.open("/audit");
  await expect(screen.getByTestId("access-denied")).toBeVisible({ timeout: 15_000 });
});

test("a user with no roles can still use Profile", async ({ app, screen, browser }) => {
  const user = await createUser(await Api.admin());
  await user.api.signIn(browser);
  await app.open("/profile");
  await expect(screen.getByTestId("totp-state")).toBeVisible({ timeout: 15_000 });
});

test("a detail page is read-only without the write role", async ({ app, screen, browser }) => {
  const admin = await Api.admin();
  const secret = await admin.call<{ id: string }>("POST", "/secrets", {
    name: uniq("e2e-secret"),
    type: "local",
    entries: { token: "value" },
  });
  const developer = await createUser(admin, { roles: ["developer"] });
  const server = await createEchoServer(developer.api);
  const requester = await createUser(admin, { roles: ["requester"] });
  await requester.api.signIn(browser);

  for (const [path, feature] of [
    [`/secrets/${secret.id}`, "secret"],
    [`/mcp-servers/${server.id}`, "mcp-server"],
    [`/users/${developer.id}`, "user"],
  ]) {
    await app.open(path);
    await expect(screen.getByTestId(`${feature}-cancel`)).toHaveText("Back", {
      timeout: 15_000,
    });
    await expect(screen.getByTestId(`${feature}-save`)).toHaveCount(0);
    await expect(screen.getByTestId(`${feature}-delete`)).toHaveCount(0);
  }

  // The writer gets the editable form on the same pages.
  await developer.api.signIn(browser);
  await app.open(`/mcp-servers/${server.id}`);
  await expect(screen.getByTestId("mcp-server-cancel")).toHaveText("Cancel", { timeout: 15_000 });
  await expect(screen.getByTestId("mcp-server-save")).toBeVisible();
  await expect(screen.getByTestId("mcp-server-delete")).toBeVisible();
});
