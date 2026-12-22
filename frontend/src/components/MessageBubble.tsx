"use client";

import type { A2UIUserAction } from "@ag-ui/a2ui-middleware";
import type { Message } from "@ag-ui/core";
import type { ReactNode } from "react";
import { ActivityMessageBubble } from "./ActivityMessageBubble";
import { AssistantMessageBubble } from "./AssistantMessageBubble";
import { UserMessageBubble } from "./UserMessageBubble";

/**
 * Dispatch a message to the appropriate role-specific bubble component.
 *
 * `avatar` is an optional sender avatar shown beside conversational (`user` /
 * `assistant`) bubbles in workflow executions. It is also forwarded to
 * `ActivityMessageBubble`, which shows it only next to a resolved A2UI
 * surface (the user who acted on it); other activity types ignore it.
 * `isOwn` says whether the signed-in viewer is that sender, which puts the
 * bubble on the right side of the thread; it goes to the branches that can sit
 * on either side (`user` and the A2UI / approval surfaces) but not to
 * `AssistantMessageBubble`, since the agent is always on the left.
 * `isThinking` is likewise forwarded to `ActivityMessageBubble`, which uses it
 * only for the reasoning branch (live edge while the agent is still
 * reasoning). `pendingToolCallIds`, `toolResultContentByCallId`, and
 * `surfaceLockedNote` are forwarded to `ActivityMessageBubble` for its A2UI
 * branch, which uses them to lock and pre-fill an already-answered surface and
 * to lock a pending one the viewer may not submit; other activity types ignore them.
 * `canEditFiles` goes to its session-file branch, which offers **Edit** on a
 * Markdown file only when it is set.
 */
export function MessageBubble({
  message,
  isStreaming = false,
  isThinking = false,
  avatar,
  isOwn = true,
  onAction,
  onApprovalResolved,
  pendingToolCallIds,
  toolResultContentByCallId,
  supersededCallIds,
  surfaceLockedNote,
  canEditFiles,
}: {
  message: Message;
  isStreaming?: boolean;
  isThinking?: boolean;
  avatar?: ReactNode;
  /** Whether the signed-in viewer is this message's sender. */
  isOwn?: boolean;
  onAction?: (action: A2UIUserAction, values: Record<string, unknown>) => void;
  onApprovalResolved?: (toolCallId: string, decision: "approved" | "rejected" | "returned") => void;
  pendingToolCallIds?: Set<string>;
  toolResultContentByCallId?: Map<string, string>;
  /** Forwarded to `ActivityMessageBubble`, which hides the error of a replaced form. */
  supersededCallIds?: Set<string>;
  /** Whom the pending A2UI surfaces wait for, when the signed-in viewer may not submit them. */
  surfaceLockedNote?: string;
  /** Whether the viewer may save edited versions of the session's Markdown files. */
  canEditFiles?: boolean;
}) {
  if (message.role === "user")
    return <UserMessageBubble message={message} avatar={avatar} isOwn={isOwn} />;
  if (message.role === "assistant")
    return <AssistantMessageBubble message={message} isStreaming={isStreaming} avatar={avatar} />;
  if (message.role === "activity")
    return (
      <ActivityMessageBubble
        message={message}
        avatar={avatar}
        isOwn={isOwn}
        isThinking={isThinking}
        onAction={onAction}
        onApprovalResolved={onApprovalResolved}
        pendingToolCallIds={pendingToolCallIds}
        toolResultContentByCallId={toolResultContentByCallId}
        supersededCallIds={supersededCallIds}
        surfaceLockedNote={surfaceLockedNote}
        canEditFiles={canEditFiles}
      />
    );
  return null;
}
