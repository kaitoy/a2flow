import { A2UI_OPERATIONS_KEY, A2UIActivityType, type A2UIUserAction } from "@ag-ui/a2ui-middleware";
import { contentToText, type Message, type ToolMessage } from "@ag-ui/core";
import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import {
  buildRenderAckMessages,
  buildToolCallCarrierMessage,
  formatActionContent,
  mergeRecoveredValuesIntoPayload,
  type PendingRenderCall,
  parseActionContent,
  RENDER_ACK_CONTENT,
  supersededFormIds,
} from "./a2uiAction";

/**
 * How `ag-ui-adk` persists a tool result it cannot parse as JSON: the raw string
 * is wrapped, so this is what a legacy prose result reads back as after a reload.
 */
function adkWrapped(content: string): string {
  return JSON.stringify({ success: true, result: content, status: "completed" });
}

/** Any JSON object: an action's context, or a surface's data model. */
const jsonObject = fc.dictionary(
  fc.string(),
  // Parsed rather than `fc.jsonValue()`, which also gives the -0 that JSON cannot write.
  fc.json().map((text): unknown => JSON.parse(text)),
  { noNullPrototype: true }
);

/** An action on some surface, from a component that may not be known. */
const userAction = fc.record(
  {
    name: fc.string(),
    surfaceId: fc.string(),
    sourceComponentId: fc.string({ minLength: 1 }),
    context: jsonObject,
  },
  { requiredKeys: ["name", "surfaceId", "context"] }
);

describe("formatActionContent / parseActionContent", () => {
  it("round-trips an action and the submitted values as JSON", () =>
    // JSON, so ag-ui-adk stores it verbatim instead of wrapping it; and, unlike the
    // no-op acknowledgement, never parsed back as null.
    fc.assert(
      fc.property(userAction, jsonObject, (action, values) => {
        const content = formatActionContent(action, values);
        expect(JSON.parse(content)).toMatchObject({ status: "action" });
        expect(parseActionContent(content)).toEqual({ action, values });
      })
    ));

  it("defaults values to an empty object when the stored result has none", () => {
    const content = JSON.stringify({ status: "action", name: "go", surfaceId: "s1" });
    expect(parseActionContent(content)).toEqual({
      action: { name: "go", surfaceId: "s1", sourceComponentId: undefined, context: {} },
      values: {},
    });
  });

  it("recovers the legacy prose format's context as its values", () => {
    const content =
      'User performed action "confirm" on surface "result" (component: btn). Context: {"userName":"Alice"}';
    expect(parseActionContent(content)).toEqual({
      action: {
        name: "confirm",
        surfaceId: "result",
        sourceComponentId: "btn",
        context: { userName: "Alice" },
      },
      values: { userName: "Alice" },
    });
  });

  it("unwraps ag-ui-adk's wrapper around a legacy prose result", () => {
    const content = adkWrapped(
      'User performed action "confirm" on surface "result". Context: {"userName":"Alice"}'
    );
    expect(parseActionContent(content)?.values).toEqual({ userName: "Alice" });
  });

  it("returns null for RENDER_ACK_CONTENT (a no-op acknowledgement, not a real action)", () => {
    expect(parseActionContent(RENDER_ACK_CONTENT)).toBeNull();
  });

  it("returns null for content that doesn't match any known format", () => {
    expect(parseActionContent("something unrelated")).toBeNull();
    expect(parseActionContent(adkWrapped("some other tool's output"))).toBeNull();
    expect(parseActionContent(JSON.stringify({ status: "completed" }))).toBeNull();
  });

  it("returns null when a legacy result's trailing context isn't a JSON object", () => {
    expect(
      parseActionContent('User performed action "c" on surface "s". Context: not json')
    ).toBeNull();
    expect(
      parseActionContent('User performed action "c" on surface "s". Context: [1,2,3]')
    ).toBeNull();
  });
});

describe("buildToolCallCarrierMessage", () => {
  it("re-declares every answered call so ag-ui-adk can resolve its function name", () =>
    fc.assert(
      fc.property(
        fc.array(fc.record({ toolCallId: fc.string(), name: fc.string() })),
        (answered) => {
          expect(buildToolCallCarrierMessage(answered)).toMatchObject({
            role: "assistant",
            toolCalls: answered.map(({ toolCallId, name }) => ({
              id: toolCallId,
              type: "function",
              function: { name, arguments: "{}" },
            })),
          });
        }
      )
    ));
});

describe("supersededFormIds", () => {
  const form = (id: string, content: Record<string, unknown> = { [A2UI_OPERATIONS_KEY]: [] }) =>
    ({ id: `form-${id}`, role: "activity", activityType: A2UIActivityType, content }) as Message;
  const result = (toolCallId: string) =>
    ({ id: `result-${toolCallId}`, role: "tool", toolCallId, content: "{}" }) as Message;

  it("names a form whose result was followed by another form", () => {
    const messages = [form("a"), result("a"), form("b"), result("b"), form("c")];
    expect(supersededFormIds(messages)).toEqual(new Set(["a", "b"]));
  });

  it("leaves out a form with only its own turn's siblings after it", () => {
    expect(supersededFormIds([form("a"), form("b"), result("a")])).toEqual(new Set());
  });

  it("does not count a surface that is still being built or could not be", () => {
    const messages = [form("a"), result("a"), form("b", { status: "failed" })];
    expect(supersededFormIds(messages)).toEqual(new Set());
  });
});

describe("buildRenderAckMessages", () => {
  /** Pending calls on a few surfaces, so several may share the acted-on one or none has it. */
  const pendingCalls = fc.uniqueArray(
    fc.record({
      toolCallId: fc.uuid(),
      surfaceId: fc.constantFrom("result", "other", null),
    }),
    { selector: (call) => call.toolCallId, minLength: 1 }
  );

  /** Check the carrier, and return the content answering each pending call in turn. */
  function contentsFor(
    pending: PendingRenderCall[],
    ...action: [] | [A2UIUserAction, Record<string, unknown>]
  ): string[] {
    const [carrier, ...results] = buildRenderAckMessages(pending, ...action);
    expect(carrier).toMatchObject({
      role: "assistant",
      toolCalls: pending.map(({ toolCallId }) => ({
        id: toolCallId,
        function: { name: "render_a2ui" },
      })),
    });
    const answers = results as ToolMessage[];
    expect(answers.map((m) => m.toolCallId)).toEqual(pending.map((call) => call.toolCallId));
    return answers.map((m) => contentToText(m.content));
  }

  it("acknowledges every pending call with the no-op ack when there is no action", () =>
    fc.assert(
      fc.property(pendingCalls, (pending) => {
        expect(contentsFor(pending)).toEqual(pending.map(() => RENDER_ACK_CONTENT));
      })
    ));

  it("puts the action on the last call that rendered its surface, else on the last call", () =>
    fc.assert(
      fc.property(pendingCalls, jsonObject, (pending, values) => {
        const action = { name: "confirm", surfaceId: "result", context: {} };
        const contents = contentsFor(pending, action, values);

        const matching = pending.findLastIndex((call) => call.surfaceId === "result");
        const [carried] = contents.splice(matching < 0 ? pending.length - 1 : matching, 1);
        expect(parseActionContent(carried)).toEqual({ action, values });
        expect(contents.every((content) => content === RENDER_ACK_CONTENT)).toBe(true);
      })
    ));

  it("returns nothing when no render call is pending", () => {
    expect(buildRenderAckMessages([])).toEqual([]);
  });
});

describe("mergeRecoveredValuesIntoPayload", () => {
  it("lays the values over the surface's data model and leaves the rest alone", () =>
    fc.assert(
      fc.property(
        fc.option(jsonObject, { nil: undefined }),
        jsonObject.filter((values) => Object.keys(values).length > 0),
        (existing, values) => {
          const payload = [
            { version: "1.0", createSurface: { surfaceId: "s1" } },
            ...(existing
              ? [{ version: "1.0", updateDataModel: { surfaceId: "s1", value: existing } }]
              : []),
            { version: "1.0", updateDataModel: { surfaceId: "other", value: { kept: true } } },
          ];
          const before = structuredClone(payload);

          const merged = {
            version: "1.0",
            updateDataModel: { surfaceId: "s1", value: { ...existing, ...values } },
          };
          expect(mergeRecoveredValuesIntoPayload(payload, values)).toEqual(
            existing ? [payload[0], merged, payload[2]] : [...payload, merged]
          );
          expect(payload).toEqual(before);
        }
      )
    ));

  it("returns the same reference when values is empty", () => {
    const payload = [{ version: "1.0", createSurface: { surfaceId: "s1" } }];
    expect(mergeRecoveredValuesIntoPayload(payload, {})).toBe(payload);
  });

  it("returns the same reference when the payload isn't an ops array", () => {
    expect(mergeRecoveredValuesIntoPayload(null, { a: 1 })).toBeNull();
    expect(mergeRecoveredValuesIntoPayload(undefined, { a: 1 })).toBeUndefined();
    expect(mergeRecoveredValuesIntoPayload({ not: "an array" }, { a: 1 })).toEqual({
      not: "an array",
    });
  });

  it("returns the same reference when there is no createSurface op", () => {
    const payload = [{ version: "1.0", updateComponents: { surfaceId: "s1", components: [] } }];
    expect(mergeRecoveredValuesIntoPayload(payload, { a: 1 })).toBe(payload);
  });
});
