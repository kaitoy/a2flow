import { test } from "@e2e-dev/web";
import type { Screen } from "e2e";
import { expect } from "e2e";
import type { Api } from "./support/api.ts";
import { createTenant } from "./support/seed.ts";

/**
 * The demo data, as website/docs/getting-started/demo-data.md describes it:
 * loading it from Admin Settings, what it registers, who sees which skill,
 * loading again restoring what was deleted, and clearing it from one tenant
 * only. Each test loads it into a throwaway tenant, so clearing it never
 * touches the Default tenant the AWS walkthrough uses.
 */

/** Returns the toast whose text matches `text`. */
function toast(screen: Screen, text: RegExp) {
  return screen.getByTestId("toast").filter({ hasText: text });
}

/** Lists the names of a collection's records as `api` sees them. */
async function names(api: Api, path: string, field = "name"): Promise<string[]> {
  const records = await api.call<Record<string, string>[]>("GET", `${path}?limit=1000`);
  return records.map((r) => r[field]);
}

/** Presses Load demo data on Admin Settings and waits for the section to say it is loaded. */
async function loadDemoData(screen: Screen): Promise<void> {
  await screen.getByTestId("demo-data-load").click();
  await screen.getByTestId("confirm-dialog-confirm").click();
  await expect(toast(screen, /demo data loaded/i).last()).toBeVisible({ timeout: 60_000 });
  await expect(screen.getByTestId("demo-data-status")).toHaveText(/^loaded in this tenant/i);
}

test(
  "loading registers the records the manual lists, and loading again restores them",
  { timeout: 240_000 },
  async ({ app, screen, browser }) => {
    const tenant = await createTenant();
    const admin = tenant.admin.api;
    await admin.signIn(browser);
    await app.open("/admin-settings");
    await expect(screen.getByTestId("demo-data-status")).toHaveText(/^not loaded/i, {
      timeout: 15_000,
    });
    await loadDemoData(screen);

    expect(await names(admin, "/agent-skills")).toEqual(
      expect.arrayContaining([
        "Demo AWS EC2 Launch",
        "Demo GKE Pod Restart",
        "Demo Azure Key Vault Secret Rotation",
      ])
    );
    expect(await names(admin, "/mcp-servers")).toEqual(
      expect.arrayContaining([
        "AWS MCP Server",
        "GKE MCP Server",
        "Azure MCP Server",
        "EC2 Cost Estimator",
        "Kubernetes Manifest Toolkit",
        "Secret Value Generator",
      ])
    );
    expect(await names(admin, "/secrets")).toEqual(
      expect.arrayContaining(["demo-aws-credentials", "demo-gcp-credentials", "demo-azure-credentials"])
    );
    expect(await names(admin, "/tags")).toEqual(
      expect.arrayContaining(["AWS", "GCP", "Azure", "Approval Required"])
    );
    expect(await names(admin, "/knowledge-bases")).toContain("AWS EC2 Pricing");
    expect(await names(admin, "/workflows")).toEqual(
      expect.arrayContaining([
        "Provision Dev EC2 Instance",
        "Launch GPU Training Instance",
        "Restart Crashlooping GKE Pod",
        "Rotate Database Password",
        "Prepare Business Trip Request",
      ])
    );
    expect(await names(admin, "/user-groups")).toEqual(
      expect.arrayContaining([
        "Demo Developers",
        "Demo Reviewers",
        "Demo Requesters",
        "Demo Approvers",
        "Demo AWS Group",
        "Demo GCP Group",
        "Demo Azure Group",
      ])
    );
    const users = (await names(admin, "/users", "username")).filter((u) => u.startsWith("demo-"));
    expect(users).toHaveLength(11);
    expect(await names(admin, "/mcp-tool-mocks", "toolName")).toEqual(
      expect.arrayContaining([
        "aws___call_aws",
        "aws___run_script",
        "patch_k8s_resource",
        "delete_k8s_resource",
        "keyvault_secret_get",
        "keyvault_secret_create",
        "request_approval",
      ])
    );

    // Loading again restores a demo record deleted since.
    const secrets = await admin.call<{ id: string; name: string }[]>("GET", "/secrets?limit=1000");
    const azure = secrets.find((s) => s.name === "demo-azure-credentials");
    await admin.call("DELETE", `/secrets/${azure?.id}`);
    expect(await names(admin, "/secrets")).not.toContain("demo-azure-credentials");
    await loadDemoData(screen);
    // The first load's toast may still be up, so wait for the record itself.
    await expect
      .poll(async () => names(admin, "/secrets"), { timeout: 60_000, interval: 1_000 })
      .toContain("demo-azure-credentials");
  }
);

test(
  "a demo developer sees only their provider's skill",
  { timeout: 240_000 },
  async ({ app, screen, browser }) => {
    const tenant = await createTenant();
    await tenant.admin.api.signIn(browser);
    await app.open("/admin-settings");
    await loadDemoData(screen);

    const users = await tenant.admin.api.call<{ id: string; username: string }[]>(
      "GET",
      "/users?limit=1000"
    );
    const developer = users.find((u) => u.username === "demo-aws-developer");
    await tenant.admin.api.call("POST", "/auth/impersonate", { targetUserId: developer?.id });
    const skills = await names(tenant.admin.api.actingAs(developer?.id ?? ""), "/agent-skills");
    expect(skills).toContain("Demo AWS EC2 Launch");
    expect(skills).not.toContain("Demo GKE Pod Restart");
    expect(skills).not.toContain("Demo Azure Key Vault Secret Rotation");
  }
);

test(
  "clearing removes the demo data from this tenant only",
  { timeout: 300_000 },
  async ({ app, screen, browser }) => {
    const [cleared, other] = [await createTenant(), await createTenant()];
    for (const tenant of [other, cleared]) {
      await tenant.admin.api.signIn(browser);
      await app.open("/admin-settings");
      await loadDemoData(screen);
    }

    await screen.getByTestId("demo-data-clear").click();
    await screen.getByTestId("confirm-dialog-confirm").click();
    await expect(toast(screen, /demo data cleared/i)).toBeVisible({ timeout: 60_000 });
    await expect(screen.getByTestId("demo-data-status")).toHaveText(/^not loaded/i);

    expect(await names(cleared.admin.api, "/agent-skills")).not.toContain("Demo AWS EC2 Launch");
    expect(await names(other.admin.api, "/agent-skills")).toContain("Demo AWS EC2 Launch");
  }
);
