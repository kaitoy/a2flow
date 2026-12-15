"use client";

import { useCallback, useState } from "react";
import { useT } from "@/i18n/provider";
import {
  type CallOptions,
  createSessionStreamAgent,
  getExecutionSessionHistory,
  getUsersByIds,
  listWorkflowTasks,
  type SessionInput,
  type StreamedSessionHistory,
  sendSessionInput,
  type User,
  uploadSessionFile,
  type WorkflowTask,
} from "@/lib/api";
import { setError } from "@/store/chatSlice";
import { useAppDispatch } from "@/store/hooks";
import { useServerSessionChat } from "./useServerSessionChat";

/**
 * Follow and take part in one session of a workflow execution.
 *
 * The server runs every turn of a workflow session -- its kickoff, a resumption
 * after an approval, and whatever someone sends -- so the chat only reads,
 * watches, and queues input (see {@link useServerSessionChat}). On top of that,
 * each history read brings the turn's sender and task attribution, and the
 * run's tasks.
 *
 * Files are uploaded before their message is queued, so an abandoned draft
 * leaves nothing behind, and the message names them so the transcript still
 * shows what was attached. Approvals are decided in their own controls
 * (`PATCH /approvals`), never here.
 *
 * @param executionId - The WorkflowExecution the session belongs to.
 * @param sessionId - The ADK session to follow.
 * @param initiatorId - The run's initiator, whom unattributed messages fall
 *   back to.
 */
export function useExecutionSessionChat(
  executionId: string,
  sessionId: string,
  initiatorId: string
) {
  const t = useT();
  const dispatch = useAppDispatch();
  const [messageSenders, setMessageSenders] = useState<Map<string, string>>(new Map());
  const [senderUsers, setSenderUsers] = useState<Map<string, User>>(new Map());
  const [messageTasks, setMessageTasks] = useState<Map<string, string>>(new Map());
  const [tasks, setTasks] = useState<WorkflowTask[]>([]);

  const fetchHistory = useCallback(
    (options?: CallOptions) => getExecutionSessionHistory(executionId, sessionId, options),
    [executionId, sessionId]
  );
  const createStreamAgent = useCallback(
    (cursor: number) => createSessionStreamAgent(executionId, sessionId, cursor),
    [executionId, sessionId]
  );
  const sendInput = useCallback(
    (input: SessionInput) => sendSessionInput(executionId, sessionId, input),
    [executionId, sessionId]
  );
  /** Apply the sender and task attribution a history read carries. */
  const onHistory = useCallback(
    async (history: StreamedSessionHistory) => {
      setMessageSenders(history.senders);
      setMessageTasks(history.tasks);
      const [users, taskList] = await Promise.all([
        getUsersByIds([initiatorId, ...history.senders.values()]),
        listWorkflowTasks(executionId),
      ]);
      setSenderUsers(users);
      setTasks(taskList);
    },
    [executionId, initiatorId]
  );

  const chat = useServerSessionChat({
    sessionId,
    fetchHistory,
    createStreamAgent,
    sendInput,
    onHistory,
  });
  const queueMessage = chat.sendMessage;

  /** Queue a chat message, uploading its attachments first. */
  const sendMessage = useCallback(
    async (prompt: string, files: File[] = []) => {
      let content = prompt;
      try {
        if (files.length > 0) {
          const uploaded = await Promise.all(
            files.map((file) => uploadSessionFile(executionId, file))
          );
          // The stored names, which may be numbered variants of the picked ones.
          const names = uploaded.map((file) => file.name).join(", ");
          content = `${prompt}\n\nAttached files: ${names}`.trim();
        }
      } catch (err) {
        console.error("failed to upload session files", err);
        dispatch(setError(t("chat.theFilesCouldNotBeAttachedNothing")));
        return;
      }
      await queueMessage(content);
    },
    [executionId, queueMessage, dispatch, t]
  );

  return {
    ...chat,
    sendMessage,
    messageSenders,
    senderUsers,
    messageTasks,
    tasks,
  };
}
