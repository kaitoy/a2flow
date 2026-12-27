import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { describe, expect, it, vi } from "vitest";
import { store } from "@/store";
import { SUPER_ADMIN } from "@/test/auth-state";
import { envelope, envelopeErr } from "@/test/msw/envelope";
import { server } from "@/test/msw/server";
import { render, screen, waitFor, within } from "@/test/test-utils";
import SystemSettingsPage from "./page";

const BASE = "http://localhost:8000";

const CONFIGURED = {
  id: "00000000-0000-0000-0000-000000000001",
  smtpEnabled: true,
  smtpHost: "smtp.example.com",
  smtpPort: 2525,
  smtpSecurity: "starttls",
  smtpUsername: "mailer",
  smtpFromEmail: "a2flow@example.com",
  smtpFromName: "A2Flow",
  smtpPasswordSet: true,
  vaultAddr: "https://vault.example.com:8200",
  captchaProvider: "none",
  captchaSiteKey: null,
  captchaSecretKeySet: false,
  captchaProjectId: null,
  captchaRecaptchaMode: "checkbox",
  captchaMinScore: 0.5,
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

function renderPage() {
  return render(<SystemSettingsPage />, { preloadedState: SUPER_ADMIN });
}

/** Serve the fully configured record instead of the handler's blank default. */
function serveConfigured() {
  server.use(http.get(`${BASE}/api/v1/system-settings`, () => envelope(CONFIGURED)));
}

describe("SystemSettingsPage", () => {
  it("titles the page", async () => {
    renderPage();
    expect(await screen.findByRole("heading", { name: "System Settings" })).toBeInTheDocument();
  });

  it("prefills the form from the saved settings", async () => {
    serveConfigured();
    renderPage();
    await waitFor(() => expect(screen.getByDisplayValue("smtp.example.com")).toBeInTheDocument());
    expect(screen.getByDisplayValue("2525")).toBeInTheDocument();
    expect(screen.getByDisplayValue("mailer")).toBeInTheDocument();
    expect(screen.getByDisplayValue("a2flow@example.com")).toBeInTheDocument();
    expect(screen.queryByLabelText(/application base url/i)).toBeNull();
  });

  it("leaves the password field blank and marks it as already saved", async () => {
    serveConfigured();
    renderPage();
    const field = await screen.findByLabelText(/smtp password/i);
    expect(field).toHaveValue("");
    expect(field).toHaveAttribute("placeholder", expect.stringContaining("Saved"));
  });

  it("omits the password from the body when it is left blank", async () => {
    serveConfigured();
    let body: Record<string, unknown> | undefined;
    server.use(
      http.patch(`${BASE}/api/v1/system-settings`, async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return envelope(CONFIGURED);
      })
    );

    renderPage();
    await waitFor(() => screen.getByDisplayValue("smtp.example.com"));
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(body).toBeDefined());
    expect(body).not.toHaveProperty("smtpPassword");
    expect(body).toMatchObject({
      smtpEnabled: true,
      smtpHost: "smtp.example.com",
      smtpPort: 2525,
      smtpSecurity: "starttls",
      smtpFromEmail: "a2flow@example.com",
    });
  });

  it("sends the global Vault address and no credential", async () => {
    server.use(
      http.get(`${BASE}/api/v1/system-settings`, () =>
        envelope({ ...CONFIGURED, vaultAddr: "https://vault.internal:8200" })
      )
    );
    let body: Record<string, unknown> | undefined;
    server.use(
      http.patch(`${BASE}/api/v1/system-settings`, async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return envelope(CONFIGURED);
      })
    );

    renderPage();
    expect(await screen.findByLabelText("Global Vault Address")).toHaveValue(
      "https://vault.internal:8200"
    );
    expect(screen.queryByLabelText("Vault Token")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(body).toBeDefined());
    expect(body).toMatchObject({ vaultAddr: "https://vault.internal:8200" });
    expect(Object.keys(body ?? {}).filter((key) => key.startsWith("vault"))).toEqual(["vaultAddr"]);
  });

  it("sends the privacy policy URL, and null once it is cleared", async () => {
    server.use(
      http.get(`${BASE}/api/v1/system-settings`, () =>
        envelope({ ...CONFIGURED, privacyPolicyUrl: "https://example.com/privacy" })
      )
    );
    let body: Record<string, unknown> | undefined;
    server.use(
      http.patch(`${BASE}/api/v1/system-settings`, async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return envelope(CONFIGURED);
      })
    );

    renderPage();
    const input = await screen.findByLabelText("Privacy Policy URL");
    expect(input).toHaveValue("https://example.com/privacy");
    await userEvent.clear(input);
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(body).toBeDefined());
    expect(body).toMatchObject({ privacyPolicyUrl: null });
  });

  it("rejects a privacy policy URL that is not http(s)", async () => {
    serveConfigured();
    renderPage();
    const input = await screen.findByLabelText("Privacy Policy URL");
    await userEvent.type(input, "javascript:alert(1)");
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));
    expect(await screen.findByText(/must match pattern/i)).toBeInTheDocument();
  });

  it("starts the document conversions per tenant at 2 and sends a new number", async () => {
    serveConfigured();
    let body: Record<string, unknown> | undefined;
    server.use(
      http.patch(`${BASE}/api/v1/system-settings`, async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return envelope(CONFIGURED);
      })
    );

    renderPage();
    const input = await screen.findByLabelText("Document Conversions per Tenant");
    expect(input).toHaveValue("2");
    await userEvent.clear(input);
    await userEvent.type(input, "4");
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(body).toBeDefined());
    expect(body).toMatchObject({ knowledgeConversionsPerTenant: 4 });
  });

  it("rejects document conversions per tenant below 1", async () => {
    serveConfigured();
    renderPage();
    const input = await screen.findByLabelText("Document Conversions per Tenant");
    await userEvent.clear(input);
    await userEvent.type(input, "0");
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));
    expect(
      await screen.findByText(
        "Document conversions per tenant must be a whole number of at least 1"
      )
    ).toBeInTheDocument();
  });

  it("sends the password when one is typed", async () => {
    serveConfigured();
    let body: Record<string, unknown> | undefined;
    server.use(
      http.patch(`${BASE}/api/v1/system-settings`, async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return envelope(CONFIGURED);
      })
    );

    renderPage();
    await waitFor(() => screen.getByDisplayValue("smtp.example.com"));
    await userEvent.type(screen.getByLabelText(/smtp password/i), "hunter2hunter2");
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(body).toBeDefined());
    expect(body?.smtpPassword).toBe("hunter2hunter2");
  });

  it("sends cleared text fields as null so clearing one actually clears it", async () => {
    serveConfigured();
    let body: Record<string, unknown> | undefined;
    server.use(
      http.patch(`${BASE}/api/v1/system-settings`, async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return envelope(CONFIGURED);
      })
    );

    renderPage();
    await waitFor(() => screen.getByDisplayValue("A2Flow"));
    await userEvent.clear(screen.getByLabelText(/from name/i));
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(body).toBeDefined());
    expect(body?.smtpFromName).toBeNull();
  });

  it("blocks the save when delivery is enabled without a host", async () => {
    const patchSpy = vi.fn(() => envelope(CONFIGURED));
    server.use(http.patch(`${BASE}/api/v1/system-settings`, patchSpy));

    renderPage();
    await waitFor(() => screen.getByLabelText(/smtp host/i));
    await userEvent.click(screen.getByLabelText(/send notifications by email/i));
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    expect(await screen.findByText(/host is required/i)).toBeInTheDocument();
    expect(patchSpy).not.toHaveBeenCalled();
  });

  it("blocks the save on an out-of-range port", async () => {
    const patchSpy = vi.fn(() => envelope(CONFIGURED));
    server.use(http.patch(`${BASE}/api/v1/system-settings`, patchSpy));

    renderPage();
    const port = await screen.findByLabelText(/smtp port/i);
    await userEvent.clear(port);
    await userEvent.type(port, "70000");
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    expect(await screen.findByText(/between 1 and 65535/i)).toBeInTheDocument();
    expect(patchSpy).not.toHaveBeenCalled();
  });

  it("shows a success toast after saving", async () => {
    serveConfigured();
    // The page's own toasts go through the react-redux context, so they land in
    // the render's store -- unlike api.ts's failure toasts, which dispatch to
    // the global singleton.
    const { store: pageStore } = renderPage();
    await waitFor(() => screen.getByDisplayValue("smtp.example.com"));
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() =>
      expect(pageStore.getState().toast.items.at(-1)?.message).toBe("System settings updated")
    );
  });

  it("sends a test email through the dedicated endpoint", async () => {
    serveConfigured();
    const testSpy = vi.fn(() => envelope(null));
    server.use(http.post(`${BASE}/api/v1/system-settings/smtp/test`, testSpy));

    const { store: pageStore } = renderPage();
    await waitFor(() => screen.getByDisplayValue("smtp.example.com"));
    await userEvent.click(screen.getByRole("button", { name: /send test email/i }));

    await waitFor(() => expect(testSpy).toHaveBeenCalled());
    await waitFor(() =>
      expect(pageStore.getState().toast.items.at(-1)?.message).toBe("Test email sent")
    );
  });

  it("does not claim success when the relay rejects the test message", async () => {
    serveConfigured();
    server.use(
      http.post(`${BASE}/api/v1/system-settings/smtp/test`, () =>
        envelopeErr("EMAIL_SEND_FAILED", "Failed to send", 502)
      )
    );

    renderPage();
    await waitFor(() => screen.getByDisplayValue("smtp.example.com"));
    await userEvent.click(screen.getByRole("button", { name: /send test email/i }));

    await waitFor(() => expect(store.getState().toast.items.at(-1)?.variant).toBe("error"));
    expect(store.getState().toast.items.at(-1)?.message).not.toBe("Test email sent");
  });

  it("explains itself instead of rendering an empty form when the fetch fails", async () => {
    server.use(
      http.get(`${BASE}/api/v1/system-settings`, () =>
        envelopeErr("FORBIDDEN", "Requires one of the roles: super_admin", 403)
      )
    );

    renderPage();
    expect(await screen.findByText(/could not be loaded/i)).toBeInTheDocument();
    expect(screen.queryByLabelText(/smtp host/i)).not.toBeInTheDocument();
  });

  it("opens a confirmation dialog before clearing SMTP settings", async () => {
    serveConfigured();
    const patchSpy = vi.fn(() => envelope(CONFIGURED));
    server.use(http.patch(`${BASE}/api/v1/system-settings`, patchSpy));

    renderPage();
    await waitFor(() => screen.getByDisplayValue("smtp.example.com"));
    await userEvent.click(screen.getByRole("button", { name: /clear smtp settings/i }));

    expect(await screen.findByRole("dialog", { name: /clear smtp settings/i })).toBeInTheDocument();
    expect(patchSpy).not.toHaveBeenCalled();
  });

  it("does not submit when the clear confirmation is cancelled", async () => {
    serveConfigured();
    const patchSpy = vi.fn(() => envelope(CONFIGURED));
    server.use(http.patch(`${BASE}/api/v1/system-settings`, patchSpy));

    renderPage();
    await waitFor(() => screen.getByDisplayValue("smtp.example.com"));
    await userEvent.click(screen.getByRole("button", { name: /clear smtp settings/i }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: /cancel/i }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(patchSpy).not.toHaveBeenCalled();
  });

  it("clears every SMTP field and disables delivery on confirm, leaving the Vault address alone", async () => {
    serveConfigured();
    let body: Record<string, unknown> | undefined;
    server.use(
      http.patch(`${BASE}/api/v1/system-settings`, async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return envelope({
          ...CONFIGURED,
          smtpEnabled: false,
          smtpHost: null,
          smtpPort: 587,
          smtpSecurity: "starttls",
          smtpUsername: null,
          smtpFromEmail: null,
          smtpFromName: null,
          smtpPasswordSet: false,
        });
      })
    );

    const { store: pageStore } = renderPage();
    await waitFor(() => screen.getByDisplayValue("smtp.example.com"));
    await userEvent.click(screen.getByRole("button", { name: /clear smtp settings/i }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: /^clear$/i }));

    await waitFor(() => expect(body).toBeDefined());
    expect(body).toEqual({
      smtpEnabled: false,
      smtpHost: null,
      smtpPort: 587,
      smtpSecurity: "starttls",
      smtpUsername: null,
      smtpPassword: null,
      smtpFromEmail: null,
      smtpFromName: null,
    });

    await waitFor(() => expect(screen.queryByDisplayValue("smtp.example.com")).toBeNull());
    expect(screen.getByDisplayValue("https://vault.example.com:8200")).toBeInTheDocument();
    const passwordField = screen.getByLabelText(/smtp password/i);
    expect(passwordField).not.toHaveAttribute("placeholder", expect.stringContaining("Saved"));
    await waitFor(() =>
      expect(pageStore.getState().toast.items.at(-1)?.message).toBe("SMTP settings cleared")
    );
  });
});

describe("SystemSettingsPage LLM", () => {
  const WITH_LLM = {
    ...CONFIGURED,
    llmModel: "litellm:openai/gpt-6.2-sol",
    llmApiKeySet: true,
  };

  /** Serve `settings` and capture the PATCH body the page sends. */
  function capturePatch(settings: object) {
    const captured: { body: Record<string, unknown> | null } = { body: null };
    server.use(
      http.get(`${BASE}/api/v1/system-settings`, () => envelope(settings)),
      http.patch(`${BASE}/api/v1/system-settings`, async ({ request }) => {
        captured.body = (await request.json()) as Record<string, unknown>;
        return envelope(settings);
      })
    );
    return captured;
  }

  it("prefills the model and marks a saved key without showing it", async () => {
    capturePatch(WITH_LLM);
    renderPage();
    expect(await screen.findByLabelText("Model")).toHaveValue("litellm:openai/gpt-6.2-sol");
    const key = screen.getByLabelText("API key");
    expect(key).toHaveValue("");
    expect(key).toHaveAttribute("placeholder", expect.stringContaining("Saved"));
  });

  it("keeps a saved key by leaving the field blank", async () => {
    const captured = capturePatch(WITH_LLM);
    renderPage();
    await screen.findByDisplayValue("litellm:openai/gpt-6.2-sol");
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(captured.body).not.toBeNull());
    expect(captured.body).toMatchObject({ llmModel: "litellm:openai/gpt-6.2-sol" });
    expect(captured.body).not.toHaveProperty("llmApiKey");
  });

  it("sends a newly typed key", async () => {
    const captured = capturePatch(WITH_LLM);
    renderPage();
    await userEvent.type(await screen.findByLabelText("API key"), "sk-new");
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(captured.body).toMatchObject({ llmApiKey: "sk-new" }));
  });

  it("clears the model when the field is emptied", async () => {
    const captured = capturePatch(WITH_LLM);
    renderPage();
    await userEvent.clear(await screen.findByLabelText("Model"));
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(captured.body).toMatchObject({ llmModel: null }));
  });

  it("rejects a model name over 200 characters without saving", async () => {
    const captured = capturePatch(WITH_LLM);
    renderPage();
    const model = await screen.findByLabelText("Model");
    await userEvent.clear(model);
    await userEvent.click(model);
    await userEvent.paste("m".repeat(201));
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    expect(await screen.findByText("Use 200 characters or fewer.")).toBeInTheDocument();
    expect(captured.body).toBeNull();
  });
});

describe("SystemSettingsPage default tenant LLM mode", () => {
  /** Serve `settings` and capture the PATCH body the page sends. */
  function capturePatch(settings: object) {
    const captured: { body: Record<string, unknown> | null } = { body: null };
    server.use(
      http.get(`${BASE}/api/v1/system-settings`, () => envelope(settings)),
      http.patch(`${BASE}/api/v1/system-settings`, async ({ request }) => {
        captured.body = (await request.json()) as Record<string, unknown>;
        return envelope(settings);
      })
    );
    return captured;
  }

  it("selects the saved mode", async () => {
    capturePatch({ ...CONFIGURED, defaultTenantLlmMode: "tenant_admin" });
    renderPage();
    const group = await screen.findByRole("tablist", { name: "Who sets the LLM for new tenants" });
    expect(within(group).getByRole("tab", { name: "Set by the tenant's Admin" })).toHaveAttribute(
      "aria-selected",
      "true"
    );
  });

  it("starts on the system default when none is saved", async () => {
    capturePatch(CONFIGURED);
    renderPage();
    const group = await screen.findByRole("tablist", { name: "Who sets the LLM for new tenants" });
    expect(within(group).getByRole("tab", { name: "System default" })).toHaveAttribute(
      "aria-selected",
      "true"
    );
  });

  it("sends the mode that is picked", async () => {
    const captured = capturePatch({ ...CONFIGURED, defaultTenantLlmMode: "system_default" });
    renderPage();
    const group = await screen.findByRole("tablist", { name: "Who sets the LLM for new tenants" });
    await userEvent.click(within(group).getByRole("tab", { name: "Set by a Super Admin" }));
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() =>
      expect(captured.body).toMatchObject({ defaultTenantLlmMode: "super_admin" })
    );
  });
});

describe("SystemSettingsPage tenant limit", () => {
  /** Serve `settings` and capture the PATCH body the page sends. */
  function capturePatch(settings: object) {
    const captured: { body: Record<string, unknown> | null } = { body: null };
    server.use(
      http.get(`${BASE}/api/v1/system-settings`, () => envelope(settings)),
      http.patch(`${BASE}/api/v1/system-settings`, async ({ request }) => {
        captured.body = (await request.json()) as Record<string, unknown>;
        return envelope(settings);
      })
    );
    return captured;
  }

  it("prefills the saved limit", async () => {
    capturePatch({ ...CONFIGURED, maxTenants: 25 });
    renderPage();
    expect(await screen.findByLabelText("Maximum Number of Tenants")).toHaveValue("25");
  });

  it("shows an empty field when there is no limit", async () => {
    capturePatch({ ...CONFIGURED, maxTenants: null });
    renderPage();
    expect(await screen.findByLabelText("Maximum Number of Tenants")).toHaveValue("");
  });

  it("sends the limit as a number", async () => {
    const captured = capturePatch({ ...CONFIGURED, maxTenants: null });
    renderPage();
    await userEvent.type(await screen.findByLabelText("Maximum Number of Tenants"), "10");
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(captured.body).toMatchObject({ maxTenants: 10 }));
  });

  it("sends null when the field is emptied, which lifts the limit", async () => {
    const captured = capturePatch({ ...CONFIGURED, maxTenants: 25 });
    renderPage();
    await userEvent.clear(await screen.findByLabelText("Maximum Number of Tenants"));
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(captured.body).toMatchObject({ maxTenants: null }));
  });

  it.each(["0", "-3", "1.5", "many"])("rejects %s without saving", async (value) => {
    const captured = capturePatch({ ...CONFIGURED, maxTenants: null });
    renderPage();
    await userEvent.type(await screen.findByLabelText("Maximum Number of Tenants"), value);
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    expect(await screen.findByText(/whole number of at least 1/i)).toBeInTheDocument();
    expect(captured.body).toBeNull();
  });
});

describe("SystemSettingsPage CAPTCHA", () => {
  /** Serve `settings` and capture the PATCH body the page sends. */
  function capturePatch(settings: object) {
    const captured: { body: Record<string, unknown> | null } = { body: null };
    server.use(
      http.get(`${BASE}/api/v1/system-settings`, () => envelope(settings)),
      http.patch(`${BASE}/api/v1/system-settings`, async ({ request }) => {
        captured.body = (await request.json()) as Record<string, unknown>;
        return envelope(settings);
      })
    );
    return captured;
  }

  async function pickProvider(label: string) {
    const trigger = await screen.findByTestId("system-settings-captcha-provider");
    await userEvent.click(trigger);
    await userEvent.click(await screen.findByRole("option", { name: label }));
  }

  it("defaults to None and hides provider-specific fields", async () => {
    capturePatch(CONFIGURED);
    renderPage();

    expect(await screen.findByRole("heading", { name: /captcha/i })).toBeInTheDocument();
    expect(screen.getByTestId("system-settings-captcha-provider")).toHaveTextContent("None");
    expect(screen.queryByTestId("system-settings-captcha-site-key")).not.toBeInTheDocument();
    expect(screen.queryByTestId("system-settings-captcha-secret-key")).not.toBeInTheDocument();
    expect(screen.queryByTestId("system-settings-captcha-project-id")).not.toBeInTheDocument();
    expect(screen.queryByTestId("system-settings-captcha-recaptcha-mode")).not.toBeInTheDocument();
    expect(screen.queryByTestId("system-settings-captcha-min-score")).not.toBeInTheDocument();
  });

  it("validates and saves Cloudflare Turnstile settings", async () => {
    const captured = capturePatch(CONFIGURED);
    renderPage();

    await pickProvider("Cloudflare Turnstile");
    const siteKey = screen.getByTestId("system-settings-captcha-site-key");
    const secretKey = screen.getByTestId("system-settings-captcha-secret-key");
    expect(screen.queryByTestId("system-settings-captcha-project-id")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));
    expect(await screen.findByText(/site key is required/i)).toBeInTheDocument();
    expect(screen.getByText(/secret key is required/i)).toBeInTheDocument();
    expect(captured.body).toBeNull();

    await userEvent.type(siteKey, "0xturnstile-site");
    await userEvent.type(secretKey, "0xturnstile-secret");
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(captured.body).not.toBeNull());
    expect(captured.body).toMatchObject({
      captchaProvider: "turnstile",
      captchaSiteKey: "0xturnstile-site",
      captchaSecretKey: "0xturnstile-secret",
    });
  });

  it("validates minimum score and saves Google Cloud reCAPTCHA Enterprise settings", async () => {
    const captured = capturePatch(CONFIGURED);
    renderPage();

    await pickProvider("Google Cloud reCAPTCHA Enterprise");
    const siteKey = screen.getByTestId("system-settings-captcha-site-key");
    const apiKey = screen.getByTestId("system-settings-captcha-secret-key");
    const projectId = screen.getByTestId("system-settings-captcha-project-id");
    expect(screen.getByLabelText("API Key")).toBe(apiKey);
    expect(screen.queryByTestId("system-settings-captcha-min-score")).not.toBeInTheDocument();

    const keyType = screen.getByTestId("system-settings-captcha-recaptcha-mode");
    expect(within(keyType).getByRole("tab", { name: "Checkbox" })).toHaveAttribute(
      "aria-selected",
      "true"
    );

    await userEvent.click(within(keyType).getByRole("tab", { name: "Score-based" }));
    const minScore = await screen.findByTestId("system-settings-captcha-min-score");

    await userEvent.type(siteKey, "recaptcha-site-key");
    await userEvent.type(apiKey, "recaptcha-api-key");
    await userEvent.type(projectId, "my-gcp-project");
    await userEvent.clear(minScore);
    await userEvent.type(minScore, "1.5");
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    expect(await screen.findByText(/between 0 and 1/i)).toBeInTheDocument();
    expect(captured.body).toBeNull();

    await userEvent.clear(minScore);
    await userEvent.type(minScore, "0.7");
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(captured.body).not.toBeNull());
    expect(captured.body).toMatchObject({
      captchaProvider: "recaptcha_enterprise",
      captchaSiteKey: "recaptcha-site-key",
      captchaSecretKey: "recaptcha-api-key",
      captchaProjectId: "my-gcp-project",
      captchaRecaptchaMode: "score",
      captchaMinScore: 0.7,
    });
  });

  it("omits a saved Turnstile secret on save, and requires a new secret when switching to hCaptcha", async () => {
    const withTurnstile = {
      ...CONFIGURED,
      captchaProvider: "turnstile",
      captchaSiteKey: "saved-turnstile-site",
      captchaSecretKeySet: true,
    };
    const captured = capturePatch(withTurnstile);
    renderPage();

    const secretKey = await screen.findByTestId("system-settings-captcha-secret-key");
    expect(secretKey).toHaveValue("");
    expect(secretKey).toHaveAttribute("placeholder", expect.stringContaining("Saved"));

    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));
    await waitFor(() => expect(captured.body).not.toBeNull());
    expect(captured.body).not.toHaveProperty("captchaSecretKey");
    expect(captured.body).toMatchObject({
      captchaProvider: "turnstile",
      captchaSiteKey: "saved-turnstile-site",
    });

    captured.body = null;
    await pickProvider("hCaptcha");
    expect(screen.getByTestId("system-settings-captcha-site-key")).toHaveValue("");
    expect(screen.getByTestId("system-settings-captcha-secret-key")).toHaveValue("");
    expect(screen.getByTestId("system-settings-captcha-secret-key")).not.toHaveAttribute(
      "placeholder",
      expect.stringContaining("Saved")
    );
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    expect(await screen.findByText(/site key is required/i)).toBeInTheDocument();
    expect(await screen.findByText(/new secret key/i)).toBeInTheDocument();
    expect(captured.body).toBeNull();
  });

  it("clears project ID when switching away from reCAPTCHA Enterprise", async () => {
    const withRecaptcha = {
      ...CONFIGURED,
      captchaProvider: "recaptcha_enterprise",
      captchaSiteKey: "saved-rc-site",
      captchaSecretKeySet: true,
      captchaProjectId: "saved-gcp-project",
      captchaRecaptchaMode: "score",
      captchaMinScore: 0.6,
    };
    const captured = capturePatch(withRecaptcha);
    renderPage();

    expect(await screen.findByTestId("system-settings-captcha-project-id")).toHaveValue(
      "saved-gcp-project"
    );
    await pickProvider("Cloudflare Turnstile");
    expect(screen.getByTestId("system-settings-captcha-site-key")).toHaveValue("");
    expect(screen.getByTestId("system-settings-captcha-secret-key")).toHaveValue("");

    await userEvent.type(screen.getByTestId("system-settings-captcha-site-key"), "ts-site");
    await userEvent.type(screen.getByTestId("system-settings-captcha-secret-key"), "ts-secret");
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(captured.body).not.toBeNull());
    expect(captured.body).toMatchObject({
      captchaProvider: "turnstile",
      captchaSiteKey: "ts-site",
      captchaSecretKey: "ts-secret",
      captchaProjectId: null,
    });
  });

  it("rejects whitespace-only CAPTCHA keys and project ID", async () => {
    const captured = capturePatch(CONFIGURED);
    renderPage();

    await pickProvider("Google Cloud reCAPTCHA Enterprise");
    await userEvent.type(screen.getByTestId("system-settings-captcha-site-key"), "   ");
    await userEvent.type(screen.getByTestId("system-settings-captcha-secret-key"), "   ");
    await userEvent.type(screen.getByTestId("system-settings-captcha-project-id"), "   ");
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    expect(await screen.findByText(/site key is required/i)).toBeInTheDocument();
    expect(await screen.findByText(/api key is required/i)).toBeInTheDocument();
    expect(await screen.findByText(/project id is required/i)).toBeInTheDocument();
    expect(captured.body).toBeNull();
  });

  it("rejects a whitespace-only secret key even when one is already saved", async () => {
    const withTurnstile = {
      ...CONFIGURED,
      captchaProvider: "turnstile",
      captchaSiteKey: "saved-turnstile-site",
      captchaSecretKeySet: true,
    };
    const captured = capturePatch(withTurnstile);
    renderPage();

    const secretKey = await screen.findByTestId("system-settings-captcha-secret-key");
    await userEvent.type(secretKey, "   ");
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }));

    expect(await screen.findByText(/secret key is required/i)).toBeInTheDocument();
    expect(captured.body).toBeNull();
  });

  it("clears CAPTCHA settings after confirmation and resets fields", async () => {
    const withTurnstile = {
      ...CONFIGURED,
      captchaProvider: "turnstile",
      captchaSiteKey: "saved-turnstile-site",
      captchaSecretKeySet: true,
    };
    let body: Record<string, unknown> | undefined;
    server.use(
      http.get(`${BASE}/api/v1/system-settings`, () => envelope(withTurnstile)),
      http.patch(`${BASE}/api/v1/system-settings`, async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return envelope(CONFIGURED);
      })
    );

    const { store: pageStore } = renderPage();
    await screen.findByTestId("system-settings-captcha-site-key");
    await userEvent.click(screen.getByTestId("system-settings-captcha-clear"));
    const dialog = await screen.findByRole("dialog", { name: /clear captcha settings/i });
    await userEvent.click(within(dialog).getByTestId("confirm-dialog-confirm"));

    await waitFor(() => expect(body).toBeDefined());
    expect(body).toEqual({
      captchaProvider: "none",
      captchaSiteKey: null,
      captchaSecretKey: null,
      captchaProjectId: null,
      captchaRecaptchaMode: "checkbox",
      captchaMinScore: 0.5,
    });

    await waitFor(() =>
      expect(screen.getByTestId("system-settings-captcha-provider")).toHaveTextContent("None")
    );
    expect(screen.queryByTestId("system-settings-captcha-site-key")).not.toBeInTheDocument();
    await waitFor(() =>
      expect(pageStore.getState().toast.items.at(-1)?.message).toBe("CAPTCHA settings cleared")
    );
  });
});
