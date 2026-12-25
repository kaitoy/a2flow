/** @module TotpStep — The authenticator-code step of a two-factor sign-in. */
"use client";

import { QRCodeSVG } from "qrcode.react";
import { FormField } from "@/components/admin/form-field";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import type { AsyncStatus } from "@/hooks/useAsyncAction";
import { useT } from "@/i18n/provider";
import type { TotpChallenge } from "@/lib/api";

/** Props for {@link TotpStep}. */
export interface TotpStepProps {
  /** What the backend asked for after the password. */
  challenge: TotpChallenge;
  /** The code typed so far. */
  code: string;
  onCodeChange: (code: string) => void;
  /** Whether this browser is to skip the code for the next 30 days. */
  rememberDevice: boolean;
  onRememberDeviceChange: (remember: boolean) => void;
  /** Status of the surrounding form's submission. */
  status: AsyncStatus;
  /** Goes back to the password fields. */
  onBack: () => void;
}

/**
 * The fields the sign-in card shows once the password is accepted and an
 * authenticator code is still needed. In `enroll` mode it first shows the QR
 * code (and the secret as text, for typing in by hand) that any TOTP app --
 * Google Authenticator, Microsoft Authenticator, FreeOTP -- registers. A
 * checkbox offers to remember this browser. The submit button submits the
 * surrounding {@link AuthCard} form.
 */
export function TotpStep({
  challenge,
  code,
  onCodeChange,
  rememberDevice,
  onRememberDeviceChange,
  status,
  onBack,
}: TotpStepProps) {
  const t = useT();
  const enroll = challenge.mode === "enroll";
  return (
    <>
      <p className="text-center text-sm text-on-surface-variant">
        {t(enroll ? "login.totp.enrollHint" : "login.totp.verifyHint")}
      </p>
      {enroll && challenge.otpauthUri && (
        <div className="flex flex-col items-center gap-2">
          <div className="rounded-lg bg-white p-3">
            <QRCodeSVG
              value={challenge.otpauthUri}
              size={168}
              title={t("login.totp.qrCode")}
              data-testid="login-totp-qr"
            />
          </div>
          <p className="text-xs text-on-surface-variant">{t("login.totp.manualEntry")}</p>
          <code
            className="break-all text-center font-mono text-sm text-on-surface"
            data-testid="login-totp-secret"
          >
            {challenge.secret}
          </code>
        </div>
      )}
      <FormField htmlFor="totpCode" label={t("login.totp.code")} required>
        <Input
          id="totpCode"
          data-testid="login-totp-code"
          name="totpCode"
          inputMode="numeric"
          autoComplete="one-time-code"
          pattern="[0-9 ]*"
          maxLength={7}
          value={code}
          onChange={(e) => onCodeChange(e.target.value)}
          required
          autoFocus
        />
      </FormField>
      <Checkbox
        label={t("login.totp.rememberDevice")}
        data-testid="login-totp-remember"
        checked={rememberDevice}
        onChange={(e) => onRememberDeviceChange(e.target.checked)}
      />
      <Button
        type="submit"
        variant="primary"
        disabled={status === "pending"}
        status={status}
        pendingLabel={t("login.signingIn")}
        className="w-full"
        data-testid="login-totp-submit"
      >
        {t("login.totp.verify")}
      </Button>
      <Button
        type="button"
        variant="ghost"
        className="w-full"
        data-testid="login-totp-back"
        onClick={onBack}
      >
        {t("login.totp.back")}
      </Button>
    </>
  );
}
