import { test } from "@e2e-dev/web";
import type { Screen } from "e2e";
import { describe, expect } from "e2e";
import { Api, uniq } from "./support/api.ts";
import { createGroup, createTag, createUser } from "./support/seed.ts";
import { filterList } from "./support/list.ts";

/**
 * Tags and access-control tags, as website/docs/guides/tags.md describes them:
 * the tag record's rules, who may write a plain or an access-control tag, who
 * sees a record carrying one, the guard rail on attaching one, and renaming and
 * deleting. (Execution and approval tags are checked with the workflow runs.)
 */

/** Returns the list row whose text matches `text`. */
function row(screen: Screen, text: string) {
  return screen.getByTestId("data-table-row").filter({ hasText: text });
}

/** Creates a local secret through `api` and returns its id and name. */
async function createSecret(api: Api): Promise<{ id: string; name: string }> {
  const name = uniq("e2e-secret");
  const secret = await api.call<{ id: string }>("POST", "/secrets", {
    name,
    type: "local",
    entries: { token: "value" },
  });
  return { id: secret.id, name };
}

describe("the tag record", () => {
  test("has a name unique in the tenant and a color from the palette only", async () => {
    const admin = await Api.admin();
    const tag = await createTag(admin);
    expect((await admin.raw("POST", "/tags", { name: tag.name })).status).toBe(409);
    expect(
      (await admin.raw("POST", "/tags", { name: uniq("e2e-tag"), color: "#123456" })).status
    ).toBe(422);
  });

  test("a Developer writes plain tags but only reads access-control ones", async ({
    app,
    screen,
    browser,
  }) => {
    const admin = await Api.admin();
    const developer = await createUser(admin, { roles: ["developer"] });
    const gate = await createTag(admin, { accessControl: true });
    const refused = await developer.api.raw("POST", "/tags", {
      name: uniq("e2e-gate"),
      accessControl: true,
    });
    expect(refused.status).toBe(403);

    await developer.api.signIn(browser);
    const name = uniq("e2e-plain");
    await app.open("/tags/new");
    await screen.getByTestId("tag-name").fill(name);
    await screen.getByTestId("tag-save").click();
    await expect(row(screen, name)).toBeVisible({ timeout: 15_000 });

    await app.open(`/tags/${gate.id}`);
    await expect(screen.getByTestId("tag-name")).toHaveCount(0, { timeout: 15_000 });
    await expect(screen.getByTestId("tag-save")).toHaveCount(0);
    await expect(screen.getByTestId("tag-delete")).toHaveCount(0);
  });
});

describe("an access-control tag", () => {
  test("hides a record from users whose groups do not carry it", async ({
    app,
    screen,
    browser,
  }) => {
    const admin = await Api.admin();
    const gate = await createTag(admin, { accessControl: true });
    const secret = await createSecret(admin);
    await admin.call("PUT", `/secrets/${secret.id}/tags`, { tagIds: [gate.id] });
    const developer = await createUser(admin, { roles: ["developer"] });

    // Absent from the list, and a direct link says it was not found.
    await developer.api.signIn(browser);
    await app.open("/secrets");
    await filterList(screen, "name", secret.name);
    await expect(row(screen, secret.name)).toHaveCount(0);
    await app.open(`/secrets/${secret.id}`);
    await expect(screen.getByTestId("toast").filter({ hasText: /not found/i })).toBeVisible({
      timeout: 15_000,
    });

    // A group carrying the tag lets its members see the record.
    const group = await createGroup(admin, { memberIds: [developer.id] });
    await admin.call("PUT", `/user-groups/${group.id}/tags`, { tagIds: [gate.id] });
    await app.open("/secrets");
    await filterList(screen, "name", secret.name);
    await expect(row(screen, secret.name)).toBeVisible({ timeout: 15_000 });

    // An Admin sees it regardless.
    await admin.signIn(browser);
    await app.open("/secrets");
    await filterList(screen, "name", secret.name);
    await expect(row(screen, secret.name)).toBeVisible({ timeout: 15_000 });
  });

  test("needs every one of a record's access-control tags", async () => {
    const admin = await Api.admin();
    const [first, second] = [
      await createTag(admin, { accessControl: true }),
      await createTag(admin, { accessControl: true }),
    ];
    const secret = await createSecret(admin);
    await admin.call("PUT", `/secrets/${secret.id}/tags`, { tagIds: [first.id, second.id] });
    const developer = await createUser(admin, { roles: ["developer"] });
    const one = await createGroup(admin, { memberIds: [developer.id] });
    await admin.call("PUT", `/user-groups/${one.id}/tags`, { tagIds: [first.id] });
    expect((await developer.api.raw("GET", `/secrets/${secret.id}`)).status).toBe(404);

    // Pooled across groups.
    const other = await createGroup(admin, { memberIds: [developer.id] });
    await admin.call("PUT", `/user-groups/${other.id}/tags`, { tagIds: [second.id] });
    expect((await developer.api.raw("GET", `/secrets/${secret.id}`)).status).toBe(200);
  });

  test("cannot be attached by someone whose groups do not carry it", async () => {
    const admin = await Api.admin();
    const gate = await createTag(admin, { accessControl: true });
    const developer = await createUser(admin, { roles: ["developer"] });
    const secret = await createSecret(developer.api);
    const refused = await developer.api.raw("PUT", `/secrets/${secret.id}/tags`, {
      tagIds: [gate.id],
    });
    expect(refused.status).toBe(403);
  });
});

describe("renaming and deleting a tag", () => {
  test("a rename reaches every record carrying the tag", async ({ app, screen, browser }) => {
    const admin = await Api.admin();
    const tag = await createTag(admin);
    const secret = await createSecret(admin);
    await admin.call("PUT", `/secrets/${secret.id}/tags`, { tagIds: [tag.id] });
    const renamed = uniq("e2e-renamed");
    await admin.call("PATCH", `/tags/${tag.id}`, { name: renamed });

    await admin.signIn(browser);
    await app.open("/secrets");
    await filterList(screen, "name", secret.name);
    await expect(row(screen, secret.name)).toContainText(renamed, { timeout: 15_000 });
  });

  test("deleting removes it from every record, as the confirmation says", async ({
    app,
    screen,
    browser,
  }) => {
    const admin = await Api.admin();
    const tag = await createTag(admin);
    const secret = await createSecret(admin);
    await admin.call("PUT", `/secrets/${secret.id}/tags`, { tagIds: [tag.id] });

    await admin.signIn(browser);
    await app.open(`/tags/${tag.id}`);
    await screen.getByTestId("tag-delete").click();
    await expect(screen.getByTestId("confirm-dialog")).toContainText(/remove|removed/i);
    await screen.getByTestId("confirm-dialog-confirm").click();
    await expect(screen.getByTestId("admin-page-header-add")).toBeVisible({ timeout: 15_000 });

    const after = await admin.call<{ tagIds: string[] }>("GET", `/secrets/${secret.id}`);
    expect(after.tagIds).toEqual([]);
  });
});
