"use client";

import { A2UI_OPERATIONS_KEY, A2UIActivityType, type A2UIUserAction } from "@ag-ui/a2ui-middleware";
import type { ActivityMessage } from "@ag-ui/core";
import { type ReactNode, useContext, useMemo } from "react";
import { useT } from "@/i18n/provider";
import {
  mergeRecoveredValuesIntoPayload,
  parseActionContent,
  parseDeclinedReason,
  RENDER_ACK_CONTENT,
} from "@/lib/a2uiAction";
import {
  A2UI_SOURCE_TOOL_CALL_ID_KEY,
  REASONING_ACTIVITY_TYPE,
  type ReasoningActivityContent,
  TOOL_CALL_ACTIVITY_TYPE,
  type ToolCallActivityContent,
} from "@/lib/agentActivity";
import { APPROVAL_ACTIVITY_TYPE } from "@/lib/approvalTool";
import { FormToolContext } from "@/lib/formCalls";
import { parseSessionFileResult, SESSION_FILE_ACTIVITY_TYPE } from "@/lib/sessionFileTool";
import { A2uiRenderer } from "./A2uiRenderer";
import { ApprovalControls } from "./ApprovalControls";
import { ELICITATION_ACTIVITY_TYPE, ElicitationControls } from "./ElicitationControls";
import { ReasoningBubble } from "./ReasoningBubble";
import { SessionFileCard } from "./SessionFileCard";
import { ToolActivityBubble } from "./ToolActivityBubble";

/** A resolved (non-pending) approval decision. */
type Decision = "approved" | "rejected" | "returned";

/**
 * Row class for a surface that carries a sender avatar (an answered A2UI form,
 * a decided approval): the viewer's own goes to the right edge, everyone else's
 * to the left. A surface nobody has acted on has no avatar and stays left.
 */
function surfaceRowClass(avatar: ReactNode, isOwn: boolean): string {
  if (!avatar) return "mb-3 flex justify-start";
  return `mb-3 flex items-end gap-2 ${isOwn ? "justify-end" : "justify-start"}`;
}

/**
 * Render an activity message by delegating to the renderer for its type: A2UI
 * surfaces to {@link A2uiRenderer}, approval requests to {@link ApprovalControls},
 * questions an MCP server asked mid-call to {@link ElicitationControls} (which
 * `surfaceLockedNote` locks exactly like an A2UI form),
 * files the agent wrote to {@link SessionFileCard}, tool-call status lines to
 * {@link ToolActivityBubble}, and streamed reasoning to {@link ReasoningBubble}.
 * Ignores unknown activity types.
 *
 * `avatar` is used by the A2UI branch (the user who resolved the surface's
 * pending action) and the approval branch (the user who decided the approval);
 * other branches ignore it. `isOwn` puts that avatar — and the surface it
 * belongs to — on the viewer's own (right) side of the thread, matching where
 * their text messages sit; the same branches ignore it while no avatar is shown.
 * `isThinking` is used only by the reasoning branch, to drive its live edge
 * while the agent is still actively reasoning.
 *
 * `pendingToolCallIds` and `toolResultContentByCallId` (both derived from the full
 * session history by `MessageList`) drive the A2UI branch: a surface whose
 * `render_a2ui` call id is absent from `pendingToolCallIds` is already resolved and
 * renders inert (see {@link A2uiRenderer}'s `resolved` prop), pre-filled with the
 * data model the resolving tool message recorded — so a reloaded session shows the
 * values the user submitted rather than the agent's defaults. A pending surface
 * also renders inert when `surfaceLockedNote` is given — the viewer shares the chat
 * but the form is someone else's to fill in — with that note in place of the
 * action, mirroring what {@link ApprovalControls} shows a non-approver. A form
 * whoever it was addressed to could not answer shows the reason they gave.
 * `canEditFiles` lets {@link SessionFileCard} offer **Edit** on a Markdown file.
 */
export function ActivityMessageBubble({
  message,
  avatar,
  isOwn = true,
  isThinking,
  onAction,
  onApprovalResolved,
  pendingToolCallIds,
  toolResultContentByCallId,
  supersededCallIds,
  surfaceLockedNote,
  canEditFiles = false,
}: {
  message: ActivityMessage;
  avatar?: ReactNode;
  /** Whether the signed-in viewer is the one who acted on this surface. */
  isOwn?: boolean;
  isThinking?: boolean;
  onAction?: (action: A2UIUserAction, values: Record<string, unknown>) => void;
  onApprovalResolved?: (toolCallId: string, decision: Decision) => void;
  pendingToolCallIds?: Set<string>;
  toolResultContentByCallId?: Map<string, string>;
  /** `render_a2ui` calls the agent has drawn another form since hearing back about. */
  supersededCallIds?: Set<string>;
  /**
   * Whom the pending A2UI surfaces wait for, when the signed-in viewer may not
   * submit them; omitted when they may.
   */
  surfaceLockedNote?: string;
  /** Whether the viewer may save edited versions of the session's Markdown files. */
  canEditFiles?: boolean;
}) {
  const t = useT();
  const callTool = useContext(FormToolContext);
  // A2UI branch data, computed unconditionally (hooks can't follow the early
  // returns below) but only meaningful when activityType === A2UIActivityType.
  const payload = message.content[A2UI_OPERATIONS_KEY];
  const sourceToolCallId = message.content[A2UI_SOURCE_TOOL_CALL_ID_KEY];
  const isResolved =
    typeof sourceToolCallId === "string" && !pendingToolCallIds?.has(sourceToolCallId);
  const resolvedContent =
    isResolved && typeof sourceToolCallId === "string"
      ? toolResultContentByCallId?.get(sourceToolCallId)
      : undefined;
  // Depends on the raw content string (stable across renders), not the object
  // parseActionContent returns (a fresh reference every call), so displayPayload
  // keeps its identity and A2uiRenderer doesn't rebuild the surface every render.
  const displayPayload = useMemo(() => {
    // RENDER_ACK_CONTENT means the call was auto-acknowledged, not actually
    // answered by the user — nothing to recover.
    if (!resolvedContent || resolvedContent === RENDER_ACK_CONTENT) return payload;
    const values = parseActionContent(resolvedContent)?.values;
    return values ? mergeRecoveredValuesIntoPayload(payload, values) : payload;
  }, [payload, resolvedContent]);
  const declinedReason = useMemo(
    () => (resolvedContent ? parseDeclinedReason(resolvedContent) : null),
    [resolvedContent]
  );

  if (message.activityType === TOOL_CALL_ACTIVITY_TYPE) {
    return <ToolActivityBubble content={message.content as unknown as ToolCallActivityContent} />;
  }
  if (message.activityType === SESSION_FILE_ACTIVITY_TYPE) {
    const file = parseSessionFileResult(message.content);
    if (!file) return null;
    return (
      <div className="mb-3 flex justify-start">
        <div className="w-full max-w-[85%]">
          <SessionFileCard content={file} canEdit={canEditFiles} />
        </div>
      </div>
    );
  }
  if (message.activityType === REASONING_ACTIVITY_TYPE) {
    return (
      <ReasoningBubble
        content={message.content as unknown as ReasoningActivityContent}
        isThinking={isThinking}
      />
    );
  }
  if (message.activityType === A2UIActivityType) {
    // The middleware also emits lifecycle snapshots (e.g. { status: "building" })
    // under the same activity type; only snapshots carrying operations are renderable.
    if (payload == null) return null;
    const interactive = !isResolved && !surfaceLockedNote;
    return (
      <div className={surfaceRowClass(avatar, isOwn)}>
        {!isOwn && avatar}
        <div className="max-w-[85%] w-full">
          <A2uiRenderer
            payload={displayPayload}
            onAction={interactive ? onAction : undefined}
            onToolCall={
              interactive && callTool && typeof sourceToolCallId === "string"
                ? (call) => callTool(sourceToolCallId, call)
                : undefined
            }
            resolved={!interactive}
            superseded={
              typeof sourceToolCallId === "string" && supersededCallIds?.has(sourceToolCallId)
            }
          />
          {!isResolved && surfaceLockedNote && (
            <p className="mt-3 text-sm text-on-surface-variant">{surfaceLockedNote}</p>
          )}
          {declinedReason && (
            <p className="mt-3 whitespace-pre-line text-sm text-on-surface-variant">
              {t("app.couldNotAnswer", { reason: declinedReason })}
            </p>
          )}
        </div>
        {isOwn && avatar}
      </div>
    );
  }
  if (message.activityType === APPROVAL_ACTIVITY_TYPE) {
    const content = message.content as {
      approvalId?: string;
      title?: string;
      description?: string;
    };
    if (!content.approvalId) return null;
    return (
      <div className={surfaceRowClass(avatar, isOwn)}>
        {!isOwn && avatar}
        <div className="max-w-[85%] w-full">
          <ApprovalControls
            approvalId={content.approvalId}
            title={content.title}
            description={content.description}
            toolCallId={message.id}
            onResolved={onApprovalResolved}
          />
        </div>
        {isOwn && avatar}
      </div>
    );
  }
  if (message.activityType === ELICITATION_ACTIVITY_TYPE) {
    const content = message.content as {
      elicitationId?: string;
      sessionId?: string;
      executionId?: string;
    };
    if (!content.elicitationId || !content.sessionId || !content.executionId) return null;
    return (
      <div className="mb-3 flex justify-start">
        <div className="max-w-[85%] w-full">
          <ElicitationControls
            executionId={content.executionId}
            sessionId={content.sessionId}
            elicitationId={content.elicitationId}
            canAnswer={!surfaceLockedNote}
          />
        </div>
      </div>
    );
  }
  return null;
}
