import { A2UI_OPERATIONS_KEY, A2UIActivityType } from "@ag-ui/a2ui-middleware";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { formatActionContent, RENDER_ACK_CONTENT } from "@/lib/a2uiAction";
import {
  A2UI_SOURCE_TOOL_CALL_ID_KEY,
  REASONING_ACTIVITY_TYPE,
  TOOL_CALL_ACTIVITY_TYPE,
} from "@/lib/agentActivity";
import { APPROVAL_ACTIVITY_TYPE } from "@/lib/approvalTool";
import { ActivityMessageBubble } from "./ActivityMessageBubble";

vi.mock("./A2uiRenderer", () => ({
  A2uiRenderer: ({
    onAction,
    resolved,
    payload,
  }: {
    onAction?: unknown;
    resolved?: boolean;
    payload?: unknown;
  }) => (
    <div
      data-testid="a2ui-renderer-mock"
      data-has-action={String(!!onAction)}
      data-resolved={String(!!resolved)}
      data-payload={JSON.stringify(payload)}
    />
  ),
}));

vi.mock("./ApprovalControls", () => ({
  ApprovalControls: ({ approvalId }: { approvalId: string }) => (
    <div data-testid="approval-controls-mock" data-approval-id={approvalId} />
  ),
}));

vi.mock("./ElicitationControls", () => ({
  ELICITATION_ACTIVITY_TYPE: "mcp_elicitation",
  ElicitationControls: ({
    elicitationId,
    canAnswer,
  }: {
    elicitationId: string;
    canAnswer: boolean;
  }) => (
    <div
      data-testid="elicitation-controls-mock"
      data-elicitation-id={elicitationId}
      data-can-answer={String(canAnswer)}
    />
  ),
}));

describe("ActivityMessageBubble", () => {
  it("renders ElicitationControls for a question an MCP server asked", () => {
    render(
      <ActivityMessageBubble
        message={{
          id: "q1",
          role: "activity",
          activityType: "mcp_elicitation",
          content: { elicitationId: "q1", sessionId: "s1", executionId: "e1" },
        }}
        surfaceLockedNote="Waiting for Dan to respond."
      />
    );
    const controls = screen.getByTestId("elicitation-controls-mock");
    expect(controls).toHaveAttribute("data-elicitation-id", "q1");
    expect(controls).toHaveAttribute("data-can-answer", "false");
  });

  it("renders nothing for a question missing the ids it is read by", () => {
    const { container } = render(
      <ActivityMessageBubble
        message={{
          id: "q1",
          role: "activity",
          activityType: "mcp_elicitation",
          content: { elicitationId: "q1" },
        }}
      />
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("renders A2uiRenderer for matching activityType", () => {
    render(
      <ActivityMessageBubble
        message={{
          id: "1",
          role: "activity",
          activityType: A2UIActivityType,
          content: { a2ui_operations: [] },
        }}
      />
    );
    expect(screen.getByTestId("a2ui-renderer-mock")).toBeInTheDocument();
  });

  it("renders null for an A2UI lifecycle snapshot without operations", () => {
    const { container } = render(
      <ActivityMessageBubble
        message={{
          id: "1",
          role: "activity",
          activityType: A2UIActivityType,
          content: { status: "building" },
        }}
      />
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("renders null for unknown activityType", () => {
    const { container } = render(
      <ActivityMessageBubble
        message={{ id: "1", role: "activity", activityType: "unknown", content: {} }}
      />
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("forwards onAction to A2uiRenderer", () => {
    const onAction = vi.fn();
    render(
      <ActivityMessageBubble
        message={{
          id: "1",
          role: "activity",
          activityType: A2UIActivityType,
          content: { a2ui_operations: [] },
        }}
        onAction={onAction}
      />
    );
    expect(screen.getByTestId("a2ui-renderer-mock")).toHaveAttribute("data-has-action", "true");
  });

  it("renders the avatar beside an A2UI surface when provided", () => {
    render(
      <ActivityMessageBubble
        message={{
          id: "1",
          role: "activity",
          activityType: A2UIActivityType,
          content: { a2ui_operations: [] },
        }}
        avatar={<div data-testid="mock-avatar" />}
      />
    );
    expect(screen.getByTestId("mock-avatar")).toBeInTheDocument();
  });

  it("puts an A2UI surface the viewer answered on the right, avatar trailing", () => {
    const { container } = render(
      <ActivityMessageBubble
        message={{
          id: "1",
          role: "activity",
          activityType: A2UIActivityType,
          content: { a2ui_operations: [] },
        }}
        avatar={<div data-testid="mock-avatar" />}
        isOwn
      />
    );
    const row = container.firstChild as HTMLElement;
    expect(row).toHaveClass("justify-end");
    expect(row.lastChild).toBe(screen.getByTestId("mock-avatar"));
  });

  it("puts an A2UI surface someone else answered on the left, avatar leading", () => {
    const { container } = render(
      <ActivityMessageBubble
        message={{
          id: "1",
          role: "activity",
          activityType: A2UIActivityType,
          content: { a2ui_operations: [] },
        }}
        avatar={<div data-testid="mock-avatar" />}
        isOwn={false}
      />
    );
    const row = container.firstChild as HTMLElement;
    expect(row).toHaveClass("justify-start");
    expect(row.firstChild).toBe(screen.getByTestId("mock-avatar"));
  });

  it("keeps an unanswered A2UI surface on the left", () => {
    const { container } = render(
      <ActivityMessageBubble
        message={{
          id: "1",
          role: "activity",
          activityType: A2UIActivityType,
          content: { a2ui_operations: [] },
        }}
      />
    );
    // No avatar means nobody has acted on it, so ownership never applies.
    expect(container.firstChild).toHaveClass("justify-start");
    expect(container.firstChild).not.toHaveClass("items-end");
  });

  it("ignores the avatar for the tool_call activity type", () => {
    render(
      <ActivityMessageBubble
        message={{
          id: "tc-1",
          role: "activity",
          activityType: TOOL_CALL_ACTIVITY_TYPE,
          content: { name: "search_web", status: "done" },
        }}
        avatar={<div data-testid="mock-avatar" />}
      />
    );
    expect(screen.queryByTestId("mock-avatar")).not.toBeInTheDocument();
  });

  it("renders ApprovalControls for the approval activity type", () => {
    render(
      <ActivityMessageBubble
        message={{
          id: "tc-1",
          role: "activity",
          activityType: APPROVAL_ACTIVITY_TYPE,
          content: { approvalId: "appr-1", title: "Deploy?" },
        }}
      />
    );
    expect(screen.getByTestId("approval-controls-mock")).toHaveAttribute(
      "data-approval-id",
      "appr-1"
    );
  });

  it("renders the avatar beside the approval controls when provided", () => {
    render(
      <ActivityMessageBubble
        message={{
          id: "tc-1",
          role: "activity",
          activityType: APPROVAL_ACTIVITY_TYPE,
          content: { approvalId: "appr-1", title: "Deploy?" },
        }}
        avatar={<div data-testid="mock-avatar" />}
      />
    );
    expect(screen.getByTestId("approval-controls-mock")).toBeInTheDocument();
    expect(screen.getByTestId("mock-avatar")).toBeInTheDocument();
  });

  it("puts an approval the viewer decided on the right, avatar trailing", () => {
    const { container } = render(
      <ActivityMessageBubble
        message={{
          id: "tc-1",
          role: "activity",
          activityType: APPROVAL_ACTIVITY_TYPE,
          content: { approvalId: "appr-1", title: "Deploy?" },
        }}
        avatar={<div data-testid="mock-avatar" />}
        isOwn
      />
    );
    const row = container.firstChild as HTMLElement;
    expect(row).toHaveClass("justify-end");
    expect(row.lastChild).toBe(screen.getByTestId("mock-avatar"));
  });

  it("puts an approval someone else decided on the left, avatar leading", () => {
    const { container } = render(
      <ActivityMessageBubble
        message={{
          id: "tc-1",
          role: "activity",
          activityType: APPROVAL_ACTIVITY_TYPE,
          content: { approvalId: "appr-1", title: "Deploy?" },
        }}
        avatar={<div data-testid="mock-avatar" />}
        isOwn={false}
      />
    );
    const row = container.firstChild as HTMLElement;
    expect(row).toHaveClass("justify-start");
    expect(row.firstChild).toBe(screen.getByTestId("mock-avatar"));
  });

  it("renders a tool-call status line for the tool_call activity type", () => {
    render(
      <ActivityMessageBubble
        message={{
          id: "tc-1",
          role: "activity",
          activityType: TOOL_CALL_ACTIVITY_TYPE,
          content: { name: "search_web", status: "done", isMcp: true },
        }}
      />
    );
    expect(screen.getByText("search_web")).toBeInTheDocument();
    expect(screen.getByText("done")).toBeInTheDocument();
    expect(screen.getByText("MCP")).toBeInTheDocument();
  });

  it("renders reasoning text for the reasoning activity type", () => {
    render(
      <ActivityMessageBubble
        message={{
          id: "r-1",
          role: "activity",
          activityType: REASONING_ACTIVITY_TYPE,
          content: { text: "Let me think about this." },
        }}
      />
    );
    expect(screen.getByText("Let me think about this.")).toBeInTheDocument();
  });

  it("forwards isThinking to the reasoning bubble's live edge", () => {
    const { container } = render(
      <ActivityMessageBubble
        message={{
          id: "r-1",
          role: "activity",
          activityType: REASONING_ACTIVITY_TYPE,
          content: { text: "Let me think about this." },
        }}
        isThinking={true}
      />
    );
    expect(container.querySelector(".live-edge")).toBeInTheDocument();
  });

  it("renders null for an approval activity missing approvalId", () => {
    const { container } = render(
      <ActivityMessageBubble
        message={{
          id: "tc-1",
          role: "activity",
          activityType: APPROVAL_ACTIVITY_TYPE,
          content: {},
        }}
      />
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("renders an A2UI surface as interactive when its render call is pending", () => {
    render(
      <ActivityMessageBubble
        message={{
          id: "1",
          role: "activity",
          activityType: A2UIActivityType,
          content: { [A2UI_OPERATIONS_KEY]: [], [A2UI_SOURCE_TOOL_CALL_ID_KEY]: "tc-1" },
        }}
        onAction={vi.fn()}
        pendingToolCallIds={new Set(["tc-1"])}
      />
    );
    const el = screen.getByTestId("a2ui-renderer-mock");
    expect(el).toHaveAttribute("data-resolved", "false");
    expect(el).toHaveAttribute("data-has-action", "true");
  });

  it("renders an A2UI surface as resolved when its render call is absent from pendingToolCallIds", () => {
    render(
      <ActivityMessageBubble
        message={{
          id: "1",
          role: "activity",
          activityType: A2UIActivityType,
          content: { [A2UI_OPERATIONS_KEY]: [], [A2UI_SOURCE_TOOL_CALL_ID_KEY]: "tc-1" },
        }}
        onAction={vi.fn()}
        pendingToolCallIds={new Set()}
      />
    );
    const el = screen.getByTestId("a2ui-renderer-mock");
    expect(el).toHaveAttribute("data-resolved", "true");
    expect(el).toHaveAttribute("data-has-action", "false");
  });

  it("renders a pending A2UI surface inert with a waiting note when the viewer cannot act on it", () => {
    render(
      <ActivityMessageBubble
        message={{
          id: "1",
          role: "activity",
          activityType: A2UIActivityType,
          content: { [A2UI_OPERATIONS_KEY]: [], [A2UI_SOURCE_TOOL_CALL_ID_KEY]: "tc-1" },
        }}
        onAction={vi.fn()}
        pendingToolCallIds={new Set(["tc-1"])}
        surfaceLockedNote="Waiting for Dan to respond."
      />
    );
    const el = screen.getByTestId("a2ui-renderer-mock");
    expect(el).toHaveAttribute("data-resolved", "true");
    expect(el).toHaveAttribute("data-has-action", "false");
    expect(screen.getByText("Waiting for Dan to respond.")).toBeInTheDocument();
  });

  it("shows no waiting note on a resolved surface even when the viewer cannot act", () => {
    render(
      <ActivityMessageBubble
        message={{
          id: "1",
          role: "activity",
          activityType: A2UIActivityType,
          content: { [A2UI_OPERATIONS_KEY]: [], [A2UI_SOURCE_TOOL_CALL_ID_KEY]: "tc-1" },
        }}
        onAction={vi.fn()}
        pendingToolCallIds={new Set()}
        surfaceLockedNote="Waiting for Dan to respond."
      />
    );
    expect(screen.queryByText("Waiting for Dan to respond.")).not.toBeInTheDocument();
  });

  it("pre-fills a resolved surface with the data model the user submitted", () => {
    const payload = [
      { version: "v0.9", createSurface: { surfaceId: "s1" } },
      { version: "v0.9", updateDataModel: { surfaceId: "s1", value: { plan: [] } } },
    ];
    // The submitted data model carries every input the user made — not just the
    // `context` bindings the agent happened to declare on the button.
    const content = formatActionContent(
      { name: "confirm", surfaceId: "s1", sourceComponentId: "btn", context: {} },
      { userName: "Alice", plan: ["pro"] }
    );
    render(
      <ActivityMessageBubble
        message={{
          id: "1",
          role: "activity",
          activityType: A2UIActivityType,
          content: { [A2UI_OPERATIONS_KEY]: payload, [A2UI_SOURCE_TOOL_CALL_ID_KEY]: "tc-1" },
        }}
        pendingToolCallIds={new Set()}
        toolResultContentByCallId={new Map([["tc-1", content]])}
      />
    );
    const rendered = JSON.parse(
      screen.getByTestId("a2ui-renderer-mock").getAttribute("data-payload") ?? "null"
    );
    expect(rendered).toEqual([
      payload[0],
      {
        version: "v0.9",
        updateDataModel: { surfaceId: "s1", value: { userName: "Alice", plan: ["pro"] } },
      },
    ]);
  });

  it("pre-fills from a legacy prose tool result wrapped by ag-ui-adk", () => {
    const payload = [{ version: "v0.9", createSurface: { surfaceId: "s1" } }];
    // How a session written before the JSON format reads back after a reload.
    const content = JSON.stringify({
      success: true,
      result:
        'User performed action "confirm" on surface "s1" (component: btn). Context: {"userName":"Alice"}',
      status: "completed",
    });
    render(
      <ActivityMessageBubble
        message={{
          id: "1",
          role: "activity",
          activityType: A2UIActivityType,
          content: { [A2UI_OPERATIONS_KEY]: payload, [A2UI_SOURCE_TOOL_CALL_ID_KEY]: "tc-1" },
        }}
        pendingToolCallIds={new Set()}
        toolResultContentByCallId={new Map([["tc-1", content]])}
      />
    );
    const rendered = JSON.parse(
      screen.getByTestId("a2ui-renderer-mock").getAttribute("data-payload") ?? "null"
    );
    expect(rendered).toEqual([
      ...payload,
      { version: "v0.9", updateDataModel: { surfaceId: "s1", value: { userName: "Alice" } } },
    ]);
  });

  it("does not augment the payload when the resolving tool result is just the no-op ack", () => {
    const payload = [{ version: "v0.9", createSurface: { surfaceId: "s1" } }];
    render(
      <ActivityMessageBubble
        message={{
          id: "1",
          role: "activity",
          activityType: A2UIActivityType,
          content: { [A2UI_OPERATIONS_KEY]: payload, [A2UI_SOURCE_TOOL_CALL_ID_KEY]: "tc-1" },
        }}
        pendingToolCallIds={new Set()}
        toolResultContentByCallId={new Map([["tc-1", RENDER_ACK_CONTENT]])}
      />
    );
    const rendered = JSON.parse(
      screen.getByTestId("a2ui-renderer-mock").getAttribute("data-payload") ?? "null"
    );
    expect(rendered).toEqual(payload);
  });

  it("shows why whoever a form was addressed to could not answer it", () => {
    render(
      <ActivityMessageBubble
        message={{
          id: "a2ui-1",
          role: "activity",
          activityType: A2UIActivityType,
          content: { [A2UI_OPERATIONS_KEY]: [], [A2UI_SOURCE_TOOL_CALL_ID_KEY]: "tc-1" },
        }}
        pendingToolCallIds={new Set()}
        toolResultContentByCallId={
          new Map([["tc-1", JSON.stringify({ status: "declined", reason: "Ask Erin" })]])
        }
      />
    );
    expect(screen.getByText("Couldn't answer: Ask Erin")).toBeInTheDocument();
  });
});
