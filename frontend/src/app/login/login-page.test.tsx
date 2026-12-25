import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { headers } from "next/headers";
import { useRouter } from "next/navigation";
import { afterEach, describe, expect, it, vi } from "vitest";
import { API_BASE } from "@/lib/api";
import { store } from "@/store";
import { envelope, envelopeErr } from "@/test/msw/envelope";
import { server } from "@/test/msw/server";
import { render } from "@/test/test-utils";
import { LoginPage } from "./login-page";
import LoginRoute from "./page";

vi.mock("next/headers", () => ({ headers: vi.fn() }));

const USER = {
  id: "user-1",
  username: "alice",
  firstName: "Alice",
  lastName: "Smith",
  email: "alice@example.com",
  enabled: true,
  emailVerified: false,
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

describe("LoginPage", () => {
  it("renders username, tenant, and password fields", async () => {
    render(<LoginPage />);
    expect(await screen.findByRole("textbox", { name: /username/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/tenant/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/password/i)).toBeInTheDocument();
  });

  it("logs in and navigates to the welcome page on success", async () => {
    const user = userEvent.setup();
    const replaceMock = vi.fn();
    vi.mocked(useRouter).mockReturnValue({
      push: vi.fn(),
      replace: replaceMock,
      back: vi.fn(),
      forward: vi.fn(),
      bfcacheId: "",
      prefetch: vi.fn(),
      refresh: vi.fn(),
    });
    const loginSpy = vi.fn(() => envelope({ user: USER }));
    server.use(http.post("http://localhost:8000/api/v1/auth/login", loginSpy));

    render(<LoginPage />);
    await user.type(await screen.findByRole("textbox", { name: /username/i }), "alice");
    await user.type(screen.getByLabelText(/password/i), "secret123abc");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() => expect(loginSpy).toHaveBeenCalled());
    expect(replaceMock).toHaveBeenCalledWith("/");
  });

  it("returns to the page in ?next after signing in", async () => {
    const user = userEvent.setup();
    const replaceMock = vi.fn();
    vi.mocked(useRouter).mockReturnValue({
      push: vi.fn(),
      replace: replaceMock,
      back: vi.fn(),
      forward: vi.fn(),
      bfcacheId: "",
      prefetch: vi.fn(),
      refresh: vi.fn(),
    });
    server.use(
      http.post("http://localhost:8000/api/v1/auth/login", () => envelope({ user: USER }))
    );
    window.history.pushState({}, "", "/login?next=%2Fworkflows%3Ftab%3Da");

    render(<LoginPage />);
    await user.type(await screen.findByRole("textbox", { name: /username/i }), "alice");
    await user.type(screen.getByLabelText(/password/i), "secret123abc");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() => expect(replaceMock).toHaveBeenCalledWith("/workflows?tab=a"));
    window.history.pushState({}, "", "/");
  });

  it("sends a user with an admin-chosen password to change it first", async () => {
    const user = userEvent.setup();
    const replaceMock = vi.fn();
    vi.mocked(useRouter).mockReturnValue({
      push: vi.fn(),
      replace: replaceMock,
      back: vi.fn(),
      forward: vi.fn(),
      bfcacheId: "",
      prefetch: vi.fn(),
      refresh: vi.fn(),
    });
    server.use(
      http.post("http://localhost:8000/api/v1/auth/login", () =>
        envelope({ user: { ...USER, mustChangePassword: true } })
      )
    );
    window.history.pushState({}, "", "/login?next=%2Fworkflows");

    render(<LoginPage />);
    await user.type(await screen.findByRole("textbox", { name: /username/i }), "alice");
    await user.type(screen.getByLabelText(/password/i), "secret123abc");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() =>
      expect(replaceMock).toHaveBeenCalledWith("/change-password?next=%2Fworkflows")
    );
    window.history.pushState({}, "", "/");
  });

  it("submits the typed tenant name in the request body", async () => {
    const user = userEvent.setup();
    vi.mocked(useRouter).mockReturnValue({
      push: vi.fn(),
      replace: vi.fn(),
      back: vi.fn(),
      forward: vi.fn(),
      bfcacheId: "",
      prefetch: vi.fn(),
      refresh: vi.fn(),
    });
    let requestBody: Record<string, unknown> | undefined;
    server.use(
      http.post("http://localhost:8000/api/v1/auth/login", async ({ request }) => {
        requestBody = (await request.json()) as Record<string, unknown>;
        return envelope({ user: USER });
      })
    );

    render(<LoginPage />);
    await user.type(await screen.findByRole("textbox", { name: /username/i }), "alice");
    await user.type(screen.getByLabelText(/tenant/i), "acme-corp");
    await user.type(screen.getByLabelText(/password/i), "secret123abc");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() => expect(requestBody?.tenantName).toBe("acme-corp"));
  });

  it("omits tenantName from the request body when left blank", async () => {
    const user = userEvent.setup();
    vi.mocked(useRouter).mockReturnValue({
      push: vi.fn(),
      replace: vi.fn(),
      back: vi.fn(),
      forward: vi.fn(),
      bfcacheId: "",
      prefetch: vi.fn(),
      refresh: vi.fn(),
    });
    let requestBody: Record<string, unknown> | undefined;
    server.use(
      http.post("http://localhost:8000/api/v1/auth/login", async ({ request }) => {
        requestBody = (await request.json()) as Record<string, unknown>;
        return envelope({ user: USER });
      })
    );

    render(<LoginPage />);
    await user.type(await screen.findByRole("textbox", { name: /username/i }), "alice");
    await user.type(screen.getByLabelText(/password/i), "secret123abc");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() => expect(requestBody).toBeDefined());
    expect(requestBody?.tenantName).toBeUndefined();
  });

  it("shows an error toast on invalid credentials", async () => {
    const user = userEvent.setup();
    server.use(
      http.post("http://localhost:8000/api/v1/auth/login", () =>
        envelopeErr("UNAUTHENTICATED", "Invalid username or password", 401)
      )
    );

    render(<LoginPage />);
    await user.type(await screen.findByRole("textbox", { name: /username/i }), "alice");
    await user.type(screen.getByLabelText(/password/i), "wrong-pass-123");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() =>
      expect(store.getState().toast.items.at(-1)).toMatchObject({
        message: "Invalid username or password",
        variant: "error",
      })
    );
  });

  it.each([
    [true, true],
    [false, false],
  ])("links to the sign-up page only when offered (signup=%s)", async (signup, shown) => {
    server.use(
      http.get("http://localhost:8000/api/v1/auth/login-options", () =>
        envelope({ tenantName: null, sso: false, signup })
      )
    );
    render(<LoginPage />);
    await screen.findByTestId("login-username");
    const link = screen.queryByTestId("login-signup");
    if (shown) expect(link).toHaveAttribute("href", "/signup");
    else expect(link).not.toBeInTheDocument();
  });

  it("links the privacy policy the backend reports", async () => {
    server.use(
      http.get("http://localhost:8000/api/v1/auth/login-options", () =>
        envelope({
          tenantName: null,
          sso: false,
          signup: false,
          privacyPolicyUrl: "https://example.com/privacy",
        })
      )
    );
    render(<LoginPage />);
    expect(await screen.findByTestId("auth-privacy-policy")).toHaveAttribute(
      "href",
      "https://example.com/privacy"
    );
  });

  describe("single sign-on", () => {
    const originalLocation = window.location;
    afterEach(() => {
      Object.defineProperty(window, "location", {
        value: originalLocation,
        writable: true,
        configurable: true,
      });
      window.history.pushState({}, "", "/");
    });

    it("disables the SSO button until a tenant is entered", async () => {
      const user = userEvent.setup();
      render(<LoginPage />);
      const button = await screen.findByTestId("login-sso");
      expect(button).toHaveTextContent("Sign in with SSO");
      expect(button).toBeDisabled();

      await user.type(screen.getByLabelText(/tenant/i), "acme");
      expect(button).toBeEnabled();
    });

    it("navigates to the OIDC start route for the typed tenant", async () => {
      const user = userEvent.setup();
      const assign = vi.fn();
      Object.defineProperty(window, "location", {
        value: { ...window.location, assign },
        writable: true,
        configurable: true,
      });
      render(<LoginPage />);
      await user.type(await screen.findByLabelText(/tenant/i), " acme ");
      await user.click(screen.getByTestId("login-sso"));

      expect(assign).toHaveBeenCalledWith(`${API_BASE}/api/v1/auth/sso/start?tenant=acme`);
    });

    it("shows a toast for the sso_error in the query and strips it", async () => {
      const replace = vi.fn();
      vi.mocked(useRouter).mockReturnValue({
        push: vi.fn(),
        replace,
        back: vi.fn(),
        forward: vi.fn(),
        bfcacheId: "",
        prefetch: vi.fn(),
        refresh: vi.fn(),
      });
      window.history.pushState({}, "", "/login?sso_error=not_permitted");
      const { store: pageStore } = render(<LoginPage />);

      await waitFor(() =>
        expect(pageStore.getState().toast.items.at(-1)).toMatchObject({
          message: "Your identity provider account is not allowed to sign in to A2Flow.",
          variant: "error",
        })
      );
      expect(replace).toHaveBeenCalledWith("/login");
    });

    it("keeps ?next when it strips the sso_error", async () => {
      const replace = vi.fn();
      vi.mocked(useRouter).mockReturnValue({
        push: vi.fn(),
        replace,
        back: vi.fn(),
        forward: vi.fn(),
        bfcacheId: "",
        prefetch: vi.fn(),
        refresh: vi.fn(),
      });
      window.history.pushState({}, "", "/login?sso_error=failed&next=%2Fworkflows");
      render(<LoginPage />);

      await waitFor(() => expect(replace).toHaveBeenCalledWith("/login?next=%2Fworkflows"));
    });

    it("falls back to the generic message for an unknown sso_error", async () => {
      window.history.pushState({}, "", "/login?sso_error=bogus");
      const { store: pageStore } = render(<LoginPage />);

      await waitFor(() =>
        expect(pageStore.getState().toast.items.at(-1)).toMatchObject({
          message: "Single sign-on failed. Please try again.",
          variant: "error",
        })
      );
    });
  });
  describe("on a tenant subdomain", () => {
    const originalLocation = window.location;
    afterEach(() => {
      Object.defineProperty(window, "location", {
        value: originalLocation,
        writable: true,
        configurable: true,
      });
      window.history.pushState({}, "", "/");
    });

    /** Answer the login-options call as a tenant subdomain would. */
    function serveOptions(sso: boolean) {
      server.use(
        http.get("http://localhost:8000/api/v1/auth/login-options", () =>
          envelope({ tenantName: "acme", sso })
        )
      );
    }

    /** Replace `window.location` with a copy whose `assign` is a spy. */
    function spyOnAssign() {
      const assign = vi.fn();
      Object.defineProperty(window, "location", {
        // Location's fields are not own properties, so the spread drops them.
        value: { ...window.location, search: window.location.search, assign },
        writable: true,
        configurable: true,
      });
      return assign;
    }

    it("asks the identity provider sign-in to return to ?next", async () => {
      serveOptions(true);
      window.history.pushState({}, "", "/login?next=%2Fworkflows");
      const assign = spyOnAssign();
      render(<LoginPage />);

      await screen.findByRole("status");
      expect(assign).toHaveBeenCalledWith(
        `${API_BASE}/api/v1/auth/sso/start?tenant=acme&subdomain=true&next=%2Fworkflows`
      );
    });

    it("goes straight to the identity provider when the tenant has SSO", async () => {
      serveOptions(true);
      const assign = spyOnAssign();
      render(<LoginPage />);

      expect(await screen.findByRole("status")).toHaveTextContent(
        "Redirecting to your organization's sign-in…"
      );
      expect(assign).toHaveBeenCalledWith(
        `${API_BASE}/api/v1/auth/sso/start?tenant=acme&subdomain=true`
      );
      expect(screen.queryByTestId("login-username")).not.toBeInTheDocument();
    });

    it("stays on the page after an SSO failure, password fields behind a link", async () => {
      serveOptions(true);
      window.history.pushState({}, "", "/login?sso_error=failed");
      const assign = spyOnAssign();
      const user = userEvent.setup();
      render(<LoginPage />);

      const sso = await screen.findByTestId("login-sso");
      expect(sso).toBeEnabled();
      expect(assign).not.toHaveBeenCalled();
      expect(screen.queryByTestId("login-username")).not.toBeInTheDocument();

      await user.click(screen.getByTestId("login-show-password"));
      expect(screen.getByTestId("login-username")).toBeInTheDocument();
      expect(screen.queryByTestId("login-tenant")).not.toBeInTheDocument();
      expect(screen.queryByTestId("login-show-password")).not.toBeInTheDocument();
    });

    it("waits for a click before going to the IdP when autoSso is off", async () => {
      serveOptions(true);
      const assign = spyOnAssign();
      const user = userEvent.setup();
      render(<LoginPage autoSso={false} />);

      const sso = await screen.findByTestId("login-sso");
      expect(assign).not.toHaveBeenCalled();
      expect(screen.queryByTestId("login-username")).not.toBeInTheDocument();

      await user.click(sso);
      expect(assign).toHaveBeenCalledWith(
        `${API_BASE}/api/v1/auth/sso/start?tenant=acme&subdomain=true`
      );
    });

    describe("the /login route", () => {
      /** Render the server route as a request marked `Sec-Fetch-Site: site`. */
      async function renderRoute(site: string) {
        vi.mocked(headers).mockResolvedValue(
          new Headers({ "sec-fetch-site": site }) as Awaited<ReturnType<typeof headers>>
        );
        render(await LoginRoute());
      }

      it("does not start SSO on its own for a request from another site", async () => {
        serveOptions(true);
        const assign = spyOnAssign();
        await renderRoute("cross-site");

        expect(await screen.findByTestId("login-sso")).toBeEnabled();
        expect(assign).not.toHaveBeenCalled();
      });

      it("starts SSO on its own for a same-origin request", async () => {
        serveOptions(true);
        const assign = spyOnAssign();
        await renderRoute("same-origin");

        await screen.findByRole("status");
        expect(assign).toHaveBeenCalledWith(
          `${API_BASE}/api/v1/auth/sso/start?tenant=acme&subdomain=true`
        );
      });
    });

    it("opens the password fields at once with ?local, staying off the IdP", async () => {
      serveOptions(true);
      window.history.pushState({}, "", "/login?local");
      const assign = spyOnAssign();
      render(<LoginPage />);

      expect(await screen.findByTestId("login-username")).toBeInTheDocument();
      expect(screen.getByTestId("login-sso")).toBeEnabled();
      expect(screen.queryByTestId("login-show-password")).not.toBeInTheDocument();
      expect(screen.queryByTestId("login-tenant")).not.toBeInTheDocument();
      expect(assign).not.toHaveBeenCalled();
    });

    it("shows only the password fields, signing in to the subdomain's tenant", async () => {
      serveOptions(false);
      const user = userEvent.setup();
      let requestBody: Record<string, unknown> | undefined;
      server.use(
        http.post("http://localhost:8000/api/v1/auth/login", async ({ request }) => {
          requestBody = (await request.json()) as Record<string, unknown>;
          return envelope({ user: USER });
        })
      );
      render(<LoginPage />);

      await user.type(await screen.findByTestId("login-username"), "alice");
      await user.type(screen.getByLabelText(/password/i), "secret123abc");
      expect(screen.queryByTestId("login-tenant")).not.toBeInTheDocument();
      expect(screen.queryByTestId("login-sso")).not.toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: /^sign in$/i }));

      await waitFor(() => expect(requestBody?.tenantName).toBe("acme"));
    });
  });
});

describe("LoginPage two-factor step", () => {
  const OTPAUTH = "otpauth://totp/A2Flow:alice?secret=JBSWY3DPEHPK3PXP&issuer=A2Flow";

  /** Render the page with a router spy and sign in up to the code step. */
  async function reachCodeStep(challenge: Record<string, unknown>) {
    const user = userEvent.setup();
    const replaceMock = vi.fn();
    vi.mocked(useRouter).mockReturnValue({
      push: vi.fn(),
      replace: replaceMock,
      back: vi.fn(),
      forward: vi.fn(),
      bfcacheId: "",
      prefetch: vi.fn(),
      refresh: vi.fn(),
    });
    server.use(
      http.post("http://localhost:8000/api/v1/auth/login", () =>
        envelope({ user: null, totpChallenge: challenge })
      )
    );
    render(<LoginPage />);
    await user.type(await screen.findByRole("textbox", { name: /username/i }), "alice");
    await user.type(screen.getByLabelText(/password/i), "secret123abc");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));
    await screen.findByTestId("login-totp-code");
    return { user, replaceMock };
  }

  it("shows the QR code and secret to register an app, then signs in with its code", async () => {
    let sent: unknown;
    server.use(
      http.post("http://localhost:8000/api/v1/auth/login/totp", async ({ request }) => {
        sent = await request.json();
        return envelope(USER);
      })
    );
    const { user, replaceMock } = await reachCodeStep({
      mode: "enroll",
      otpauthUri: OTPAUTH,
      secret: "JBSWY3DPEHPK3PXP",
    });

    expect(screen.getByTestId("login-totp-secret")).toHaveTextContent("JBSWY3DPEHPK3PXP");
    expect(screen.getByTestId("login-totp-qr")).toBeInTheDocument();
    expect(screen.queryByTestId("login-password")).not.toBeInTheDocument();

    await user.type(screen.getByTestId("login-totp-code"), "123456");
    await user.click(screen.getByTestId("login-totp-submit"));

    await waitFor(() => expect(replaceMock).toHaveBeenCalledWith("/"));
    expect(sent).toEqual({ code: "123456", rememberDevice: false });
  });

  it("asks the backend to remember the device when the box is checked", async () => {
    let sent: unknown;
    server.use(
      http.post("http://localhost:8000/api/v1/auth/login/totp", async ({ request }) => {
        sent = await request.json();
        return envelope(USER);
      })
    );
    const { user } = await reachCodeStep({ mode: "verify" });
    await user.type(screen.getByTestId("login-totp-code"), "123456");
    await user.click(screen.getByTestId("login-totp-remember"));
    await user.click(screen.getByTestId("login-totp-submit"));

    await waitFor(() => expect(sent).toEqual({ code: "123456", rememberDevice: true }));
  });

  it("asks only for the code once an app is registered", async () => {
    await reachCodeStep({ mode: "verify", otpauthUri: null, secret: null });
    expect(
      screen.getByText("Enter the 6-digit code from your authenticator app.")
    ).toBeInTheDocument();
    expect(screen.queryByTestId("login-totp-qr")).not.toBeInTheDocument();
  });

  it("stays on the code step after a wrong code", async () => {
    server.use(
      http.post("http://localhost:8000/api/v1/auth/login/totp", () =>
        envelopeErr("INVALID_TOTP_CODE", "The authentication code is incorrect.", 422)
      )
    );
    const { user, replaceMock } = await reachCodeStep({ mode: "verify" });
    await user.type(screen.getByTestId("login-totp-code"), "000000");
    await user.click(screen.getByTestId("login-totp-submit"));

    await waitFor(() => expect(screen.getByTestId("login-totp-submit")).toBeEnabled());
    expect(screen.getByTestId("login-totp-code")).toBeInTheDocument();
    expect(replaceMock).not.toHaveBeenCalled();
  });

  it("goes back to the password fields", async () => {
    const { user } = await reachCodeStep({ mode: "verify" });
    await user.click(screen.getByTestId("login-totp-back"));
    expect(screen.getByTestId("login-password")).toBeInTheDocument();
  });
});
