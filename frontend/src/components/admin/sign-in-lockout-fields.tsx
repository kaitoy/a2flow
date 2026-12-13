/**
 * @module SignInLockoutFields — Shared schema and field set for a tenant's
 * sign-in rules (the lockout, whether two-factor sign-in is required, and
 * whether members may issue themselves personal access tokens),
 * edited on both the Admin Settings page (the tenant's own admin) and the
 * tenant detail page (super admins).
 */
"use client";

import type { UseFormRegisterReturn } from "react-hook-form";
import { z } from "zod";
import { FormField } from "@/components/admin/form-field";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { zAdminSettingsUpdate } from "@/generated/api/zod.gen";
import { useT } from "@/i18n/provider";

/**
 * A whole number typed into a text input, checked against a generated field
 * schema so the bounds stay the backend's.
 */
function wholeNumber(schema: z.ZodType, message: string) {
  return z
    .string()
    .refine((v) => /^\d+$/.test(v) && schema.safeParse(Number(v)).success, { message });
}

/**
 * Zod shape for the sign-in fields: the two lockout numbers, held as strings
 * in the form, and the two-factor requirement. Spread into a page's schema
 * with `.extend(signInLockoutShape)`.
 */
export const signInLockoutShape = {
  loginMaxFailures: wholeNumber(
    zAdminSettingsUpdate.shape.loginMaxFailures,
    "Enter a whole number from 1 to 100"
  ),
  loginLockoutMinutes: wholeNumber(
    zAdminSettingsUpdate.shape.loginLockoutMinutes,
    "Enter a whole number of minutes from 1 to 1440"
  ),
  requireTotp: z.boolean(),
  allowUserPats: z.boolean(),
};

/** Form values for the sign-in fields. */
export type SignInLockoutFormValues = {
  loginMaxFailures: string;
  loginLockoutMinutes: string;
  requireTotp: boolean;
  allowUserPats: boolean;
};

/**
 * Convert stored settings into form values.
 *
 * @param settings - The tenant's stored limit, lockout minutes, and two flags.
 * @returns The numbers as strings for the inputs, and the flags as they are.
 */
export function toSignInLockoutFormValues(settings: {
  loginMaxFailures?: number;
  loginLockoutMinutes?: number;
  requireTotp?: boolean;
  allowUserPats?: boolean;
}): SignInLockoutFormValues {
  return {
    loginMaxFailures: String(settings.loginMaxFailures ?? 5),
    loginLockoutMinutes: String(settings.loginLockoutMinutes ?? 15),
    requireTotp: settings.requireTotp ?? false,
    allowUserPats: settings.allowUserPats ?? false,
  };
}

/**
 * Convert form values into the request body fields.
 *
 * @param values - Validated form values.
 * @returns The limit and lockout minutes as numbers, and the two flags.
 */
export function toSignInLockoutBody(values: SignInLockoutFormValues): {
  loginMaxFailures: number;
  loginLockoutMinutes: number;
  requireTotp: boolean;
  allowUserPats: boolean;
} {
  return {
    loginMaxFailures: Number(values.loginMaxFailures),
    loginLockoutMinutes: Number(values.loginLockoutMinutes),
    requireTotp: values.requireTotp,
    allowUserPats: values.allowUserPats,
  };
}

/** Props for {@link SignInLockoutFields}. */
export interface SignInLockoutFieldsProps {
  /** `register("loginMaxFailures")` from the page's `useForm`. */
  maxFailures: UseFormRegisterReturn;
  /** `register("loginLockoutMinutes")` from the page's `useForm`. */
  lockoutMinutes: UseFormRegisterReturn;
  /** `register("requireTotp")` from the page's `useForm`. */
  requireTotp: UseFormRegisterReturn;
  /** `register("allowUserPats")` from the page's `useForm`. */
  allowUserPats: UseFormRegisterReturn;
  /** Validation errors for the two fields, if any. */
  errors: { loginMaxFailures?: string; loginLockoutMinutes?: string };
}

/**
 * How many failed sign-ins lock one of the tenant's accounts, and for how long,
 * whether every member must sign in with an authenticator code too, and
 * whether members may issue themselves personal access tokens from their
 * profile. Failures are counted over the same number of minutes the lock lasts.
 */
export function SignInLockoutFields({
  maxFailures,
  lockoutMinutes,
  requireTotp,
  allowUserPats,
  errors,
}: SignInLockoutFieldsProps) {
  const t = useT();
  return (
    <>
      <FormField
        htmlFor="loginMaxFailures"
        label={t("admin.failedSignInsBeforeLockout")}
        required
        error={errors.loginMaxFailures}
      >
        <Input
          id="loginMaxFailures"
          inputMode="numeric"
          data-testid="login-max-failures"
          {...maxFailures}
        />
      </FormField>
      <FormField
        htmlFor="loginLockoutMinutes"
        label={t("admin.lockoutMinutes")}
        required
        error={errors.loginLockoutMinutes}
      >
        <Input
          id="loginLockoutMinutes"
          inputMode="numeric"
          data-testid="login-lockout-minutes"
          {...lockoutMinutes}
        />
        <p className="text-xs text-on-surface-variant">
          {t("admin.failuresAreCountedOverThisManyMinutes")}
        </p>
      </FormField>
      <div>
        <Checkbox label={t("admin.requireTotp")} data-testid="require-totp" {...requireTotp} />
        <p className="px-3 text-xs text-on-surface-variant">{t("admin.requireTotpHint")}</p>
      </div>
      <div>
        <Checkbox
          label={t("admin.allowUserPats")}
          data-testid="allow-user-pats"
          {...allowUserPats}
        />
        <p className="px-3 text-xs text-on-surface-variant">{t("admin.allowUserPatsHint")}</p>
      </div>
    </>
  );
}
