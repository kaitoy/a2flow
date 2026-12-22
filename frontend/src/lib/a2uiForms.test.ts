import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { server } from "@/test/msw/server";
import { RUN_FINISHED, RUN_STARTED, sse } from "@/test/msw/sse";
import { createChatAgent } from "./api";

// The backend judges the forms of the turns it runs itself. It must reach the browser's
// verdict, so `backend/tests/test_a2ui_validation.py` runs these same forms.
const forms = JSON.parse(
  readFileSync(resolve(process.cwd(), "../backend/tests/a2ui_forms.json"), "utf8")
) as { data: unknown; valid: Record<string, unknown>; invalid: Record<string, unknown> };

/** Render a form in the general chat and tell whether the browser reported it as failed. */
async function fails(components: unknown): Promise<boolean> {
  const delta = JSON.stringify({ surfaceId: "s", components, data: forms.data });
  let requests = 0;
  server.use(
    http.post("*/api/v1/agent", () => {
      requests += 1;
      if (requests > 1) return sse([RUN_STARTED, RUN_FINISHED]);
      return sse([
        RUN_STARTED,
        { type: "TOOL_CALL_START", toolCallId: "call-1", toolCallName: "render_a2ui" },
        { type: "TOOL_CALL_ARGS", toolCallId: "call-1", delta },
        { type: "TOOL_CALL_END", toolCallId: "call-1" },
        RUN_FINISHED,
      ]);
    })
  );
  await createChatAgent("t").runAgent();
  return requests > 1;
}

describe("the forms shared with the backend's validator", () => {
  it.each(Object.keys(forms.valid))("draws: %s", async (name) => {
    expect(await fails(forms.valid[name])).toBe(false);
  });

  it.each(Object.keys(forms.invalid))("cannot draw: %s", async (name) => {
    expect(await fails(forms.invalid[name])).toBe(true);
  });
});
