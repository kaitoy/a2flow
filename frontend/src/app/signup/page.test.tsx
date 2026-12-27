import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { useRouter } from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { en } from "@/i18n/messages/en";
import type { CaptchaPublicConfig } from "@/lib/api";
import { envelope, envelopeErr } from "@/test/msw/envelope";
import { server } from "@/test/msw/server";
import { makeStore, render } from "@/test/test-utils";
import SignupPage from "./page";

const BASE = "http://localhost:8000/api/v1/auth";

/** Answer the login-options call with sign-up offered or not and optional CAPTCHA config. */
function offerSignup(signup: boolean, captcha: CaptchaPublicConfig | null = null) {
  server.use(
    http.get(`${BASE}/login-options`, () =>
      envelope({ tenantName: null, sso: false, signup, captcha })
    )
  );
}

/** Fill in all required sign-up fields. */
async function fillForm(user: ReturnType<typeof userEvent.setup>) {
  await user.type(await screen.findByTestId("signup-email"), "new@example.com");
  await user.type(screen.getByTestId("signup-username"), "newbie");
  await user.type(screen.getByTestId("signup-firstName"), "New");
  await user.type(screen.getByTestId("signup-lastName"), "Bie");
  await user.type(screen.getByTestId("signup-password"), "a-long-password-1");
}

describe("SignupPage", () => {
  let replaceMock = vi.fn<(href: string) => void>();
  beforeEach(() => {
    replaceMock = vi.fn<(href: string) => void>();
    vi.mocked(useRouter).mockReturnValue({
      push: vi.fn(),
      replace: replaceMock,
      back: vi.fn(),
      forward: vi.fn(),
      bfcacheId: "",
      prefetch: vi.fn(),
      refresh: vi.fn(),
    });
  });

  afterEach(() => {
    delete window.turnstile;
    delete window.hcaptcha;
    delete window.grecaptcha;
  });

  it("sends the visitor to /login when sign-up is not offered", async () => {
    offerSignup(false);
    render(<SignupPage />);
    await waitFor(() => expect(replaceMock).toHaveBeenCalledWith("/login"));
    expect(screen.queryByTestId("signup-email")).not.toBeInTheDocument();
  });

  it("submits the form and asks the visitor to check their email", async () => {
    offerSignup(true);
    const user = userEvent.setup();
    let body: Record<string, unknown> | undefined;
    server.use(
      http.post(`${BASE}/signup`, async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return envelope(null);
      })
    );

    render(<SignupPage />);
    await fillForm(user);
    await user.click(screen.getByTestId("signup-submit"));

    expect(await screen.findByTestId("signup-sent")).toHaveTextContent("new@example.com");
    expect(body).toEqual({
      email: "new@example.com",
      username: "newbie",
      firstName: "New",
      lastName: "Bie",
      password: "a-long-password-1",
    });
  });

  it.each([422, 429])(
    "gates submit on Turnstile token, sends captchaToken, and resets after HTTP %i failure",
    async (status) => {
      let emitToken: ((token: string) => void) | undefined;
      const resetMock = vi.fn();
      window.turnstile = {
        render: vi.fn((_el: HTMLElement, opts: Record<string, unknown>) => {
          emitToken = opts.callback as (token: string) => void;
          return "ts-signup";
        }),
        reset: resetMock,
        remove: vi.fn(),
      };

      offerSignup(true, { provider: "turnstile", siteKey: "pk-test", recaptchaMode: null });
      const user = userEvent.setup();
      let attempts = 0;
      const bodies: Record<string, unknown>[] = [];
      server.use(
        http.post(`${BASE}/signup`, async ({ request }) => {
          attempts += 1;
          bodies.push((await request.json()) as Record<string, unknown>);
          if (attempts === 1) {
            return envelopeErr("CAPTCHA_FAILED", "CAPTCHA verification failed", status);
          }
          return envelope(null);
        })
      );

      render(<SignupPage />);
      await fillForm(user);
      const submit = screen.getByTestId("signup-submit");
      expect(submit).toBeDisabled();

      await waitFor(() => expect(emitToken).toBeDefined());
      act(() => emitToken?.("tok-123"));
      expect(submit).toBeEnabled();

      await user.click(submit);
      await waitFor(() => expect(resetMock).toHaveBeenCalledWith("ts-signup"));
      expect(submit).toBeDisabled();
      expect(bodies[0]).toEqual({
        email: "new@example.com",
        username: "newbie",
        firstName: "New",
        lastName: "Bie",
        password: "a-long-password-1",
        captchaToken: "tok-123",
      });

      act(() => emitToken?.("tok-456"));
      expect(submit).toBeEnabled();
      await user.click(submit);
      expect(await screen.findByTestId("signup-sent")).toHaveTextContent("new@example.com");
      expect(bodies[1].captchaToken).toBe("tok-456");
    }
  );

  it("executes reCAPTCHA Enterprise score mode on submit and sends captchaToken", async () => {
    const executeMock = vi.fn().mockResolvedValue("score-tok");
    window.grecaptcha = {
      enterprise: {
        ready: vi.fn((cb: () => void) => cb()),
        render: vi.fn(),
        reset: vi.fn(),
        execute: executeMock,
      },
    };

    offerSignup(true, {
      provider: "recaptcha_enterprise",
      siteKey: "rc-key",
      recaptchaMode: "score",
    });
    const user = userEvent.setup();
    let body: Record<string, unknown> | undefined;
    server.use(
      http.post(`${BASE}/signup`, async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return envelope(null);
      })
    );

    render(<SignupPage />);
    await fillForm(user);
    const submit = screen.getByTestId("signup-submit");
    expect(submit).toBeEnabled();
    expect(screen.queryByTestId("captcha-container")).not.toBeInTheDocument();

    await user.click(submit);
    expect(await screen.findByTestId("signup-sent")).toHaveTextContent("new@example.com");
    expect(executeMock).toHaveBeenCalledWith("rc-key", { action: "signup" });
    expect(body).toEqual({
      email: "new@example.com",
      username: "newbie",
      firstName: "New",
      lastName: "Bie",
      password: "a-long-password-1",
      captchaToken: "score-tok",
    });
  });

  it("aborts signup, shows error toast, and recovers submit button when score execute() rejects", async () => {
    const executeMock = vi.fn().mockRejectedValue(new Error("boom"));
    window.grecaptcha = {
      enterprise: {
        ready: vi.fn((cb: () => void) => cb()),
        render: vi.fn(),
        reset: vi.fn(),
        execute: executeMock,
      },
    };

    offerSignup(true, {
      provider: "recaptcha_enterprise",
      siteKey: "rc-key",
      recaptchaMode: "score",
    });
    const user = userEvent.setup();
    const signupSpy = vi.fn();
    server.use(
      http.post(`${BASE}/signup`, () => {
        signupSpy();
        return envelope(null);
      })
    );

    const store = makeStore();
    render(<SignupPage />, { store });
    await fillForm(user);
    const submit = screen.getByTestId("signup-submit");
    expect(submit).toBeEnabled();

    await user.click(submit);
    await waitFor(() =>
      expect(store.getState().toast.items).toEqual(
        expect.arrayContaining([
          expect.objectContaining({
            variant: "error",
            message: en["signup.captcha.loadError"],
          }),
        ])
      )
    );
    expect(signupSpy).not.toHaveBeenCalled();
    expect(submit).toBeEnabled();
  });
});
