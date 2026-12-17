/** @module SessionNotice — the bar a workflow session shows above its chat input, saying what it takes now. */
"use client";

import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

/** Props for {@link SessionNotice}. */
export interface SessionNoticeProps {
  /** The icon beside the message. */
  icon: LucideIcon;
  /** What the session waits for, or that it is read-only; announced to screen readers when it appears. */
  message: string;
  /** A button beside the message, if the viewer can do something about it. */
  action?: ReactNode;
  /** Anything shown under the message, such as a small form. */
  children?: ReactNode;
  /** Test id of the message. */
  testId?: string;
}

/**
 * The shared shell of the notices above a workflow session's chat input:
 * `ConsultationNotice`, `InitiatorResumeNotice` and `InputRequestNotice`, and the
 * session page's own note to a viewer who may only read.
 *
 * Only the message is the live region, so typing into `children` or a button
 * appearing in `action` is not read out as a status change.
 */
export function SessionNotice({
  icon: Icon,
  message,
  action,
  children,
  testId,
}: SessionNoticeProps) {
  return (
    <div className="shrink-0 mx-4 mb-2 rounded-xl glass-panel px-4 py-3 text-sm text-on-surface animate-message-in">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="flex min-w-64 flex-1 items-start gap-2" role="status" data-testid={testId}>
          <Icon className="mt-0.5 size-4 shrink-0 text-accent" aria-hidden="true" />
          <span>{message}</span>
        </span>
        {action}
      </div>
      {children}
    </div>
  );
}
