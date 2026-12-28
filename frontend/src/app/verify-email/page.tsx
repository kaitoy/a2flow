/** @module VerifyEmailPage — Verifies an email address from the link mailed to it. */
"use client";

import { useState } from "react";
import { AuthCard } from "@/components/auth/auth-card";
import { MailedLinkCard } from "@/components/auth/mailed-link-card";
import { Button } from "@/components/ui/button";
import { useT } from "@/i18n/provider";
import { verifyEmail } from "@/lib/api";

/**
 * Where the link mailed to an admin-registered user lands:
 * `/verify-email#<token>` (see {@link MailedLinkCard}).
 *
 * Choosing **Verify email address** verifies it. The page works with or without
 * a session and starts none. A link with no token says so; an expired or
 * outdated one gets the backend's error as a toast.
 */
export default function VerifyEmailPage() {
  const t = useT();
  const [done, setDone] = useState(false);

  if (done) {
    return (
      <AuthCard title={t("verifyEmail.doneTitle")}>
        <p className="text-center text-sm text-on-surface-variant" data-testid="verify-email-done">
          {t("verifyEmail.doneMessage")}
        </p>
        <Button href="/" variant="primary" className="w-full">
          {t("signup.continue")}
        </Button>
      </AuthCard>
    );
  }

  return (
    <MailedLinkCard
      title={t("verifyEmail.title")}
      message={t("verifyEmail.message")}
      submitLabel={t("verifyEmail.submit")}
      pendingLabel={t("verifyEmail.verifying")}
      incompleteMessage={t("verifyEmail.linkIncomplete")}
      onSubmit={async (token) => {
        await verifyEmail(token);
        setDone(true);
      }}
    />
  );
}
