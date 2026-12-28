/** @module SignupVerifyPage — Finishes a sign-up from the link in its confirmation email. */
"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { AuthCard } from "@/components/auth/auth-card";
import { MailedLinkCard } from "@/components/auth/mailed-link-card";
import { Button } from "@/components/ui/button";
import { useT } from "@/i18n/provider";
import { completeSignup, type SignupResult } from "@/lib/api";
import { persistImpersonatedUserId } from "@/lib/impersonation";
import { clearImpersonation, setUser } from "@/store/authSlice";
import { useAppDispatch } from "@/store/hooks";

/**
 * Where the sign-up confirmation email's link lands: `/signup/verify#<token>`
 * (see {@link MailedLinkCard}).
 *
 * Once the visitor chooses **Complete sign-up**, the backend creates the tenant, makes the visitor its admin and signs
 * them in, and the page shows the tenant name and username they sign in with
 * from now on. Its button links to the tenant's own address, where they sign in
 * once more because the session cookie belongs to the main host; a tenant with
 * no address of its own continues to the welcome page at `/` instead. A link
 * with no token says so and offers the sign-up form again; an expired or used
 * one gets the backend's error as a toast.
 */
export default function SignupVerifyPage() {
  const t = useT();
  const router = useRouter();
  const dispatch = useAppDispatch();
  const [result, setResult] = useState<SignupResult | null>(null);

  const onComplete = async (token: string) => {
    const created = await completeSignup(token);
    dispatch(setUser(created.user));
    // A fresh session must never inherit a previous one's impersonation
    // selection lingering in localStorage.
    dispatch(clearImpersonation());
    persistImpersonatedUserId(null);
    setResult(created);
  };

  if (result !== null) {
    return (
      <AuthCard title={t("signup.doneTitle")}>
        <p className="text-center text-sm text-on-surface-variant">
          {t(result.tenantUrl ? "signup.doneMessageAtAddress" : "signup.doneMessage")}
        </p>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
          <dt className="text-on-surface-variant">{t("common.tenant")}</dt>
          <dd className="font-mono text-on-surface" data-testid="signup-tenant-name">
            {result.tenantName}
          </dd>
          <dt className="text-on-surface-variant">{t("common.username")}</dt>
          <dd className="font-mono text-on-surface">{result.user.username}</dd>
          {result.tenantUrl && (
            <>
              <dt className="text-on-surface-variant">{t("signup.tenantAddress")}</dt>
              <dd className="break-all font-mono text-on-surface">{result.tenantUrl}</dd>
            </>
          )}
        </dl>
        {result.tenantUrl ? (
          <Button
            href={result.tenantUrl}
            variant="primary"
            className="w-full"
            data-testid="signup-continue"
          >
            {t("login.signIn")}
          </Button>
        ) : (
          <Button
            type="button"
            variant="primary"
            className="w-full"
            data-testid="signup-continue"
            onClick={() => router.replace("/")}
          >
            {t("signup.continue")}
          </Button>
        )}
      </AuthCard>
    );
  }

  return (
    <MailedLinkCard
      title={t("signup.verifyTitle")}
      message={t("signup.verifyMessage")}
      submitLabel={t("signup.completeSignup")}
      pendingLabel={t("signup.completingSignup")}
      incompleteMessage={t("signup.linkIncomplete")}
      incompleteAction={
        <Button href="/signup" variant="primary" className="w-full">
          {t("signup.signUpAgain")}
        </Button>
      }
      onSubmit={onComplete}
    />
  );
}
