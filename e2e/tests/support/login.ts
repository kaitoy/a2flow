import type { App, Screen } from "e2e";
import { expect } from "e2e";
import { ADMIN_PASSWORD } from "./api.ts";

/**
 * Signs in through the sign-in screen and waits until the form is gone, so the
 * session cookie is set before the test opens a page.
 *
 * @param username - The account's username.
 * @param password - Its password.
 * @param tenant - The tenant's name; leave it empty for a platform account such as `root`.
 */
export async function login(
  app: App,
  screen: Screen,
  username: string,
  password: string,
  tenant = ""
): Promise<void> {
  await app.open("/login");
  await screen.getByTestId("login-username").fill(username);
  await screen.getByTestId("login-tenant").fill(tenant);
  await screen.getByTestId("login-password").fill(password);
  await screen.getByTestId("login-submit").click();
  await expect(screen.getByTestId("login-submit")).toBeHidden({ timeout: 15_000 });
}

/** Signs in through the sign-in screen as `admin` in the seeded Default tenant. */
export function loginAsAdmin(app: App, screen: Screen): Promise<void> {
  return login(app, screen, "admin", ADMIN_PASSWORD, "default");
}
