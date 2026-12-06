/** @module TwoFactorCard — The profile card where a user turns two-factor sign-in on or off. */
"use client";

import { Smartphone } from "lucide-react";
import { useState } from "react";
import { FormField } from "@/components/admin/form-field";
import { Button } from "@/components/ui/button";
import { PasswordInput } from "@/components/ui/password-input";
import { SectionCard } from "@/components/ui/section-card";
import { useAsyncAction } from "@/hooks/useAsyncAction";
import { useT } from "@/i18n/provider";
import { setTotp, type User } from "@/lib/api";
import { setUser } from "@/store/authSlice";
import { useAppDispatch, useAppSelector } from "@/store/hooks";
import { showToast } from "@/store/toastSlice";

/**
 * Shows whether the signed-in user signs in with an authenticator code, and
 * turns it on or off once they confirm their password. Turning it on registers
 * no app yet: the sign-in page shows the QR code at the next sign-in. Turning
 * it off forgets the app; while the tenant requires two-factor sign-in that is
 * not offered. Renders nothing for an SSO-only account, whose identity provider
 * owns the second factor, and is disabled while impersonating.
 *
 * @param props.user - The user shown on the profile page.
 */
export function TwoFactorCard({ user }: { user: User }) {
  const t = useT();
  const dispatch = useAppDispatch();
  const impersonating = useAppSelector((s) => s.auth.impersonatedBy !== null);
  const required = useAppSelector((s) => s.auth.totpRequiredByTenant ?? false);
  const [password, setPassword] = useState("");
  const submit = useAsyncAction({ showDone: false });

  if (!user.hasPassword) return null;

  const enabled = Boolean(user.totpEnabled) || required;
  const state = !enabled ? "off" : user.totpEnrolled ? "on" : "pending";

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    try {
      await submit.run(async () => {
        dispatch(setUser(await setTotp(!enabled, password)));
      });
    } catch {
      return; // Toasted by api.ts.
    }
    setPassword("");
    dispatch(
      showToast({ message: t(enabled ? "profile.totp.turnedOff" : "profile.totp.turnedOn") })
    );
  }

  return (
    <SectionCard icon={Smartphone} title={t("profile.totp.title")}>
      <p className="text-sm text-on-surface" data-testid="totp-state">
        {t(`profile.totp.state.${state}`)}
      </p>
      {required && (
        <p className="mt-1.5 text-xs text-on-surface-variant">
          {t("profile.totp.requiredByTenant")}
        </p>
      )}
      {!required && (
        <form onSubmit={onSubmit} className="mt-4 flex flex-col gap-4">
          <FormField htmlFor="totp-password" label={t("changePassword.current")} required>
            <PasswordInput
              id="totp-password"
              data-testid="totp-password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              disabled={impersonating}
            />
          </FormField>
          <Button
            type="submit"
            variant={enabled ? "secondary" : "primary"}
            disabled={impersonating || submit.inFlight}
            status={submit.status}
            className="self-start"
            data-testid="totp-toggle"
          >
            {t(enabled ? "profile.totp.turnOff" : "profile.totp.turnOn")}
          </Button>
        </form>
      )}
      {impersonating && (
        <p className="mt-1.5 text-xs text-on-surface-variant">{t("profile.totp.impersonating")}</p>
      )}
    </SectionCard>
  );
}
