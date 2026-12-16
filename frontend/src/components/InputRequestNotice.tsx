/** @module InputRequestNotice — the bar a workflow session shows while it waits for someone's answer. */
"use client";

import { MessageCircleQuestion } from "lucide-react";
import { useState } from "react";
import { SessionNotice } from "@/components/SessionNotice";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useT } from "@/i18n/provider";

/** Props for {@link InputRequestNotice}. */
export interface InputRequestNoticeProps {
  /** The request's headline, as the agent wrote it. */
  title: string;
  /** The user or group asked. */
  recipient: string;
  /** Whether the viewer is the one asked, or a member of the group asked. */
  canAnswer: boolean;
  /** Tells the agent the viewer cannot answer, and why. */
  onDecline: (reason: string) => void;
}

/**
 * Notice above the chat input of a session that is `waiting_for_answer`: its
 * last form is addressed to someone other than the run's initiator.
 *
 * Whoever was asked is told so, and can say they are unable to answer, giving
 * the reason the agent acts on — the form itself is in the chat above. Everyone
 * else sees whom the run waits for. Either way the waiting session takes no
 * messages, so the bar says that a question goes to a consultation instead, as
 * `ConsultationNotice` does for an approval.
 */
export function InputRequestNotice({
  title,
  recipient,
  canAnswer,
  onDecline,
}: InputRequestNoticeProps) {
  const t = useT();
  const [declining, setDeclining] = useState(false);
  const [reason, setReason] = useState("");
  const trimmed = reason.trim();
  return (
    <SessionNotice
      icon={MessageCircleQuestion}
      testId="input-request-notice"
      message={
        canAnswer
          ? t("app.youAreAskedForInput", { title })
          : t("app.waitingForRecipientToAnswer", { recipient, title })
      }
      action={
        canAnswer &&
        !declining && (
          <Button
            variant="secondary"
            data-testid="input-request-decline"
            onClick={() => setDeclining(true)}
          >
            {t("app.iCantAnswer")}
          </Button>
        )
      }
    >
      {canAnswer && declining && (
        <div className="mt-3">
          <Textarea
            rows={2}
            data-testid="input-request-reason"
            autoFocus
            placeholder={t("app.whyYouCantAnswer")}
            aria-label={t("app.whyYouCantAnswer")}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          <div className="mt-2 flex gap-2">
            <Button
              variant="primary"
              disabled={trimmed === ""}
              data-testid="input-request-send-reason"
              onClick={() => onDecline(trimmed)}
            >
              {t("app.sendReason")}
            </Button>
            <Button variant="secondary" onClick={() => setDeclining(false)}>
              {t("common.cancel")}
            </Button>
          </div>
        </div>
      )}
    </SessionNotice>
  );
}
