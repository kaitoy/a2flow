/**
 * @module formCalls — Answers the tool calls a form makes while the user fills it in.
 *
 * The A2UI renderer sends `checkWithTool` and `optionsFromTool` out as function calls and
 * waits for a value. This turns each into a request to the backend and its result into
 * the value the form's components read. A tool that gives no answer never blocks the
 * user: a check then passes with a warning, and options fall back to free text.
 */
import { createContext } from "react";
import {
  callToolFromForm,
  type FormCallCreate,
  type FormCallResult,
  isSessionRunInProgressError,
} from "./api";

/** `code` of the warning on a value whose tool gave no answer. */
export const UNVERIFIED_CODE = "UNVERIFIED";

/**
 * How often to retry while the turn that drew the form is ending. It usually ends at once,
 * so the wait starts short and doubles up to a second.
 */
const TURN_END_RETRIES = 13;
const TURN_END_RETRY_MS = 100;
const TURN_END_MAX_RETRY_MS = 1_000;

/** A function call as the A2UI renderer sends it, its bindings resolved. */
export interface FormFunctionCall {
  "@call": string;
  args?: Record<string, unknown>;
}

/** A tool call, for whichever form makes it. */
export type FormToolCall = Omit<FormCallCreate, "toolCallId">;

/** Calls a tool for one form and resolves to the backend's result. */
export type FormToolCaller = (call: FormToolCall) => Promise<FormCallResult>;

/** What `optionsFromTool` evaluates to: null when the tool gave no answer. */
export type ToolOptions = { options: NonNullable<FormCallResult["options"]> | null };

/** Calls a tool for the form a `render_a2ui` call drew; absent where forms cannot call any. */
export const FormToolContext = createContext<
  ((toolCallId: string, call: FormToolCall) => Promise<FormCallResult>) | null
>(null);

/**
 * Create the caller a workflow session's page provides through {@link FormToolContext}.
 *
 * A form is on screen moments before the turn that drew it has ended, when the backend
 * still refuses its calls, so those are retried.
 */
export function createFormToolCaller(executionId: string, sessionId: string) {
  return async (toolCallId: string, call: FormToolCall) => {
    for (let attempt = 0; ; attempt += 1) {
      try {
        return await callToolFromForm(executionId, sessionId, { ...call, toolCallId });
      } catch (err) {
        if (!isSessionRunInProgressError(err) || attempt === TURN_END_RETRIES) throw err;
        const wait = Math.min(TURN_END_RETRY_MS * 2 ** attempt, TURN_END_MAX_RETRY_MS);
        await new Promise((resolve) => setTimeout(resolve, wait));
      }
    }
  };
}

/** Whether an argument is still to be filled in. */
function isEmpty(value: unknown): boolean {
  return value == null || value === "" || (Array.isArray(value) && value.length === 0);
}

/**
 * Work out the value of a function call a form made.
 *
 * @param call - The call.
 * @param caller - Reaches the backend; without one the tool counts as unavailable.
 * @returns A validation result for `checkWithTool`, {@link ToolOptions} otherwise.
 */
export async function answerFormCall(
  call: FormFunctionCall,
  caller: FormToolCaller | undefined
): Promise<unknown> {
  const args = call.args ?? {};
  const isOptions = call["@call"] === "optionsFromTool";
  if (Object.values(args.arguments ?? {}).some(isEmpty)) {
    return isOptions ? { options: [] } : { valid: true };
  }
  const result = await caller?.({
    ...args,
    function: isOptions ? "optionsFromTool" : "checkWithTool",
  } as FormToolCall).catch((err: unknown) => {
    console.error("a form's tool call failed", err);
    return undefined;
  });
  if (isOptions) {
    return { options: result?.available ? (result.options ?? []) : null };
  }
  return result?.available
    ? { valid: result.valid === true }
    : { valid: false, severity: "warning", code: UNVERIFIED_CODE };
}
