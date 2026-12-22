import {
  A2UI_OPERATIONS_KEY,
  A2UIActivityType,
  type A2UIUserAction,
  RENDER_A2UI_TOOL_NAME,
} from "@ag-ui/a2ui-middleware";
import type { AssistantMessage, Message, ToolMessage } from "@ag-ui/core";
import { A2UI_CATALOG_ID, A2UI_PROTOCOL_VERSION } from "./a2uiCatalogId";

/**
 * No-op acknowledgement content sent as the tool result of a `render_a2ui` call
 * the user never acted on. Mirrors the synthetic acknowledgement
 * `@ag-ui/a2ui-middleware` itself emits for unanswered render calls
 * (`JSON.stringify({status:"rendered"})`), and doubles as a marker the backend
 * uses to skip sender attribution for these responses — only genuine user
 * actions are attributed (see `record_new_senders` in
 * `backend/services/workflow_execution.py`).
 */
export const RENDER_ACK_CONTENT = JSON.stringify({ status: "rendered" });

/**
 * A `render_a2ui` tool call still awaiting its acknowledging tool result on the
 * next agent run. `surfaceId` is parsed from the call's arguments (null when
 * unavailable) and lets a user action target the render call that produced the
 * acted-on surface.
 */
export interface PendingRenderCall {
  /** Id of the pending `render_a2ui` tool call. */
  toolCallId: string;
  /** The A2UI surface the call rendered, or null when not parseable. */
  surfaceId: string | null;
}

/**
 * Discriminator marking a tool result as a genuine user action on a surface.
 * Deliberately distinct from {@link RENDER_ACK_CONTENT}'s `"rendered"` so the
 * backend's sender attribution keeps telling the two apart.
 */
const ACTION_STATUS = "action";

/**
 * The tool result the frontend sends for a `render_a2ui` call the user acted on.
 *
 * Serialized as JSON rather than prose because `ag-ui-adk` wraps any tool result
 * it cannot `json.loads` into `{success, result: <the string>, status: "completed"}`
 * before persisting it to the ADK session. A JSON object survives that round trip
 * byte-for-byte, so {@link parseActionContent} can still recover the submitted
 * values from a reloaded history — a plain sentence cannot.
 */
export interface A2uiActionResult {
  /** Always {@link ACTION_STATUS}; distinguishes a real action from a no-op ack. */
  status: typeof ACTION_STATUS;
  /** The action's name, as declared on the acted-on component. */
  name: string;
  /** The surface the action was performed on. */
  surfaceId: string;
  /** The component that triggered the action, when known. */
  sourceComponentId?: string;
  /** The action context the agent declared in the component's `action.event.context`. */
  context: Record<string, unknown>;
  /**
   * The surface's entire data model at submit time — every value the user typed
   * or selected, keyed by the same paths the components bind to. Unlike
   * {@link A2uiActionResult.context}, this does not depend on the agent having
   * declared any bindings, so it is the only complete record of the input.
   */
  values: Record<string, unknown>;
}

/** What {@link parseActionContent} recovers from a stored action tool result. */
export interface ParsedActionResult {
  /** The action the user performed. */
  action: A2UIUserAction;
  /** The surface's data model at submit time (see {@link A2uiActionResult.values}). */
  values: Record<string, unknown>;
}

/**
 * Serialize a user action, plus the acted-on surface's full data model, into the
 * JSON tool result sent to the agent for the `render_a2ui` call that rendered it.
 *
 * `values` gives the agent the values the user actually entered, which the
 * declared `context` alone does not (it carries only the bindings the agent wrote
 * onto the component).
 */
export function formatActionContent(
  action: A2UIUserAction,
  values: Record<string, unknown> = {}
): string {
  const result: A2uiActionResult = {
    status: ACTION_STATUS,
    name: action.name ?? "unknown_action",
    surfaceId: action.surfaceId ?? "unknown_surface",
    context: action.context ?? {},
    values,
  };
  if (action.sourceComponentId) result.sourceComponentId = action.sourceComponentId;
  return JSON.stringify(result);
}

/** Matches the legacy prose format {@link formatActionContent} used to emit. */
const LEGACY_ACTION_CONTENT_PATTERN =
  /^User performed action "([^"]*)" on surface "([^"]*)"(?: \(component: ([^)]*)\))?\. Context: ([\s\S]*)$/;

/** Narrow an unknown to a plain (non-array, non-null) object. */
function asRecord(value: unknown): Record<string, unknown> | null {
  if (value === null || typeof value !== "object" || Array.isArray(value)) return null;
  return value as Record<string, unknown>;
}

/** Parse a legacy prose action tool result. Returns `null` when it isn't one. */
function parseLegacyActionContent(content: string): ParsedActionResult | null {
  const match = LEGACY_ACTION_CONTENT_PATTERN.exec(content);
  if (!match) return null;
  const [, name, surfaceId, sourceComponentId, contextRaw] = match;
  let context: Record<string, unknown> | null;
  try {
    context = asRecord(JSON.parse(contextRaw));
  } catch {
    return null;
  }
  if (!context) return null;
  return {
    action: { name, surfaceId, sourceComponentId: sourceComponentId || undefined, context },
    // The prose format never carried the data model, so the declared context is
    // the most a session written before this format change can give back.
    values: context,
  };
}

/**
 * Recover what the user submitted from a `render_a2ui` call's stored tool result,
 * so a resolved surface can be redisplayed pre-filled.
 *
 * Accepts three shapes, in order:
 *
 * 1. The current JSON format ({@link A2uiActionResult}).
 * 2. `ag-ui-adk`'s wrapper around a legacy prose result
 *    (`{success, result: "<prose>", status: "completed"}`) — what sessions written
 *    before the JSON format read back as after a reload.
 * 3. The bare legacy prose string.
 *
 * Returns `null` for anything else, including {@link RENDER_ACK_CONTENT} — a no-op
 * acknowledgement with nothing to recover.
 */
export function parseActionContent(content: string): ParsedActionResult | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(content);
  } catch {
    return parseLegacyActionContent(content);
  }

  const record = asRecord(parsed);
  if (!record) return null;

  if (record.status === ACTION_STATUS) {
    const { name, surfaceId, sourceComponentId } = record;
    return {
      action: {
        name: typeof name === "string" ? name : "unknown_action",
        surfaceId: typeof surfaceId === "string" ? surfaceId : "unknown_surface",
        sourceComponentId: typeof sourceComponentId === "string" ? sourceComponentId : undefined,
        context: asRecord(record.context) ?? {},
      },
      values: asRecord(record.values) ?? {},
    };
  }

  // ag-ui-adk's fallback wrapper for a tool result it could not parse as JSON.
  if (typeof record.result === "string") return parseLegacyActionContent(record.result);

  return null;
}

/**
 * Recover why whoever a form was addressed to could not answer it, from the
 * form call's stored result. The backend writes `{status: "declined", reason}`
 * there (`WorkflowExecutionService.send_input`).
 *
 * @param content - The tool result.
 * @returns The reason, or `null` when the form was not declined.
 */
export function parseDeclinedReason(content: string): string | null {
  try {
    const record = asRecord(JSON.parse(content));
    return record?.status === "declined" && typeof record.reason === "string"
      ? record.reason
      : null;
  } catch {
    return null;
  }
}

/** A single A2UI operation, as produced by `render_a2ui` tool-call args. */
interface A2uiOp {
  version?: string;
  createSurface?: { surfaceId: string };
  updateDataModel?: { surfaceId: string; value?: unknown };
}

/**
 * Return a copy of an A2UI ops `payload` with `values` shallow-merged on top of its
 * surface's data model, so a resolved surface can be redisplayed pre-filled with what
 * the user actually submitted. No-op (returns `payload` unchanged) when the payload
 * isn't a recognizable ops array, has no `createSurface` op, or `values` is empty.
 * Never mutates `payload` — the caller relies on referential equality to avoid
 * rebuilding the surface on every render.
 */
export function mergeRecoveredValuesIntoPayload(
  payload: unknown,
  values: Record<string, unknown>
): unknown {
  if (!Array.isArray(payload) || Object.keys(values).length === 0) return payload;
  const ops = payload as A2uiOp[];
  const surfaceId = ops.find((op) => op.createSurface)?.createSurface?.surfaceId;
  if (!surfaceId) return payload;

  const dataOpIndex = ops.findIndex((op) => op.updateDataModel?.surfaceId === surfaceId);
  const existingValue = ops[dataOpIndex]?.updateDataModel?.value;
  const mergedOp: A2uiOp = {
    version: ops[0]?.version ?? A2UI_PROTOCOL_VERSION,
    updateDataModel: {
      surfaceId,
      value: {
        ...(existingValue && typeof existingValue === "object" ? existingValue : {}),
        ...values,
      },
    },
  };
  return dataOpIndex >= 0
    ? ops.map((op, i) => (i === dataOpIndex ? mergedOp : op))
    : [...ops, mergedOp];
}

/**
 * Build the operations that create the surface a `render_a2ui` call describes, as
 * `A2UIMiddleware` does while the call streams.
 *
 * The catalog is the host's to choose, never the agent's: A2UIMiddleware is
 * configured with `defaultCatalogId`, and its live path lets that win over any
 * `catalogId` in the tool-call args. Mirror that here rather than reading the
 * args back. `render_a2ui` has no `catalogId` parameter and its usage guide
 * says not to pass one, but nothing stops the LLM from putting one in the args
 * anyway. Honoring it would resolve against a catalog id this app never
 * registered — the live surface renders, then a rebuild (a poll or a reload)
 * throws `Catalog not found` and the surface vanishes.
 *
 * @param args - The call's parsed arguments.
 */
export function buildSurfaceOperations(args: {
  surfaceId: string;
  components?: unknown[];
  data?: unknown;
}): Record<string, unknown>[] {
  const { surfaceId, components, data } = args;
  const version = A2UI_PROTOCOL_VERSION;
  const ops: Record<string, unknown>[] = [
    { version, createSurface: { surfaceId, catalogId: A2UI_CATALOG_ID } },
    { version, updateComponents: { surfaceId, components: components ?? [] } },
  ];
  if (data != null) ops.push({ version, updateDataModel: { surfaceId, value: data } });
  return ops;
}

/**
 * Find the calls whose result was followed by another form.
 *
 * The agent learns that a form could not be drawn from its call's result, so a form
 * after that result is the agent's next attempt, and the error shown in place of the
 * first has served its purpose. A form that merely shares the broken one's turn comes
 * before the result and replaces nothing.
 *
 * @param messages - The chat's messages, in order.
 * @returns Their tool call ids, of whatever tool: look up a form's own id in it.
 */
export function supersededFormIds(messages: Message[]): Set<string> {
  // Lifecycle snapshots (`{status: "building"}`) carry no operations: no form yet.
  const lastForm = messages.findLastIndex(
    (message) =>
      message.role === "activity" &&
      message.activityType === A2UIActivityType &&
      message.content[A2UI_OPERATIONS_KEY] != null
  );
  return new Set(
    messages
      .slice(0, Math.max(lastForm, 0))
      .flatMap((message) => (message.role === "tool" ? [message.toolCallId] : []))
  );
}

/** A tool call a tool result is about to answer. */
export interface AnsweredToolCall {
  /** Id of the tool call being answered. */
  toolCallId: string;
  /** Name of the tool the agent called (e.g. `render_a2ui`). */
  name: string;
}

/**
 * Build the assistant message that re-declares the tool calls a batch of tool
 * results answers.
 *
 * Load-bearing, not cosmetic. `ag-ui-adk` resolves a tool result's function name
 * by scanning `RunAgentInput.messages` for the assistant message that issued the
 * call (`ADKAgent._extract_tool_results`), falling back to the literal string
 * `"unknown"` when it finds none. Every send builds a fresh `HttpAgent`, so
 * without this carrier the request holds tool results and nothing else: ADK
 * persists `FunctionResponse(name="unknown")` and Gemini rejects the entire
 * request with `400 INVALID_ARGUMENT`, because no function by that name was
 * ever declared.
 *
 * The carrier must be added *before* the tool messages — `ag-ui-adk` decides a
 * request is a tool-result submission by looking at the last unseen message.
 *
 * `arguments` is deliberately `"{}"`: only `function.name` is ever read from it,
 * and real arguments would hand `@ag-ui/a2ui-middleware` a second,
 * argument-bearing `render_a2ui` call to rebuild a surface from.
 */
export function buildToolCallCarrierMessage(calls: AnsweredToolCall[]): AssistantMessage {
  return {
    id: crypto.randomUUID(),
    role: "assistant",
    toolCalls: calls.map(({ toolCallId, name }) => ({
      id: toolCallId,
      type: "function",
      function: { name, arguments: "{}" },
    })),
  };
}

/**
 * Build the messages that acknowledge every pending `render_a2ui` call on the
 * next agent run: a {@link buildToolCallCarrierMessage} carrier followed by one
 * tool result per pending call.
 *
 * Without an `action`, every pending call gets the no-op
 * {@link RENDER_ACK_CONTENT}. With an `action`, the last pending call whose
 * `surfaceId` matches the acted-on surface carries
 * {@link formatActionContent} instead — including `values`, the acted-on
 * surface's full data model — so the agent receives what the user entered and
 * the backend attributes exactly that response to the acting user; the rest
 * still get the no-op acknowledgement. When no pending call matches the action's
 * surface (e.g. its arguments could not be parsed), the last pending call
 * carries the action so it is never silently dropped.
 *
 * Returns an empty array when nothing is pending — a carrier with no tool
 * results would look like an unanswered tool call.
 */
export function buildRenderAckMessages(
  pending: PendingRenderCall[],
  action?: A2UIUserAction,
  values?: Record<string, unknown>
): Array<AssistantMessage | ToolMessage> {
  if (pending.length === 0) return [];

  let actionTargetIndex = -1;
  if (action) {
    actionTargetIndex = pending.findLastIndex((call) => call.surfaceId === action.surfaceId);
    if (actionTargetIndex === -1) actionTargetIndex = pending.length - 1;
  }

  const results: ToolMessage[] = pending.map((call, index) => ({
    id: crypto.randomUUID(),
    role: "tool",
    toolCallId: call.toolCallId,
    content:
      index === actionTargetIndex && action
        ? formatActionContent(action, values ?? {})
        : RENDER_ACK_CONTENT,
  }));

  const carrier = buildToolCallCarrierMessage(
    pending.map((call) => ({ toolCallId: call.toolCallId, name: RENDER_A2UI_TOOL_NAME }))
  );
  return [carrier, ...results];
}
