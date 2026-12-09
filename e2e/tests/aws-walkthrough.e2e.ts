import { test } from "@e2e-dev/web";
import { expect } from "e2e";
import { loginAsAdmin } from "./support/login.ts";
import { filterList } from "./support/list.ts";

/** The demo data's mock of `aws___call_aws` (DEMO_CALL_AWS_MOCK_ID in backend/infrastructure/demo_data.py). */
const DEMO_CALL_AWS_MOCK_ID = "00000000-0000-0000-0000-00000000d601";
/** The demo data's mock of `request_approval` (DEMO_REQUEST_APPROVAL_MOCK_ID there). */
const DEMO_REQUEST_APPROVAL_MOCK_ID = "00000000-0000-0000-0000-00000000d603";

/**
 * The manual's AWS walkthrough on its no-account path: the admin loads the demo
 * data from Admin Settings, then the demo developer generates a workflow from
 * the demo skill and runs the draft with the seeded tool mocks, so nothing reaches AWS or waits on an approver. The backend's
 * scripted LLM (backend/scripts/e2e_server.py) plays both agents; its closing
 * message is FINAL_TEXT there.
 *
 * Text matches ignore case: e2e compares rendered text, and the GUI capitalizes
 * statuses and upper-cases the "Acting as" chip with CSS.
 */
test(
  "the demo AWS EC2 launch plays through with tool mocks",
  { timeout: 300_000 },
  async ({ app, screen, browser }) => {
    const row = (text: string) => screen.getByTestId("data-table-row").filter({ hasText: text });

    await loginAsAdmin(app, screen);

    // Load the demo data. Loading again (a CI retry) just restores what is missing.
    await app.open("/admin-settings");
    await screen.getByTestId("demo-data-load").click();
    await screen.getByTestId("confirm-dialog-confirm").click();
    await expect(screen.getByTestId("demo-data-status")).toHaveText(/^loaded in this tenant/i, {
      timeout: 60_000,
    });

    // Act as the demo developer: only a developer may run a draft.
    await app.open("/users");
    await filterList(screen, "username", "demo-aws-developer");
    await row("demo-aws-developer").getByTestId("user-impersonate").click();
    await screen.getByTestId("confirm-dialog-confirm").click();
    await expect(screen.getByTestId("impersonation-indicator")).toContainText(
      /demo-aws-developer/i,
      { timeout: 15_000 }
    );

    // The skill is cloned from GitHub in the background after the load.
    await app.open("/agent-skills");
    const skill = row("Demo AWS EC2 Launch");
    await expect
      .poll(
        async () => {
          await browser.reload();
          await filterList(screen, "name", "Demo AWS EC2 Launch");
          await expect(skill).toBeVisible({ timeout: 15_000 });
          return (await skill.getByTestId("agent-skill-status").textContent())?.toLowerCase();
        },
        { timeout: 120_000, interval: 3_000 }
      )
      .toBe("ready");

    await skill.getByTestId("agent-skill-generate").click();
    await screen
      .getByTestId("generate-workflow-prompt")
      .fill("Launch an EC2 instance after approval from the Demo Approvers group.");
    await screen.getByTestId("generate-workflow-submit").click();
    await expect(screen.getByTestId("workflow-status")).toHaveText(/^draft$/i, { timeout: 120_000 });

    await screen.getByTestId("workflow-run").click();
    await screen.getByTestId(`run-workflow-mock-${DEMO_CALL_AWS_MOCK_ID}`).check();
    await screen.getByTestId(`run-workflow-mock-${DEMO_REQUEST_APPROVAL_MOCK_ID}`).check();
    await screen.getByTestId("run-workflow-submit").click();

    await expect(
      screen.getByTestId("chat-message-assistant").filter({ hasText: "Launched the EC2 instance." })
    ).toBeVisible({ timeout: 120_000 });
    await expect(
      screen.getByTestId("workflow-task-status").filter({ hasText: /^completed$/i })
    ).toHaveCount(2, { timeout: 30_000 });

    await app.open("/workflow-executions");
    // Newest first, so a CI retry's run is the first row.
    await expect(screen.getByTestId("workflow-execution-status").first()).toHaveText(/^completed$/i, {
      timeout: 15_000,
    });

    await screen.getByTestId("impersonation-stop").click();
    await expect(screen.getByTestId("impersonation-indicator")).toBeHidden({ timeout: 15_000 });
  }
);
