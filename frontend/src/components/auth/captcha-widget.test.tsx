import { act, screen, waitFor } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { en } from "@/i18n/messages/en";
import { render } from "@/test/test-utils";
import { CaptchaWidget, type CaptchaWidgetHandle } from "./captcha-widget";

type WidgetCallbacks = {
  sitekey: string;
  theme: "light" | "dark";
  action?: string;
  callback: (token: string) => void;
  "expired-callback": () => void;
  "error-callback": () => void;
};

describe("CaptchaWidget", () => {
  beforeEach(() => {
    document.documentElement.dataset.theme = "light";
  });

  afterEach(() => {
    delete window.turnstile;
    delete window.hcaptcha;
    delete window.grecaptcha;
    document.head.querySelectorAll("script").forEach((s) => {
      s.remove();
    });
    document.documentElement.dataset.theme = "light";
  });

  it("renders Turnstile, propagates token/expiry/error, resets on resetKey, and removes on unmount", async () => {
    let captured: WidgetCallbacks | undefined;
    const renderMock = vi.fn((_el: HTMLElement, opts: WidgetCallbacks) => {
      captured = opts;
      return "ts-1";
    });
    const resetMock = vi.fn();
    const removeMock = vi.fn();
    window.turnstile = { render: renderMock, reset: resetMock, remove: removeMock };
    document.documentElement.dataset.theme = "dark";

    const onTokenChange = vi.fn();
    const { rerender, unmount } = render(
      <CaptchaWidget
        config={{ provider: "turnstile", siteKey: "ts-key", recaptchaMode: null }}
        onTokenChange={onTokenChange}
        resetKey={0}
      />
    );

    await waitFor(() => expect(renderMock).toHaveBeenCalledTimes(1));
    expect(captured?.sitekey).toBe("ts-key");
    expect(captured?.theme).toBe("dark");

    act(() => captured?.callback("tok-ts"));
    expect(onTokenChange).toHaveBeenLastCalledWith("tok-ts");

    act(() => captured?.["expired-callback"]());
    expect(onTokenChange).toHaveBeenLastCalledWith(null);

    act(() => captured?.callback("tok-ts-2"));
    act(() => captured?.["error-callback"]());
    expect(onTokenChange).toHaveBeenLastCalledWith(null);

    rerender(
      <CaptchaWidget
        config={{ provider: "turnstile", siteKey: "ts-key", recaptchaMode: null }}
        onTokenChange={onTokenChange}
        resetKey={1}
      />
    );
    expect(resetMock).toHaveBeenCalledWith("ts-1");

    unmount();
    expect(removeMock).toHaveBeenCalledWith("ts-1");
  });

  it("renders hCaptcha, propagates token/expiry/error, resets on resetKey, and removes on unmount", async () => {
    let captured: WidgetCallbacks | undefined;
    const renderMock = vi.fn((_el: HTMLElement, opts: WidgetCallbacks) => {
      captured = opts;
      return "hc-1";
    });
    const resetMock = vi.fn();
    const removeMock = vi.fn();
    window.hcaptcha = { render: renderMock, reset: resetMock, remove: removeMock };

    const onTokenChange = vi.fn();
    const { rerender, unmount } = render(
      <CaptchaWidget
        config={{ provider: "hcaptcha", siteKey: "hc-key", recaptchaMode: null }}
        onTokenChange={onTokenChange}
        resetKey={0}
      />
    );

    await waitFor(() => expect(renderMock).toHaveBeenCalledTimes(1));
    expect(captured?.sitekey).toBe("hc-key");
    expect(captured?.theme).toBe("light");

    act(() => captured?.callback("tok-hc"));
    expect(onTokenChange).toHaveBeenLastCalledWith("tok-hc");

    act(() => captured?.["expired-callback"]());
    expect(onTokenChange).toHaveBeenLastCalledWith(null);

    act(() => captured?.callback("tok-hc-2"));
    act(() => captured?.["error-callback"]());
    expect(onTokenChange).toHaveBeenLastCalledWith(null);

    rerender(
      <CaptchaWidget
        config={{ provider: "hcaptcha", siteKey: "hc-key", recaptchaMode: null }}
        onTokenChange={onTokenChange}
        resetKey={1}
      />
    );
    expect(resetMock).toHaveBeenCalledWith("hc-1");

    unmount();
    expect(removeMock).toHaveBeenCalledWith("hc-1");
  });

  it("renders reCAPTCHA Enterprise checkbox with action signup and resets on resetKey", async () => {
    let captured: WidgetCallbacks | undefined;
    const readyMock = vi.fn((cb: () => void) => cb());
    const renderMock = vi.fn((_el: HTMLElement, opts: WidgetCallbacks) => {
      captured = opts;
      return 7;
    });
    const resetMock = vi.fn();
    const executeMock = vi.fn();
    window.grecaptcha = {
      enterprise: {
        ready: readyMock,
        render: renderMock,
        reset: resetMock,
        execute: executeMock,
      },
    };

    const onTokenChange = vi.fn();
    const { rerender, unmount } = render(
      <CaptchaWidget
        config={{
          provider: "recaptcha_enterprise",
          siteKey: "rc-checkbox-key",
          recaptchaMode: "checkbox",
        }}
        onTokenChange={onTokenChange}
        resetKey={0}
      />
    );

    await waitFor(() => expect(renderMock).toHaveBeenCalledTimes(1));
    expect(readyMock).toHaveBeenCalled();
    expect(captured?.sitekey).toBe("rc-checkbox-key");
    expect(captured?.action).toBe("signup");
    expect(captured?.theme).toBe("light");

    act(() => captured?.callback("tok-rc"));
    expect(onTokenChange).toHaveBeenLastCalledWith("tok-rc");

    act(() => captured?.["expired-callback"]());
    expect(onTokenChange).toHaveBeenLastCalledWith(null);

    act(() => captured?.callback("tok-rc-2"));
    act(() => captured?.["error-callback"]());
    expect(onTokenChange).toHaveBeenLastCalledWith(null);

    rerender(
      <CaptchaWidget
        config={{
          provider: "recaptcha_enterprise",
          siteKey: "rc-checkbox-key",
          recaptchaMode: "checkbox",
        }}
        onTokenChange={onTokenChange}
        resetKey={1}
      />
    );
    expect(resetMock).toHaveBeenCalledWith(7);

    unmount();
  });

  it("renders no checkbox in reCAPTCHA Enterprise score mode and executes imperatively", async () => {
    const readyMock = vi.fn((cb: () => void) => cb());
    const renderMock = vi.fn();
    const executeMock = vi.fn().mockResolvedValue("score-tok-42");
    window.grecaptcha = {
      enterprise: {
        ready: readyMock,
        render: renderMock,
        reset: vi.fn(),
        execute: executeMock,
      },
    };

    const ref = createRef<CaptchaWidgetHandle>();
    render(
      <CaptchaWidget
        ref={ref}
        config={{
          provider: "recaptcha_enterprise",
          siteKey: "rc-score-key",
          recaptchaMode: "score",
        }}
        onTokenChange={vi.fn()}
        resetKey={0}
      />
    );

    expect(screen.queryByTestId("captcha-container")).not.toBeInTheDocument();
    expect(renderMock).not.toHaveBeenCalled();

    const token = await ref.current?.execute();
    expect(token).toBe("score-tok-42");
    expect(executeMock).toHaveBeenCalledWith("rc-score-key", { action: "signup" });
  });

  it("shows inline load error when script loading fails and allows retry", async () => {
    const appended: HTMLScriptElement[] = [];
    const appendSpy = vi.spyOn(document.head, "appendChild").mockImplementation((node) => {
      if (node instanceof HTMLScriptElement) appended.push(node);
      return node;
    });

    try {
      const onTokenChange = vi.fn();
      const first = render(
        <CaptchaWidget
          config={{ provider: "turnstile", siteKey: "ts-key", recaptchaMode: null }}
          onTokenChange={onTokenChange}
          resetKey={0}
        />
      );

      expect(appended).toHaveLength(1);
      const script = appended[0];
      expect(script.src).toBe(
        "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit"
      );
      expect(script.async).toBe(true);
      expect(script.defer).toBe(true);
      const removeSpy = vi.spyOn(script, "remove");

      await act(async () => {
        script.dispatchEvent(new Event("error"));
      });

      expect(removeSpy).toHaveBeenCalledTimes(1);
      expect(await screen.findByTestId("captcha-load-error")).toHaveTextContent(
        en["signup.captcha.loadError"]
      );
      first.unmount();

      // Failed entry must be removed from cache so a subsequent mount injects a fresh script.
      const second = render(
        <CaptchaWidget
          config={{ provider: "turnstile", siteKey: "ts-key", recaptchaMode: null }}
          onTokenChange={onTokenChange}
          resetKey={0}
        />
      );
      expect(appended).toHaveLength(2);
      const retryScript = appended[1];
      expect(retryScript).not.toBe(script);
      expect(retryScript.src).toBe(
        "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit"
      );

      // Settle the retry script cleanly so no pending promise remains in the loader cache.
      await act(async () => {
        retryScript.dispatchEvent(new Event("error"));
      });
      second.unmount();
    } finally {
      appendSpy.mockRestore();
    }
  });

  it("deduplicates concurrent script loads for the same provider URL", async () => {
    const appended: HTMLScriptElement[] = [];
    const appendSpy = vi.spyOn(document.head, "appendChild").mockImplementation((node) => {
      if (node instanceof HTMLScriptElement) appended.push(node);
      return node;
    });

    try {
      const renderMock = vi.fn(() => "hc-dup");
      render(
        <>
          <CaptchaWidget
            config={{ provider: "hcaptcha", siteKey: "hc-key", recaptchaMode: null }}
            onTokenChange={vi.fn()}
            resetKey={0}
          />
          <CaptchaWidget
            config={{ provider: "hcaptcha", siteKey: "hc-key", recaptchaMode: null }}
            onTokenChange={vi.fn()}
            resetKey={0}
          />
        </>
      );

      expect(appended).toHaveLength(1);
      expect(appended[0].src).toBe("https://js.hcaptcha.com/1/api.js?render=explicit");

      window.hcaptcha = { render: renderMock, reset: vi.fn(), remove: vi.fn() };
      await act(async () => {
        appended[0].dispatchEvent(new Event("load"));
      });

      await waitFor(() => expect(renderMock).toHaveBeenCalledTimes(2));
    } finally {
      appendSpy.mockRestore();
    }
  });
});
