/**
 * @module CaptchaSettingsFields — Schema helpers and field set for self-service
 * sign-up CAPTCHA protection on the System Settings page.
 */
"use client";

import type { UseFormRegisterReturn } from "react-hook-form";
import { z } from "zod";
import { FormField } from "@/components/admin/form-field";
import { Input } from "@/components/ui/input";
import { PasswordInput } from "@/components/ui/password-input";
import { SegmentedControl, type SegmentedOption } from "@/components/ui/segmented-control";
import { Select, type SelectOption } from "@/components/ui/select";
import { zSystemSettingsUpdate } from "@/generated/api/zod.gen";
import { useT } from "@/i18n/provider";
import type {
  CaptchaProvider,
  RecaptchaMode,
  SystemSettings,
  SystemSettingsUpdate,
} from "@/lib/api";

/**
 * Zod shape for the sign-up CAPTCHA fields, held as plain strings in the form
 * (empty meaning "unset"). Spread into the System Settings page schema.
 */
export const captchaShape = {
  captchaProvider: z.enum(["none", "turnstile", "hcaptcha", "recaptcha_enterprise"]),
  captchaSiteKey: z.string(),
  captchaSecretKey: z.string(),
  captchaProjectId: z.string(),
  captchaRecaptchaMode: z.enum(["checkbox", "score"]),
  captchaMinScore: z.string(),
};

/** Form values for {@link captchaShape}. */
export type CaptchaFormValues = z.infer<z.ZodObject<typeof captchaShape>>;

/** Stored CAPTCHA fields from the System Settings read model. */
export type StoredCaptcha = Pick<
  Partial<SystemSettings>,
  | "captchaProvider"
  | "captchaSiteKey"
  | "captchaProjectId"
  | "captchaRecaptchaMode"
  | "captchaMinScore"
>;

/** CAPTCHA fields of a System Settings PATCH request body. */
export type CaptchaBody = Pick<
  SystemSettingsUpdate,
  | "captchaProvider"
  | "captchaSiteKey"
  | "captchaSecretKey"
  | "captchaProjectId"
  | "captchaRecaptchaMode"
  | "captchaMinScore"
>;

/** Options controlling {@link refineCaptcha} validation rules. */
export interface RefineCaptchaOptions {
  /** Whether a CAPTCHA secret key or API key is already stored on the server. */
  secretSaved: boolean;
  /** The CAPTCHA provider currently stored on the server. */
  savedProvider: CaptchaProvider;
}

/** Default empty CAPTCHA form values, used when initializing or clearing the section. */
export const EMPTY_CAPTCHA_VALUES: CaptchaFormValues = {
  captchaProvider: "none",
  captchaSiteKey: "",
  captchaSecretKey: "",
  captchaProjectId: "",
  captchaRecaptchaMode: "checkbox",
  captchaMinScore: "0.5",
};

/**
 * PATCH body for "Clear CAPTCHA settings": disables CAPTCHA, wipes stored keys
 * and project ID, and resets reCAPTCHA Enterprise options to their defaults.
 */
export const CLEARED_CAPTCHA_BODY: SystemSettingsUpdate = {
  captchaProvider: "none",
  captchaSiteKey: null,
  captchaSecretKey: null,
  captchaProjectId: null,
  captchaRecaptchaMode: "checkbox",
  captchaMinScore: 0.5,
};

/** Provider choices offered in the Select dropdown; labels are catalog keys. */
const PROVIDER_OPTIONS: SelectOption[] = [
  { value: "none", label: "systemSettings.captcha.providerNone" },
  { value: "turnstile", label: "systemSettings.captcha.providerTurnstile" },
  { value: "hcaptcha", label: "systemSettings.captcha.providerHcaptcha" },
  {
    value: "recaptcha_enterprise",
    label: "systemSettings.captcha.providerRecaptchaEnterprise",
  },
];

/** reCAPTCHA Enterprise key type choices; labels are catalog keys. */
const RECAPTCHA_MODE_OPTIONS: ReadonlyArray<SegmentedOption<RecaptchaMode>> = [
  { value: "checkbox", label: "systemSettings.captcha.recaptchaModeCheckbox" },
  { value: "score", label: "systemSettings.captcha.recaptchaModeScore" },
];

/**
 * Convert stored CAPTCHA settings into form values. The secret key / API key
 * always starts blank because it is write-only.
 *
 * @param stored - Stored System Settings record (or partial record).
 * @returns Form values for the CAPTCHA fields.
 */
export function toCaptchaFormValues(stored: StoredCaptcha): CaptchaFormValues {
  return {
    captchaProvider: stored.captchaProvider ?? "none",
    captchaSiteKey: stored.captchaSiteKey ?? "",
    captchaSecretKey: "",
    captchaProjectId: stored.captchaProjectId ?? "",
    captchaRecaptchaMode: stored.captchaRecaptchaMode ?? "checkbox",
    captchaMinScore: String(stored.captchaMinScore ?? 0.5),
  };
}

/**
 * Convert CAPTCHA form values into PATCH body fields. Blank text fields are
 * sent as `null` so clearing them takes effect, while a blank secret key / API
 * key is omitted so the server keeps the encrypted value it already holds.
 *
 * @param values - Validated CAPTCHA form values.
 * @returns The CAPTCHA fields of the System Settings PATCH body.
 */
export function toCaptchaBody(values: CaptchaFormValues): CaptchaBody {
  const minScoreRaw = values.captchaMinScore.trim();
  const minScoreNum = Number(minScoreRaw);
  const captchaMinScore =
    minScoreRaw !== "" && Number.isFinite(minScoreNum) && minScoreNum >= 0 && minScoreNum <= 1
      ? minScoreNum
      : 0.5;

  const body: CaptchaBody = {
    captchaProvider: values.captchaProvider,
    captchaSiteKey: values.captchaSiteKey.trim() || null,
    captchaProjectId: values.captchaProjectId.trim() || null,
    captchaRecaptchaMode: values.captchaRecaptchaMode,
    captchaMinScore,
  };
  if (values.captchaSecretKey.trim() !== "") {
    body.captchaSecretKey = values.captchaSecretKey;
  }
  return body;
}

/**
 * Validate cross-field CAPTCHA rules, mirroring `SystemSettingsService` on the
 * backend:
 * - When `captchaProvider` is `"none"`, no provider-specific fields are required.
 * - Active providers require a site key and either a new secret/API key or an
 *   already-saved key for the same provider.
 * - Switching directly between two different active providers requires a new
 *   secret/API key (the saved credential belongs to the previous provider).
 * - Google Cloud reCAPTCHA Enterprise additionally requires a project ID and,
 *   in `"score"` mode, a minimum score in `[0, 1]`.
 *
 * @param values - The CAPTCHA fields of the form.
 * @param options - Stored secret flag and currently saved provider.
 * @param ctx - Zod refinement context to report issues on.
 */
export function refineCaptcha(
  values: CaptchaFormValues,
  { secretSaved, savedProvider }: RefineCaptchaOptions,
  ctx: z.RefinementCtx
): void {
  const provider = values.captchaProvider;
  if (provider === "none") return;

  const isRecaptcha = provider === "recaptcha_enterprise";
  const switchingProvider = savedProvider !== "none" && provider !== savedProvider;

  const siteKey = values.captchaSiteKey.trim();
  if (siteKey === "") {
    ctx.addIssue({
      code: "custom",
      path: ["captchaSiteKey"],
      message: "systemSettings.captcha.siteKeyRequired",
    });
  } else {
    const result = zSystemSettingsUpdate.shape.captchaSiteKey.safeParse(siteKey);
    if (!result.success) {
      ctx.addIssue({
        code: "custom",
        path: ["captchaSiteKey"],
        message: result.error.issues[0].message,
      });
    }
  }

  const secretKey = values.captchaSecretKey.trim();
  if (secretKey !== "") {
    const result = zSystemSettingsUpdate.shape.captchaSecretKey.safeParse(values.captchaSecretKey);
    if (!result.success) {
      ctx.addIssue({
        code: "custom",
        path: ["captchaSecretKey"],
        message: result.error.issues[0].message,
      });
    }
  } else if (switchingProvider) {
    ctx.addIssue({
      code: "custom",
      path: ["captchaSecretKey"],
      message: isRecaptcha
        ? "systemSettings.captcha.apiKeyRequiredOnSwitch"
        : "systemSettings.captcha.secretKeyRequiredOnSwitch",
    });
  } else if (!secretSaved || values.captchaSecretKey !== "") {
    ctx.addIssue({
      code: "custom",
      path: ["captchaSecretKey"],
      message: isRecaptcha
        ? "systemSettings.captcha.apiKeyRequired"
        : "systemSettings.captcha.secretKeyRequired",
    });
  }

  if (!isRecaptcha) return;

  const projectId = values.captchaProjectId.trim();
  if (projectId === "") {
    ctx.addIssue({
      code: "custom",
      path: ["captchaProjectId"],
      message: "systemSettings.captcha.projectIdRequired",
    });
  } else {
    const result = zSystemSettingsUpdate.shape.captchaProjectId.safeParse(projectId);
    if (!result.success) {
      ctx.addIssue({
        code: "custom",
        path: ["captchaProjectId"],
        message: result.error.issues[0].message,
      });
    }
  }

  if (values.captchaRecaptchaMode === "score") {
    const raw = values.captchaMinScore.trim();
    const score = Number(raw);
    if (raw === "" || !Number.isFinite(score) || score < 0 || score > 1) {
      ctx.addIssue({
        code: "custom",
        path: ["captchaMinScore"],
        message: "systemSettings.captcha.minScoreRange",
      });
    }
  }
}

/** Props for {@link CaptchaSettingsFields}. */
export interface CaptchaSettingsFieldsProps {
  /** Currently selected CAPTCHA provider. */
  provider: CaptchaProvider;
  /** Called when the admin selects a different provider. */
  onProviderChange: (provider: CaptchaProvider) => void;
  /** `register("captchaSiteKey")` from the page's `useForm`. */
  siteKey: UseFormRegisterReturn;
  /** `register("captchaSecretKey")` from the page's `useForm`. */
  secretKey: UseFormRegisterReturn;
  /** `register("captchaProjectId")` from the page's `useForm`. */
  projectId: UseFormRegisterReturn;
  /** Currently selected reCAPTCHA Enterprise key type. */
  recaptchaMode: RecaptchaMode;
  /** Called when the admin switches between Checkbox and Score-based. */
  onRecaptchaModeChange: (mode: RecaptchaMode) => void;
  /** `register("captchaMinScore")` from the page's `useForm`. */
  minScore: UseFormRegisterReturn;
  /** Whether a CAPTCHA secret key or API key is already saved on the server. */
  secretSaved: boolean;
  /** The CAPTCHA provider currently saved on the server. */
  savedProvider: CaptchaProvider;
  /** Validation error messages keyed by field name. */
  errors: {
    captchaSiteKey?: string;
    captchaSecretKey?: string;
    captchaProjectId?: string;
    captchaMinScore?: string;
  };
}

/**
 * The "Sign-up CAPTCHA" section heading, provider picker, and conditional
 * fields for Cloudflare Turnstile, hCaptcha, or Google Cloud reCAPTCHA
 * Enterprise.
 */
export function CaptchaSettingsFields({
  provider,
  onProviderChange,
  siteKey,
  secretKey,
  projectId,
  recaptchaMode,
  onRecaptchaModeChange,
  minScore,
  secretSaved,
  savedProvider,
  errors,
}: CaptchaSettingsFieldsProps) {
  const t = useT();
  const isRecaptcha = provider === "recaptcha_enterprise";
  const showSavedPlaceholder = secretSaved && provider === savedProvider;

  return (
    <>
      <h2 className="font-display text-lg font-semibold tracking-tight text-on-surface">
        {t("systemSettings.captcha.title")}
      </h2>

      <FormField htmlFor="captchaProvider" label={t("systemSettings.captcha.provider")}>
        <Select
          id="captchaProvider"
          data-testid="system-settings-captcha-provider"
          options={PROVIDER_OPTIONS}
          value={provider}
          onChange={(value) => onProviderChange(value as CaptchaProvider)}
          aria-label={t("systemSettings.captcha.provider")}
        />
        <p className="text-xs text-on-surface-variant">
          {t("systemSettings.captcha.providerHint")}
        </p>
      </FormField>

      {provider !== "none" && (
        <>
          <FormField
            htmlFor="captchaSiteKey"
            label={t("systemSettings.captcha.siteKey")}
            error={errors.captchaSiteKey}
          >
            <Input
              id="captchaSiteKey"
              data-testid="system-settings-captcha-site-key"
              autoComplete="off"
              {...siteKey}
            />
            <p className="text-xs text-on-surface-variant">
              {t("systemSettings.captcha.siteKeyHint")}
            </p>
          </FormField>

          <FormField
            htmlFor="captchaSecretKey"
            label={t(
              isRecaptcha ? "systemSettings.captcha.apiKey" : "systemSettings.captcha.secretKey"
            )}
            error={errors.captchaSecretKey}
          >
            <PasswordInput
              id="captchaSecretKey"
              data-testid="system-settings-captcha-secret-key"
              autoComplete="new-password"
              placeholder={showSavedPlaceholder ? t("common.savedLeaveEmptyToKeepIt") : ""}
              {...secretKey}
            />
            <p className="text-xs text-on-surface-variant">
              {t(
                isRecaptcha
                  ? "systemSettings.captcha.apiKeyHint"
                  : "systemSettings.captcha.secretKeyHint"
              )}
            </p>
          </FormField>

          {isRecaptcha && (
            <>
              <FormField
                htmlFor="captchaProjectId"
                label={t("systemSettings.captcha.projectId")}
                error={errors.captchaProjectId}
              >
                <Input
                  id="captchaProjectId"
                  data-testid="system-settings-captcha-project-id"
                  autoComplete="off"
                  placeholder={t("common.exampleValue", { value: "my-gcp-project" })}
                  {...projectId}
                />
                <p className="text-xs text-on-surface-variant">
                  {t("systemSettings.captcha.projectIdHint")}
                </p>
              </FormField>

              <FormField
                htmlFor="captchaRecaptchaMode"
                label={t("systemSettings.captcha.recaptchaMode")}
              >
                <SegmentedControl
                  data-testid="system-settings-captcha-recaptcha-mode"
                  options={RECAPTCHA_MODE_OPTIONS}
                  value={recaptchaMode}
                  onChange={onRecaptchaModeChange}
                  aria-label={t("systemSettings.captcha.recaptchaMode")}
                />
                <p className="text-xs text-on-surface-variant">
                  {t(
                    recaptchaMode === "score"
                      ? "systemSettings.captcha.recaptchaModeScoreHint"
                      : "systemSettings.captcha.recaptchaModeCheckboxHint"
                  )}
                </p>
              </FormField>

              {recaptchaMode === "score" && (
                <FormField
                  htmlFor="captchaMinScore"
                  label={t("systemSettings.captcha.minScore")}
                  error={errors.captchaMinScore}
                >
                  <Input
                    id="captchaMinScore"
                    data-testid="system-settings-captcha-min-score"
                    inputMode="decimal"
                    {...minScore}
                  />
                  <p className="text-xs text-on-surface-variant">
                    {t("systemSettings.captcha.minScoreHint")}
                  </p>
                </FormField>
              )}
            </>
          )}
        </>
      )}
    </>
  );
}
