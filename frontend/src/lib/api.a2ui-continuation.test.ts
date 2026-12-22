import type { RunAgentInput } from "@ag-ui/client";
import { http } from "msw";
import { describe, expect, it, vi } from "vitest";
import { server } from "@/test/msw/server";
import { RUN_FINISHED, RUN_STARTED, sse } from "@/test/msw/sse";
import { createChatAgent, createSessionStreamAgent } from "./api";

/** A binding A2UI 1.0 understands. */
const VALID = { "@path": "/name" };
/** The v0.9 binding, which is no binding in A2UI 1.0. */
const INVALID = { path: "/name" };

/**
 * A turn that renders one form per entry of `bindings`, as `call-1`, `call-2`, ...
 * Each form has one field, called `fieldId`, that binds its value with the entry.
 */
function renderTurn(bindings: object[], fieldId = "name") {
  const calls = bindings.flatMap((binding, index) => {
    const toolCallId = `call-${index + 1}`;
    const components = [
      { id: "root", component: "Column", children: [fieldId] },
      { id: fieldId, component: "TextField", label: "Name", value: binding },
    ];
    return [
      { type: "TOOL_CALL_START", toolCallId, toolCallName: "render_a2ui" },
      {
        type: "TOOL_CALL_ARGS",
        toolCallId,
        delta: JSON.stringify({ surfaceId: `s${index + 1}`, components, data: { name: "" } }),
      },
      { type: "TOOL_CALL_END", toolCallId },
    ];
  });
  return [RUN_STARTED, ...calls, RUN_FINISHED];
}

/** Serve `turn` to the general chat's first request and an empty turn to later ones. */
function serveChat(turn: Record<string, unknown>[]): RunAgentInput[] {
  const bodies: RunAgentInput[] = [];
  server.use(
    http.post("*/api/v1/agent", async ({ request }) => {
      bodies.push((await request.json()) as RunAgentInput);
      return sse(bodies.length === 1 ? turn : [RUN_STARTED, RUN_FINISHED]);
    })
  );
  return bodies;
}

describe("the A2UI middleware's automatic continuation", () => {
  it("leaves a rendered form open for the user instead of answering it", async () => {
    const bodies = serveChat(renderTurn([VALID]));
    const snapshots: unknown[] = [];
    let finished = 0;
    await createChatAgent("t").runAgent(undefined, {
      onActivitySnapshotEvent: ({ event }) => {
        snapshots.push(event.content);
      },
      onRunFinishedEvent: () => {
        finished += 1;
      },
    });
    expect(bodies).toHaveLength(1);
    expect(finished).toBe(1);
    expect(snapshots.at(-1)).toHaveProperty("a2ui_operations");
  });

  it.each([
    ["rendered", VALID],
    ["failed", INVALID],
  ])("does not read a session's stream a second time after a %s form", async (_, binding) => {
    let requests = 0;
    server.use(
      http.get("*/api/v1/workflow-executions/e/sessions/s/stream", () => {
        requests += 1;
        return sse(renderTurn([binding]));
      })
    );
    await createSessionStreamAgent("e", "s", 0).runAgent();
    expect(requests).toBe(1);
  });

  it("still tells the agent about a form that could not be rendered", async () => {
    const bodies = serveChat(renderTurn([INVALID]));
    await createChatAgent("t").runAgent();
    expect(bodies).toHaveLength(2);
    expect(bodies[1].messages.at(-1)).toMatchObject({ role: "tool", toolCallId: "call-1" });
    expect(JSON.stringify(bodies[1].messages.at(-1))).toContain("a2ui_render_failed");
  });

  it.each([
    ["after", [VALID, INVALID], "call-2"],
    ["before", [INVALID, VALID], "call-1"],
  ])(
    "reports only the broken form when it comes %s one that rendered",
    async (_, bindings, failed) => {
      const bodies = serveChat(renderTurn(bindings));
      const onFormsFailed = vi.fn();
      await createChatAgent("t", onFormsFailed).runAgent();
      expect(bodies).toHaveLength(2);
      const results = bodies[1].messages.filter((message) => message.role === "tool");
      expect(results).toHaveLength(1);
      expect(results[0]).toMatchObject({ toolCallId: failed });
      expect(results[0].content).toContain("a2ui_render_failed");
      expect(onFormsFailed).toHaveBeenCalledExactlyOnceWith([failed]);
    }
  );

  it("reports a form the middleware accepts but the renderer rejects", async () => {
    const bodies = serveChat(renderTurn([VALID], "server-name"));
    const onFormsFailed = vi.fn();
    await createChatAgent("t", onFormsFailed).runAgent();
    expect(bodies).toHaveLength(2);
    const result = bodies[1].messages.at(-1);
    expect(result).toMatchObject({ role: "tool", toolCallId: "call-1" });
    expect(result?.content).toContain("a2ui_render_failed");
    expect(result?.content).toContain("server-name");
    expect(onFormsFailed).toHaveBeenCalledExactlyOnceWith(["call-1"]);
  });

  it("keeps a failed form unsettled when the report does not get through", async () => {
    let requests = 0;
    server.use(
      http.post("*/api/v1/agent", () => {
        requests += 1;
        return requests === 1
          ? sse(renderTurn([INVALID]))
          : sse([RUN_STARTED, { type: "RUN_ERROR", message: "busy" }]);
      })
    );
    const onFormsFailed = vi.fn();
    await createChatAgent("t", onFormsFailed)
      .runAgent()
      .catch(() => {});
    expect(requests).toBe(2);
    expect(onFormsFailed).not.toHaveBeenCalled();
  });
});
