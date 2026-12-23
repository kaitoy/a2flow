"use client";

import type { A2UIUserAction } from "@ag-ui/a2ui-middleware";
import type { AgentSubscriber, HttpAgent } from "@ag-ui/client";
import { useCallback, useEffect, useRef, useState } from "react";
import { useStore } from "react-redux";
import { formatActionContent, type PendingRenderCall } from "@/lib/a2uiAction";
import { createAgentSubscriber } from "@/lib/agentSubscriber";
import {
  type CallOptions,
  isForbiddenError,
  type SessionInput,
  type StreamedSessionHistory,
  SUPPRESS_FORBIDDEN_TOAST,
} from "@/lib/api";
import { APPROVAL_ACTIVITY_TYPE } from "@/lib/approvalTool";
import type { AppDispatch, RootState } from "@/store";
import {
  addActivityMessage,
  addPendingRenderCall,
  addUserMessage,
  clearPendingRenderCalls,
  finishRun,
  restorePendingRenderCalls,
  resumeSession,
  setSession,
  startRun,
  syncPolledMessages,
} from "@/store/chatSlice";
import { useAppDispatch, useAppSelector } from "@/store/hooks";

/** How long to wait before re-subscribing after a stream fails, in ms. */
const RETRY_DELAY_MS = 2_000;

/**
 * Map a session's streamed AG-UI events to Redux, including the events that
 * mark a turn starting and the approval controls a `render_approval` call shows.
 */
function makeSubscriber(
  dispatch: AppDispatch,
  onRenderA2uiEnd: (call: PendingRenderCall) => void
): AgentSubscriber {
  return {
    ...createAgentSubscriber(dispatch, {
      onRenderA2uiEnd: (toolCallId, args) => {
        const surfaceId = typeof args.surfaceId === "string" ? args.surfaceId : null;
        onRenderA2uiEnd({ toolCallId, surfaceId });
      },
      onRenderApprovalEnd: (toolCallId, args) => {
        // The decision is made with PATCH /approvals and resumes the run on the
        // server; the controls only need drawing here.
        const { approvalId, title, description } = args as {
          approvalId?: string;
          title?: string;
          description?: string;
        };
        if (approvalId) {
          dispatch(
            addActivityMessage({
              id: toolCallId,
              activityType: APPROVAL_ACTIVITY_TYPE,
              content: { approvalId, title, description },
            })
          );
        }
      },
    }),
    onRunStartedEvent: async () => {
      dispatch(startRun());
    },
  };
}

/** Wait `ms` milliseconds, or less if `signal` aborts first. */
function delay(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => {
      clearTimeout(timer);
      resolve();
    });
  });
}

/** Where a server-run session lives: how to read it, watch it, and send to it. */
export interface ServerSession {
  /** The ADK session followed; a change re-initializes the chat. */
  sessionId: string;
  /** Read the session's history and the cursor its stream continues from. */
  fetchHistory: (options?: CallOptions) => Promise<StreamedSessionHistory>;
  /** Create the agent that streams the session's next turn after `cursor`. */
  createStreamAgent: (cursor: number) => HttpAgent;
  /** Queue input for the session's next turn. */
  sendInput: (input: SessionInput) => Promise<void>;
  /** Apply the attribution every history read carries. */
  onHistory: (history: StreamedSessionHistory) => Promise<void>;
}

/**
 * Follow and take part in a session whose turns the server runs -- a workflow
 * execution's session or a workflow's design session.
 *
 * The browser never drives the agent. It reads the session's history, then
 * subscribes to its stream from the history's cursor: every viewer sees each
 * turn live, whoever started it, and closing the page does not stop it. When a
 * turn ends the stream closes, and the hook re-reads the history (which by then
 * carries the turn's attribution) and subscribes again for the next one.
 *
 * Sending is queuing: {@link sendMessage} and {@link sendA2uiAction} post input
 * the server runs as the next turn. A FORBIDDEN (403) failure on the first
 * history load surfaces as `forbidden` instead of an error toast, so the page
 * can render its access-denied state.
 *
 * The callbacks in `session` must be stable (memoized by the caller): a new one
 * re-subscribes.
 *
 * @param session - How to read, watch, and send to the session.
 */
export function useServerSessionChat(session: ServerSession) {
  const { sessionId, fetchHistory, createStreamAgent, sendInput, onHistory } = session;
  const dispatch = useAppDispatch();
  const store = useStore<RootState>();
  const { messages, isRunning, isStreaming, error, pendingRenderCalls, suggestions } =
    useAppSelector((s) => s.chat);
  const [forbidden, setForbidden] = useState(false);
  // Ids of messages this viewer sent: their optimistic ids differ from the
  // persisted ones until the next history read replaces them.
  const locallySentIds = useRef<Set<string>>(new Set());

  useEffect(() => {
    const controller = new AbortController();
    let agent: HttpAgent | null = null;
    dispatch(setSession(sessionId));
    setForbidden(false);

    /** Read the history and return the cursor to stream from, or null to stop. */
    const read = async (initial: boolean): Promise<number | null> => {
      try {
        const history = await fetchHistory(initial ? SUPPRESS_FORBIDDEN_TOAST : undefined);
        if (controller.signal.aborted) return null;
        dispatch(
          initial
            ? resumeSession({ sessionId, messages: history.messages })
            : syncPolledMessages({ sessionId, messages: history.messages })
        );
        // Both reducers clear isRunning; a queued or running turn shows the
        // agent working now rather than once its first event streams in.
        if (history.running) dispatch(startRun());
        void onHistory(history).catch((err: unknown) => {
          console.error("failed to load session attribution", err);
        });
        return history.streamCursor;
      } catch (err) {
        if (initial && isForbiddenError(err)) {
          setForbidden(true);
          return null;
        }
        console.error("failed to load session history", err);
        return controller.signal.aborted ? null : 0;
      }
    };

    void (async () => {
      let cursor = await read(true);
      while (cursor !== null && !controller.signal.aborted) {
        agent = createStreamAgent(cursor);
        try {
          await agent.runAgent(
            {},
            makeSubscriber(dispatch, (call) => dispatch(addPendingRenderCall(call)))
          );
        } catch (err) {
          if (controller.signal.aborted) return;
          console.error("session stream failed", err);
          await delay(RETRY_DELAY_MS, controller.signal);
        }
        if (controller.signal.aborted) return;
        dispatch(finishRun());
        cursor = await read(false);
      }
    })();

    return () => {
      controller.abort();
      agent?.abortRun();
    };
  }, [sessionId, fetchHistory, createStreamAgent, onHistory, dispatch]);

  /** Queue a chat message, showing it at once. */
  const sendMessage = useCallback(
    async (content: string) => {
      const id = crypto.randomUUID();
      dispatch(addUserMessage({ id, content }));
      locallySentIds.current.add(id);
      dispatch(startRun());
      try {
        await sendInput({ message: content });
      } catch (err) {
        // The error toast already explains it (a turn is under way, say); the
        // message is dropped on the next read.
        console.error("failed to send the message", err);
        dispatch(finishRun());
      }
    },
    [sendInput, dispatch]
  );

  /** Queue what becomes of a form's `render_a2ui` call, and show the agent working. */
  const answerForm = useCallback(
    async (toolCallId: string, content: string, declined?: boolean) => {
      const open = store.getState().chat.pendingRenderCalls;
      dispatch(clearPendingRenderCalls());
      dispatch(startRun());
      try {
        await sendInput({ a2uiAction: { toolCallId, content, declined } });
      } catch (err) {
        console.error("failed to submit the form", err);
        dispatch(finishRun());
        // A value may not have been accepted: leave the form open to correct it.
        dispatch(restorePendingRenderCalls(open));
      }
    },
    [sendInput, dispatch, store]
  );

  /**
   * Queue the answer to a form the agent rendered: the action taken and the
   * values entered, as the result of the `render_a2ui` call that drew it.
   */
  const sendA2uiAction = useCallback(
    async (action: A2UIUserAction, values: Record<string, unknown>) => {
      const pending = store.getState().chat.pendingRenderCalls;
      const target =
        pending.findLast((call) => call.surfaceId === action.surfaceId) ?? pending.at(-1);
      if (target) await answerForm(target.toolCallId, formatActionContent(action, values));
    },
    [answerForm, store]
  );

  /** Say that the viewer cannot answer the form addressed to them, and why. */
  const declineForm = useCallback(
    (toolCallId: string, reason: string) => answerForm(toolCallId, reason, true),
    [answerForm]
  );

  return {
    messages,
    sessionId,
    isRunning,
    isStreaming,
    error,
    pendingRenderCalls,
    suggestions,
    sendMessage,
    sendA2uiAction,
    declineForm,
    locallySentMessageIds: locallySentIds.current,
    forbidden,
  };
}
