import { HttpAgent } from "@ag-ui/client";
import { delay, HttpResponse, http } from "msw";
import { describe, expect, it } from "vitest";
import { envelope, envelopeErr } from "@/test/msw/envelope";
import { server } from "@/test/msw/server";
import {
  ApiClientError,
  createChatAgent,
  getAgentSkill,
  getDesignSessionHistory,
  getExecutionSessionHistory,
  getSessionMessages,
  isForbiddenError,
  listSessions,
} from "./api";

const BASE = "http://localhost:8000";

describe("listSessions", () => {
  it("returns parsed session list", async () => {
    const result = await listSessions();
    expect(result).toHaveLength(2);
    expect(result[0].id).toBe("sess-1");
  });

  it("throws on server error", async () => {
    server.use(http.get(`${BASE}/api/v1/sessions`, () => HttpResponse.json(null, { status: 500 })));
    await expect(listSessions()).rejects.toThrow("500");
  });
});

describe("GET request deduplication", () => {
  it("shares one network request between concurrent identical GETs", async () => {
    let callCount = 0;
    server.use(
      http.get(`${BASE}/api/v1/sessions`, async () => {
        callCount++;
        await delay(10);
        return envelope([]);
      })
    );

    const [first, second] = await Promise.all([listSessions(), listSessions()]);

    expect(callCount).toBe(1);
    expect(first).toEqual(second);
  });

  it("issues a separate request for a GET that starts after the previous one settles", async () => {
    let callCount = 0;
    server.use(
      http.get(`${BASE}/api/v1/sessions`, async () => {
        callCount++;
        return envelope([]);
      })
    );

    await listSessions();
    await listSessions();

    expect(callCount).toBe(2);
  });
});

describe("getSessionMessages", () => {
  it("returns messages array", async () => {
    const result = await getSessionMessages("sess-1");
    expect(Array.isArray(result)).toBe(true);
  });

  it("calls the correct URL", async () => {
    let calledUrl = "";
    server.use(
      http.get(`${BASE}/api/v1/sessions/:sessionId/messages`, ({ request }) => {
        calledUrl = request.url;
        return envelope([]);
      })
    );
    await getSessionMessages("my-session");
    expect(calledUrl).toContain("/sessions/my-session/messages");
  });

  it("throws on 404", async () => {
    server.use(
      http.get(`${BASE}/api/v1/sessions/:sessionId/messages`, () =>
        HttpResponse.json(null, { status: 404 })
      )
    );
    await expect(getSessionMessages("missing")).rejects.toThrow("404");
  });
});

describe("getExecutionSessionHistory", () => {
  it("fetches the session-scoped messages URL and its stream cursor", async () => {
    let calledUrl = "";
    server.use(
      http.get(
        `${BASE}/api/v1/workflow-executions/:executionId/sessions/:sessionId/messages`,
        ({ request }) => {
          calledUrl = request.url;
          return envelope({ messages: [], streamCursor: 7, running: true });
        }
      )
    );
    const result = await getExecutionSessionHistory("execution-1", "sess-1");
    expect(Array.isArray(result.messages)).toBe(true);
    expect(result.streamCursor).toBe(7);
    expect(result.running).toBe(true);
    expect(calledUrl).toContain("/workflow-executions/execution-1/sessions/sess-1/messages");
  });

  it("derives the messages, senders and tasks from a single request", async () => {
    let requests = 0;
    server.use(
      http.get(
        `${BASE}/api/v1/workflow-executions/:executionId/sessions/:sessionId/messages`,
        () => {
          requests += 1;
          return envelope({
            streamCursor: 0,
            messages: [
              {
                id: "m1",
                role: "user",
                content: "go",
                senderUserId: "alice",
                workflowTaskId: null,
              },
              {
                id: "m2",
                role: "assistant",
                content: "a",
                senderUserId: null,
                workflowTaskId: "task-a",
              },
              {
                // A tool message's own id is regenerated on every fetch, so its
                // attribution is keyed by the call it answers instead.
                id: "m3-random",
                role: "tool",
                toolCallId: "tc-1",
                content: "ack",
                senderUserId: "bob",
                workflowTaskId: "task-a",
              },
              {
                id: "m4",
                role: "user",
                content: "later",
                senderUserId: null,
                workflowTaskId: null,
              },
            ],
          });
        }
      )
    );
    const result = await getExecutionSessionHistory("execution-1", "sess-1");
    expect(requests).toBe(1);
    expect(result.messages).toHaveLength(4);
    expect(result.senders.get("m1")).toBe("alice");
    expect(result.senders.get("tc-1")).toBe("bob");
    expect(result.senders.has("m3-random")).toBe(false);
    expect(result.senders.has("m2")).toBe(false);
    expect(result.senders.has("m4")).toBe(false);
    expect(result.tasks.get("m2")).toBe("task-a");
    expect(result.tasks.get("m3-random")).toBe("task-a");
    expect(result.tasks.has("m1")).toBe(false);
  });
});

describe("getDesignSessionHistory", () => {
  it("reads the history and its attribution off the design session's own endpoint", async () => {
    server.use(
      http.get(`${BASE}/api/v1/workflows/:workflowId/messages`, () =>
        envelope({
          messages: [
            // The generation run records no sender.
            { id: "m1", role: "user", content: "Build me a report", senderUserId: null },
            { id: "m2", role: "user", content: "add a step", senderUserId: "dev-2" },
            { id: "m3", role: "assistant", content: "done", senderUserId: null },
          ],
          streamCursor: 7,
          running: true,
        })
      )
    );
    const result = await getDesignSessionHistory("wf-1");
    expect(result.messages).toHaveLength(3);
    expect(result.streamCursor).toBe(7);
    expect(result.running).toBe(true);
    expect(result.senders.get("m2")).toBe("dev-2");
    expect(result.senders.has("m1")).toBe(false);
    expect(result.senders.has("m3")).toBe(false);
    // A design session has no status-ful tasks.
    expect(result.tasks.size).toBe(0);
  });
});

describe("isForbiddenError", () => {
  it("returns true for an ApiClientError with code FORBIDDEN", () => {
    expect(isForbiddenError(new ApiClientError("FORBIDDEN", "nope"))).toBe(true);
  });

  it("returns false for an ApiClientError with a different code", () => {
    expect(isForbiddenError(new ApiClientError("NOT_FOUND", "nope"))).toBe(false);
  });

  it("returns true for a raw HTTP 403 with a FORBIDDEN envelope", async () => {
    server.use(
      http.get(`${BASE}/api/v1/agent-skills/:id`, () =>
        envelopeErr("FORBIDDEN", "Requires developer", 403)
      )
    );
    const error = await getAgentSkill("skill-1").catch((err: unknown) => err);
    expect(isForbiddenError(error)).toBe(true);
  });

  it("returns false for a non-403 error", async () => {
    server.use(
      http.get(`${BASE}/api/v1/agent-skills/:id`, () =>
        envelopeErr("NOT_FOUND", "AgentSkill not found", 404)
      )
    );
    const error = await getAgentSkill("skill-1").catch((err: unknown) => err);
    expect(isForbiddenError(error)).toBe(false);
  });

  it("returns false for a plain Error and other non-error values", () => {
    expect(isForbiddenError(new Error("boom"))).toBe(false);
    expect(isForbiddenError(undefined)).toBe(false);
  });
});

describe("createChatAgent", () => {
  it("returns an HttpAgent with correct url and threadId", () => {
    const agent = createChatAgent("my-session");
    expect(agent).toBeInstanceOf(HttpAgent);
    expect((agent as unknown as { url: string }).url).toBe(`${BASE}/api/v1/agent`);
    expect((agent as unknown as { threadId: string }).threadId).toBe("my-session");
  });
});
