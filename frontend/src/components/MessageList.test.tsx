import type { Message } from "@ag-ui/core";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { useEffect } from "react";
import { describe, expect, it, vi } from "vitest";
import type { WorkflowTask } from "@/lib/api";
import type { RenderedMessage } from "@/store/chatSlice";
import { MessageList } from "./MessageList";

const makeTask = (id: string, title: string): WorkflowTask => ({
  id,
  workflowExecutionId: "execution",
  title,
  status: "in_progress",
  dependsOnIds: [],
  toolBindings: [],
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
});

const { mountSpy } = vi.hoisted(() => ({ mountSpy: vi.fn() }));

vi.mock("./MessageBubble", () => ({
  MessageBubble: ({
    message,
    isStreaming,
    isThinking,
    avatar,
    isOwn,
    pendingToolCallIds,
    toolResultContentByCallId,
    supersededCallIds,
  }: {
    message: Message;
    isStreaming: boolean;
    isThinking?: boolean;
    avatar?: ReactNode;
    isOwn?: boolean;
    pendingToolCallIds?: Set<string>;
    toolResultContentByCallId?: Map<string, string>;
    supersededCallIds?: Set<string>;
  }) => {
    // Mount-only (empty deps), mirroring how ApprovalControls fetches on mount —
    // lets tests detect an unwanted remount of a message bubble.
    // biome-ignore lint/correctness/useExhaustiveDependencies: intentionally mount-only
    useEffect(() => {
      mountSpy(message.id);
    }, []);
    return (
      <div
        data-testid={`bubble-${message.id}`}
        data-streaming={String(isStreaming)}
        data-thinking={String(isThinking)}
        data-own={String(isOwn)}
        data-pending={pendingToolCallIds ? Array.from(pendingToolCallIds).join(",") : ""}
        data-tool-content={toolResultContentByCallId?.get("tc-1") ?? ""}
        data-superseded={Array.from(supersededCallIds ?? []).join(",")}
      >
        {avatar}
      </div>
    );
  },
}));

/**
 * Records every constructed observer's callback and observed targets so a test
 * can fire the callback by hand. happy-dom ships a real IntersectionObserver,
 * but with no layout engine behind it nothing ever actually intersects, so the
 * scroll-spy has to be driven explicitly.
 */
class FakeIntersectionObserver {
  static instances: FakeIntersectionObserver[] = [];
  callback: IntersectionObserverCallback;
  observed: Element[] = [];
  constructor(callback: IntersectionObserverCallback) {
    this.callback = callback;
    FakeIntersectionObserver.instances.push(this);
  }
  observe(el: Element) {
    this.observed.push(el);
  }
  unobserve() {}
  disconnect() {}
  takeRecords() {
    return [];
  }
}

/**
 * Records the constructed observer's callback so a test can fire it by hand.
 * happy-dom ships a real ResizeObserver, but with no layout engine behind it
 * nothing ever actually resizes, so the content-growth follow has to be
 * driven explicitly, same as {@link FakeIntersectionObserver}.
 */
class FakeResizeObserver {
  static instances: FakeResizeObserver[] = [];
  callback: ResizeObserverCallback;
  constructor(callback: ResizeObserverCallback) {
    this.callback = callback;
    FakeResizeObserver.instances.push(this);
  }
  observe() {}
  unobserve() {}
  disconnect() {}
}

describe("MessageList", () => {
  it("shows empty state when messages is empty", () => {
    render(<MessageList messages={[]} />);
    expect(screen.getByText("Start a conversation")).toBeInTheDocument();
  });

  it("renders one MessageBubble per message", () => {
    const messages: Message[] = [
      { id: "m1", role: "user", content: "hi" },
      { id: "m2", role: "assistant", content: "hello" },
    ];
    render(<MessageList messages={messages} />);
    expect(screen.getByTestId("bubble-m1")).toBeInTheDocument();
    expect(screen.getByTestId("bubble-m2")).toBeInTheDocument();
  });

  it("passes a renderAvatar result to each bubble when provided", () => {
    const messages: Message[] = [
      { id: "m1", role: "user", content: "hi" },
      { id: "m2", role: "assistant", content: "hello" },
    ];
    render(
      <MessageList
        messages={messages}
        renderAvatar={(m) => <span data-testid={`avatar-${m.id}`}>{m.role}</span>}
      />
    );
    expect(screen.getByTestId("avatar-m1")).toHaveTextContent("user");
    expect(screen.getByTestId("avatar-m2")).toHaveTextContent("assistant");
  });

  it("passes the isOwnMessage verdict to each bubble when provided", () => {
    const messages: Message[] = [
      { id: "m1", role: "user", content: "hi" },
      { id: "m2", role: "user", content: "hello" },
    ];
    render(<MessageList messages={messages} isOwnMessage={(m) => m.id === "m1"} />);
    expect(screen.getByTestId("bubble-m1")).toHaveAttribute("data-own", "true");
    expect(screen.getByTestId("bubble-m2")).toHaveAttribute("data-own", "false");
  });

  it("treats every message as the viewer's own when no predicate is given", () => {
    // The single-user chat passes neither avatars nor ownership.
    render(<MessageList messages={[{ id: "m1", role: "user", content: "hi" }]} />);
    expect(screen.getByTestId("bubble-m1")).toHaveAttribute("data-own", "true");
  });

  it("only the last bubble receives isStreaming=true when list isStreaming", () => {
    const messages: Message[] = [
      { id: "m1", role: "user", content: "hi" },
      { id: "m2", role: "assistant", content: "" },
    ];
    render(<MessageList messages={messages} isStreaming={true} />);
    expect(screen.getByTestId("bubble-m1")).toHaveAttribute("data-streaming", "false");
    expect(screen.getByTestId("bubble-m2")).toHaveAttribute("data-streaming", "true");
  });

  it("calls scrollIntoView on mount", () => {
    render(<MessageList messages={[]} />);
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
  });

  it("follows new messages to the bottom while the viewer is near the bottom", () => {
    const initial: Message[] = [{ id: "m1", role: "user", content: "hi" }];
    const { container, rerender } = render(<MessageList messages={initial} />);
    const scrollEl = container.querySelector(".overflow-y-auto") as HTMLElement;
    // Near the bottom: scrollHeight === clientHeight, scrollTop 0 -> distance 0.
    Object.defineProperty(scrollEl, "scrollHeight", { value: 200, configurable: true });
    Object.defineProperty(scrollEl, "clientHeight", { value: 200, configurable: true });
    fireEvent.scroll(scrollEl);

    vi.mocked(Element.prototype.scrollIntoView).mockClear();
    rerender(<MessageList messages={[...initial, { id: "m2", role: "user", content: "yo" }]} />);
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
  });

  it("does not follow new messages after the viewer scrolls up", () => {
    const initial: Message[] = [{ id: "m1", role: "user", content: "hi" }];
    const { container, rerender } = render(<MessageList messages={initial} />);
    const scrollEl = container.querySelector(".overflow-y-auto") as HTMLElement;
    // Scrolled up: 1000 - 0 - 200 = 800px from the bottom, well past the 120 threshold.
    Object.defineProperty(scrollEl, "scrollHeight", { value: 1000, configurable: true });
    Object.defineProperty(scrollEl, "clientHeight", { value: 200, configurable: true });
    fireEvent.scroll(scrollEl);

    vi.mocked(Element.prototype.scrollIntoView).mockClear();
    rerender(<MessageList messages={[...initial, { id: "m2", role: "user", content: "yo" }]} />);
    expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled();
  });

  it("follows to the bottom when content resizes without a messages change (e.g. an A2UI surface finishing its async mount)", () => {
    const realResizeObserver = window.ResizeObserver;
    FakeResizeObserver.instances = [];
    window.ResizeObserver = FakeResizeObserver as unknown as typeof ResizeObserver;
    try {
      const messages: Message[] = [{ id: "m1", role: "user", content: "hi" }];
      render(<MessageList messages={messages} />);

      vi.mocked(Element.prototype.scrollIntoView).mockClear();
      const observer = FakeResizeObserver.instances[0];
      observer.callback([] as ResizeObserverEntry[], observer as unknown as ResizeObserver);

      expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
    } finally {
      window.ResizeObserver = realResizeObserver;
    }
  });

  it("does not follow a content resize once the viewer has scrolled up", () => {
    const realResizeObserver = window.ResizeObserver;
    FakeResizeObserver.instances = [];
    window.ResizeObserver = FakeResizeObserver as unknown as typeof ResizeObserver;
    try {
      const messages: Message[] = [{ id: "m1", role: "user", content: "hi" }];
      const { container } = render(<MessageList messages={messages} />);
      const scrollEl = container.querySelector(".overflow-y-auto") as HTMLElement;
      // Scrolled up: 1000 - 0 - 200 = 800px from the bottom, well past the 120 threshold.
      Object.defineProperty(scrollEl, "scrollHeight", { value: 1000, configurable: true });
      Object.defineProperty(scrollEl, "clientHeight", { value: 200, configurable: true });
      fireEvent.scroll(scrollEl);

      vi.mocked(Element.prototype.scrollIntoView).mockClear();
      const observer = FakeResizeObserver.instances[0];
      observer.callback([] as ResizeObserverEntry[], observer as unknown as ResizeObserver);

      expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled();
    } finally {
      window.ResizeObserver = realResizeObserver;
    }
  });

  describe("run anchoring and the new-messages button", () => {
    const initial: Message[] = [
      { id: "m1", role: "assistant", content: "hello" },
      { id: "m2", role: "user", content: "hi" },
    ];

    /** Stub the scroll container's layout: `scrollHeight` 1000 and `clientHeight` 500. */
    const stubLayout = (container: HTMLElement, scrollTop: number) => {
      const scrollEl = container.querySelector(".overflow-y-auto") as HTMLElement;
      Object.defineProperty(scrollEl, "scrollHeight", { value: 1000, configurable: true });
      Object.defineProperty(scrollEl, "clientHeight", { value: 500, configurable: true });
      scrollEl.scrollTop = scrollTop;
      fireEvent.scroll(scrollEl);
      return scrollEl;
    };

    it("scrolls the latest message to the top and reserves a screenful below it", () => {
      const { container, rerender } = render(<MessageList messages={initial} />);
      const scrollEl = stubLayout(container, 500);

      vi.mocked(Element.prototype.scrollIntoView).mockClear();
      rerender(<MessageList messages={initial} isRunning={true} />);

      const scroll = vi.mocked(Element.prototype.scrollIntoView);
      expect(scroll).toHaveBeenCalledTimes(1);
      expect(scroll.mock.contexts[0]).toBe(screen.getByTestId("bubble-m2").parentElement);
      expect(scroll.mock.calls[0][0]).toMatchObject({ block: "start" });
      // happy-dom has no layout, so the reserved room is the whole clientHeight.
      expect((scrollEl.lastElementChild as HTMLElement).style.height).toBe("500px");
    });

    it("does not follow the reply as it grows", () => {
      const realResizeObserver = window.ResizeObserver;
      FakeResizeObserver.instances = [];
      window.ResizeObserver = FakeResizeObserver as unknown as typeof ResizeObserver;
      try {
        const { container, rerender } = render(<MessageList messages={initial} />);
        stubLayout(container, 500);
        rerender(<MessageList messages={initial} isRunning={true} />);

        vi.mocked(Element.prototype.scrollIntoView).mockClear();
        rerender(
          <MessageList
            messages={[...initial, { id: "m3", role: "assistant", content: "reply" }]}
            isRunning={true}
            isStreaming={true}
          />
        );
        const observer = FakeResizeObserver.instances[0];
        observer.callback([] as ResizeObserverEntry[], observer as unknown as ResizeObserver);

        expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled();
      } finally {
        window.ResizeObserver = realResizeObserver;
      }
    });

    it("does not catch up to a reply that ran past the screen once the run ends", () => {
      const { container, rerender } = render(<MessageList messages={initial} />);
      const scrollEl = stubLayout(container, 500);
      rerender(<MessageList messages={initial} isRunning={true} />);
      // The reply grows 800px past the screen with no scroll event.
      Object.defineProperty(scrollEl, "scrollHeight", { value: 1800, configurable: true });
      const withReply = [...initial, { id: "m3", role: "assistant", content: "reply" } as Message];
      rerender(<MessageList messages={withReply} isRunning={true} />);

      vi.mocked(Element.prototype.scrollIntoView).mockClear();
      rerender(<MessageList messages={withReply} />);
      rerender(
        <MessageList messages={[...withReply, { id: "m4", role: "assistant", content: "x" }]} />
      );

      expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled();
    });

    /** Stub `getBoundingClientRect` to report the given top and bottom edges. */
    const rect = (top: number, bottom: number) => () => ({ top, bottom }) as DOMRect;
    const BUTTON = { name: "New messages below" };

    it("shows the new-messages button when the reply finishes past the screen, not while it streams", () => {
      const realResizeObserver = window.ResizeObserver;
      FakeResizeObserver.instances = [];
      window.ResizeObserver = FakeResizeObserver as unknown as typeof ResizeObserver;
      try {
        const { container, rerender } = render(<MessageList messages={initial} />);
        const scrollEl = stubLayout(container, 500);
        const sentinel = scrollEl.firstElementChild?.lastElementChild as HTMLElement;
        scrollEl.getBoundingClientRect = rect(0, 500);
        sentinel.getBoundingClientRect = rect(300, 300);
        rerender(<MessageList messages={initial} isRunning={true} />);
        const reply: Message = { id: "m3", role: "assistant", content: "" };
        rerender(
          <MessageList messages={[...initial, reply]} isRunning={true} isStreaming={true} />
        );

        // The reply streams 300px past the screen: no button yet.
        sentinel.getBoundingClientRect = rect(800, 800);
        Object.defineProperty(scrollEl, "scrollHeight", { value: 1800, configurable: true });
        const grown = [...initial, { ...reply, content: "long" } as Message];
        rerender(<MessageList messages={grown} isRunning={true} isStreaming={true} />);
        const observer = FakeResizeObserver.instances[0];
        observer.callback([] as ResizeObserverEntry[], observer as unknown as ResizeObserver);
        expect(screen.queryByRole("button", BUTTON)).toBeNull();

        rerender(<MessageList messages={grown} />);
        expect(screen.getByRole("button", BUTTON)).toBeInTheDocument();
      } finally {
        window.ResizeObserver = realResizeObserver;
      }
    });

    it("jumps to the end and follows the rest of the run when the button is clicked", () => {
      const realResizeObserver = window.ResizeObserver;
      FakeResizeObserver.instances = [];
      window.ResizeObserver = FakeResizeObserver as unknown as typeof ResizeObserver;
      try {
        const { container, rerender } = render(<MessageList messages={initial} />);
        const scrollEl = stubLayout(container, 500);
        const sentinel = scrollEl.firstElementChild?.lastElementChild as HTMLElement;
        scrollEl.getBoundingClientRect = rect(0, 500);
        sentinel.getBoundingClientRect = rect(800, 800);
        rerender(<MessageList messages={initial} isRunning={true} />);
        // A message added mid-run that ends below the screen shows the button.
        rerender(
          <MessageList
            messages={[...initial, { id: "m3", role: "assistant", content: "reply" }]}
            isRunning={true}
          />
        );

        vi.mocked(Element.prototype.scrollIntoView).mockClear();
        fireEvent.click(screen.getByRole("button", BUTTON));
        const scroll = vi.mocked(Element.prototype.scrollIntoView);
        expect(scroll.mock.contexts[0]).toBe(sentinel);
        expect(scroll.mock.calls[0][0]).toMatchObject({ block: "end" });
        expect(screen.queryByRole("button", BUTTON)).toBeNull();

        // The reply keeps growing: the list now follows it.
        scroll.mockClear();
        const observer = FakeResizeObserver.instances[0];
        observer.callback([] as ResizeObserverEntry[], observer as unknown as ResizeObserver);
        expect(scroll.mock.contexts[0]).toBe(sentinel);
        expect(scroll.mock.calls[0][0]).toMatchObject({ block: "nearest" });
      } finally {
        window.ResizeObserver = realResizeObserver;
      }
    });

    it("shows the new-messages button for a message added while scrolled up, not for a resize", () => {
      const realResizeObserver = window.ResizeObserver;
      FakeResizeObserver.instances = [];
      window.ResizeObserver = FakeResizeObserver as unknown as typeof ResizeObserver;
      try {
        const { container, rerender } = render(<MessageList messages={initial} />);
        const scrollEl = stubLayout(container, 0);
        const sentinel = scrollEl.firstElementChild?.lastElementChild as HTMLElement;
        scrollEl.getBoundingClientRect = rect(0, 500);
        sentinel.getBoundingClientRect = rect(900, 900);

        const observer = FakeResizeObserver.instances[0];
        observer.callback([] as ResizeObserverEntry[], observer as unknown as ResizeObserver);
        expect(screen.queryByRole("button", BUTTON)).toBeNull();

        rerender(
          <MessageList
            messages={[...initial, { id: "m3", role: "user", content: "from someone" }]}
          />
        );
        expect(screen.getByRole("button", BUTTON)).toBeInTheDocument();

        // Scrolling the end into view dismisses the button.
        sentinel.getBoundingClientRect = rect(480, 480);
        fireEvent.scroll(scrollEl);
        expect(screen.queryByRole("button", BUTTON)).toBeNull();
      } finally {
        window.ResizeObserver = realResizeObserver;
      }
    });

    it("does not jump for someone else's message while the viewer is scrolled up into the history", () => {
      const notMine = () => false;
      const { container, rerender } = render(
        <MessageList messages={initial} isOwnMessage={notMine} />
      );
      const scrollEl = stubLayout(container, 0);

      vi.mocked(Element.prototype.scrollIntoView).mockClear();
      rerender(<MessageList messages={initial} isOwnMessage={notMine} isRunning={true} />);

      expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled();
      expect((scrollEl.lastElementChild as HTMLElement).style.height).not.toBe("500px");
    });

    it("jumps for the viewer's own prompt even when scrolled up, e.g. partway up the last reply", () => {
      const { container, rerender } = render(<MessageList messages={initial.slice(0, 1)} />);
      const scrollEl = stubLayout(container, 0);

      vi.mocked(Element.prototype.scrollIntoView).mockClear();
      // Sending adds the prompt and starts the run in one commit.
      rerender(<MessageList messages={initial} isRunning={true} />);

      const scroll = vi.mocked(Element.prototype.scrollIntoView);
      expect(scroll.mock.contexts[0]).toBe(screen.getByTestId("bubble-m2").parentElement);
      expect(scroll.mock.calls[0][0]).toMatchObject({ block: "start" });
      expect((scrollEl.lastElementChild as HTMLElement).style.height).toBe("500px");
    });
  });

  it("shows the working indicator with the live edge while running and not streaming", () => {
    const messages: Message[] = [{ id: "m1", role: "user", content: "hi" }];
    const { container } = render(<MessageList messages={messages} isRunning={true} />);
    expect(screen.getByText("Agent is thinking…")).toBeInTheDocument();
    expect(screen.getByText("Agent is thinking…").closest(".live-edge")).not.toBeNull();
    expect(container.querySelectorAll(".live-edge")).toHaveLength(1);
  });

  it("hides the working indicator while streaming text", () => {
    const messages: Message[] = [{ id: "m1", role: "assistant", content: "" }];
    render(<MessageList messages={messages} isRunning={true} isStreaming={true} />);
    expect(screen.queryByText("Agent is thinking…")).not.toBeInTheDocument();
  });

  it("hides the working indicator when the last message is a running tool line", () => {
    const messages: Message[] = [
      {
        id: "tc-1",
        role: "activity",
        activityType: "tool_call",
        content: { name: "create_workflow_task", status: "running" },
      } as Message,
    ];
    render(<MessageList messages={messages} isRunning={true} />);
    expect(screen.queryByText("Agent is thinking…")).not.toBeInTheDocument();
  });

  it("hides the working indicator when the last message is a live reasoning panel", () => {
    const messages: Message[] = [
      {
        id: "r-1",
        role: "activity",
        activityType: "reasoning",
        content: { text: "Planning the steps." },
      } as Message,
    ];
    render(<MessageList messages={messages} isRunning={true} />);
    expect(screen.queryByText("Agent is thinking…")).not.toBeInTheDocument();
  });

  it("hides the working indicator while an MCP server's question awaits an answer", () => {
    const messages: Message[] = [
      {
        id: "e-1",
        role: "activity",
        activityType: "mcp_elicitation",
        content: { elicitationId: "q1", sessionId: "s1", executionId: "x1" },
      } as Message,
    ];
    render(<MessageList messages={messages} isRunning={true} />);
    expect(screen.queryByText("Agent is thinking…")).not.toBeInTheDocument();
  });

  it("shows the working indicator again once the MCP server's question is answered", () => {
    const messages: Message[] = [
      {
        id: "e-1",
        role: "activity",
        activityType: "mcp_elicitation",
        content: { elicitationId: "q1", sessionId: "s1", executionId: "x1", status: "accepted" },
      } as Message,
    ];
    render(<MessageList messages={messages} isRunning={true} />);
    expect(screen.getByText("Agent is thinking…")).toBeInTheDocument();
  });

  it("only the last message receives isThinking=true while running and not streaming", () => {
    const messages: Message[] = [
      { id: "m1", role: "user", content: "hi" },
      {
        id: "r-1",
        role: "activity",
        activityType: "reasoning",
        content: { text: "Planning the steps." },
      } as Message,
    ];
    render(<MessageList messages={messages} isRunning={true} />);
    expect(screen.getByTestId("bubble-m1")).toHaveAttribute("data-thinking", "false");
    expect(screen.getByTestId("bubble-r-1")).toHaveAttribute("data-thinking", "true");
  });

  it("does not mark the last message as thinking once text is streaming", () => {
    const messages: Message[] = [
      {
        id: "r-1",
        role: "activity",
        activityType: "reasoning",
        content: { text: "Planning the steps." },
      } as Message,
      { id: "m2", role: "assistant", content: "" },
    ];
    render(<MessageList messages={messages} isRunning={true} isStreaming={true} />);
    expect(screen.getByTestId("bubble-r-1")).toHaveAttribute("data-thinking", "false");
    expect(screen.getByTestId("bubble-m2")).toHaveAttribute("data-thinking", "false");
  });

  it("wraps each task's messages in a group where the active task changes", () => {
    const messages: Message[] = [
      { id: "m1", role: "user", content: "go" },
      { id: "m2", role: "assistant", content: "on task A" },
      { id: "m3", role: "assistant", content: "on task B" },
    ];
    const messageTasks = new Map([
      ["m2", "task-a"],
      ["m3", "task-b"],
    ]);
    const tasksById = new Map<string, WorkflowTask>([
      ["task-a", makeTask("task-a", "Task A")],
      ["task-b", makeTask("task-b", "Task B")],
    ]);
    render(<MessageList messages={messages} messageTasks={messageTasks} tasksById={tasksById} />);
    expect(screen.getByText("Task A")).toBeInTheDocument();
    expect(screen.getByText("Task B")).toBeInTheDocument();
  });

  it("anchors only the first group for each task", () => {
    const messages: Message[] = [
      { id: "m1", role: "assistant", content: "a1" },
      { id: "m2", role: "assistant", content: "a2" },
    ];
    const messageTasks = new Map([
      ["m1", "task-a"],
      ["m2", "task-a"],
    ]);
    const tasksById = new Map<string, WorkflowTask>([["task-a", makeTask("task-a", "Task A")]]);
    const { container } = render(
      <MessageList messages={messages} messageTasks={messageTasks} tasksById={tasksById} />
    );
    // Consecutive messages share the task, so there is a single, anchored group.
    expect(container.querySelectorAll("#wf-task-group-task-a")).toHaveLength(1);
    expect(screen.getAllByText("Task A")).toHaveLength(1);
  });

  it("keeps an unmapped activity bubble inside its task group", () => {
    // A2UI / approval / MCP activity bubbles, reasoning and tool messages carry
    // generated ids absent from messageTasks. They must inherit the surrounding
    // task instead of splitting the run into duplicate headings.
    const messages: Message[] = [
      { id: "evt-1", role: "assistant", content: "rendering a surface" },
      // Synthesized A2UI activity bubble — id is not an ADK event id.
      {
        id: "a2ui-surface-s1-tc-1",
        role: "activity",
        activityType: "a2ui",
        content: {},
      } as Message,
      { id: "evt-2", role: "assistant", content: "done" },
    ];
    const messageTasks = new Map([
      ["evt-1", "task-a"],
      ["evt-2", "task-a"],
    ]);
    const tasksById = new Map<string, WorkflowTask>([["task-a", makeTask("task-a", "Task A")]]);
    const { container } = render(
      <MessageList messages={messages} messageTasks={messageTasks} tasksById={tasksById} />
    );
    // The unmapped activity bubble does not break the run: one heading, one anchor.
    expect(screen.getAllByText("Task A")).toHaveLength(1);
    expect(container.querySelectorAll("#wf-task-group-task-a")).toHaveLength(1);
  });

  it("leaves leading pre-task messages ungrouped", () => {
    const messages: Message[] = [
      { id: "m0", role: "user", content: "kick off" },
      { id: "evt-1", role: "assistant", content: "on task A" },
    ];
    // Only the task message is mapped; the opening prompt has no task.
    const messageTasks = new Map([["evt-1", "task-a"]]);
    const tasksById = new Map<string, WorkflowTask>([["task-a", makeTask("task-a", "Task A")]]);
    const { container } = render(
      <MessageList messages={messages} messageTasks={messageTasks} tasksById={tasksById} />
    );
    // The opening prompt stays outside any group; only task A is wrapped.
    expect(container.querySelectorAll("#wf-task-group-task-a")).toHaveLength(1);
    expect(screen.getByTestId("bubble-m0")).toBeInTheDocument();
    const group = container.querySelector("#wf-task-group-task-a");
    expect(group?.querySelector('[data-testid="bubble-m0"]')).toBeNull();
  });

  it("numbers each group from taskIndexById", () => {
    const messages: Message[] = [
      { id: "m1", role: "assistant", content: "a" },
      { id: "m2", role: "assistant", content: "b" },
    ];
    const messageTasks = new Map([
      ["m1", "task-a"],
      ["m2", "task-b"],
    ]);
    const tasksById = new Map<string, WorkflowTask>([
      ["task-a", makeTask("task-a", "Task A")],
      ["task-b", makeTask("task-b", "Task B")],
    ]);
    const taskIndexById = new Map([
      ["task-a", 1],
      ["task-b", 2],
    ]);
    render(
      <MessageList
        messages={messages}
        messageTasks={messageTasks}
        tasksById={tasksById}
        taskIndexById={taskIndexById}
      />
    );
    expect(screen.getByText("1")).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();
  });

  it("does not remount a task group's bubbles when a lagging messageTasks update changes the run's leading message", () => {
    const messages: Message[] = [
      { id: "m0", role: "user", content: "kick off" },
      { id: "m1", role: "assistant", content: "working" },
      { id: "appr-1", role: "activity", activityType: "approval", content: {} } as Message,
    ];
    const tasksById = new Map<string, WorkflowTask>([["task-a", makeTask("task-a", "Task A")]]);

    const { rerender } = render(
      <MessageList
        messages={messages}
        messageTasks={new Map([["m1", "task-a"]])}
        tasksById={tasksById}
      />
    );
    mountSpy.mockClear();

    // messageTasks "catches up" and now also maps the earlier message to the
    // same task — this changes the run's leading message from m1 to m0
    // without changing the task itself, which must not remount the group.
    rerender(
      <MessageList
        messages={messages}
        messageTasks={
          new Map([
            ["m0", "task-a"],
            ["m1", "task-a"],
          ])
        }
        tasksById={tasksById}
      />
    );

    expect(mountSpy).not.toHaveBeenCalledWith("appr-1");
  });

  it("keys a bubble on renderKey, so a polled id swap does not remount it", () => {
    // A poll replaces the id the live stream minted with the persisted one. The
    // bubble carries the key it was first drawn under, so React keeps it: no
    // remount, no replayed entrance animation, no reset internal state.
    const live: RenderedMessage[] = [{ id: "live-a", role: "assistant", content: "done" }];
    const { rerender } = render(<MessageList messages={live} />);
    mountSpy.mockClear();

    const reconciled: RenderedMessage[] = [
      { id: "adk-a", role: "assistant", content: "done", renderKey: "live-a" },
    ];
    rerender(<MessageList messages={reconciled} />);

    expect(mountSpy).not.toHaveBeenCalled();
    // The bubble is addressed by the new (persisted) id all the same.
    expect(screen.getByTestId("bubble-adk-a")).toBeInTheDocument();
  });

  it("remounts a bubble whose id changes with no renderKey to carry over", () => {
    const before: RenderedMessage[] = [{ id: "m1", role: "assistant", content: "done" }];
    const { rerender } = render(<MessageList messages={before} />);
    mountSpy.mockClear();

    rerender(<MessageList messages={[{ id: "m2", role: "assistant", content: "done" }]} />);

    expect(mountSpy).toHaveBeenCalledWith("m2");
  });

  it("derives pendingToolCallIds and toolResultContentByCallId for MessageBubble", () => {
    const messages: Message[] = [
      { id: "t1", role: "tool", toolCallId: "tc-1", content: "answered" } as Message,
      { id: "m1", role: "user", content: "hi" },
    ];
    render(
      <MessageList
        messages={messages}
        pendingRenderCalls={[{ toolCallId: "tc-2", surfaceId: "s2" }]}
      />
    );
    expect(screen.getByTestId("bubble-m1")).toHaveAttribute("data-pending", "tc-2");
    expect(screen.getByTestId("bubble-m1")).toHaveAttribute("data-tool-content", "answered");
  });

  it("tells MessageBubble which forms the agent has replaced", () => {
    const form = (id: string) =>
      ({
        id,
        role: "activity",
        activityType: "a2ui-surface",
        content: { a2ui_operations: [] },
      }) as Message;
    const result = { id: "t1", role: "tool", toolCallId: "tc-1", content: "{}" } as Message;
    render(<MessageList messages={[form("f1"), result, form("f2")]} />);
    expect(screen.getByTestId("bubble-f1")).toHaveAttribute("data-superseded", "tc-1");
  });

  it("renders no task groups when messageTasks is omitted", () => {
    const messages: Message[] = [
      { id: "m1", role: "user", content: "hi" },
      { id: "m2", role: "assistant", content: "hello" },
    ];
    const { container } = render(<MessageList messages={messages} />);
    expect(container.querySelector('[id^="wf-task-group-"]')).toBeNull();
  });

  it("reports the last task as active once the bottom sentinel is reached", () => {
    // The last task's own group may be too short to ever cross the scroll-spy's
    // 30%-of-viewport line, so reaching the bottom must force it active via the
    // separate observer watching the trailing sentinel.
    const realIntersectionObserver = window.IntersectionObserver;
    FakeIntersectionObserver.instances = [];
    window.IntersectionObserver =
      FakeIntersectionObserver as unknown as typeof IntersectionObserver;
    try {
      const messages: Message[] = [
        { id: "m1", role: "assistant", content: "on task A" },
        { id: "m2", role: "assistant", content: "on task B" },
      ];
      const messageTasks = new Map([
        ["m1", "task-a"],
        ["m2", "task-b"],
      ]);
      const tasksById = new Map<string, WorkflowTask>([
        ["task-a", makeTask("task-a", "Task A")],
        ["task-b", makeTask("task-b", "Task B")],
      ]);
      const onVisibleTaskChange = vi.fn();
      render(
        <MessageList
          messages={messages}
          messageTasks={messageTasks}
          tasksById={tasksById}
          onVisibleTaskChange={onVisibleTaskChange}
        />
      );

      // The bottom-sentinel observer is the one watching a single, non-task
      // element (bottomRef), unlike the section observer watching both groups.
      const bottomObserver = FakeIntersectionObserver.instances.find(
        (o) => o.observed.length === 1 && !(o.observed[0] as HTMLElement).dataset.taskId
      );
      expect(bottomObserver).toBeDefined();
      bottomObserver?.callback(
        [{ isIntersecting: true } as IntersectionObserverEntry],
        bottomObserver as unknown as IntersectionObserver
      );

      expect(onVisibleTaskChange).toHaveBeenCalledWith("task-b");
    } finally {
      window.IntersectionObserver = realIntersectionObserver;
    }
  });
});
