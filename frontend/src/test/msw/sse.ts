import { HttpResponse } from "msw";

/** The first event of any agent run. */
export const RUN_STARTED = { type: "RUN_STARTED", threadId: "t", runId: "r" };

/** The last event of a run that succeeded. */
export const RUN_FINISHED = { type: "RUN_FINISHED", threadId: "t", runId: "r" };

/** Build the SSE response an agent endpoint streams, carrying the AG-UI `events`. */
export function sse(events: Record<string, unknown>[]) {
  return new HttpResponse(events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join(""), {
    headers: { "Content-Type": "text/event-stream" },
  });
}
