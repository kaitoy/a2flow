/** @module CaptchaWidget — Provider-agnostic sign-up CAPTCHA widget and script loader. */
"use client";

import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import { useT } from "@/i18n/provider";
import type { CaptchaPublicConfig } from "@/lib/api";

/** Action name expected by the backend for reCAPTCHA Enterprise sign-up assessments. */
const RECAPTCHA_SIGNUP_ACTION = "signup";

/** Opaque handle returned by Turnstile, hCaptcha, and reCAPTCHA Enterprise `render()`. */
type CaptchaWidgetId = string | number;

interface TurnstileApi {
  render(container: HTMLElement, options: Record<string, unknown>): CaptchaWidgetId;
  reset(widgetId?: CaptchaWidgetId): void;
  remove(widgetId?: CaptchaWidgetId): void;
}

interface HCaptchaApi {
  render(container: HTMLElement, options: Record<string, unknown>): CaptchaWidgetId;
  reset(widgetId?: CaptchaWidgetId): void;
  remove(widgetId?: CaptchaWidgetId): void;
}

interface RecaptchaEnterpriseApi {
  ready(callback: () => void): void;
  render?(container: HTMLElement, options: Record<string, unknown>): CaptchaWidgetId;
  reset?(widgetId?: CaptchaWidgetId): void;
  execute?(siteKey: string, options: { action: string }): Promise<string>;
}

declare global {
  interface Window {
    turnstile?: TurnstileApi;
    hcaptcha?: HCaptchaApi;
    grecaptcha?: {
      enterprise?: RecaptchaEnterpriseApi;
    };
  }
}

/** Imperative handle exposed by {@link CaptchaWidget} for score-based execution. */
export interface CaptchaWidgetHandle {
  /** Execute a score-based reCAPTCHA Enterprise challenge and resolve with its token. */
  execute: () => Promise<string>;
}

/** Props for {@link CaptchaWidget}. */
export interface CaptchaWidgetProps {
  /** Public CAPTCHA configuration returned by `getLoginOptions`. */
  config: CaptchaPublicConfig;
  /** Called with a solved token, or `null` when the token expires, errors, or resets. */
  onTokenChange: (token: string | null) => void;
  /** Increment to reset a visible widget after a single-use token is consumed or rejected. */
  resetKey: number;
}

const scriptPromises = new Map<string, Promise<void>>();

/** Read the current document theme matching A2Flow's `data-theme` attribute. */
function readDocumentTheme(): "dark" | "light" {
  if (typeof document === "undefined") return "light";
  return document.documentElement.dataset.theme === "dark" ? "dark" : "light";
}

/** Return the script URL required for the active CAPTCHA provider and mode. */
function getScriptUrl(config: CaptchaPublicConfig): string {
  switch (config.provider) {
    case "turnstile":
      return "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
    case "hcaptcha":
      return "https://js.hcaptcha.com/1/api.js?render=explicit";
    case "recaptcha_enterprise":
      return config.recaptchaMode === "score"
        ? `https://www.google.com/recaptcha/enterprise.js?render=${encodeURIComponent(config.siteKey)}`
        : "https://www.google.com/recaptcha/enterprise.js?render=explicit";
  }
}

/** Check whether the expected global provider API is already available on `window`. */
function isProviderReady(config: CaptchaPublicConfig): boolean {
  if (typeof window === "undefined") return false;
  switch (config.provider) {
    case "turnstile":
      return typeof window.turnstile?.render === "function";
    case "hcaptcha":
      return typeof window.hcaptcha?.render === "function";
    case "recaptcha_enterprise":
      return typeof window.grecaptcha?.enterprise?.ready === "function";
  }
}

/**
 * Load an external script URL once across mounts. Failed entries are evicted
 * from the cache and their `<script>` node is removed so subsequent retries work.
 */
function loadScript(src: string): Promise<void> {
  const existing = scriptPromises.get(src);
  if (existing) return existing;

  const promise = new Promise<void>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = src;
    script.async = true;
    script.defer = true;
    script.addEventListener("load", () => resolve(), { once: true });
    script.addEventListener(
      "error",
      () => {
        scriptPromises.delete(src);
        script.remove();
        reject(new Error(`Failed to load CAPTCHA script: ${src}`));
      },
      { once: true }
    );
    document.head.appendChild(script);
  });

  scriptPromises.set(src, promise);
  return promise;
}

/** Ensure the active CAPTCHA provider script is loaded and its global API exists. */
async function ensureProviderLoaded(config: CaptchaPublicConfig): Promise<void> {
  if (isProviderReady(config)) return;
  const src = getScriptUrl(config);
  await loadScript(src);
  if (!isProviderReady(config)) {
    for (const script of document.head.querySelectorAll("script")) {
      if (script.src === src) script.remove();
    }
    scriptPromises.delete(src);
    throw new Error(`CAPTCHA provider ${config.provider} did not initialize`);
  }
}

/** Remove or clear a previously rendered widget instance. */
function teardownWidget(
  provider: CaptchaPublicConfig["provider"],
  widgetId: CaptchaWidgetId,
  container: HTMLDivElement | null
): void {
  if (provider === "turnstile") {
    window.turnstile?.remove(widgetId);
  } else if (provider === "hcaptcha") {
    window.hcaptcha?.remove(widgetId);
  } else if (container) {
    container.innerHTML = "";
  }
}

/**
 * Renders the configured sign-up CAPTCHA provider without bundling vendor SDKs.
 *
 * Supports Cloudflare Turnstile, hCaptcha, Google Cloud reCAPTCHA Enterprise
 * checkbox mode, and reCAPTCHA Enterprise score mode (triggered imperatively
 * via {@link CaptchaWidgetHandle.execute}).
 */
export const CaptchaWidget = forwardRef<CaptchaWidgetHandle, CaptchaWidgetProps>(
  function CaptchaWidget({ config, onTokenChange, resetKey }, ref) {
    const t = useT();
    const containerRef = useRef<HTMLDivElement | null>(null);
    const widgetIdRef = useRef<CaptchaWidgetId | null>(null);
    const onTokenChangeRef = useRef(onTokenChange);
    const lastResetKeyRef = useRef(resetKey);
    const [loadError, setLoadError] = useState(false);

    onTokenChangeRef.current = onTokenChange;

    const { provider, siteKey, recaptchaMode } = config;
    const isScoreMode = provider === "recaptcha_enterprise" && recaptchaMode === "score";

    useImperativeHandle(
      ref,
      () => ({
        async execute(): Promise<string> {
          if (!isScoreMode) {
            throw new Error("execute() is only supported for reCAPTCHA Enterprise score mode");
          }
          try {
            await ensureProviderLoaded({ provider, siteKey, recaptchaMode });
            const enterprise = window.grecaptcha?.enterprise;
            if (!enterprise) {
              throw new Error("reCAPTCHA Enterprise API unavailable");
            }
            const token = await new Promise<string>((resolve, reject) => {
              enterprise.ready(() => {
                Promise.resolve()
                  .then(() => {
                    const current = window.grecaptcha?.enterprise ?? enterprise;
                    if (typeof current.execute !== "function") {
                      throw new Error("reCAPTCHA Enterprise execute() unavailable");
                    }
                    return current.execute(siteKey, { action: RECAPTCHA_SIGNUP_ACTION });
                  })
                  .then((value) => {
                    if (typeof value !== "string" || value.length === 0) {
                      reject(new Error("Empty CAPTCHA token"));
                    } else {
                      resolve(value);
                    }
                  }, reject);
              });
            });
            setLoadError(false);
            return token;
          } catch (error) {
            setLoadError(true);
            throw error;
          }
        },
      }),
      [isScoreMode, provider, recaptchaMode, siteKey]
    );

    useEffect(() => {
      let cancelled = false;
      const activeConfig: CaptchaPublicConfig = { provider, siteKey, recaptchaMode };
      const container = containerRef.current;

      setLoadError(false);

      ensureProviderLoaded(activeConfig)
        .then(() => {
          if (cancelled) return;
          if (isScoreMode || !container) return;

          const baseOptions: Record<string, unknown> = {
            sitekey: siteKey,
            theme: readDocumentTheme(),
            callback: (token: string) => onTokenChangeRef.current(token),
            "expired-callback": () => onTokenChangeRef.current(null),
            "error-callback": () => onTokenChangeRef.current(null),
          };

          if (provider === "turnstile" && window.turnstile) {
            widgetIdRef.current = window.turnstile.render(container, baseOptions);
          } else if (provider === "hcaptcha" && window.hcaptcha) {
            widgetIdRef.current = window.hcaptcha.render(container, baseOptions);
          } else if (provider === "recaptcha_enterprise" && window.grecaptcha?.enterprise) {
            const enterprise = window.grecaptcha.enterprise;
            enterprise.ready(() => {
              if (cancelled || !containerRef.current) return;
              const current = window.grecaptcha?.enterprise ?? enterprise;
              if (typeof current.render !== "function") {
                setLoadError(true);
                return;
              }
              try {
                widgetIdRef.current = current.render(containerRef.current, {
                  ...baseOptions,
                  action: RECAPTCHA_SIGNUP_ACTION,
                });
              } catch {
                setLoadError(true);
              }
            });
          } else {
            setLoadError(true);
          }
        })
        .catch(() => {
          if (!cancelled) setLoadError(true);
        });

      return () => {
        cancelled = true;
        if (widgetIdRef.current !== null) {
          teardownWidget(provider, widgetIdRef.current, container);
          widgetIdRef.current = null;
        }
      };
    }, [isScoreMode, provider, recaptchaMode, siteKey]);

    useEffect(() => {
      if (resetKey === lastResetKeyRef.current) return;
      lastResetKeyRef.current = resetKey;
      if (isScoreMode) return;

      const widgetId = widgetIdRef.current;
      if (widgetId !== null) {
        if (provider === "turnstile") {
          window.turnstile?.reset(widgetId);
        } else if (provider === "hcaptcha") {
          window.hcaptcha?.reset(widgetId);
        } else if (provider === "recaptcha_enterprise") {
          window.grecaptcha?.enterprise?.reset?.(widgetId);
        }
      }
      onTokenChangeRef.current(null);
    }, [isScoreMode, provider, resetKey]);

    if (isScoreMode) {
      return loadError ? (
        <p role="alert" data-testid="captcha-load-error" className="text-center text-xs text-error">
          {t("signup.captcha.loadError")}
        </p>
      ) : null;
    }

    return (
      <div className="flex flex-col items-center gap-2" data-testid="captcha-widget">
        <div ref={containerRef} data-testid="captcha-container" />
        {loadError && (
          <p
            role="alert"
            data-testid="captcha-load-error"
            className="text-center text-xs text-error"
          >
            {t("signup.captcha.loadError")}
          </p>
        )}
      </div>
    );
  }
);
