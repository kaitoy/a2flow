import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { ADMIN } from "@/test/auth-state";
import { envelope, envelopeErr } from "@/test/msw/envelope";
import { server } from "@/test/msw/server";
import { render, screen, waitFor, within } from "@/test/test-utils";
import AdminSettingsPage from "./page";

const BASE = "http://localhost:8000";

function renderPage() {
  return render(<AdminSettingsPage />, { preloadedState: ADMIN });
}

describe("AdminSettingsPage", () => {
  it("prefills the form from the saved settings", async () => {
    server.use(
      http.get(`${BASE}/api/v1/admin-settings`, () =>
        envelope({ loginMaxFailures: 3, loginLockoutMinutes: 45 })
      )
    );
    renderPage();
    expect(await screen.findByRole("heading", { name: "Admin Settings" })).toBeInTheDocument();
    expect(await screen.findByLabelText(/Failed Sign-ins Before Lockout/)).toHaveValue("3");
    expect(screen.getByLabelText(/Lockout Minutes/)).toHaveValue("45");
  });

  it("saves the edited values as numbers", async () => {
    let captured: unknown = null;
    server.use(
      http.patch(`${BASE}/api/v1/admin-settings`, async ({ request }) => {
        captured = await request.json();
        return envelope({ loginMaxFailures: 10, loginLockoutMinutes: 30 });
      })
    );
    renderPage();
    const minutes = await screen.findByLabelText(/Lockout Minutes/);
    await userEvent.clear(minutes);
    await userEvent.type(minutes, "30");
    const failures = screen.getByLabelText(/Failed Sign-ins Before Lockout/);
    await userEvent.clear(failures);
    await userEvent.type(failures, "10");
    await userEvent.click(screen.getByRole("button", { name: /save/i }));
    await waitFor(() =>
      expect(captured).toMatchObject({ loginMaxFailures: 10, loginLockoutMinutes: 30 })
    );
  });

  it("rejects an out-of-range value without saving", async () => {
    let patched = false;
    server.use(
      http.patch(`${BASE}/api/v1/admin-settings`, () => {
        patched = true;
        return envelope({ loginMaxFailures: 5, loginLockoutMinutes: 15 });
      })
    );
    renderPage();
    const failures = await screen.findByLabelText(/Failed Sign-ins Before Lockout/);
    await userEvent.clear(failures);
    await userEvent.type(failures, "0");
    await userEvent.click(screen.getByRole("button", { name: /save/i }));
    expect(await screen.findByText("Enter a whole number from 1 to 100")).toBeInTheDocument();
    expect(patched).toBe(false);
  });

  it("shows a message when the settings cannot be loaded", async () => {
    server.use(
      http.get(`${BASE}/api/v1/admin-settings`, () =>
        envelopeErr("FORBIDDEN", "Operation not permitted", 403)
      )
    );
    renderPage();
    expect(await screen.findByText("The admin settings could not be loaded.")).toBeInTheDocument();
  });

  describe("Vault connection", () => {
    const VAULT_SETTINGS = {
      loginMaxFailures: 5,
      loginLockoutMinutes: 15,
      vaultAddr: "https://vault.acme.example.com",
      vaultAuthMethod: "token",
      vaultRoleId: null,
      vaultApproleMount: null,
      vaultCredentialSet: true,
    };

    /** Serve `settings` and capture the PATCH body the page sends. */
    function capturePatch(settings: object) {
      const captured: { body: Record<string, unknown> | null } = { body: null };
      server.use(
        http.get(`${BASE}/api/v1/admin-settings`, () => envelope(settings)),
        http.patch(`${BASE}/api/v1/admin-settings`, async ({ request }) => {
          captured.body = (await request.json()) as Record<string, unknown>;
          return envelope(settings);
        })
      );
      return captured;
    }

    it("keeps a saved token by leaving the field blank", async () => {
      const captured = capturePatch(VAULT_SETTINGS);
      renderPage();
      await screen.findByDisplayValue("https://vault.acme.example.com");
      expect(screen.getByLabelText("Vault Token")).toHaveAttribute(
        "placeholder",
        "Saved — leave empty to keep it"
      );
      await userEvent.click(screen.getByRole("button", { name: /save/i }));

      await waitFor(() => expect(captured.body).not.toBeNull());
      expect(captured.body).toMatchObject({
        vaultAddr: "https://vault.acme.example.com",
        vaultAuthMethod: "token",
      });
      expect(captured.body).not.toHaveProperty("vaultCredential");
    });

    it("clears the whole connection when the address is emptied", async () => {
      const captured = capturePatch(VAULT_SETTINGS);
      renderPage();
      const addr = await screen.findByDisplayValue("https://vault.acme.example.com");
      await userEvent.clear(addr);
      await userEvent.click(screen.getByRole("button", { name: /save/i }));

      await waitFor(() => expect(captured.body).not.toBeNull());
      expect(captured.body).toMatchObject({ vaultAddr: null, vaultCredential: null });
    });

    it("asks for a role id and a new secret id when switching to AppRole", async () => {
      const captured = capturePatch(VAULT_SETTINGS);
      renderPage();
      await screen.findByDisplayValue("https://vault.acme.example.com");
      await userEvent.click(screen.getByRole("tab", { name: "AppRole" }));
      await userEvent.click(screen.getByRole("button", { name: /save/i }));

      expect(await screen.findByText("Role ID is required")).toBeInTheDocument();
      expect(screen.getByText("Secret ID is required")).toBeInTheDocument();
      expect(captured.body).toBeNull();

      await userEvent.type(screen.getByLabelText("Vault Role ID"), "role-1");
      await userEvent.type(screen.getByLabelText("Vault Secret ID"), "sid-1");
      await userEvent.click(screen.getByRole("button", { name: /save/i }));
      await waitFor(() => expect(captured.body).not.toBeNull());
      expect(captured.body).toMatchObject({
        vaultAuthMethod: "approle",
        vaultRoleId: "role-1",
        vaultCredential: "sid-1",
      });
    });
  });

  describe("Single sign-on", () => {
    const OIDC_SETTINGS = {
      loginMaxFailures: 5,
      loginLockoutMinutes: 15,
      oidcEnabled: true,
      oidcIssuer: "https://idp.acme.example.com",
      oidcClientId: "a2flow",
      oidcClientSecretSet: true,
      oidcGroupsClaim: "groups",
      oidcTrustEmail: false,
      oidcRedirectUri: "https://a2flow.example.com/api/v1/auth/oidc/callback",
    };

    /** Serve `OIDC_SETTINGS` and capture the PATCH body the page sends. */
    function capturePatch() {
      const captured: { body: Record<string, unknown> | null } = { body: null };
      server.use(
        http.get(`${BASE}/api/v1/admin-settings`, () => envelope(OIDC_SETTINGS)),
        http.patch(`${BASE}/api/v1/admin-settings`, async ({ request }) => {
          captured.body = (await request.json()) as Record<string, unknown>;
          return envelope(OIDC_SETTINGS);
        })
      );
      return captured;
    }

    it("saves an edited issuer and leaves a blank client secret out of the body", async () => {
      const captured = capturePatch();
      renderPage();
      const issuer = await screen.findByLabelText("Issuer URL");
      expect(issuer).toHaveValue("https://idp.acme.example.com");
      expect(screen.getByLabelText("Client secret")).toHaveValue("");
      await userEvent.clear(issuer);
      await userEvent.type(issuer, "https://login.acme.example.com");
      await userEvent.click(screen.getByRole("button", { name: /save/i }));

      await waitFor(() => expect(captured.body).not.toBeNull());
      expect(captured.body).toMatchObject({
        oidcEnabled: true,
        oidcIssuer: "https://login.acme.example.com",
        oidcClientId: "a2flow",
        oidcGroupsClaim: "groups",
        oidcTrustEmail: false,
      });
      expect(captured.body).not.toHaveProperty("oidcClientSecret");
    });

    it("sends a newly typed client secret", async () => {
      const captured = capturePatch();
      renderPage();
      await userEvent.type(await screen.findByLabelText("Client secret"), "s3cret");
      await userEvent.click(screen.getByRole("button", { name: /save/i }));

      await waitFor(() => expect(captured.body).toMatchObject({ oidcClientSecret: "s3cret" }));
    });

    it("starts on a referenced client secret and saves the reference alone", async () => {
      const captured = { body: null as Record<string, unknown> | null };
      const settings = {
        ...OIDC_SETTINGS,
        oidcClientSecretSet: false,
        oidcClientSecretRef: "idp/client-secret",
      };
      server.use(
        http.get(`${BASE}/api/v1/admin-settings`, () => envelope(settings)),
        http.patch(`${BASE}/api/v1/admin-settings`, async ({ request }) => {
          captured.body = (await request.json()) as Record<string, unknown>;
          return envelope(settings);
        })
      );
      renderPage();

      const source = await screen.findByRole("tablist", { name: "How Client secret is provided" });
      expect(within(source).getByRole("tab", { name: "Use a secret" })).toHaveAttribute(
        "aria-selected",
        "true"
      );
      await userEvent.click(screen.getByRole("button", { name: /save/i }));

      await waitFor(() =>
        expect(captured.body).toMatchObject({ oidcClientSecretRef: "idp/client-secret" })
      );
      expect(captured.body).not.toHaveProperty("oidcClientSecret");
    });
  });
});

describe("AdminSettingsPage LLM", () => {
  const SETTINGS = { loginMaxFailures: 5, loginLockoutMinutes: 15 };

  /** Serve `settings` and capture the PATCH body the page sends. */
  function capturePatch(settings: object) {
    const captured: { body: Record<string, unknown> | null } = { body: null };
    server.use(
      http.get(`${BASE}/api/v1/admin-settings`, () => envelope(settings)),
      http.patch(`${BASE}/api/v1/admin-settings`, async ({ request }) => {
        captured.body = (await request.json()) as Record<string, unknown>;
        return envelope(settings);
      })
    );
    return captured;
  }

  it.each(["system_default", "super_admin"])(
    "shows no LLM fields while the mode is %s, and never sends them",
    async (llmMode) => {
      const captured = capturePatch({ ...SETTINGS, llmMode, llmModel: "gemini-3.8-flash" });
      renderPage();
      await screen.findByLabelText(/Failed Sign-ins Before Lockout/);
      expect(screen.queryByLabelText("Model")).toBeNull();
      expect(screen.queryByLabelText("API key")).toBeNull();

      await userEvent.click(screen.getByRole("button", { name: /save/i }));
      await waitFor(() => expect(captured.body).not.toBeNull());
      expect(Object.keys(captured.body ?? {}).filter((key) => key.startsWith("llm"))).toEqual([]);
    }
  );

  it("shows the LLM fields once a super admin has handed them over", async () => {
    capturePatch({
      ...SETTINGS,
      llmMode: "tenant_admin",
      llmModel: "litellm:openai/gpt-6.1-sol",
      llmApiKeySet: true,
    });
    renderPage();
    expect(await screen.findByLabelText("Model")).toHaveValue("litellm:openai/gpt-6.1-sol");
    expect(screen.getByLabelText("API key")).toHaveAttribute(
      "placeholder",
      expect.stringContaining("Saved")
    );
  });

  it("refuses a model without an API key, and saves once one is typed", async () => {
    const captured = capturePatch({ ...SETTINGS, llmMode: "tenant_admin" });
    renderPage();
    await userEvent.type(await screen.findByLabelText("Model"), "litellm:openai/gpt-6.1-sol");
    await userEvent.click(screen.getByRole("button", { name: /save/i }));

    expect(await screen.findByText("Enter an API key to use your own model.")).toBeInTheDocument();
    expect(captured.body).toBeNull();

    await userEvent.type(screen.getByLabelText("API key"), "sk-tenant");
    await userEvent.click(screen.getByRole("button", { name: /save/i }));
    await waitFor(() =>
      expect(captured.body).toMatchObject({
        llmModel: "litellm:openai/gpt-6.1-sol",
        llmApiKey: "sk-tenant",
      })
    );
  });

  it("saves the model, and the key only when one is typed", async () => {
    const captured = capturePatch({
      ...SETTINGS,
      llmMode: "tenant_admin",
      llmModel: "gemini-3.8-flash",
      llmApiKeySet: true,
    });
    renderPage();
    const model = await screen.findByLabelText("Model");
    await userEvent.clear(model);
    await userEvent.type(model, "litellm:openai/gpt-6.1-sol");
    await userEvent.click(screen.getByRole("button", { name: /save/i }));

    await waitFor(() => expect(captured.body).not.toBeNull());
    expect(captured.body).toMatchObject({ llmModel: "litellm:openai/gpt-6.1-sol" });
    expect(captured.body).not.toHaveProperty("llmApiKey");

    captured.body = null;
    await userEvent.type(screen.getByLabelText("API key"), "sk-tenant");
    await userEvent.click(screen.getByRole("button", { name: /save/i }));
    await waitFor(() => expect(captured.body).toMatchObject({ llmApiKey: "sk-tenant" }));
  });

  it("refuses to save a key that should come from a secret until one is chosen", async () => {
    const captured = capturePatch({ ...SETTINGS, llmMode: "tenant_admin" });
    renderPage();
    const source = await screen.findByRole("tablist", { name: "How API key is provided" });
    await userEvent.click(within(source).getByRole("tab", { name: "Use a secret" }));
    await userEvent.click(screen.getByRole("button", { name: /save/i }));

    expect(await screen.findByText("Select a secret and an entry.")).toBeInTheDocument();
    expect(captured.body).toBeNull();
  });

  it("saves a referenced key and clears it once a key is typed instead", async () => {
    const captured = capturePatch({
      ...SETTINGS,
      llmMode: "tenant_admin",
      llmModel: "litellm:openai/gpt-6.1-sol",
      llmApiKeyRef: "llm/key",
    });
    renderPage();
    const source = await screen.findByRole("tablist", { name: "How API key is provided" });
    await userEvent.click(screen.getByRole("button", { name: /save/i }));
    await waitFor(() => expect(captured.body).toMatchObject({ llmApiKeyRef: "llm/key" }));
    expect(captured.body).not.toHaveProperty("llmApiKey");

    captured.body = null;
    await userEvent.click(within(source).getByRole("tab", { name: "Enter value" }));
    await userEvent.type(screen.getByLabelText("API key"), "sk-tenant");
    await userEvent.click(screen.getByRole("button", { name: /save/i }));
    await waitFor(() =>
      expect(captured.body).toMatchObject({ llmApiKey: "sk-tenant", llmApiKeyRef: null })
    );
  });
});
