import { test } from "@e2e-dev/web";
import type { App, Screen } from "e2e";
import { describe, expect } from "e2e";
import { ja } from "../../frontend/src/i18n/messages/ja.ts";
import { Api, ApiError, BASE_URL, USER_PASSWORD, uniq } from "./support/api.ts";
import { login } from "./support/login.ts";
import { linkIn, waitForMail } from "./support/mail.ts";
import { createTenant, createUser } from "./support/seed.ts";
import { totp } from "./support/totp.ts";
import { filterList } from "./support/list.ts";

/**
 * Signing in and a user's own account, as the manual describes them:
 * - website/docs/guides/users-and-groups.md — "Failed sign-ins",
 *   "Two-factor authentication", and "Your own account" (language, password,
 *   a password set by an admin).
 * - website/docs/getting-started/sign-up.md — the sign-up form, its rules,
 *   the confirmation link and the tenant it creates.
 * - website/docs/guides/system-settings.md — "The privacy policy" and
 *   "Sign-up CAPTCHA".
 */

/** Submits the sign-in form without waiting for it to succeed. */
async function submitLogin(
  screen: Screen,
  username: string,
  password: string,
  tenant: string
): Promise<void> {
  await screen.getByTestId("login-username").fill(username);
  await screen.getByTestId("login-tenant").fill(tenant);
  await screen.getByTestId("login-password").fill(password);
  await screen.getByTestId("login-submit").click();
}

/** Fills the three password fields and submits them. */
async function changePassword(screen: Screen, current: string, next: string): Promise<void> {
  await screen.getByTestId("password-current").fill(current);
  await screen.getByTestId("password-next").fill(next);
  await screen.getByTestId("password-confirm").fill(next);
  await screen.getByTestId("password-submit").click();
}

/** Returns the toast whose text matches `text`. */
function toast(screen: Screen, text: RegExp) {
  return screen.getByTestId("toast").filter({ hasText: text });
}

/** Enters the current authenticator code for the key the sign-in screen shows. */
async function enterTotp(screen: Screen): Promise<void> {
  await expect(screen.getByTestId("login-totp-qr")).toBeVisible({ timeout: 15_000 });
  const secret = (await screen.getByTestId("login-totp-secret").textContent()) ?? "";
  await screen.getByTestId("login-totp-code").fill(totp(secret));
  await screen.getByTestId("login-totp-submit").click();
  await expect(screen.getByTestId("user-menu-button")).toBeVisible({ timeout: 15_000 });
}

/** Signs out by clearing the browser's state, then opens the sign-in screen. */
async function signOut(app: App): Promise<void> {
  await app.clearState();
  await app.open("/login");
}

describe("a password set by an admin", () => {
  test("must be changed before anything else", async ({ app, screen, browser }) => {
    const username = uniq("e2e-forced");
    await (await Api.admin()).call("POST", "/users", {
      username,
      firstName: "E2E",
      lastName: "Forced",
      email: `${username}@example.com`,
      password: "set-by-the-admin-123",
    });

    await login(app, screen, username, "set-by-the-admin-123", "default");
    await expect(browser).toHaveURL(/\/change-password/, { timeout: 15_000 });
    // No other screen opens until the password is changed.
    await app.open("/profile");
    await expect(browser).toHaveURL(/\/change-password/, { timeout: 15_000 });

    await changePassword(screen, "set-by-the-admin-123", USER_PASSWORD);
    await expect(screen.getByTestId("user-menu-button")).toBeVisible({ timeout: 15_000 });
    await app.open("/profile");
    await expect(browser).toHaveURL(/\/profile/);
  });

  test("is not asked of the seeded admin", async ({ app, screen, browser }) => {
    await login(app, screen, "admin", "e2e-admin-pass-123", "default");
    await expect(screen.getByTestId("user-menu-button")).toBeVisible({ timeout: 15_000 });
    await expect(browser).not.toHaveURL(/\/change-password/);
  });
});

test("the Password card checks the current and the new password", async ({
  app,
  screen,
  browser,
}) => {
  const user = await createUser(await Api.admin());
  await user.api.signIn(browser);
  await app.open("/profile");

  await changePassword(screen, "not-the-password-123", "a-brand-new-pass-123");
  await expect(toast(screen, /current password is incorrect/i)).toBeVisible({ timeout: 15_000 });

  await changePassword(screen, USER_PASSWORD, USER_PASSWORD);
  await expect(toast(screen, /must differ/i)).toBeVisible({ timeout: 15_000 });

  // 12 to 72 characters: the form stops a shorter one, and so does the server.
  const short = await user.api.raw("POST", "/auth/password", {
    currentPassword: USER_PASSWORD,
    newPassword: "short-pass1",
  });
  expect(short.status).toBe(422);

  await changePassword(screen, USER_PASSWORD, "a-brand-new-pass-123");
  await expect(toast(screen, /password was changed/i)).toBeVisible({ timeout: 15_000 });
  await Api.login(user.username, "a-brand-new-pass-123", "default");
});

describe("failed sign-ins", () => {
  test("lock the account after the tenant's limit, correct password included", async ({
    app,
    screen,
    browser,
  }) => {
    const tenant = await createTenant();
    await tenant.admin.api.signIn(browser);
    await app.open("/admin-settings");

    // The defaults: 5 failures within 15 minutes.
    await expect(screen.getByTestId("login-max-failures")).toHaveValue("5", { timeout: 15_000 });
    await expect(screen.getByTestId("login-lockout-minutes")).toHaveValue("15");

    // 1 to 100 failures.
    await screen.getByTestId("login-max-failures").fill("101");
    await screen.getByTestId("admin-settings-save").click();
    await expect(screen.getByTestId("form-field-error-loginMaxFailures")).toBeVisible();

    await screen.getByTestId("login-max-failures").fill("3");
    await screen.getByTestId("admin-settings-save").click();
    await expect(toast(screen, /admin settings updated/i)).toBeVisible({ timeout: 15_000 });

    const user = await createUser(tenant.admin.api, { tenant: tenant.name });
    await signOut(app);
    await submitLogin(screen, user.username, "wrong-password-123", tenant.name);
    await expect(toast(screen, /invalid/i)).toBeVisible({ timeout: 15_000 });
    // Two more failures, sent the way the sign-in screen sends them.
    for (let i = 0; i < 2; i++) {
      await Api.login(user.username, "wrong-password-123", tenant.name).catch(() => {});
    }
    await submitLogin(screen, user.username, USER_PASSWORD, tenant.name);
    await expect(toast(screen, /try again in \d+ minutes?/i)).toBeVisible({ timeout: 15_000 });
    await expect(screen.getByTestId("login-submit")).toBeVisible();
  });

  test("lock a username that does not exist the same way", async () => {
    const username = uniq("e2e-nobody");
    for (let i = 0; i < 5; i++) {
      const failure = await Api.login(username, "wrong-password-123", "default").catch((e) => e);
      expect((failure as ApiError).status).toBe(401);
    }
    const locked = await Api.login(username, "wrong-password-123", "default").catch((e) => e);
    expect((locked as ApiError).code).toBe("TOO_MANY_LOGIN_ATTEMPTS");
  });
});

describe("two-factor authentication", () => {
  test("is turned on from Profile, registered at the next sign-in, and turned off", async ({
    app,
    screen,
    browser,
  }) => {
    const user = await createUser(await Api.admin());
    await user.api.signIn(browser);
    await app.open("/profile");
    await expect(screen.getByTestId("totp-state")).toHaveText(/^Off/, { timeout: 15_000 });

    await screen.getByTestId("totp-password").fill(USER_PASSWORD);
    await screen.getByTestId("totp-toggle").click();
    await expect(screen.getByTestId("totp-state")).toContainText(/next time you sign in/i, {
      timeout: 15_000,
    });

    await signOut(app);
    await submitLogin(screen, user.username, USER_PASSWORD, "default");
    await enterTotp(screen);

    await app.open("/profile");
    await expect(screen.getByTestId("totp-state")).toHaveText(/^On/, { timeout: 15_000 });
    await screen.getByTestId("totp-password").fill(USER_PASSWORD);
    await screen.getByTestId("totp-toggle").click();
    await expect(screen.getByTestId("totp-state")).toHaveText(/^Off/, { timeout: 15_000 });
  });

  test("skips the code on a device the user chose to remember", async ({
    app,
    screen,
    browser,
  }) => {
    const user = await createUser(await Api.admin());
    await user.api.call("PUT", "/auth/totp", { enabled: true, password: USER_PASSWORD });

    await app.open("/login");
    await submitLogin(screen, user.username, USER_PASSWORD, "default");
    await expect(screen.getByTestId("login-totp-remember")).toBeVisible({ timeout: 15_000 });
    await screen.getByTestId("login-totp-remember").check();
    await enterTotp(screen);

    // Signing out from the menu, unlike `signOut`, keeps the browser's other cookies.
    await screen.getByTestId("user-menu-button").click();
    await screen.getByRole("menuitem", { name: /log out/i }).click();
    await expect(browser).toHaveURL(/\/signed-out/, { timeout: 15_000 });

    await app.open("/login");
    await submitLogin(screen, user.username, USER_PASSWORD, "default");
    await expect(screen.getByTestId("user-menu-button")).toBeVisible({ timeout: 15_000 });
  });

  test("required by the tenant has every password sign-in register a code", async ({
    app,
    screen,
    browser,
  }) => {
    const tenant = await createTenant();
    const user = await createUser(tenant.admin.api, { tenant: tenant.name });
    await tenant.admin.api.signIn(browser);
    await app.open("/admin-settings");
    await screen.getByTestId("require-totp").check();
    await screen.getByTestId("admin-settings-save").click();
    await expect(toast(screen, /admin settings updated/i)).toBeVisible({ timeout: 15_000 });

    await signOut(app);
    await submitLogin(screen, user.username, USER_PASSWORD, tenant.name);
    await enterTotp(screen);

    // Profile says the tenant requires it and offers no way to turn it off.
    await app.open("/profile");
    await expect(screen.getByTestId("totp-state")).toHaveText(/^On/, { timeout: 15_000 });
    await expect(screen.getByTestId("totp-toggle")).toHaveCount(0);
  });
});

describe("the language preference", () => {
  test("switches the screen at once and follows the user", async ({ app, screen, browser }) => {
    const user = await createUser(await Api.admin());
    await user.api.signIn(browser);
    await app.open("/profile");
    await screen.getByTestId("profile-language").click();
    await screen.getByTestId("profile-language-option-ja").click();
    await expect(screen.getByTestId("totp-state")).toHaveText(ja["profile.totp.state.off"], {
      timeout: 15_000,
    });

    // It is stored on the account, so a new session gets it too.
    const me = await (await Api.login(user.username, USER_PASSWORD, "default")).call<{
      user: { language: string | null };
    }>("GET", "/auth/me");
    expect(me.user.language).toBe("ja");
  });

  test("is disabled while acting as another user", async ({ app, screen, browser }) => {
    const user = await createUser(await Api.admin(), { roles: ["requester"] });
    await (await Api.admin()).signIn(browser);
    await app.open("/users");
    await filterList(screen, "username", user.username);
    await screen
      .getByTestId("data-table-row")
      .filter({ hasText: user.username })
      .getByTestId("user-impersonate")
      .click();
    await screen.getByTestId("confirm-dialog-confirm").click();
    await expect(screen.getByTestId("impersonation-indicator")).toBeVisible({ timeout: 15_000 });

    await app.open("/profile");
    await expect(screen.getByTestId("profile-language")).toBeDisabled({ timeout: 15_000 });
    await expect(screen.getByTestId("password-submit")).toBeDisabled();
  });
});

describe("signing up", () => {
  test("creates a tenant named after the username, with the visitor as its Admin", async ({
    app,
    screen,
    browser,
  }) => {
    const suffix = uniq("x").slice(2);
    const username = `E2E.Signup-${suffix}`;
    const email = `signup-${suffix}@example.com`;

    await app.open("/login");
    await screen.getByTestId("login-signup").click();
    await screen.getByTestId("signup-email").fill(email);
    await screen.getByTestId("signup-username").fill(username);
    await screen.getByTestId("signup-firstName").fill("E2E");
    await screen.getByTestId("signup-lastName").fill("Signup");
    await screen.getByTestId("signup-password").fill(USER_PASSWORD);
    await screen.getByTestId("signup-submit").click();
    await expect(screen.getByTestId("signup-sent")).toBeVisible({ timeout: 15_000 });

    const link = linkIn(await waitForMail(email), `${BASE_URL}/signup/verify#`);
    const path = link.slice(BASE_URL.length);

    await app.clearState();
    await app.open(path);
    await screen.getByTestId("signup-complete").click();
    await expect(screen.getByTestId("signup-tenant-name")).toHaveText(
      new RegExp(`^e2e-signup-${suffix.toLowerCase()}-[a-z0-9]{6}$`),
      { timeout: 15_000 }
    );
    await screen.getByTestId("signup-continue").click();
    // Signed in as the new tenant's Admin.
    await expect(screen.getByTestId("admin-nav-admin-settings")).toBeVisible({ timeout: 15_000 });

    // The link works once.
    await app.clearState();
    await app.open(path);
    await screen.getByTestId("signup-complete").click();
    await expect(toast(screen, /invalid or has expired/i)).toBeVisible({ timeout: 15_000 });
  });

  test("says when the link is incomplete", async ({ app, screen }) => {
    await app.open("/signup/verify");
    await expect(screen.getByTestId("signup-no-token")).toBeVisible({ timeout: 15_000 });
  });

  test("refuses a username or password outside the rules", async () => {
    const attempt = async (username: string, password: string) => {
      const response = await fetch(`${BASE_URL}/api/v1/auth/signup`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          email: `${uniq("signup")}@example.com`,
          username,
          firstName: "E2E",
          lastName: "Signup",
          password,
        }),
      });
      return response.status;
    };
    expect(await attempt("ab", USER_PASSWORD)).toBe(422);
    expect(await attempt("x".repeat(65), USER_PASSWORD)).toBe(422);
    expect(await attempt("someone@example.com", USER_PASSWORD)).toBe(422);
    expect(await attempt(uniq("ok"), "short-pass1")).toBe(422);
    expect(await attempt(uniq("ok"), "x".repeat(73))).toBe(422);
  });
});

test("a privacy policy URL adds a link to the sign-in and sign-up pages", async ({
  app,
  screen,
}) => {
  const root = await Api.root();
  const url = "https://example.com/privacy";
  await root.call("PATCH", "/system-settings", { privacyPolicyUrl: url });
  try {
    for (const path of ["/login", "/signup"]) {
      await app.open(path);
      const link = screen.getByTestId("auth-privacy-policy");
      await expect(link).toHaveAttribute("href", url, { timeout: 15_000 });
      await expect(link).toHaveAttribute("target", "_blank");
    }
    // Only an http(s) address is accepted.
    const refused = await root.raw("PATCH", "/system-settings", {
      privacyPolicyUrl: "ftp://example.com/privacy",
    });
    expect(refused.status).toBe(422);
  } finally {
    await root.call("PATCH", "/system-settings", { privacyPolicyUrl: null });
  }
});

test("sign-up CAPTCHA can be configured, blocks sign-up without a token, and clears", async ({
  app,
  screen,
  browser,
}) => {
  const root = await Api.root();
  await root.signIn(browser);
  try {
    await app.open("/system-settings");
    await screen.getByTestId("system-settings-captcha-provider").click();
    await screen.getByTestId("system-settings-captcha-provider-option-turnstile").click();
    await screen.getByTestId("system-settings-captcha-site-key").fill("e2e-turnstile-site-key");
    await screen.getByTestId("system-settings-captcha-secret-key").fill("e2e-turnstile-secret-key");
    await screen.getByTestId("system-settings-save").click();
    await expect(toast(screen, /system settings updated/i)).toBeVisible({ timeout: 15_000 });

    // Reload and confirm the site key persists while the secret key stays write-only.
    await app.open("/system-settings");
    await expect(screen.getByTestId("system-settings-captcha-site-key")).toHaveValue(
      "e2e-turnstile-site-key",
      { timeout: 15_000 }
    );
    // The runner refuses to read anything from a password field, so the API shows that the
    // key is stored but not returned; the page's own tests cover how the field shows it.
    const saved = await root.call<Record<string, unknown>>("GET", "/system-settings");
    expect(saved.captchaSecretKeySet).toBe(true);
    expect(JSON.stringify(saved)).not.toContain("e2e-turnstile-secret-key");

    // Calling sign-up without a CAPTCHA token is refused while CAPTCHA is enabled.
    const blocked = await fetch(`${BASE_URL}/api/v1/auth/signup`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        email: `${uniq("captcha")}@example.com`,
        username: uniq("e2e-cap"),
        firstName: "E2E",
        lastName: "Captcha",
        password: USER_PASSWORD,
      }),
    });
    expect(blocked.status).toBe(422);
    const payload = (await blocked.json()) as { error?: { code?: string } };
    expect(payload.error?.code).toBe("CAPTCHA_FAILED");

    await screen.getByTestId("system-settings-captcha-clear").click();
    await screen.getByTestId("confirm-dialog-confirm").click();
    await expect(toast(screen, /captcha settings cleared/i)).toBeVisible({ timeout: 15_000 });
    await expect(screen.getByTestId("system-settings-captcha-provider")).toHaveText("None");
    await expect(screen.getByTestId("system-settings-captcha-site-key")).toHaveCount(0);
  } finally {
    await root.call("PATCH", "/system-settings", {
      captchaProvider: "none",
      captchaSiteKey: null,
      captchaSecretKey: null,
      captchaProjectId: null,
      captchaRecaptchaMode: "checkbox",
      captchaMinScore: 0.5,
    });
  }
});
