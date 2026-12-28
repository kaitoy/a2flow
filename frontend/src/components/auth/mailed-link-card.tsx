/** @module MailedLinkCard — The card a link mailed to someone opens on. */
"use client";

import { type ReactNode, useEffect, useState } from "react";
import { AuthCard } from "@/components/auth/auth-card";
import { Button } from "@/components/ui/button";
import { useAsyncAction } from "@/hooks/useAsyncAction";

/** Props for {@link MailedLinkCard}. */
export interface MailedLinkCardProps {
  /** The heading under the logo. */
  title: string;
  /** What choosing the button does. */
  message: string;
  submitLabel: string;
  /** The button's label while a slow {@link onSubmit} runs. */
  pendingLabel: string;
  /** Shown instead of the message and button when the link carries no token. */
  incompleteMessage: string;
  /** What to offer below {@link incompleteMessage}, if anything. */
  incompleteAction?: ReactNode;
  /** Redeems the token. A rejection leaves the card as it was; api.ts shows the toast. */
  onSubmit: (token: string) => Promise<void>;
}

/**
 * Where a mailed link of the form `/path#<token>` lands. The token rides in the
 * fragment, which the browser never sends to a server.
 *
 * Opening the page redeems nothing: the visitor has to choose the button, so a
 * mail scanner that opens links on its own cannot do it for them. The page
 * replaces this card once `onSubmit` has succeeded.
 */
export function MailedLinkCard({
  title,
  message,
  submitLabel,
  pendingLabel,
  incompleteMessage,
  incompleteAction,
  onSubmit,
}: MailedLinkCardProps) {
  // `undefined` until read from the URL after mount; "" when the link has none.
  const [token, setToken] = useState<string>();
  const submit = useAsyncAction({ showDone: false });

  useEffect(() => {
    setToken(window.location.hash.slice(1));
  }, []);

  const handleClick = async (value: string) => {
    try {
      await submit.run(() => onSubmit(value));
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  };

  return (
    <AuthCard title={title}>
      {token === "" && (
        <>
          <p
            className="text-center text-sm text-on-surface-variant"
            data-testid="mailed-link-no-token"
          >
            {incompleteMessage}
          </p>
          {incompleteAction}
        </>
      )}
      {token && (
        <>
          <p className="text-center text-sm text-on-surface-variant">{message}</p>
          <Button
            type="button"
            variant="primary"
            disabled={submit.inFlight}
            status={submit.status}
            pendingLabel={pendingLabel}
            className="w-full"
            data-testid="mailed-link-submit"
            onClick={() => handleClick(token)}
          >
            {submitLabel}
          </Button>
        </>
      )}
    </AuthCard>
  );
}
