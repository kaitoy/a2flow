import { test } from "@e2e-dev/web";
import { describe, expect } from "e2e";
import { Api, uniq } from "./support/api.ts";
import { createGroup, createUser } from "./support/seed.ts";
import { createCast, generateWorkflow, waitForRun } from "./support/workflow.ts";

/**
 * Data that runs collect through forms, as the manual describes it:
 * - website/docs/guides/collected-data.md — registering a data schema, several
 *   people filling in one record, a value that does not fit being refused,
 *   Collected data, and a schema in use taking only safe changes and not
 *   being deletable.
 *
 * The backend's scripted LLM (backend/scripts/e2e_server.py) designs three tasks
 * for one schema: the initiator requests an instance, the approvers' group
 * comments, a third group reports the result, and a tool's answer is recorded with
 * nobody entering it. The time of the request is stamped by the server.
 */

/** Waits until a run's main session has `status`, and returns the session's id. */
async function waitForSession(api: Api, executionId: string, status: string): Promise<string> {
  let id = "";
  await expect
    .poll(
      async () => {
        const [main] = await api.call<{ id: string; status: string }[]>(
          "GET",
          `/workflow-executions/${executionId}/sessions`
        );
        id = main?.id ?? "";
        return main?.status;
      },
      { timeout: 120_000, interval: 1_000 }
    )
    .toBe(status);
  return id;
}

describe("data collected from workflow executions", () => {
  test(
    "is one record per run, filled in by several people",
    { timeout: 420_000 },
    async ({ app, screen, browser }) => {
      const cast = await createCast();
      const worker = await createUser(await Api.admin(), { roles: [], prefix: "e2e-worker" });
      const workers = await createGroup(await Api.admin(), {
        memberIds: [worker.id],
        prefix: "e2e-workers",
      });

      // A Developer registers the schema, one field of it through the form.
      const name = uniq("EC2 requests");
      await cast.developer.api.signIn(browser);
      await app.open("/data-schemas/new");
      await screen.getByTestId("data-schema-name").fill(name);
      await screen.getByTestId("data-schema-label-0").fill("Host name");
      await screen.getByTestId("data-schema-key-0").fill("name");
      await screen.getByTestId("data-schema-save").click();
      await expect(screen.getByTestId("data-schema-link").filter({ hasText: name })).toBeVisible({
        timeout: 15_000,
      });
      const schemas = await cast.developer.api.call<
        { id: string; name: string; fields: object[] }[]
      >("GET", "/data-schemas?limit=100");
      const schema = schemas.find((s) => s.name === name);
      await cast.developer.api.call("PATCH", `/data-schemas/${schema?.id}`, {
        fields: [
          ...(schema?.fields ?? []),
          { key: "size", label: "Size", type: "choice", options: ["t3.micro", "m7i.large"] },
          {
            key: "requested_at",
            label: "Requested at",
            type: "datetime",
            filledBy: "submission_time",
          },
          { key: "echoed", label: "Echoed", filledBy: "tool" },
          { key: "comment", label: "Comment" },
          { key: "instance_id", label: "Instance ID" },
        ],
      });

      const workflow = await generateWorkflow(cast, { collect: schema?.id, worker: workers.id });
      expect(workflow.status).toBe("draft");
      await cast.reviewer.api.call("POST", `/workflows/${workflow.id}/publish`);
      const start = async () =>
        (
          await cast.requester.api.call<{ id: string }>("POST", `/workflows/${workflow.id}/execute`)
        ).id;

      // The initiator requests, the approver comments, the worker reports.
      const executionId = await start();
      const session = `/workflow-executions/${executionId}/session`;
      await waitForSession(cast.requester.api, executionId, "waiting_for_input");
      await cast.requester.api.signIn(browser);
      await app.open(session);
      await screen.getByTestId("a2ui-text-field").fill("web-1");
      await screen.getByText("t3.micro").click();
      await screen.getByTestId("a2ui-button").click();
      for (const [person, text] of [
        [cast.approver, "Fine by me"],
        [worker, "i-0abc"],
      ] as const) {
        await expect
          .poll(
            async () =>
              (
                await cast.requester.api.call<{ status: string }[]>(
                  "GET",
                  `/workflow-executions/${executionId}/input-requests`
                )
              ).length,
            { timeout: 120_000, interval: 1_000 }
          )
          .toBe(person === worker ? 2 : 1);
        await waitForSession(cast.requester.api, executionId, "waiting_for_answer");
        await person.api.signIn(browser);
        await app.open(session);
        await expect(screen.getByTestId("input-request-decline")).toBeVisible({ timeout: 60_000 });
        await screen.getByTestId("a2ui-text-field").last().fill(text);
        await screen.getByTestId("a2ui-button").last().click();
      }
      await waitForRun(cast.requester.api, executionId, "completed");

      // A second run got as far as its first form; a size the schema lacks is refused.
      const second = await start();
      const sessionId = await waitForSession(cast.requester.api, second, "waiting_for_input");
      const { waitingOn } = (
        await cast.requester.api.call<{ waitingOn: { tool_call_id: string }[] }[]>(
          "GET",
          `/workflow-executions/${second}/sessions`
        )
      )[0];
      const submit = (size: string) =>
        cast.requester.api.raw(
          "POST",
          `/workflow-executions/${second}/sessions/${sessionId}/input`,
          {
            a2uiAction: {
              toolCallId: waitingOn[0].tool_call_id,
              content: JSON.stringify({
                status: "action",
                values: { record: { name: "db-1", size: [size] } },
              }),
            },
          }
        );
      expect((await submit("huge")).status).toBe(422);
      expect((await submit("m7i.large")).status).toBe(202);

      // Both runs are rows of one list, the first one complete.
      await cast.requester.api.signIn(browser);
      await app.open(`/data-records?schema=${schema?.id}`);
      const rows = screen.getByTestId("data-table-row");
      await expect(rows).toHaveCount(2, { timeout: 30_000 });
      const complete = rows.filter({ hasText: "web-1" });
      for (const value of ["t3.micro", "Fine by me", "i-0abc", "hello from the e2e run"]) {
        await expect(complete).toContainText(value);
      }
      await expect(rows.filter({ hasText: "db-1" })).toContainText("m7i.large");

      // The record names who entered each value.
      const [record] = await cast.requester.api.call<{ id: string; data: { requested_at: string } }[]>(
        "GET",
        `/data-records?schema=${schema?.id}&q=data.name:eq:web-1`
      );
      expect(Math.abs(Date.now() - Date.parse(record.data.requested_at))).toBeLessThan(420_000);
      await app.open(`/data-records/${record.id}`);
      await expect(screen.getByText(/^echo, .*, in Echo it$/)).toBeVisible({ timeout: 15_000 });
      await expect(
        screen.getByText(new RegExp(`${worker.username}, .*, in Report the result`))
      ).toBeVisible({ timeout: 15_000 });

      const refused = await cast.developer.api.raw("DELETE", `/data-schemas/${schema?.id}`);
      expect(refused.status).toBe(409);
      const inUse = await cast.developer.api.call<{ fields: object[] }>(
        "GET",
        `/data-schemas/${schema?.id}`
      );
      const kept = await cast.developer.api.raw("PATCH", `/data-schemas/${schema?.id}`, {
        fields: schema?.fields,
      });
      expect(kept.status).toBe(409);
      const extended = await cast.developer.api.raw("PATCH", `/data-schemas/${schema?.id}`, {
        fields: [...inUse.fields, { key: "note", label: "Note", required: false }],
      });
      expect(extended.status).toBe(200);
    }
  );
});
