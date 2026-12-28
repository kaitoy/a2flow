import { test } from "@e2e-dev/web";
import { expect } from "e2e";
import { filterList, row } from "./support/list.ts";
import { loginAsAdmin } from "./support/login.ts";

test("an admin creates, edits, and deletes a tag", async ({ app, screen }) => {
  // Unique per attempt: a CI retry reuses the same database.
  const name = `e2e-tag-${Date.now()}`;
  const description = "Edited by the e2e suite";
  const tag = row(screen, name);

  await loginAsAdmin(app, screen);
  await app.open("/tags");

  await screen.getByTestId("admin-page-header-add").click();
  await screen.getByTestId("tag-name").fill(name);
  await screen.getByTestId("tag-save").click();
  await filterList(screen, "name", name);
  await expect(tag).toBeVisible({ timeout: 15_000 });

  await tag.getByTestId("tag-link").click();
  await screen.getByTestId("tag-description").fill(description);
  await screen.getByTestId("tag-save").click();
  await filterList(screen, "name", name);
  await expect(tag).toContainText(description, { timeout: 15_000 });

  await tag.getByTestId("tag-link").click();
  await screen.getByTestId("tag-delete").click();
  await screen.getByTestId("confirm-dialog-confirm").click();
  await expect(screen.getByTestId("admin-page-header-add")).toBeVisible({ timeout: 15_000 });
  await filterList(screen, "name", name);
  await expect(tag).toHaveCount(0);
});
