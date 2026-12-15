import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { formatActionContent } from "@/lib/a2uiAction";
import * as api from "@/lib/api";
import { addPendingRenderCall } from "@/store/chatSlice";
import { makeStore } from "@/test/test-utils";
import { useDesignSessionChat } from "./useDesignSessionChat";

vi.mock("@/lib/api", () => ({
  createDesignSessionStreamAgent: vi.fn(),
  getDesignSessionHistory: vi.fn(),
  getUsersByIds: vi.fn(),
  isForbiddenError: vi.fn(),
  sendDesignSessionInput: vi.fn(),
  SUPPRESS_FORBIDDEN_TOAST: { suppressForbiddenToast: true },
}));

/** A history read with the given senders and stream cursor. */
function history(
  streamCursor: number,
  { running = false, senders = new Map<string, string>() } = {}
): api.StreamedSessionHistory {
  return { messages: [], senders, tasks: new Map(), streamCursor, running };
}

/** A stream agent whose `runAgent` stays open until the test settles it. */
function streamAgent() {
  let finish: () => void = () => {};
  const agent = {
    use: vi.fn(),
    abortRun: vi.fn(),
    runAgent: vi.fn(
      () =>
        new Promise<void>((resolve) => {
          finish = resolve;
        })
    ),
  };
  return { agent, finish: () => finish() };
}

function makeWrapper(store: ReturnType<typeof makeStore>) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return <Provider store={store}>{children}</Provider>;
  };
}

function mount(store = makeStore()) {
  return {
    store,
    ...renderHook(() => useDesignSessionChat("wf-1", "design-sess", "owner-1"), {
      wrapper: makeWrapper(store),
    }),
  };
}

beforeEach(() => {
  vi.mocked(api.getDesignSessionHistory).mockReset().mockResolvedValue(history(5));
  vi.mocked(api.createDesignSessionStreamAgent)
    .mockReset()
    .mockImplementation(() => streamAgent().agent as never);
  vi.mocked(api.getUsersByIds).mockReset().mockResolvedValue(new Map());
  vi.mocked(api.isForbiddenError).mockReset().mockReturnValue(false);
  vi.mocked(api.sendDesignSessionInput).mockReset().mockResolvedValue(undefined);
});

describe("useDesignSessionChat", () => {
  it("reads the history, then subscribes to the design session's stream from its cursor", async () => {
    mount();
    await waitFor(() =>
      expect(api.createDesignSessionStreamAgent).toHaveBeenCalledWith("wf-1", "design-sess", 5)
    );
    expect(api.getDesignSessionHistory).toHaveBeenCalledWith("wf-1", api.SUPPRESS_FORBIDDEN_TOAST);
  });

  it("shows the agent working while the generation run (or anyone's turn) is under way", async () => {
    vi.mocked(api.getDesignSessionHistory).mockResolvedValue(history(5, { running: true }));
    const { result } = mount();
    await waitFor(() => expect(result.current.isRunning).toBe(true));
  });

  it("re-reads the history after a turn and subscribes again from the new cursor", async () => {
    const first = streamAgent();
    vi.mocked(api.createDesignSessionStreamAgent)
      .mockImplementationOnce(() => first.agent as never)
      .mockImplementation(() => streamAgent().agent as never);
    vi.mocked(api.getDesignSessionHistory)
      .mockResolvedValueOnce(history(5))
      .mockResolvedValue(history(9));
    mount();
    await waitFor(() => expect(first.agent.runAgent).toHaveBeenCalled());

    act(() => first.finish());

    await waitFor(() =>
      expect(api.createDesignSessionStreamAgent).toHaveBeenLastCalledWith("wf-1", "design-sess", 9)
    );
    expect(api.getDesignSessionHistory).toHaveBeenCalledTimes(2);
  });

  it("resolves every sender, plus the owner unattributed messages fall back to", async () => {
    vi.mocked(api.getDesignSessionHistory).mockResolvedValue(
      history(5, { senders: new Map([["m2", "dev-2"]]) })
    );
    const { result } = mount();
    await waitFor(() => expect(result.current.messageSenders.get("m2")).toBe("dev-2"));
    expect(api.getUsersByIds).toHaveBeenCalledWith(["owner-1", "dev-2"]);
  });

  it("stops the stream when unmounted", async () => {
    const stream = streamAgent();
    vi.mocked(api.createDesignSessionStreamAgent).mockImplementation(() => stream.agent as never);
    const { unmount } = mount();
    await waitFor(() => expect(stream.agent.runAgent).toHaveBeenCalled());
    unmount();
    expect(stream.agent.abortRun).toHaveBeenCalled();
  });

  it("queues a message instead of running the agent itself", async () => {
    const { result, store } = mount();
    await waitFor(() => expect(api.createDesignSessionStreamAgent).toHaveBeenCalled());

    await act(async () => {
      await result.current.sendMessage("add a review step");
    });

    expect(api.sendDesignSessionInput).toHaveBeenCalledWith("wf-1", {
      message: "add a review step",
    });
    const sent = store.getState().chat.messages.filter((m) => m.role === "user");
    expect(sent.map((m) => m.content)).toEqual(["add a review step"]);
    expect(result.current.locallySentMessageIds.has(sent[0].id)).toBe(true);
    expect(result.current.isRunning).toBe(true);
  });

  it("stops showing the agent working when the message is refused", async () => {
    vi.mocked(api.sendDesignSessionInput).mockRejectedValue(new Error("in progress"));
    const { result } = mount();
    await waitFor(() => expect(api.createDesignSessionStreamAgent).toHaveBeenCalled());

    await act(async () => {
      await result.current.sendMessage("hi");
    });

    expect(result.current.isRunning).toBe(false);
  });

  it("answers the form the action came from", async () => {
    const { result, store } = mount();
    await waitFor(() => expect(api.createDesignSessionStreamAgent).toHaveBeenCalled());
    act(() => {
      store.dispatch(addPendingRenderCall({ toolCallId: "tc-1", surfaceId: "s1" }));
      store.dispatch(addPendingRenderCall({ toolCallId: "tc-2", surfaceId: "s2" }));
    });
    const action = { name: "submit", surfaceId: "s1", context: {} };

    await act(async () => {
      await result.current.sendA2uiAction(action as never, { region: "eu" });
    });

    expect(api.sendDesignSessionInput).toHaveBeenCalledWith("wf-1", {
      a2uiAction: {
        toolCallId: "tc-1",
        content: formatActionContent(action as never, { region: "eu" }),
      },
    });
  });

  it("reports a FORBIDDEN first read as forbidden and never subscribes", async () => {
    vi.mocked(api.getDesignSessionHistory).mockRejectedValue(new Error("forbidden"));
    vi.mocked(api.isForbiddenError).mockReturnValue(true);
    const { result } = mount();

    await waitFor(() => expect(result.current.forbidden).toBe(true));
    expect(api.createDesignSessionStreamAgent).not.toHaveBeenCalled();
  });
});
