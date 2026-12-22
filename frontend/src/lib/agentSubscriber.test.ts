import {
  A2UI_OPERATIONS_KEY,
  A2UIActivityType,
  RENDER_A2UI_TOOL_NAME,
} from "@ag-ui/a2ui-middleware";
import { afterEach, describe, expect, it, vi } from "vitest";
import { loadMessages } from "@/i18n/load";
import { ja } from "@/i18n/messages/ja";
import { createTranslator, defaultTranslator, setActiveTranslator } from "@/i18n/translate";
import { supersededFormIds } from "@/lib/a2uiAction";
import {
  A2UI_SOURCE_TOOL_CALL_ID_KEY,
  CALL_MCP_TOOL_NAME,
  TOOL_CALL_ACTIVITY_TYPE,
} from "@/lib/agentActivity";
import { createAgentSubscriber } from "@/lib/agentSubscriber";
import { RENDER_APPROVAL_TOOL_NAME } from "@/lib/approvalTool";
import { SUGGEST_REPLIES_TOOL_NAME } from "@/lib/replySuggestions";
import { makeStore } from "@/test/test-utils";

function lastActivity(store: ReturnType<typeof makeStore>) {
  const messages = store.getState().chat.messages;
  return messages[messages.length - 1];
}

describe("createAgentSubscriber", () => {
  it("adds a running tool line on tool-call start and marks it done on end", async () => {
    const store = makeStore();
    const sub = createAgentSubscriber(store.dispatch, { onRenderA2uiEnd: vi.fn() });

    await sub.onToolCallStartEvent?.({
      event: { toolCallId: "tc-1", toolCallName: "list_workflow_tasks" },
    } as never);
    let msg = lastActivity(store);
    expect(msg.role).toBe("activity");
    expect((msg.content as { status: string }).status).toBe("running");

    await sub.onToolCallEndEvent?.({
      event: { toolCallId: "tc-1" },
      toolCallName: "list_workflow_tasks",
      toolCallArgs: {},
    } as never);
    msg = lastActivity(store);
    expect(store.getState().chat.messages).toHaveLength(1);
    expect((msg.content as { status: string }).status).toBe("done");
  });

  it("labels a call_mcp_tool end with the real tool name and an MCP flag", async () => {
    const store = makeStore();
    const sub = createAgentSubscriber(store.dispatch, { onRenderA2uiEnd: vi.fn() });

    await sub.onToolCallEndEvent?.({
      event: { toolCallId: "tc-mcp" },
      toolCallName: CALL_MCP_TOOL_NAME,
      toolCallArgs: { tool_name: "search_web" },
    } as never);
    const msg = lastActivity(store);
    if (msg.role !== "activity") throw new Error("expected activity message");
    expect(msg.activityType).toBe(TOOL_CALL_ACTIVITY_TYPE);
    expect(msg.content).toMatchObject({ name: "search_web", status: "done", isMcp: true });
  });

  it("carries the proxied tool's own arguments onto the line", async () => {
    const store = makeStore();
    const sub = createAgentSubscriber(store.dispatch, { onRenderA2uiEnd: vi.fn() });

    await sub.onToolCallEndEvent?.({
      event: { toolCallId: "tc-mcp" },
      toolCallName: CALL_MCP_TOOL_NAME,
      toolCallArgs: { server_id: "srv-1", tool_name: "search_web", arguments: { q: "rust" } },
    } as never);
    expect(lastActivity(store).content).toMatchObject({ args: { q: "rust" } });
  });

  it("attaches a tool result to the line that made the call", async () => {
    const store = makeStore();
    const sub = createAgentSubscriber(store.dispatch, { onRenderA2uiEnd: vi.fn() });

    await sub.onToolCallEndEvent?.({
      event: { toolCallId: "tc-mcp" },
      toolCallName: CALL_MCP_TOOL_NAME,
      toolCallArgs: { tool_name: "search_web", arguments: {} },
    } as never);
    await sub.onToolCallResultEvent?.({
      event: { toolCallId: "tc-mcp", content: '{"result":{"content":["ok"]}}' },
    } as never);

    expect(store.getState().chat.messages).toHaveLength(1);
    expect(lastActivity(store).content).toMatchObject({
      name: "search_web",
      result: { result: { content: ["ok"] } },
      mocked: false,
    });
  });

  it("flags a mocked result on the line", async () => {
    const store = makeStore();
    const sub = createAgentSubscriber(store.dispatch, { onRenderA2uiEnd: vi.fn() });

    await sub.onToolCallEndEvent?.({
      event: { toolCallId: "tc-mcp" },
      toolCallName: CALL_MCP_TOOL_NAME,
      toolCallArgs: { tool_name: "delete_record", arguments: {} },
    } as never);
    await sub.onToolCallResultEvent?.({
      event: { toolCallId: "tc-mcp", content: '{"result":{},"mocked":true}' },
    } as never);

    expect(lastActivity(store).content).toMatchObject({ mocked: true });
  });

  it("records where a form's result came, after the form and before its rewrite", async () => {
    const store = makeStore();
    const sub = createAgentSubscriber(store.dispatch, { onRenderA2uiEnd: vi.fn() });
    const draw = async (toolCallId: string) => {
      await sub.onActivitySnapshotEvent?.({
        event: {
          messageId: `a2ui-surface-${toolCallId}`,
          activityType: A2UIActivityType,
          content: { [A2UI_OPERATIONS_KEY]: [] },
        },
      } as never);
      await sub.onToolCallEndEvent?.({
        event: { toolCallId },
        toolCallName: RENDER_A2UI_TOOL_NAME,
        toolCallArgs: {},
      } as never);
    };
    await draw("broken");
    await sub.onToolCallResultEvent?.({
      event: { messageId: "result", toolCallId: "broken", content: '{"status":"failed"}' },
    } as never);
    await draw("rewritten");

    const { messages } = store.getState().chat;
    expect(messages.map((m) => m.id)).toEqual([
      "a2ui-surface-broken",
      "result",
      "a2ui-surface-rewritten",
    ]);
    expect(supersededFormIds(messages)).toEqual(new Set(["broken"]));
  });

  it("does not create a tool line for render tools", async () => {
    const store = makeStore();
    const onRenderA2uiEnd = vi.fn();
    const sub = createAgentSubscriber(store.dispatch, { onRenderA2uiEnd });

    await sub.onToolCallStartEvent?.({
      event: { toolCallId: "tc-a2ui", toolCallName: RENDER_A2UI_TOOL_NAME },
    } as never);
    expect(store.getState().chat.messages).toHaveLength(0);

    await sub.onToolCallEndEvent?.({
      event: { toolCallId: "tc-a2ui" },
      toolCallName: RENDER_A2UI_TOOL_NAME,
      toolCallArgs: { surfaceId: "surf-1" },
    } as never);
    // The parsed args ride along so the caller can record which surface the
    // pending call rendered.
    expect(onRenderA2uiEnd).toHaveBeenCalledWith("tc-a2ui", { surfaceId: "surf-1" });
    expect(store.getState().chat.messages).toHaveLength(0);
  });

  it("routes render_approval ends to onRenderApprovalEnd without a tool line", async () => {
    const store = makeStore();
    const onRenderApprovalEnd = vi.fn();
    const sub = createAgentSubscriber(store.dispatch, {
      onRenderA2uiEnd: vi.fn(),
      onRenderApprovalEnd,
    });

    await sub.onToolCallEndEvent?.({
      event: { toolCallId: "tc-appr" },
      toolCallName: RENDER_APPROVAL_TOOL_NAME,
      toolCallArgs: { approvalId: "appr-1" },
    } as never);
    expect(onRenderApprovalEnd).toHaveBeenCalledWith("tc-appr", { approvalId: "appr-1" });
    expect(store.getState().chat.messages).toHaveLength(0);
  });

  it("stores a suggest_replies call's replies without a tool line", async () => {
    const store = makeStore();
    const sub = createAgentSubscriber(store.dispatch, { onRenderA2uiEnd: vi.fn() });

    await sub.onToolCallStartEvent?.({
      event: { toolCallId: "tc-sug", toolCallName: SUGGEST_REPLIES_TOOL_NAME },
    } as never);
    expect(store.getState().chat.messages).toHaveLength(0);

    await sub.onToolCallEndEvent?.({
      event: { toolCallId: "tc-sug" },
      toolCallName: SUGGEST_REPLIES_TOOL_NAME,
      toolCallArgs: { suggestions: ["Yes, go ahead", " Skip this step ", 7] },
    } as never);
    expect(store.getState().chat.suggestions).toEqual(["Yes, go ahead", "Skip this step"]);
    expect(store.getState().chat.messages).toHaveLength(0);

    // The bare ack that comes back has no line to attach to, and must not
    // conjure one.
    await sub.onToolCallResultEvent?.({
      event: { toolCallId: "tc-sug", content: '{"status":"ok"}' },
    } as never);
    expect(store.getState().chat.messages).toHaveLength(0);
  });

  it("accumulates reasoning content into a reasoning activity", async () => {
    const store = makeStore();
    const sub = createAgentSubscriber(store.dispatch, { onRenderA2uiEnd: vi.fn() });

    await sub.onReasoningMessageStartEvent?.({ event: { messageId: "r-1" } } as never);
    await sub.onReasoningMessageContentEvent?.({
      event: { messageId: "r-1", delta: "Plan" },
      reasoningMessageBuffer: "Plan the steps",
    } as never);

    const msg = lastActivity(store);
    expect(store.getState().chat.messages).toHaveLength(1);
    expect(msg.content).toMatchObject({ text: "Plan the steps" });
  });

  it("stamps sourceToolCallId onto an A2UI activity snapshot from its messageId", async () => {
    const store = makeStore();
    const sub = createAgentSubscriber(store.dispatch, { onRenderA2uiEnd: vi.fn() });

    await sub.onActivitySnapshotEvent?.({
      event: {
        messageId: "a2ui-surface-tc-live-1",
        activityType: A2UIActivityType,
        content: { a2ui_operations: [] },
      },
    } as never);

    const msg = lastActivity(store);
    expect(msg.content).toMatchObject({ [A2UI_SOURCE_TOOL_CALL_ID_KEY]: "tc-live-1" });
  });

  it("leaves non-A2UI activity snapshots untouched", async () => {
    const store = makeStore();
    const sub = createAgentSubscriber(store.dispatch, { onRenderA2uiEnd: vi.fn() });

    await sub.onActivitySnapshotEvent?.({
      event: { messageId: "other-1", activityType: "some_other_type", content: { foo: "bar" } },
    } as never);

    const msg = lastActivity(store);
    expect(msg.content).toEqual({ foo: "bar" });
  });

  describe("run errors", () => {
    afterEach(() => setActiveTranslator(defaultTranslator));

    it("shows an error code the GUI knows in the language on screen", async () => {
      setActiveTranslator(createTranslator("ja", await loadMessages("ja")));
      const store = makeStore();
      const sub = createAgentSubscriber(store.dispatch, { onRenderA2uiEnd: vi.fn() });

      await sub.onRunErrorEvent?.({
        event: { code: "LLM_NOT_CONFIGURED", message: "This tenant's LLM is not set up" },
      } as never);

      expect(store.getState().chat.error).toBe(ja["errors.LLM_NOT_CONFIGURED"]);
    });

    it("falls back to the message for any other code", async () => {
      setActiveTranslator(createTranslator("ja", await loadMessages("ja")));
      const store = makeStore();
      const sub = createAgentSubscriber(store.dispatch, { onRenderA2uiEnd: vi.fn() });

      await sub.onRunErrorEvent?.({
        event: { code: "EXECUTION_ERROR", message: "model exploded" },
      } as never);

      expect(store.getState().chat.error).toBe("model exploded");
    });
  });
});
