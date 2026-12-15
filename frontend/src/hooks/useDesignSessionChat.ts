"use client";

import { useCallback, useState } from "react";
import {
  type CallOptions,
  createDesignSessionStreamAgent,
  getDesignSessionHistory,
  getUsersByIds,
  type SessionInput,
  type StreamedSessionHistory,
  sendDesignSessionInput,
  type User,
} from "@/lib/api";
import { useServerSessionChat } from "./useServerSessionChat";

/**
 * Follow and take part in a workflow's design session.
 *
 * A design session is addressed by its workflow. The server runs every one of
 * its turns -- the generation run that writes the first draft, and whatever a
 * developer sends afterwards -- so the chat only reads, watches, and queues
 * input (see {@link useServerSessionChat}): every developer with the chat open
 * sees each turn live, and closing it does not stop the turn.
 *
 * Sender attribution rides on the same `/messages` response as the history, so
 * each message can show who sent it without a request of its own.
 *
 * @param workflowId - The workflow whose design session this is.
 * @param sessionId - The design session's ADK session id.
 * @param ownerUserId - The session's owner, whom unattributed messages (the
 *   generation run's) fall back to.
 */
export function useDesignSessionChat(workflowId: string, sessionId: string, ownerUserId: string) {
  const [messageSenders, setMessageSenders] = useState<Map<string, string>>(new Map());
  const [senderUsers, setSenderUsers] = useState<Map<string, User>>(new Map());

  const fetchHistory = useCallback(
    (options?: CallOptions) => getDesignSessionHistory(workflowId, options),
    [workflowId]
  );
  const createStreamAgent = useCallback(
    (cursor: number) => createDesignSessionStreamAgent(workflowId, sessionId, cursor),
    [workflowId, sessionId]
  );
  const sendInput = useCallback(
    (input: SessionInput) => sendDesignSessionInput(workflowId, input),
    [workflowId]
  );
  /** Apply the sender attribution a history read carries. */
  const onHistory = useCallback(
    async (history: StreamedSessionHistory) => {
      setMessageSenders(history.senders);
      // The owner is resolved too, even when they sent nothing: unattributed
      // messages fall back to them.
      setSenderUsers(await getUsersByIds([ownerUserId, ...history.senders.values()]));
    },
    [ownerUserId]
  );

  const chat = useServerSessionChat({
    sessionId,
    fetchHistory,
    createStreamAgent,
    sendInput,
    onHistory,
  });

  return { ...chat, messageSenders, senderUsers };
}
