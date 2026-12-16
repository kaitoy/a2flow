/** @module InitiatorResumeNotice — the bar a workflow session shows while it waits for its initiator. */
"use client";

import { Hand } from "lucide-react";
import { SessionNotice } from "@/components/SessionNotice";
import { Button } from "@/components/ui/button";
import { useT } from "@/i18n/provider";

/** What the initiator's resume button sends; the turn it starts may begin the held task. */
export const RESUME_MESSAGE = "I'm here — resume the workflow.";

/** Props for {@link InitiatorResumeNotice}. */
export interface InitiatorResumeNoticeProps {
  /** Title of the task held back for the initiator, if it is known yet. */
  taskTitle: string | null;
  /** Whether the viewer is the run's initiator — the only one who may resume it. */
  canResume: boolean;
  /** Sends a chat message on the viewer's behalf. */
  onSend: (text: string) => void;
}

/**
 * Notice above the chat input of a session that is `waiting_for_initiator`.
 *
 * Its next task binds a tool that asks the run's initiator questions while it
 * runs, so the server holds the task back until the initiator is in the chat.
 * The initiator gets a **Resume** button, which sends an ordinary chat message:
 * a turn the initiator drove is what lets the task start, and its questions then
 * appear right here. Anyone else viewing the run only sees what it waits for.
 * The page hides the notice while a turn runs, so a pressed button goes away.
 */
export function InitiatorResumeNotice({
  taskTitle,
  canResume,
  onSend,
}: InitiatorResumeNoticeProps) {
  const t = useT();
  const task = taskTitle ? `“${taskTitle}”` : t("app.theNextTask");
  return (
    <SessionNotice
      icon={Hand}
      message={
        canResume
          ? t("app.taskWillAskYouQuestionsWhileIt", { task })
          : t("app.taskIsWaitingForThePersonWho", { task })
      }
      action={
        canResume && <Button onClick={() => onSend(RESUME_MESSAGE)}>{t("app.resume")}</Button>
      }
    />
  );
}
