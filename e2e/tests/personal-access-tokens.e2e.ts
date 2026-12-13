import { test } from "@e2e-dev/web";
import { describe, expect } from "e2e";
import { Api, BASE_URL, uniq } from "./support/api.ts";
import { createTenant, createUser } from "./support/seed.ts";

/**
 * Personal Access Tokens and service accounts, as
 * website/docs/guides/personal-access-tokens.md describes them: what a token
 * may do (its scopes on top of its user's roles), who issues tokens (no Admin
 * for another Admin), revoking one, a service account that cannot sign in, and
 * letting members issue their own from Profile.
 */

/** Calls the API with a token instead of a session, the way a program would. */
function withToken(token: string, method: string, path: string, body?: unknown) {
  return fetch(`${BASE_URL}/api/v1${path}`, {
    method,
    headers: {
      "X-A2FLOW-ACCESS-TOKEN": token,
      ...(body === undefined ? {} : { "content-type": "application/json" }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

describe("a service account's token", () => {
  test("reads within its scopes, is refused outside them, and stops once revoked", async () => {
    const admin = await Api.admin();
    const username = uniq("e2e-bot");
    const bot = await admin.call<{ id: string }>("POST", "/users", {
      username,
      firstName: "E2E",
      lastName: "Bot",
      email: `${username}@example.com`,
      serviceAccount: true,
      roles: ["developer"],
    });

    // A service account cannot sign in.
    const signIn = await fetch(`${BASE_URL}/api/v1/auth/login`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ username, password: "any-password-123", tenantName: "default" }),
    });
    expect(signIn.status).toBe(401);

    const pat = await admin.call<{ id: string; token: string }>("POST", "/personal-access-tokens", {
      userId: bot.id,
      name: "ci",
      scopes: { tags: "read" },
      expiresAt: null,
    });
    expect(pat.token).toMatch(/^a2fpat_/);

    expect((await withToken(pat.token, "GET", "/tags")).status).toBe(200);
    // Read only: a write is refused, and so is a resource it was not granted.
    expect((await withToken(pat.token, "POST", "/tags", { name: uniq("t") })).status).toBe(403);
    expect((await withToken(pat.token, "GET", "/workflows")).status).toBe(403);

    await admin.call("DELETE", `/personal-access-tokens/${pat.id}`);
    expect((await withToken(pat.token, "GET", "/tags")).status).toBe(401);
  });

  test("never does more than its user's roles allow", async () => {
    const admin = await Api.admin();
    const user = await createUser(admin, { roles: [] });
    const pat = await admin.call<{ token: string }>("POST", "/personal-access-tokens", {
      userId: user.id,
      name: "ci",
      scopes: { tags: "write" },
      expiresAt: null,
    });
    // In scope, but creating a tag needs the Developer or Admin role.
    expect((await withToken(pat.token, "POST", "/tags", { name: uniq("t") })).status).toBe(403);
  });
});

describe("who issues tokens", () => {
  test("an Admin cannot issue a token to another Admin; a Super Admin can", async () => {
    const admin = await Api.admin();
    const other = await createUser(admin, { roles: ["admin"] });
    const body = { userId: other.id, name: "ci", scopes: { tags: "read" }, expiresAt: null };
    expect((await admin.raw("POST", "/personal-access-tokens", body)).status).toBe(403);

    const tenant = await createTenant();
    const root = (await Api.root()).inTenant(tenant.id);
    const pat = await root.call<{ token: string }>("POST", "/personal-access-tokens", {
      ...body,
      userId: tenant.admin.id,
    });
    expect(pat.token).toMatch(/^a2fpat_/);
  });
});

describe("members issuing their own", () => {
  test("is offered on Profile only while the tenant allows it", async ({ app, screen, browser }) => {
    const tenant = await createTenant();
    const user = await createUser(tenant.admin.api, { tenant: tenant.name });

    await user.api.signIn(browser);
    await app.open("/profile");
    // The page has loaded the tenant's setting once the cards beside it are up.
    await expect(screen.getByTestId("totp-state")).toBeVisible({ timeout: 15_000 });
    await expect(screen.getByTestId("pat-issue")).toHaveCount(0);

    await tenant.admin.api.call("PATCH", "/admin-settings", { allowUserPats: true });
    await app.open("/profile");
    await screen.getByTestId("pat-issue").click();
    await screen.getByTestId("pat-name").fill("my script");
    await screen.getByTestId("pat-no-expiry").check();
    await screen.getByTestId("pat-scope-tags-read").click();
    await screen.getByTestId("pat-issue-submit").click();
    await expect(screen.getByTestId("pat-issued-token")).toHaveText(/^a2fpat_/, {
      timeout: 15_000,
    });
  });
});
