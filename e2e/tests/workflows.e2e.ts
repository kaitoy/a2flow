import { test } from "@e2e-dev/web";
import type { Screen } from "e2e";
import { describe, expect } from "e2e";
import { Api, uniq } from "./support/api.ts";
import { createEchoServer, createGroup, createUser, type SeededUser } from "./support/seed.ts";
import { filterList } from "./support/list.ts";
import {
  type Cast,
  type ScenarioOptions,
  createCast,
  generateWorkflow,
  waitForApproval,
  waitForRun,
} from "./support/workflow.ts";

/**
 * Workflows from generation to a finished run, as the manual describes them:
 * - website/docs/guides/workflows.md — statuses, publishing, editing a
 *   published workflow, version history, deactivating, running, task
 *   templates, and deleting a bound server.
 * - website/docs/guides/approvals.md — a group approval, "This authorizes",
 *   who may decide, a decision being final, and the chat being closed to the
 *   approver once they have decided.
 * - website/docs/guides/workflow-executions.md — run statuses, the task
 *   timeline, input requests: who may answer, what being asked opens, and
 *   declining, and a form that checks a value with a tool.
 * - website/docs/guides/notifications.md — the bell's draft-ready, approval,
 *   input-request and completion notifications.
 * - website/docs/guides/audit-logs.md — Tool Invocations and Certificates.
 * - website/docs/architecture/sessions.md — a design-session turn runs to its
 *   end with no chat open.
 * - website/docs/guides/tool-mocks.md — mocks in a draft run only.
 *
 * The backend's scripted LLM (backend/scripts/e2e_server.py) designs a
 * two-task workflow — "Request approval", then "Echo the text" with a script
 * MCP server's `echo` tool — and plays the run through.
 */

/** Returns the list row whose text matches `text`. */
function row(screen: Screen, text: string | RegExp) {
  return screen.getByTestId("data-table-row").filter({ hasText: text });
}

/** Starts a published run of `workflowId` as the cast's requester and returns its id. */
async function run(cast: Cast, workflowId: string): Promise<string> {
  const execution = await cast.requester.api.call<{ id: string }>(
    "POST",
    `/workflows/${workflowId}/execute`
  );
  return execution.id;
}

/** Reads the run's main session. */
async function mainSession(
  api: Api,
  executionId: string
): Promise<{ id: string; status: string } | undefined> {
  const sessions = await api.call<{ id: string; status: string }[]>(
    "GET",
    `/workflow-executions/${executionId}/sessions`
  );
  return sessions[0];
}

/** Sends a chat message to the run's main session and returns the response status. */
async function sendMessage(api: Api, executionId: string): Promise<number> {
  const session = await mainSession(api, executionId);
  const response = await api.raw(
    "POST",
    `/workflow-executions/${executionId}/sessions/${session?.id}/input`,
    { message: "hi" }
  );
  return response.status;
}

describe("a workflow's life", () => {
  test(
    "generated, published by a Reviewer, run, approved by the group, and completed",
    { timeout: 420_000 },
    async ({ app, screen, browser }) => {
      const cast = await createCast();

      // A Developer generates it from the skill; it lands as a draft and the bell says so.
      await cast.developer.api.signIn(browser);
      await app.open("/agent-skills");
      await filterList(screen, "name", cast.skillName);
      await row(screen, cast.skillName).getByTestId("agent-skill-generate").click();
      await screen
        .getByTestId("generate-workflow-prompt")
        .fill(`Approve, then echo. [e2e:${JSON.stringify({ server: cast.server.id, approvers: cast.approvers.id })}]`);
      await screen.getByTestId("generate-workflow-submit").click();
      await expect(screen.getByTestId("workflow-status")).toHaveText(/^draft$/i, {
        timeout: 120_000,
      });
      const workflowId = (await browser.url()).split("/workflows/")[1].split(/[/?#]/)[0];
      await expect(screen.getByTestId("notification-bell-badge")).toBeVisible({ timeout: 30_000 });
      // Publishing is not a Developer's.
      await expect(screen.getByTestId("workflow-publish")).toHaveCount(0);

      // A Reviewer publishes it.
      await cast.reviewer.api.signIn(browser);
      await app.open(`/workflows/${workflowId}`);
      await screen.getByTestId("workflow-publish").click();
      await screen.getByTestId("confirm-dialog-confirm").click();
      await expect(screen.getByTestId("workflow-status")).toHaveText(/^published$/i, {
        timeout: 15_000,
      });

      // A Requester runs it: a published run offers no mocks.
      await cast.requester.api.signIn(browser);
      await app.open(`/workflows/${workflowId}`);
      await screen.getByTestId("workflow-run").click();
      await expect(screen.getByTestId("run-workflow-dialog")).toBeVisible();
      await expect(screen.getByTestId("run-workflow-dialog")).not.toContainText(/mock/i);
      await screen.getByTestId("run-workflow-submit").click();
      await expect(browser).toHaveURL(/\/workflow-executions\/[^/]+\/session/, {
        timeout: 30_000,
      });
      const executionId = (await browser.url()).split("/workflow-executions/")[1].split("/")[0];

      // The run waits on the group; the Requester sees the wait, not the controls.
      const approvalId = await waitForApproval(cast.approver.api, executionId);
      await expect(screen.getByTestId("approval-waiting")).toBeVisible({ timeout: 60_000 });
      await expect(screen.getByTestId("approval-approve")).toHaveCount(0);

      // The approver is notified, finds it under Approvals, and approves it in the session.
      await cast.approver.api.signIn(browser);
      await app.open("/approvals");
      await expect(screen.getByTestId("notification-bell-badge")).toBeVisible({ timeout: 15_000 });
      await expect(row(screen, "Approve the e2e run")).toContainText(/pending/i, {
        timeout: 15_000,
      });
      await app.open(`/workflow-executions/${executionId}/session`);
      await expect(screen.getByTestId("approved-calls")).toContainText(
        'text is "hello from the e2e run"',
        { timeout: 30_000 }
      );
      await screen.getByTestId("approval-approve").click();

      // Deciding was their part: the chat stays readable, but not theirs to drive.
      await expect(screen.getByTestId("chat-read-only")).toBeVisible({ timeout: 30_000 });
      expect(await sendMessage(cast.approver.api, executionId)).toBe(403);

      // The run finishes; the Requester sees it complete and is notified.
      await waitForRun(cast.requester.api, executionId, "completed");
      await cast.requester.api.signIn(browser);
      await app.open(`/workflow-executions/${executionId}/session`);
      await expect(
        screen.getByTestId("chat-message-assistant").filter({ hasText: "Echoed the text." })
      ).toBeVisible({ timeout: 60_000 });
      await expect(
        screen.getByTestId("workflow-task-status").filter({ hasText: /^completed$/i })
      ).toHaveCount(2, { timeout: 30_000 });
      await expect(screen.getByTestId("notification-bell-badge")).toBeVisible();

      // A decision is final.
      const again = await cast.approver.api.raw("PATCH", `/approvals/${approvalId}`, {
        status: "rejected",
      });
      expect(again.status).toBe(409);

      // The real tool call is in the audit trail, with the certificate the approval granted.
      await (await Api.admin()).signIn(browser);
      await app.open("/audit/tool-invocations");
      await expect(row(screen, cast.server.name)).toContainText(/allowed/i, { timeout: 15_000 });
      await app.open("/audit/tool-certificates");
      await expect(row(screen, /approver/i).first()).toBeVisible({ timeout: 15_000 });
    }
  );
});

/** One cast per test file instance: cloning the skill is the slow part. */
let sharedCast: Promise<Cast> | undefined;
function cast(): Promise<Cast> {
  sharedCast ??= createCast();
  return sharedCast;
}

/** Generates a draft and has the cast's Reviewer publish it (v1). */
async function publishedWorkflow(c: Cast, options: ScenarioOptions = {}): Promise<string> {
  const workflow = await generateWorkflow(c, options);
  expect(workflow.status).toBe("draft");
  await c.reviewer.api.call("POST", `/workflows/${workflow.id}/publish`);
  return workflow.id;
}

/** Reads a workflow's status as `api` sees it. */
async function statusOf(api: Api, workflowId: string): Promise<string> {
  return (await api.call<{ status: string }>("GET", `/workflows/${workflowId}`)).status;
}

describe("a published workflow", () => {
  test(
    "edited becomes modified for its builders only, and Discard changes undoes it",
    { timeout: 300_000 },
    async ({ app, screen, browser }) => {
      const c = await cast();
      const id = await publishedWorkflow(c);
      const original = (await c.developer.api.call<{ description: string | null }>("GET", `/workflows/${id}`))
        .description;

      await c.developer.api.call("PATCH", `/workflows/${id}`, { description: "Edited by e2e" });
      expect(await statusOf(c.developer.api, id)).toBe("modified");
      expect(await statusOf(c.reviewer.api, id)).toBe("modified");
      // Everyone else reads the published version.
      const seen = await c.requester.api.call<{ status: string; description: string | null }>(
        "GET",
        `/workflows/${id}`
      );
      expect(seen.status).toBe("published");
      expect(seen.description).toBe(original);

      await c.developer.api.signIn(browser);
      await app.open(`/workflows/${id}`);
      await expect(screen.getByTestId("workflow-status")).toHaveText(/^modified$/i, {
        timeout: 15_000,
      });
      await screen.getByTestId("workflow-discard").click();
      await screen.getByTestId("confirm-dialog-confirm").click();
      await expect(screen.getByTestId("workflow-status")).toHaveText(/^published$/i, {
        timeout: 15_000,
      });
      // Nothing left to discard.
      expect((await c.developer.api.raw("POST", `/workflows/${id}/discard-changes`)).status).toBe(
        409
      );
    }
  );

  test(
    "keeps every published version, and a restore does not publish",
    { timeout: 300_000 },
    async ({ app, screen, browser }) => {
      const c = await cast();
      const id = await publishedWorkflow(c);
      await c.developer.api.call("PATCH", `/workflows/${id}`, { description: "Second version" });
      await c.reviewer.api.call("POST", `/workflows/${id}/publish`);
      const versions = await c.developer.api.call<{ version: number }[]>(
        "GET",
        `/workflows/${id}/versions`
      );
      expect(versions.map((v) => v.version)).toEqual([2, 1]);

      await c.developer.api.call("POST", `/workflows/${id}/versions/1/restore`);
      expect(await statusOf(c.developer.api, id)).toBe("modified");
      await c.developer.api.call("POST", `/workflows/${id}/versions/2/restore`);
      expect(await statusOf(c.developer.api, id)).toBe("published");

      // Internal notes change nothing about the status.
      await c.developer.api.call("PUT", `/workflows/${id}/internal-notes`, {
        internalNotes: "Rolled back and forth by the e2e suite.",
      });
      expect(await statusOf(c.developer.api, id)).toBe("published");

      // A Requester has no version history, and no prompt.
      await c.requester.api.signIn(browser);
      await app.open(`/workflows/${id}`);
      await expect(screen.getByTestId("workflow-run")).toBeVisible({ timeout: 15_000 });
      await expect(screen.getByTestId("workflow-versions")).toHaveCount(0);
      expect((await c.requester.api.raw("GET", `/workflows/${id}/versions`)).status).toBe(403);
      const asRequester = await c.requester.api.call<{ prompt: string | null }>(
        "GET",
        `/workflows/${id}`
      );
      expect(asRequester.prompt ?? "").toBe("");
    }
  );

  test("deactivated returns to draft, which a Requester can no longer run", async ({
    app,
    screen,
    browser,
  }) => {
    const c = await cast();
    const id = await publishedWorkflow(c);
    await c.reviewer.api.signIn(browser);
    await app.open(`/workflows/${id}`);
    await screen.getByTestId("workflow-deactivate").click();
    await screen.getByTestId("confirm-dialog-confirm").click();
    await expect(screen.getByTestId("workflow-status")).toHaveText(/^draft$/i, {
      timeout: 15_000,
    });
    expect((await c.requester.api.raw("POST", `/workflows/${id}/execute`)).status).not.toBe(201);
  });
});

describe("a run that asks a group for input", () => {
  /** Starts a run asking a group of one user who holds no role, and waits until it asks. */
  async function asking(c: Cast): Promise<{ executionId: string; asked: SeededUser }> {
    const admin = await Api.admin();
    const asked = await createUser(admin, { roles: [], prefix: "e2e-asked" });
    const group = await createGroup(admin, { memberIds: [asked.id], prefix: "e2e-askers" });
    const executionId = await run(c, await publishedWorkflow(c, { ask: group.id }));
    await expect
      .poll(async () => (await mainSession(c.requester.api, executionId))?.status, {
        timeout: 120_000,
        interval: 1_000,
      })
      .toBe("waiting_for_answer");
    return { executionId, asked };
  }

  test(
    "takes the answer from them alone, and goes on",
    { timeout: 420_000 },
    async ({ app, screen, browser }) => {
      const c = await cast();
      const { executionId, asked } = await asking(c);

      // The initiator sees whom the run waits for, and cannot fill the form in.
      await c.requester.api.signIn(browser);
      await app.open(`/workflow-executions/${executionId}/session`);
      await expect(screen.getByTestId("input-request-notice")).toBeVisible({ timeout: 60_000 });
      await expect(screen.getByTestId("input-request-decline")).toHaveCount(0);
      await expect(screen.getByTestId("a2ui-button")).toBeDisabled();

      // Whoever was asked holds no role; the notification takes them to the form.
      await asked.api.signIn(browser);
      await app.open("/");
      await screen.getByTestId("notification-bell").click();
      await screen.getByTestId("notification-item").first().click();
      await expect(browser).toHaveURL(new RegExp(`/workflow-executions/${executionId}/session`), {
        timeout: 30_000,
      });
      await expect(screen.getByTestId("input-request-decline")).toBeVisible({ timeout: 60_000 });
      await screen.getByTestId("a2ui-text-field").fill("From the e2e run");
      await screen.getByTestId("a2ui-button").click();

      // The run goes on to its approval, as its initiator's.
      const approvalId = await waitForApproval(c.approver.api, executionId);
      // They still read the chat, but may not write to the run.
      expect(await sendMessage(asked.api, executionId)).toBe(403);
      await c.approver.api.call("PATCH", `/approvals/${approvalId}`, { status: "approved" });
      await waitForRun(c.requester.api, executionId, "completed");

      // Reopened, the answered form shows what was submitted, and stays inert.
      await app.open(`/workflow-executions/${executionId}/session`);
      const answered = screen.getByTestId("a2ui-text-field");
      await expect(answered).toHaveValue("From the e2e run", { timeout: 30_000 });
      await expect(answered).toBeDisabled();
    }
  );

  test(
    "is told why when they cannot answer",
    { timeout: 420_000 },
    async ({ app, screen, browser }) => {
      const c = await cast();
      const { executionId, asked } = await asking(c);
      await asked.api.signIn(browser);
      await app.open(`/workflow-executions/${executionId}/session`);
      await screen.getByTestId("input-request-decline").click({ timeout: 60_000 });
      await screen.getByTestId("input-request-reason").fill("Not my area");
      await screen.getByTestId("input-request-send-reason").click();
      await expect(
        screen
          .getByTestId("chat-message-assistant")
          .filter({ hasText: "Nobody could answer: Not my area" })
      ).toBeVisible({ timeout: 60_000 });
    }
  );
});

describe("a form that checks what is entered", () => {
  test(
    "refuses a value its tool rejects, and takes one it accepts",
    { timeout: 420_000 },
    async ({ app, screen, browser }) => {
      const c = await cast();
      const executionId = await run(c, await publishedWorkflow(c, { check: true }));
      await expect
        .poll(async () => (await mainSession(c.requester.api, executionId))?.status, {
          timeout: 120_000,
          interval: 1_000,
        })
        .toBe("waiting_for_input");

      await c.requester.api.signIn(browser);
      await app.open(`/workflow-executions/${executionId}/session`);
      const host = screen.getByTestId("a2ui-text-field");
      const submit = screen.getByTestId("a2ui-button");
      await host.fill("web-1", { timeout: 60_000 });
      await expect(screen.getByText("This host name is taken")).toBeVisible({ timeout: 30_000 });
      await expect(submit).toBeDisabled();

      // Digits, so the server is also asked which type the tool takes.
      await host.fill("42");
      await expect(screen.getByText("This host name is taken")).toHaveCount(0, {
        timeout: 30_000,
      });
      await expect(submit).toBeEnabled({ timeout: 30_000 });
      await expect(screen.getByText(/could not be checked/)).toHaveCount(0);
      await submit.click();

      // The run goes on with the answer.
      await waitForApproval(c.approver.api, executionId);
      await app.open(`/workflow-executions/${executionId}/session`);
      await expect(screen.getByTestId("a2ui-text-field")).toHaveValue("42", {
        timeout: 30_000,
      });
    }
  );
});

describe("workflow design", () => {
  test("a design run that registers nothing fails, and adding a template recovers it", {
    timeout: 300_000,
  }, async () => {
    const c = await cast();
    const workflow = await generateWorkflow(c, { fail: true });
    expect(workflow.status).toBe("failed");
    const notifications = await c.developer.api.call<{ type: string; link?: string | null }[]>(
      "GET",
      "/notifications?limit=50"
    );
    expect(notifications.map((n) => n.type)).toContain("workflow_generation_failed");

    await c.developer.api.call("POST", "/workflow-task-templates", {
      workflowId: workflow.id,
      title: "Added by hand",
    });
    expect(await statusOf(c.developer.api, workflow.id)).toBe("draft");
  });

  test(
    "a design-chat message is answered by the server, whether or not a chat is open",
    { timeout: 300_000 },
    async ({ app, screen, browser }) => {
      const c = await cast();
      const workflow = await generateWorkflow(c);

      // Sent with no chat open: the server runs the turn on its own.
      const queued = await c.developer.api.raw("POST", `/workflows/${workflow.id}/input`, {
        message: "Anything else to add?",
      });
      expect(queued.status).toBe(202);
      await expect
        .poll(
          async () =>
            (
              await c.developer.api.call<{ running: boolean }>(
                "GET",
                `/workflows/${workflow.id}/messages`
              )
            ).running,
          { timeout: 60_000, interval: 1_000 }
        )
        .toBe(false);

      // Opening the chat afterwards shows both replies: the generation's and this one's.
      await c.developer.api.signIn(browser);
      await app.open(`/workflows/${workflow.id}/design-session`);
      await expect(
        screen
          .getByTestId("chat-message-assistant")
          .filter({ hasText: "Registered the task templates." })
      ).toHaveCount(2, { timeout: 60_000 });
    }
  );

  test("task templates refuse a cycle and an over-long title", { timeout: 300_000 }, async () => {
    const c = await cast();
    const workflow = await generateWorkflow(c);
    const templates = await c.developer.api.call<{ id: string; title: string }[]>(
      "GET",
      `/workflows/${workflow.id}/task-templates`
    );
    const approve = templates.find((t) => t.title === "Request approval");
    const echo = templates.find((t) => t.title === "Echo the text");
    // "Echo the text" already depends on "Request approval".
    const cycle = await c.developer.api.raw("PATCH", `/workflow-task-templates/${approve?.id}`, {
      dependsOnIds: [echo?.id],
    });
    expect(cycle.ok).toBe(false);
    const long = await c.developer.api.raw("POST", "/workflow-task-templates", {
      workflowId: workflow.id,
      title: "x".repeat(201),
    });
    expect(long.status).toBe(422);
  });

  test("an MCP server whose tools a template binds cannot be deleted", { timeout: 300_000 }, async () => {
    const c = await cast();
    await generateWorkflow(c);
    const refused = await c.developer.api.raw("DELETE", `/mcp-servers/${c.server.id}`);
    expect(refused.status).toBe(409);
  });
});

describe("a draft run", () => {
  test(
    "offers the mocks of the tools its tasks use, and a mocked call is not invoked",
    { timeout: 300_000 },
    async ({ app, screen, browser }) => {
      const c = await cast();
      const workflow = await generateWorkflow(c);
      const echoMock = await c.developer.api.call<{ id: string }>("POST", "/mcp-tool-mocks", {
        name: uniq("e2e-mock-echo"),
        mcpServerId: c.server.id,
        toolName: "echo",
        responses: [{ kind: "text", value: "mocked echo" }],
      });
      const approvalMock = await c.developer.api.call<{ id: string }>("POST", "/mcp-tool-mocks", {
        name: uniq("e2e-mock-approval"),
        toolName: "request_approval",
        responses: [{ kind: "structured", value: { status: "approved" } }],
      });
      const otherServer = await createEchoServer(c.developer.api);
      const unusedMock = await c.developer.api.call<{ id: string }>("POST", "/mcp-tool-mocks", {
        name: uniq("e2e-mock-unused"),
        mcpServerId: otherServer.id,
        toolName: "echo",
        responses: [{ kind: "text", value: "never offered" }],
      });

      await c.developer.api.signIn(browser);
      await app.open(`/workflows/${workflow.id}`);
      await screen.getByTestId("workflow-run").click();
      // A mock of a tool no task uses is not offered.
      await expect(screen.getByTestId(`run-workflow-mock-${unusedMock.id}`)).toHaveCount(0);
      await screen.getByTestId(`run-workflow-mock-${echoMock.id}`).check();
      await screen.getByTestId(`run-workflow-mock-${approvalMock.id}`).check();
      await screen.getByTestId("run-workflow-submit").click();
      await expect(
        screen.getByTestId("chat-message-assistant").filter({ hasText: "Echoed the text." })
      ).toBeVisible({ timeout: 120_000 });

      const executionId = (await browser.url()).split("/workflow-executions/")[1].split("/")[0];
      await waitForRun(c.developer.api, executionId, "completed");
      const invocations = await (await Api.admin()).call<unknown[]>(
        "GET",
        `/workflow-executions/${executionId}/tool-invocations`
      );
      expect(invocations).toEqual([]);
    }
  );
});
