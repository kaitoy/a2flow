/** @module VerifyEmailPage — Verifies an email address from the link mailed to it. */
"use client";

import { useEffect, useState } from "react";
import { AuthCard } from "@/components/auth/auth-card";
import { Button } from "@/components/ui/button";
import { useAsyncAction } from "@/hooks/useAsyncAction";
import { useT } from "@/i18n/provider";
import { verifyEmail } from "@/lib/api";

/**
 * Where the link mailed to an admin-registered user lands:
 * `/verify-email#<token>`. The token rides in the fragment, which the browser
 * never sends to a server.
 *
 * Opening the page verifies nothing. The user chooses **Verify email address**,
 * so a mail scanner that opens links on its own cannot do it for them. It works
 * with or without a session and starts none. A link with no token says so; an
 * expired or outdated one gets the backend's error as a toast.
 */
export default function VerifyEmailPage() {
  const t = useT();
  // `undefined` until read from the URL after mount; "" when the link has none.
  const [token, setToken] = useState<string>();
  const [done, setDone] = useState(false);
  const verify = useAsyncAction({ showDone: false });

  useEffect(() => {
    setToken(window.location.hash.slice(1));
  }, []);

  const onVerify = async () => {
    try {
      await verify.run(() => verifyEmail(token ?? ""));
      setDone(true);
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  };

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
    <AuthCard title={t("verifyEmail.title")}>
      {token === "" ? (
        <p
          className="text-center text-sm text-on-surface-variant"
          data-testid="verify-email-no-token"
        >
          {t("verifyEmail.linkIncomplete")}
        </p>
      ) : (
        token !== undefined && (
          <>
            <p className="text-center text-sm text-on-surface-variant">
              {t("verifyEmail.message")}
            </p>
            <Button
              type="button"
              variant="primary"
              disabled={verify.inFlight}
              status={verify.status}
              pendingLabel={t("verifyEmail.verifying")}
              className="w-full"
              data-testid="verify-email-submit"
              onClick={onVerify}
            >
              {t("verifyEmail.submit")}
            </Button>
          </>
        )
      )}
    </AuthCard>
  );
}
