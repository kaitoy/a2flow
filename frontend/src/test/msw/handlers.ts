import { http } from "msw";
import { envelope } from "./envelope";

const BASE = "http://localhost:8000";

const SKILL_1 = {
  id: "skill-1",
  tenantId: "tenant-1",
  name: "my-skill",
  repoUrl: "https://github.com/example/repo",
  repoPath: "",
  description: null,
  syncStatus: "ready",
  syncError: null,
  commitSha: "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
  syncedAt: "2026-01-01T00:00:00Z",
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

export const USER_1 = {
  id: "user-1",
  username: "alice",
  firstName: "Alice",
  lastName: "Smith",
  email: "alice@example.com",
  enabled: true,
  emailVerified: false,
  tenantId: "tenant-1",
  roles: [],
  groupRoles: [],
  groupIds: ["group-1"],
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

export const USER_GROUP_1 = {
  id: "group-1",
  tenantId: "tenant-1",
  name: "Developers",
  description: "People who build workflows",
  roles: ["developer"],
  memberIds: ["user-1"],
  tagIds: [],
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

const TENANT_1 = {
  id: "tenant-1",
  displayName: "Acme Corp",
  name: "acme-corp",
  enabled: true,
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

const SYSTEM_SETTINGS = {
  id: "00000000-0000-0000-0000-000000000001",
  smtpEnabled: false,
  smtpHost: null,
  smtpPort: 587,
  smtpSecurity: "starttls",
  smtpUsername: null,
  smtpFromEmail: null,
  smtpFromName: null,
  smtpPasswordSet: false,
  captchaProvider: "none",
  captchaSiteKey: null,
  captchaSecretKeySet: false,
  captchaProjectId: null,
  captchaRecaptchaMode: "checkbox",
  captchaMinScore: 0.5,
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

const WORKFLOW_1 = {
  id: "wf-1",
  tenantId: "tenant-1",
  name: "my-workflow",
  description: null,
  prompt: null,
  generatedPrompt: null,
  agentSkillId: "skill-1",
  sessionId: "design-session-id",
  agentSkillCommitSha: "a".repeat(40),
  status: "published",
  generationError: null,
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "user",
  updatedBy: "user",
};

const WORKFLOW_EXECUTION_1 = {
  id: "execution-1",
  tenantId: "tenant-1",
  sessionId: "executed-session-id",
  workflowId: "wf-1",
  name: "My Workflow",
  description: null,
  agentSkillId: "skill-1",
  agentSkillName: "My Skill",
  agentSkillRepoUrl: "https://github.com/example/repo",
  agentSkillRepoPath: "",
  skillDir: "/tmp/skill",
  initiatorId: "user",
  status: "completed",
  isDraft: false,
  workflowVersion: 3,
  finishedAt: "2026-01-01T00:05:00Z",
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

const WORKFLOW_TASK_TEMPLATE_1 = {
  id: "tmpl-1",
  workflowId: "wf-1",
  title: "Template Step 1",
  description: null,
  dependsOnIds: [],
  toolBindings: [{ mcpServerId: "mcp-1", toolName: "search" }],
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

const WORKFLOW_TASK_1 = {
  id: "task-1",
  workflowExecutionId: "execution-1",
  title: "Step 1",
  description: null,
  status: "pending",
  dependsOnIds: [],
  toolBindings: [],
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

export const APPROVAL_1 = {
  id: "appr-1",
  tenantId: "tenant-1",
  workflowExecutionId: "execution-1",
  workflowTaskId: null,
  title: "Deploy to production",
  description: "The agent wants to deploy. Approve?",
  status: "approved",
  response: "Looks good to me",
  approver: "user-1",
  approverGroupId: null,
  decidedBy: "user-1",
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "owner",
  updatedBy: "owner",
};

/** An approval addressed to a user group rather than one named user. */
export const APPROVAL_GROUP = {
  ...APPROVAL_1,
  id: "appr-group-1",
  title: "Restart the cluster",
  status: "pending",
  response: null,
  approver: null,
  approverGroupId: "group-1",
  decidedBy: null,
};

export const MCP_SERVER_1 = {
  id: "mcp-1",
  tenantId: "tenant-1",
  name: "my-mcp-server",
  description: null,
  transport: "streamable_http",
  url: "https://mcp.example.com/mcp",
  headers: { Authorization: "Bearer secret" },
  args: [],
  env: {},
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

export const MCP_STDIO_SERVER = {
  id: "mcp-2",
  tenantId: "tenant-1",
  name: "local-files",
  description: null,
  transport: "stdio",
  headers: {},
  command: "npx",
  args: ["-y", "files-mcp@0.3.0"],
  // biome-ignore lint/suspicious/noTemplateCurlyInString: literal secret-reference syntax stored by the API
  env: { API_KEY: "${secret:files-key}" },
  createdAt: "2026-01-02T00:00:00Z",
  updatedAt: "2026-01-02T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

export const MCP_SCRIPT_SERVER = {
  id: "mcp-3",
  tenantId: "tenant-1",
  name: "calc",
  description: null,
  transport: "script",
  headers: {},
  args: [],
  env: {},
  language: "python",
  source: "def add(a: int, b: int) -> int:\n    return a + b\n",
  createdAt: "2026-01-03T00:00:00Z",
  updatedAt: "2026-01-03T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

export const MCP_TOOL_1 = {
  name: "search",
  description: "Search the web",
  inputSchema: { type: "object" },
  outputSchema: {
    type: "object",
    properties: { hits: { type: "array", items: { type: "string" } } },
  },
};

export const MCP_TOOL_MOCK_1 = {
  id: "mock-1",
  tenantId: "tenant-1",
  name: "search returns nothing",
  description: null,
  mcpServerId: "mcp-1",
  toolName: "search",
  responses: [{ kind: "structured", value: { hits: [] } }],
  tagIds: [],
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

/** A knowledge base with one page and two sources (one read, one still queued). */
export const KNOWLEDGE_BASE_1 = {
  id: "kb-1",
  tenantId: "tenant-1",
  name: "IT",
  description: "IT know-how",
  tagIds: [],
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

export const KNOWLEDGE_SOURCE_READY = {
  id: "src-a",
  tenantId: "tenant-1",
  knowledgeBaseId: "kb-1",
  kind: "file",
  url: null,
  fileName: "vpn.pdf",
  contentType: "application/pdf",
  sizeBytes: 1024,
  title: "VPN guide",
  status: "ready",
  error: null,
  ingestedAt: "2026-01-02T00:00:00Z",
  citationKey: "src-aaaaaaaa",
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-02T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

export const KNOWLEDGE_SOURCE_FAILED = {
  ...KNOWLEDGE_SOURCE_READY,
  id: "src-b",
  kind: "url",
  url: "https://example.com/handbook",
  fileName: null,
  contentType: null,
  title: null,
  status: "failed",
  error: "https://example.com/handbook answered HTTP 404",
  ingestedAt: null,
  citationKey: "src-bbbbbbbb",
};

export const KNOWLEDGE_PAGE_1 = {
  path: "/procedures/vpn-setup.md",
  type: "Procedure",
  title: "VPN setup",
  description: "How to connect remotely.",
  updatedAt: "2026-01-02T00:00:00Z",
};

/** A mock of the built-in approval tool: no server, two successive decisions. */
export const MCP_TOOL_MOCK_BUILTIN = {
  id: "mock-2",
  tenantId: "tenant-1",
  name: "approve then reject",
  description: null,
  mcpServerId: null,
  toolName: "request_approval",
  responses: [
    { kind: "structured", value: { status: "approved" } },
    { kind: "structured", value: { status: "rejected" } },
  ],
  tagIds: [],
  createdAt: "2026-01-02T00:00:00Z",
  updatedAt: "2026-01-02T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

export const MCP_TOOL_INVOCATION_1 = {
  id: "invocation-1",
  tenantId: "tenant-1",
  sessionId: "session-1",
  workflowExecutionId: "execution-1",
  workflowTaskId: null,
  certificateSerial: null,
  approvalId: null,
  mcpServerId: "mcp-1",
  toolName: "search",
  decision: "allowed",
  denialReason: null,
  argumentsDigest: "a".repeat(64),
  signature: null,
  nonce: null,
  signedAt: null,
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

export const IMPERSONATION_EVENT_1 = {
  id: "impersonation-1",
  impersonatorId: "user-1",
  targetUserId: "user-2",
  startedAt: "2026-01-01T00:00:00Z",
  endedAt: null,
  targetTenantId: "tenant-1",
};

export const TOOL_CERTIFICATE_1 = {
  id: "certificate-1",
  tenantId: "tenant-1",
  grantKind: "approval",
  approvalId: "appr-1",
  grantedBy: "user-1",
  workflowExecutionId: "execution-1",
  workflowTaskId: "task-1",
  caId: "ca-1",
  serialNumber: "123456789",
  notBefore: "2026-01-01T00:00:00Z",
  notAfter: "2026-01-02T00:00:00Z",
  revokedAt: null,
  revocationReason: null,
  allowedTools: [{ mcpServerId: "mcp-1", toolName: "search" }],
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

export const TOOL_CERTIFICATE_INITIATOR = {
  ...TOOL_CERTIFICATE_1,
  id: "certificate-2",
  grantKind: "initiator",
  approvalId: null,
  serialNumber: "987654321",
};

export const OUTBOUND_EMAIL_1 = {
  id: "email-1",
  tenantId: "tenant-1",
  notificationId: "notification-1",
  toEmail: "alice@example.com",
  subject: "Approval requested",
  body: "Please review the pending approval.",
  status: "sent",
  attempts: 1,
  nextAttemptAt: "2026-01-01T00:00:00Z",
  leaseExpiresAt: null,
  lastError: null,
  sentAt: "2026-01-01T00:01:00Z",
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:01:00Z",
  createdBy: "",
  updatedBy: "",
};

// Note: secret responses carry only the entry `keys`, never their values — the
// API is write-only.
export const SECRET_1 = {
  id: "secret-1",
  tenantId: "tenant-1",
  name: "github-token",
  description: null,
  type: "local",
  keys: ["token"],
  vaultMount: null,
  vaultPath: null,
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

export const SECRET_VAULT_1 = {
  id: "secret-2",
  tenantId: "tenant-1",
  name: "vault-token",
  description: null,
  type: "vault",
  keys: [],
  vaultMount: "secret",
  vaultPath: "myapp/github",
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

export const TAG_1 = {
  id: "tag-1",
  tenantId: "tenant-1",
  name: "production",
  color: "rose",
  description: "Live customer-facing environment.",
  accessControl: true,
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

export const TAG_2 = {
  id: "tag-2",
  tenantId: "tenant-1",
  name: "aws",
  color: "amber",
  accessControl: false,
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

/** A personal access token as the list endpoint returns it. */
export const PAT_1 = {
  id: "pat-1",
  tenantId: "tenant-1",
  userId: "user-1",
  name: "ci",
  scopes: { workflows: "read", tags: "write" },
  expiresAt: null,
  tokenPrefix: "a2fpat_abcd",
  lastUsedAt: null,
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

export const handlers = [
  http.get(`${BASE}/api/v1/sessions`, () =>
    envelope([
      { id: "sess-1", userId: "user", lastUpdateTime: "2026-05-10T12:00:01.000Z" },
      { id: "sess-2", userId: "user", lastUpdateTime: "2026-05-10T12:00:00.000Z" },
    ])
  ),

  http.get(`${BASE}/api/v1/sessions/:sessionId/messages`, () => envelope([])),

  http.get(`${BASE}/api/v1/sessions/:sessionId`, ({ params }) =>
    envelope({
      id: params.sessionId as string,
      userId: "user",
      lastUpdateTime: "2026-05-10T12:00:02.000Z",
    })
  ),

  http.delete(`${BASE}/api/v1/sessions/:sessionId`, () => envelope(null)),

  http.post(`${BASE}/api/v1/sessions`, () =>
    envelope(
      {
        id: "new-session-id",
        userId: "user",
        lastUpdateTime: "2026-05-10T12:00:00.000Z",
      },
      201
    )
  ),

  http.get(`${BASE}/api/v1/agent-skills`, () => envelope([SKILL_1])),

  http.get(`${BASE}/api/v1/agent-skills/:skillId`, () => envelope(SKILL_1)),

  http.get(`${BASE}/api/v1/agent-skills/:skillId/content`, () =>
    envelope({ content: "# Sample skill\n\nDo the thing." })
  ),

  http.post(`${BASE}/api/v1/agent-skills`, () => envelope({ ...SKILL_1, id: "new-skill-id" }, 201)),

  http.post(`${BASE}/api/v1/agent-skills/:skillId/pull`, () =>
    envelope({ ...SKILL_1, syncStatus: "pending" }, 202)
  ),

  http.patch(`${BASE}/api/v1/agent-skills/:skillId`, () => envelope(SKILL_1)),

  http.delete(`${BASE}/api/v1/agent-skills/:skillId`, () => envelope(null)),

  http.get(`${BASE}/api/v1/tenants`, () => envelope([TENANT_1])),

  http.get(`${BASE}/api/v1/tenants/:tenantId`, () => envelope(TENANT_1)),

  http.post(`${BASE}/api/v1/tenants`, () => envelope({ ...TENANT_1, id: "new-tenant-id" }, 201)),

  http.patch(`${BASE}/api/v1/tenants/:tenantId`, () => envelope(TENANT_1)),

  http.delete(`${BASE}/api/v1/tenants/:tenantId`, () => envelope(null)),

  http.get(`${BASE}/api/v1/admin-settings`, () =>
    envelope({ loginMaxFailures: 5, loginLockoutMinutes: 15 })
  ),

  http.patch(`${BASE}/api/v1/admin-settings`, async ({ request }) =>
    envelope({
      loginMaxFailures: 5,
      loginLockoutMinutes: 15,
      ...((await request.json()) as object),
    })
  ),

  http.get(`${BASE}/api/v1/demo-data`, () => envelope({ loaded: false, keptCount: 0 })),

  http.post(`${BASE}/api/v1/demo-data`, () => envelope({ loaded: true, keptCount: 0 })),

  http.delete(`${BASE}/api/v1/demo-data`, () => envelope({ loaded: false, keptCount: 0 })),

  http.get(`${BASE}/api/v1/system-settings`, () => envelope(SYSTEM_SETTINGS)),

  http.patch(`${BASE}/api/v1/system-settings`, () => envelope(SYSTEM_SETTINGS)),

  http.post(`${BASE}/api/v1/system-settings/smtp/test`, () => envelope(null)),

  http.get(`${BASE}/api/v1/users`, () => envelope([USER_1])),

  // Batch name resolution: every requested ID resolves to USER_1's display
  // name, mirroring the single-user handler below.
  http.post(`${BASE}/api/v1/users/resolve-names`, async ({ request }) => {
    const { ids } = (await request.json()) as { ids: string[] };
    return envelope(
      ids.map((id) => ({ id, displayName: `${USER_1.firstName} ${USER_1.lastName}` }))
    );
  }),

  http.get(`${BASE}/api/v1/users/:userId`, () => envelope(USER_1)),

  http.post(`${BASE}/api/v1/users`, () => envelope({ ...USER_1, id: "new-user-id" }, 201)),

  http.patch(`${BASE}/api/v1/users/:userId`, () => envelope(USER_1)),

  http.delete(`${BASE}/api/v1/users/:userId`, () => envelope(null)),

  http.put(`${BASE}/api/v1/users/:userId/groups`, () => envelope(USER_1)),

  http.get(`${BASE}/api/v1/users/:userId/groups`, () => envelope([USER_GROUP_1])),

  http.get(`${BASE}/api/v1/user-groups`, () => envelope([USER_GROUP_1])),

  http.get(`${BASE}/api/v1/user-groups/:groupId`, () => envelope(USER_GROUP_1)),

  http.post(`${BASE}/api/v1/user-groups`, () =>
    envelope({ ...USER_GROUP_1, id: "new-group-id" }, 201)
  ),

  http.patch(`${BASE}/api/v1/user-groups/:groupId`, () => envelope(USER_GROUP_1)),

  http.delete(`${BASE}/api/v1/user-groups/:groupId`, () => envelope(null)),

  http.get(`${BASE}/api/v1/workflows`, () => envelope([WORKFLOW_1])),

  http.get(`${BASE}/api/v1/workflows/:id`, () => envelope(WORKFLOW_1)),

  http.post(`${BASE}/api/v1/agent-skills/:skillId/workflows`, () =>
    envelope({ ...WORKFLOW_1, id: "new-wf-id", status: "generating" }, 201)
  ),

  http.patch(`${BASE}/api/v1/workflows/:id`, () => envelope(WORKFLOW_1)),

  http.delete(`${BASE}/api/v1/workflows/:id`, () => envelope(null)),

  http.post(`${BASE}/api/v1/workflows/:id/publish`, () =>
    envelope({ ...WORKFLOW_1, status: "published" })
  ),

  http.post(`${BASE}/api/v1/workflows/:id/generate-prompt`, () =>
    envelope({ ...WORKFLOW_1, generatedPrompt: "A freshly generated summary" })
  ),

  http.post(`${BASE}/api/v1/workflows/:id/discard-changes`, () =>
    envelope({ ...WORKFLOW_1, status: "published" })
  ),

  http.post(`${BASE}/api/v1/workflows/:id/deactivate`, () =>
    envelope({ ...WORKFLOW_1, status: "draft" })
  ),

  http.get(`${BASE}/api/v1/workflows/:id/versions`, () =>
    envelope([
      {
        id: "ver-2",
        workflowId: "wf-1",
        version: 2,
        name: "my-workflow",
        description: "Second publish",
        createdAt: "2026-01-02T00:00:00Z",
        updatedAt: "2026-01-02T00:00:00Z",
        createdBy: "",
        updatedBy: "",
      },
      {
        id: "ver-1",
        workflowId: "wf-1",
        version: 1,
        name: "first-name",
        description: null,
        createdAt: "2026-01-01T00:00:00Z",
        updatedAt: "2026-01-01T00:00:00Z",
        createdBy: "",
        updatedBy: "",
      },
    ])
  ),

  http.post(`${BASE}/api/v1/workflows/:id/versions/:version/restore`, () =>
    envelope({ ...WORKFLOW_1, status: "modified" })
  ),

  http.put(`${BASE}/api/v1/workflows/:id/internal-notes`, async ({ request }) => {
    const { internalNotes } = (await request.json()) as { internalNotes: string | null };
    return envelope({ ...WORKFLOW_1, internalNotes: internalNotes || null });
  }),

  http.get(`${BASE}/api/v1/workflows/:id/task-templates`, () =>
    envelope([WORKFLOW_TASK_TEMPLATE_1])
  ),

  http.post(`${BASE}/api/v1/workflow-task-templates`, () =>
    envelope({ ...WORKFLOW_TASK_TEMPLATE_1, id: "new-tmpl-id" }, 201)
  ),

  http.get(`${BASE}/api/v1/workflow-task-templates/:templateId`, () =>
    envelope(WORKFLOW_TASK_TEMPLATE_1)
  ),

  http.patch(`${BASE}/api/v1/workflow-task-templates/:templateId`, () =>
    envelope(WORKFLOW_TASK_TEMPLATE_1)
  ),

  http.delete(`${BASE}/api/v1/workflow-task-templates/:templateId`, () => envelope(null)),

  http.get(`${BASE}/api/v1/workflows/:id/messages`, () => envelope([])),

  http.post(`${BASE}/api/v1/workflows/:id/execute`, () => envelope(WORKFLOW_EXECUTION_1, 201)),

  http.get(`${BASE}/api/v1/workflow-executions`, () => envelope([WORKFLOW_EXECUTION_1])),

  http.get(`${BASE}/api/v1/workflow-executions/:id`, () => envelope(WORKFLOW_EXECUTION_1)),

  http.get(`${BASE}/api/v1/workflow-executions/:executionId/messages`, () => envelope([])),

  http.get(`${BASE}/api/v1/workflow-executions/:executionId/sessions`, () => envelope([])),

  http.get(`${BASE}/api/v1/workflow-executions/:executionId/input-requests`, () => envelope([])),

  http.get(`${BASE}/api/v1/workflow-executions/:executionId/workflow-tasks`, () =>
    envelope([WORKFLOW_TASK_1])
  ),

  // Echoes the uploaded file's own name and size, so a test can assert that the
  // composer sent the file it staged rather than a fixture.
  http.post(
    `${BASE}/api/v1/workflow-executions/:executionId/files`,
    async ({ request, params }) => {
      const form = await request.formData();
      const file = form.get("file") as File;
      return envelope(
        {
          id: "session-file-1",
          tenantId: "tenant-1",
          createdAt: "2026-01-01T00:00:00Z",
          updatedAt: "2026-01-01T00:00:00Z",
          createdBy: "user",
          updatedBy: "user",
          workflowExecutionId: params.executionId as string,
          name: file.name,
          contentType: file.type || "application/octet-stream",
          sizeBytes: file.size,
          origin: "user",
        },
        201
      );
    }
  ),

  http.get(`${BASE}/api/v1/workflow-tasks`, () => envelope([WORKFLOW_TASK_1])),

  http.get(`${BASE}/api/v1/workflow-tasks/:taskId`, () => envelope(WORKFLOW_TASK_1)),

  http.patch(`${BASE}/api/v1/workflow-tasks/:taskId`, () => envelope(WORKFLOW_TASK_1)),

  http.get(`${BASE}/api/v1/mcp-servers`, () => envelope([MCP_SERVER_1, MCP_STDIO_SERVER])),

  http.get(`${BASE}/api/v1/mcp-servers/:serverId/tools`, () => envelope([MCP_TOOL_1])),

  http.get(`${BASE}/api/v1/mcp-servers/:serverId`, () => envelope(MCP_SERVER_1)),

  http.post(`${BASE}/api/v1/mcp-servers/python-lint`, () => envelope([])),

  http.post(`${BASE}/api/v1/mcp-servers/script-tools`, () =>
    envelope({ tools: [MCP_TOOL_1], error: null })
  ),

  http.post(`${BASE}/api/v1/mcp-servers/script-call`, () =>
    envelope({ isError: false, content: ["ok"], structured: null })
  ),

  http.post(`${BASE}/api/v1/mcp-servers`, () =>
    envelope({ ...MCP_SERVER_1, id: "new-mcp-id" }, 201)
  ),

  http.patch(`${BASE}/api/v1/mcp-servers/:serverId`, () => envelope(MCP_SERVER_1)),

  http.delete(`${BASE}/api/v1/mcp-servers/:serverId`, () => envelope(null)),

  http.get(`${BASE}/api/v1/knowledge-bases`, () => envelope([KNOWLEDGE_BASE_1])),

  http.get(`${BASE}/api/v1/knowledge-bases/:kbId`, () => envelope(KNOWLEDGE_BASE_1)),

  http.post(`${BASE}/api/v1/knowledge-bases`, () =>
    envelope({ ...KNOWLEDGE_BASE_1, id: "new-kb-id" }, 201)
  ),

  http.patch(`${BASE}/api/v1/knowledge-bases/:kbId`, () => envelope(KNOWLEDGE_BASE_1)),

  http.delete(`${BASE}/api/v1/knowledge-bases/:kbId`, () => envelope(null)),

  http.get(`${BASE}/api/v1/knowledge-bases/:kbId/sources`, () =>
    envelope([KNOWLEDGE_SOURCE_READY, KNOWLEDGE_SOURCE_FAILED])
  ),

  http.get(`${BASE}/api/v1/knowledge-bases/:kbId/pages`, () => envelope([KNOWLEDGE_PAGE_1])),

  http.get(`${BASE}/api/v1/workflows/:id/knowledge-bases`, () => envelope([])),

  http.put(`${BASE}/api/v1/workflows/:id/knowledge-bases`, () => envelope([KNOWLEDGE_BASE_1])),

  http.get(`${BASE}/api/v1/mcp-tool-mocks`, () =>
    envelope([MCP_TOOL_MOCK_1, MCP_TOOL_MOCK_BUILTIN])
  ),

  http.get(`${BASE}/api/v1/mcp-tool-mocks/:mockId`, () => envelope(MCP_TOOL_MOCK_1)),

  http.post(`${BASE}/api/v1/mcp-tool-mocks`, () =>
    envelope({ ...MCP_TOOL_MOCK_1, id: "new-mock-id" }, 201)
  ),

  http.patch(`${BASE}/api/v1/mcp-tool-mocks/:mockId`, () => envelope(MCP_TOOL_MOCK_1)),

  http.delete(`${BASE}/api/v1/mcp-tool-mocks/:mockId`, () => envelope(null)),

  http.get(`${BASE}/api/v1/workflow-executions/:executionId/tool-invocations`, () =>
    envelope([MCP_TOOL_INVOCATION_1])
  ),

  http.get(`${BASE}/api/v1/personal-access-tokens`, () => envelope([PAT_1])),

  http.post(`${BASE}/api/v1/personal-access-tokens`, () =>
    envelope({ ...PAT_1, id: "pat-new", token: "a2fpat_abcdSECRET" }, 201)
  ),

  http.delete(`${BASE}/api/v1/personal-access-tokens/:tokenId`, () => envelope(null)),

  http.get(`${BASE}/api/v1/data-schemas`, () => envelope([])),

  http.get(`${BASE}/api/v1/tags`, () => envelope([TAG_2, TAG_1])),

  http.get(`${BASE}/api/v1/tags/:tagId`, () => envelope(TAG_1)),

  http.post(`${BASE}/api/v1/tags`, () => envelope({ ...TAG_1, id: "new-tag-id" }, 201)),

  http.patch(`${BASE}/api/v1/tags/:tagId`, () => envelope(TAG_1)),

  http.delete(`${BASE}/api/v1/tags/:tagId`, () => envelope(null)),

  http.put(`${BASE}/api/v1/secrets/:secretId/tags`, () => envelope(SECRET_1)),

  http.put(`${BASE}/api/v1/workflows/:workflowId/tags`, () => envelope(WORKFLOW_1)),

  http.put(`${BASE}/api/v1/mcp-servers/:serverId/tags`, () => envelope(MCP_SERVER_1)),

  http.put(`${BASE}/api/v1/agent-skills/:skillId/tags`, () => envelope(SKILL_1)),

  http.put(`${BASE}/api/v1/mcp-tool-mocks/:mockId/tags`, () => envelope(MCP_TOOL_MOCK_1)),

  http.put(`${BASE}/api/v1/user-groups/:groupId/tags`, () => envelope(USER_GROUP_1)),

  // The one list route that honours its query string. `SecretRefField` resolves
  // a stored `name/key` reference by asking for that one name, and an empty
  // result is precisely what marks the reference as dangling — a handler that
  // returned the whole fixture set regardless could never produce that case.
  // Only `name:eq:` is understood, which is all any caller sends; anything else
  // is ignored rather than guessed at.
  http.get(`${BASE}/api/v1/secrets`, ({ request }) => {
    const all = [SECRET_1, SECRET_VAULT_1];
    // `listConfig` in lib/api.ts serialises each filter as a repeated
    // `q=field:op:value` param.
    const rows = new URL(request.url).searchParams.getAll("q").reduce((kept, spec) => {
      const [field, op, ...rest] = spec.split(":");
      if (field !== "name" || op !== "eq") return kept;
      return kept.filter((secret) => secret.name === rest.join(":"));
    }, all);
    return envelope(rows);
  }),

  http.get(`${BASE}/api/v1/secrets/:secretId`, () => envelope(SECRET_1)),

  // A vault secret's keys are not in its read view (they live in Vault), so the
  // picker reads them from this route for both kinds alike.
  http.get(`${BASE}/api/v1/secrets/:secretId/keys`, ({ params }) =>
    envelope(params.secretId === SECRET_VAULT_1.id ? ["password", "username"] : SECRET_1.keys)
  ),

  http.post(`${BASE}/api/v1/secrets`, () => envelope({ ...SECRET_1, id: "new-secret-id" }, 201)),

  http.patch(`${BASE}/api/v1/secrets/:secretId`, () => envelope(SECRET_1)),

  http.delete(`${BASE}/api/v1/secrets/:secretId`, () => envelope(null)),

  http.get(`${BASE}/api/v1/approvals`, () => envelope([APPROVAL_1])),

  http.get(`${BASE}/api/v1/approvals/:approvalId`, ({ params }) =>
    envelope({ ...APPROVAL_1, id: params.approvalId as string })
  ),

  http.get(`${BASE}/api/v1/approvals/:approvalId/certificates`, () =>
    envelope([TOOL_CERTIFICATE_1])
  ),

  http.patch(`${BASE}/api/v1/approvals/:approvalId`, async ({ params, request }) => {
    const body = (await request.json()) as { status?: string; response?: string | null };
    return envelope({
      ...APPROVAL_1,
      id: params.approvalId as string,
      status: body.status ?? "pending",
      response: body.response ?? null,
      updatedBy: "alice",
    });
  }),

  http.get(`${BASE}/api/v1/mcp-tool-invocations`, () => envelope([MCP_TOOL_INVOCATION_1])),

  http.get(`${BASE}/api/v1/mcp-tool-invocations/:invocationId`, ({ params }) =>
    envelope({ ...MCP_TOOL_INVOCATION_1, id: params.invocationId as string })
  ),

  http.get(`${BASE}/api/v1/impersonation-events`, () => envelope([IMPERSONATION_EVENT_1])),

  http.get(`${BASE}/api/v1/impersonation-events/:eventId`, ({ params }) =>
    envelope({ ...IMPERSONATION_EVENT_1, id: params.eventId as string })
  ),

  http.get(`${BASE}/api/v1/mcp-tool-certificates`, () =>
    envelope([TOOL_CERTIFICATE_1, TOOL_CERTIFICATE_INITIATOR])
  ),

  http.get(`${BASE}/api/v1/mcp-tool-certificates/:certificateId`, ({ params }) =>
    envelope({ ...TOOL_CERTIFICATE_1, id: params.certificateId as string })
  ),

  http.get(`${BASE}/api/v1/outbound-emails`, () => envelope([OUTBOUND_EMAIL_1])),

  http.get(`${BASE}/api/v1/outbound-emails/:emailId`, ({ params }) =>
    envelope({ ...OUTBOUND_EMAIL_1, id: params.emailId as string })
  ),

  http.get(`${BASE}/api/v1/notifications`, () => envelope([])),

  http.patch(`${BASE}/api/v1/notifications/:notificationId`, async ({ params, request }) => {
    // `read` is the only mutable field; echo what the caller asked for so tests
    // that flip it in either direction see a truthful response.
    const body = (await request.json()) as { read?: boolean };
    return envelope({
      id: params.notificationId as string,
      tenantId: "tenant-1",
      userId: "user",
      type: "approval_request",
      title: "Plan ready for approval",
      body: null,
      workflowExecutionId: "execution-1",
      read: body.read ?? true,
      createdAt: "2026-01-01T00:00:00Z",
      updatedAt: "2026-01-01T00:00:00Z",
      createdBy: "",
      updatedBy: "",
    });
  }),

  http.post(`${BASE}/api/v1/notifications/read-all`, () => envelope(null)),

  http.delete(`${BASE}/api/v1/notifications/:notificationId`, () => envelope(null)),

  http.post(`${BASE}/api/v1/auth/login`, () => envelope({ user: USER_1, totpChallenge: null })),
  http.post(`${BASE}/api/v1/auth/login/totp`, () => envelope(USER_1)),
  http.put(`${BASE}/api/v1/auth/totp`, async ({ request }) => {
    const { enabled } = (await request.json()) as { enabled: boolean };
    return envelope({ ...USER_1, hasPassword: true, totpEnabled: enabled, totpEnrolled: false });
  }),
  http.get(`${BASE}/api/v1/auth/login-options`, () =>
    envelope({ tenantName: null, sso: false, signup: false, captcha: null, privacyPolicyUrl: null })
  ),

  http.post(`${BASE}/api/v1/auth/logout`, () => envelope(null)),

  http.post(`${BASE}/api/v1/auth/password`, () =>
    envelope({ ...USER_1, hasPassword: true, mustChangePassword: false })
  ),

  http.get(`${BASE}/api/v1/auth/me`, () =>
    envelope({ user: USER_1, impersonatedBy: null, totpRequiredByTenant: false })
  ),
];
