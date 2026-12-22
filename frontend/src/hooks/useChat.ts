"use client";

import type { A2UIUserAction } from "@ag-ui/a2ui-middleware";
import { useRouter } from "next/navigation";
import { useCallback, useEffect } from "react";
import { useStore } from "react-redux";
import { useT } from "@/i18n/provider";
import { buildRenderAckMessages } from "@/lib/a2uiAction";
import { type AgentSubscriberOptions, createAgentSubscriber } from "@/lib/agentSubscriber";
import { createChatAgent, getSessionMessages } from "@/lib/api";
import type { AppDispatch, RootState } from "@/store";
import {
  addPendingRenderCall,
  addUserMessage,
  clearPendingRenderCalls,
  dropPendingRenderCalls,
  finishRun,
  resumeSession,
  setError,
  setSession,
  startRun,
} from "@/store/chatSlice";
import { useAppDispatch, useAppSelector } from "@/store/hooks";

/**
 * Build the `onRenderA2uiEnd` subscriber option that records a finished
 * `render_a2ui` call (tool call id plus rendered surfaceId) as pending, so the
 * next agent run can acknowledge it.
 */
function makePendingRenderHandler(
  dispatch: AppDispatch
): AgentSubscriberOptions["onRenderA2uiEnd"] {
  return (toolCallId, args) => {
    const surfaceId = typeof args.surfaceId === "string" ? args.surfaceId : null;
    dispatch(addPendingRenderCall({ toolCallId, surfaceId }));
  };
}

/**
 * Manage the active chat session and agent invocation for the general chat UI.
 *
 * Handles session initialization, message history loading on resume, sending user
 * messages, and forwarding A2UI user actions.
 */
export function useChat(initialSessionId: string | null) {
  const t = useT();
  const router = useRouter();
  const dispatch = useAppDispatch();
  const store = useStore<RootState>();
  const { messages, sessionId, isRunning, isStreaming, error, pendingRenderCalls } = useAppSelector(
    (s) => s.chat
  );

  // biome-ignore lint/correctness/useExhaustiveDependencies: store.getState is a stable reference; adding it would cause spurious re-runs
  useEffect(() => {
    if (initialSessionId === null) {
      // /sessions/new route — clear any leftover state from a previous session
      // so the chat panel renders empty and sendMessage sees a null sessionId.
      dispatch(setSession(null));
      return;
    }
    // After router.replace from /sessions/new, the page remounts with the same id
    // already in Redux from the optimistic sendMessage path — preserve the in-flight stream.
    if (store.getState().chat.sessionId === initialSessionId) return;
    dispatch(setSession(initialSessionId));
    getSessionMessages(initialSessionId)
      .then((messages) => dispatch(resumeSession({ sessionId: initialSessionId, messages })))
      .catch((err) => {
        console.error("failed to load session history", err);
        dispatch(setError(t("chat.failedToLoadThisSessionsMessageHistory")));
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialSessionId, dispatch, t]);

  // biome-ignore lint/correctness/useExhaustiveDependencies: store.getState is a stable reference; adding it would cause spurious re-runs
  const sendMessage = useCallback(
    async (prompt: string) => {
      if (isRunning) return;

      let activeSessionId = sessionId;
      if (!activeSessionId) {
        activeSessionId = crypto.randomUUID();
        dispatch(setSession(activeSessionId));
        router.replace(`/sessions/${activeSessionId}`);
      }

      const msgId = crypto.randomUUID();
      dispatch(addUserMessage({ id: msgId, content: prompt }));

      const agent = createChatAgent(activeSessionId, (ids) =>
        dispatch(dropPendingRenderCalls(ids))
      );

      const pending = store.getState().chat.pendingRenderCalls;
      for (const ack of buildRenderAckMessages(pending)) {
        agent.addMessage(ack);
      }
      if (pending.length > 0) dispatch(clearPendingRenderCalls());

      agent.addMessage({ id: msgId, role: "user", content: prompt });

      try {
        await agent.runAgent(
          undefined,
          createAgentSubscriber(dispatch, {
            onRenderA2uiEnd: makePendingRenderHandler(dispatch),
          })
        );
      } catch (err) {
        console.error("stream error", err);
        dispatch(setError(t("chat.anErrorOccurredWhileCommunicatingWithThe")));
        return;
      }

      dispatch(finishRun());
    },
    [sessionId, isRunning, dispatch, router, t]
  );

  // biome-ignore lint/correctness/useExhaustiveDependencies: store.getState is a stable reference; adding it would cause spurious re-runs
  const sendA2uiAction = useCallback(
    async (action: A2UIUserAction, values: Record<string, unknown>) => {
      if (!sessionId || isRunning) return;

      dispatch(startRun());

      const agent = createChatAgent(sessionId, (ids) => dispatch(dropPendingRenderCalls(ids)));

      // The action rides as the tool result of the render call that produced
      // the acted-on surface, carrying `values` (the surface's data model) so
      // the agent sees what the user entered; other pending calls get the no-op ack.
      const pending = store.getState().chat.pendingRenderCalls;
      for (const ack of buildRenderAckMessages(pending, action, values)) {
        agent.addMessage(ack);
      }
      if (pending.length > 0) dispatch(clearPendingRenderCalls());

      try {
        await agent.runAgent(
          undefined,
          createAgentSubscriber(dispatch, {
            onRenderA2uiEnd: makePendingRenderHandler(dispatch),
          })
        );
      } catch (err) {
        console.error("stream error", err);
        dispatch(setError(t("chat.anErrorOccurredWhileCommunicatingWithThe")));
        return;
      }

      dispatch(finishRun());
    },
    [sessionId, isRunning, dispatch, t]
  );

  return {
    messages,
    sessionId,
    isRunning,
    isStreaming,
    error,
    pendingRenderCalls,
    sendMessage,
    sendA2uiAction,
  };
}
