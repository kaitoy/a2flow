import { test } from "@e2e-dev/web";
import { describe, expect } from "e2e";
import { Api, uniq } from "./support/api.ts";
import { createEchoServer, createTenant, createUser, ECHO_SCRIPT } from "./support/seed.ts";
import { filterList } from "./support/list.ts";

/**
 * The registries the agent builds on, as the manual describes them:
 * - website/docs/guides/secrets.md — values never returned, Vault secrets
 *   being Admin-only, and references to missing secrets refused.
 * - website/docs/guides/mcp-servers.md — the save-time checks on a script,
 *   the built-in A2Flow server,
 *   "Testing a script", "Checking a server's tools", and `${env:NAME}`.
 * - website/docs/guides/agent-skills.md — no password over http://, no
 *   Generate workflow without a cloned revision, and the built-in A2Flow skill.
 * - website/docs/guides/knowledge-bases.md — what a source may be, and the
 *   tenant LLM a source needs.
 * (Deleting a server whose tools are bound is checked with the workflows.)
 */

/** Reads the error code from a failed response's envelope. */
async function errorCode(response: Response): Promise<string | undefined> {
  return ((await response.json()) as { error?: { code: string } }).error?.code;
}

/** Registers a Python script server with `source`, returning the raw response. */
async function scriptServer(api: Api, source: string, packages: string[] = []) {
  return api.raw("POST", "/mcp-servers", {
    name: uniq("e2e-script"),
    transport: "script",
    language: "python",
    source,
    packages,
  });
}

describe("secrets", () => {
  test("never return their values, only their keys", async () => {
    const admin = await Api.admin();
    const secret = await admin.call<Record<string, unknown>>("POST", "/secrets", {
      name: uniq("e2e-secret"),
      type: "local",
      entries: { token: "do-not-show-me" },
    });
    const read = await admin.call<Record<string, unknown>>("GET", `/secrets/${secret.id}`);
    expect(read.keys).toEqual(["token"]);
    expect(JSON.stringify(read)).not.toContain("do-not-show-me");
  });

  test("of the Vault type are an Admin's alone", async ({ app, screen, browser }) => {
    const admin = await Api.admin();
    const developer = await createUser(admin, { roles: ["developer"] });
    const refused = await developer.api.raw("POST", "/secrets", {
      name: uniq("e2e-vault"),
      type: "vault",
      vaultMount: "secret",
      vaultPath: "e2e",
    });
    expect(refused.status).toBe(403);

    await developer.api.signIn(browser);
    await app.open("/secrets/new");
    await expect(screen.getByTestId("secret-vault-admin-only")).toBeVisible({ timeout: 15_000 });
    await admin.signIn(browser);
    await app.open("/secrets/new");
    await expect(screen.getByTestId("user-menu-button")).toBeVisible({ timeout: 15_000 });
    await expect(screen.getByTestId("secret-vault-admin-only")).toHaveCount(0);
  });

  test("a reference to a missing secret is refused on save", async () => {
    const developer = await createUser(await Api.admin(), { roles: ["developer"] });
    const refused = await developer.api.raw("POST", "/mcp-servers", {
      name: uniq("e2e-http"),
      transport: "streamable_http",
      url: "https://example.com/mcp",
      headers: { Authorization: `Bearer \${secret:${uniq("missing")}/token}` },
    });
    expect(await errorCode(refused)).toBe("FOREIGN_KEY_VIOLATION");
  });
});

describe("MCP servers", () => {
  test("a script is checked when it is saved", async () => {
    const developer = await createUser(await Api.admin(), { roles: ["developer"] });

    // A Python syntax error, with its line number.
    const syntax = await scriptServer(developer.api, "def broken(:\n    pass\n");
    expect(syntax.status).toBe(422);
    expect(await syntax.text()).toMatch(/line 1/i);

    // At most 30,000 characters.
    expect((await scriptServer(developer.api, `# ${"x".repeat(30_000)}\n`)).status).toBe(422);

    // At most 20 packages, each at most 200 characters starting with a letter, digit or @.
    const many = Array.from({ length: 21 }, (_, i) => `pkg${i}`);
    expect((await scriptServer(developer.api, ECHO_SCRIPT, many)).status).toBe(422);
    expect((await scriptServer(developer.api, ECHO_SCRIPT, [`a${"b".repeat(200)}`])).status).toBe(
      422
    );
    expect((await scriptServer(developer.api, ECHO_SCRIPT, ["-pkg"])).status).toBe(422);
    expect((await scriptServer(developer.api, ECHO_SCRIPT, ["requests"])).status).toBe(201);
  });

  test("an ${env:NAME} argument must name one of the server's variables", async () => {
    const developer = await createUser(await Api.admin(), { roles: ["developer"] });
    const stdio = (env: Record<string, string>) =>
      developer.api.raw("POST", "/mcp-servers", {
        name: uniq("e2e-stdio"),
        transport: "stdio",
        command: "npx",
        args: ["some-server", "--token", "${env:API_KEY}"],
        env,
      });
    expect((await stdio({})).status).toBe(422);
    expect((await stdio({ API_KEY: "value" })).status).toBe(201);
  });

  test("Test Run loads the tools, runs one, and checks the arguments", async ({
    app,
    screen,
    browser,
  }) => {
    const developer = await createUser(await Api.admin(), { roles: ["developer"] });
    const server = await createEchoServer(developer.api);
    await developer.api.signIn(browser);
    await app.open(`/mcp-servers/${server.id}`);

    await screen.getByTestId("script-test-load").click();
    await expect(screen.getByTestId("script-test-tool")).toHaveText("echo", { timeout: 60_000 });
    // Arguments start with every declared argument set to null.
    await expect(screen.getByTestId("script-test-args")).toHaveValue(/"text":\s*null/);

    await screen.getByTestId("script-test-args").fill("[]");
    await screen.getByTestId("script-test-run").click();
    await expect(screen.getByTestId("form-field-error-script-test-args")).toHaveText(
      "Arguments must be a JSON object."
    );
    await screen.getByTestId("script-test-args").fill("{");
    await screen.getByTestId("script-test-run").click();
    await expect(screen.getByTestId("form-field-error-script-test-args")).toContainText(
      "Invalid JSON"
    );

    await screen.getByTestId("script-test-args").fill('{"text": "hello from e2e"}');
    await screen.getByTestId("script-test-run").click();
    await expect(screen.getByTestId("script-test-output")).toContainText("hello from e2e", {
      timeout: 60_000,
    });
  });

  test("Test Run says when a script exposes no tools", async ({ app, screen, browser }) => {
    const developer = await createUser(await Api.admin(), { roles: ["developer"] });
    const response = await scriptServer(developer.api, "ANSWER = 42\n");
    const { data } = (await response.json()) as { data: { id: string } };
    await developer.api.signIn(browser);
    await app.open(`/mcp-servers/${data.id}`);
    await screen.getByTestId("script-test-load").click();
    await expect(screen.getByTestId("script-test-no-tools")).toBeVisible({ timeout: 60_000 });
  });

  test("Fetch tools is a Developer's; other roles see no Tools panel", async ({
    app,
    screen,
    browser,
  }) => {
    const admin = await Api.admin();
    const developer = await createUser(admin, { roles: ["developer"] });
    const server = await createEchoServer(developer.api);

    await developer.api.signIn(browser);
    await app.open(`/mcp-servers/${server.id}`);
    await screen.getByTestId("mcp-server-fetch-tools").click();
    await expect(screen.getByTestId("mcp-server-tool")).toContainText("echo", { timeout: 60_000 });

    await admin.signIn(browser);
    await app.open(`/mcp-servers/${server.id}`);
    await expect(screen.getByTestId("mcp-server-cancel")).toBeVisible({ timeout: 15_000 });
    await expect(screen.getByTestId("mcp-server-tools")).toHaveCount(0);
    expect((await admin.raw("GET", `/mcp-servers/${server.id}/tools`)).status).toBe(403);
  });

  test("the built-in A2Flow server offers its tools and cannot be changed or deleted", async ({
    app,
    screen,
    browser,
  }) => {
    const developer = await createUser(await Api.admin(), { roles: ["developer"] });
    const [server] = await developer.api.call<{ id: string; name: string }[]>(
      "GET",
      "/mcp-servers?q=transport:eq:builtin"
    );
    expect(server.name).toBe("A2Flow");
    const tools = await developer.api.call<{ name: string }[]>(
      "GET",
      `/mcp-servers/${server.id}/tools`
    );
    expect(tools.map((t) => t.name)).toEqual(["send_email", "convert_session_file"]);
    const patch = await developer.api.raw("PATCH", `/mcp-servers/${server.id}`, {
      description: "changed",
    });
    expect(await errorCode(patch)).toBe("INVALID_MCP_SERVER");
    const removal = await developer.api.raw("DELETE", `/mcp-servers/${server.id}`);
    expect(await errorCode(removal)).toBe("INVALID_MCP_SERVER");

    await developer.api.signIn(browser);
    await app.open(`/mcp-servers/${server.id}`);
    await expect(screen.getByText(/A2Flow provides this server/)).toBeVisible({ timeout: 15_000 });
    await expect(screen.getByTestId("mcp-server-delete")).toHaveCount(0);
  });
});

describe("agent skills", () => {
  test("refuse a password sent over http://", async () => {
    const admin = await Api.admin();
    const secret = uniq("e2e-git");
    await admin.call("POST", "/secrets", { name: secret, type: "local", entries: { token: "t" } });
    const developer = await createUser(admin, { roles: ["developer"] });
    const refused = await developer.api.raw("POST", "/agent-skills", {
      name: uniq("e2e-skill"),
      repoUrl: "http://example.com/repo.git",
      repoAuthPassword: `${secret}/token`,
    });
    expect(await errorCode(refused)).toBe("INVALID_AGENT_SKILL");
  });

  test("offer Generate workflow only once a revision is cloned", async ({
    app,
    screen,
    browser,
  }) => {
    const developer = await createUser(await Api.admin(), { roles: ["developer"] });
    const name = uniq("e2e-skill");
    // No repository is there, so the clone fails and no revision ever exists.
    await developer.api.call("POST", "/agent-skills", {
      name,
      repoUrl: "https://example.com/e2e-no-such-repo.git",
    });
    await developer.api.signIn(browser);
    await app.open("/agent-skills");
    await filterList(screen, "name", name);
    const row = screen.getByTestId("data-table-row").filter({ hasText: name });
    await expect(row.getByTestId("agent-skill-status")).toHaveText(/^failed$/i, {
      timeout: 60_000,
    });
    await expect(row.getByTestId("agent-skill-generate")).toBeDisabled();
  });

  test("the built-in A2Flow skill is ready and cannot be changed, pulled or deleted", async ({
    app,
    screen,
    browser,
  }) => {
    const developer = await createUser(await Api.admin(), { roles: ["developer"] });
    const skills = await developer.api.call<
      { id: string; builtin: boolean; syncStatus: string }[]
    >("GET", "/agent-skills?q=name:eq:A2Flow");
    const skill = skills.find((s) => s.builtin);
    expect(skill?.syncStatus).toBe("ready");
    const id = skill?.id ?? "";
    const { content } = await developer.api.call<{ content: string }>(
      "GET",
      `/agent-skills/${id}/content`
    );
    expect(content).toContain("send_email");
    const patch = await developer.api.raw("PATCH", `/agent-skills/${id}`, {
      description: "changed",
    });
    expect(await errorCode(patch)).toBe("INVALID_AGENT_SKILL");
    const pull = await developer.api.raw("POST", `/agent-skills/${id}/pull`);
    expect(await errorCode(pull)).toBe("INVALID_AGENT_SKILL");
    const removal = await developer.api.raw("DELETE", `/agent-skills/${id}`);
    expect(await errorCode(removal)).toBe("INVALID_AGENT_SKILL");

    await developer.api.signIn(browser);
    await app.open(`/agent-skills/${id}`);
    await expect(screen.getByText(/A2Flow provides this general-purpose skill/)).toBeVisible({
      timeout: 15_000,
    });
    await expect(screen.getByTestId("agent-skill-delete")).toHaveCount(0);
  });
});

describe("knowledge bases", () => {
  test("refuse a private address and an unsupported file", async () => {
    const developer = await createUser(await Api.admin(), { roles: ["developer"] });
    const kb = await developer.api.call<{ id: string }>("POST", "/knowledge-bases", {
      name: uniq("e2e-kb"),
    });
    const url = await developer.api.raw("POST", `/knowledge-bases/${kb.id}/sources/url`, {
      url: "http://127.0.0.1:8099/api/v1/health",
    });
    expect(url.status).toBe(422);

    const form = new FormData();
    form.append("file", new Blob(["MZ"], { type: "application/octet-stream" }), "tool.exe");
    const file = await developer.api.raw("POST", `/knowledge-bases/${kb.id}/sources/file`, form);
    expect(file.status).toBe(422);
  });

  test("need the tenant's LLM when its Admin sets it and has not", async () => {
    const tenant = await createTenant();
    await (await Api.root()).call("PATCH", `/tenants/${tenant.id}`, { llmMode: "tenant_admin" });
    const developer = await createUser(tenant.admin.api, {
      roles: ["developer"],
      tenant: tenant.name,
    });
    const kb = await developer.api.call<{ id: string }>("POST", "/knowledge-bases", {
      name: uniq("e2e-kb"),
    });
    const form = new FormData();
    form.append("file", new Blob(["Some notes."], { type: "text/plain" }), "notes.txt");
    const refused = await developer.api.raw(
      "POST",
      `/knowledge-bases/${kb.id}/sources/file`,
      form
    );
    expect(((await refused.json()) as { error: { code: string } }).error.code).toBe(
      "LLM_NOT_CONFIGURED"
    );
  });
});
