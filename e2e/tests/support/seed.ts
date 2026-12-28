import { Api, USER_PASSWORD, uniq } from "./api.ts";

/** A role as the API names it. */
export type Role = "super_admin" | "admin" | "developer" | "reviewer" | "requester" | "approver";

/** A user a test created, already past its forced first password change. */
export interface SeededUser {
  /** The user's id. */
  id: string;
  /** The user's unique username. */
  username: string;
  /** The tenant's name, for signing in. */
  tenant: string;
  /** A client signed in as this user. */
  api: Api;
}

/** The password a user is created with; the helper changes it to {@link USER_PASSWORD}. */
const INITIAL_PASSWORD = "e2e-initial-pass-123";

/**
 * Creates a user with `roles` and signs in as them.
 *
 * A password set by an admin must be changed at the next sign-in, so this signs
 * in once with the initial password and changes it to {@link USER_PASSWORD}
 * before returning; the user's session is the one that made the change. The
 * address is created verified, so notifications are mailed to it and no
 * verification email lands in the mailbox first.
 *
 * @param admin - A client allowed to create users in the tenant.
 * @param options.roles - The user's own roles.
 * @param options.prefix - The username's prefix; a unique suffix is added.
 * @param options.tenant - The tenant's name (default `default`).
 * @param options.tenantId - The tenant's id, needed only when `admin` is a Super Admin.
 */
export async function createUser(
  admin: Api,
  options: { roles?: Role[]; prefix?: string; tenant?: string; tenantId?: string } = {}
): Promise<SeededUser> {
  const username = uniq(options.prefix ?? "e2e-user");
  const tenant = options.tenant ?? "default";
  const user = await admin.call<{ id: string }>("POST", "/users", {
    username,
    firstName: "E2E",
    lastName: username,
    email: `${username}@example.com`,
    emailVerified: true,
    password: INITIAL_PASSWORD,
    roles: options.roles ?? [],
    tenantId: options.tenantId ?? null,
  });
  const api = await Api.login(username, INITIAL_PASSWORD, tenant);
  await api.call("POST", "/auth/password", {
    currentPassword: INITIAL_PASSWORD,
    newPassword: USER_PASSWORD,
  });
  return { id: user.id, username, tenant, api };
}

/**
 * Creates a user group.
 *
 * @param admin - A client allowed to manage groups.
 * @param options.roles - The roles the group grants its members.
 * @param options.memberIds - The members' user ids.
 * @returns The group's id and name.
 */
export async function createGroup(
  admin: Api,
  options: { roles?: Role[]; memberIds?: string[]; prefix?: string } = {}
): Promise<{ id: string; name: string }> {
  const name = uniq(options.prefix ?? "e2e-group");
  const group = await admin.call<{ id: string }>("POST", "/user-groups", {
    name,
    roles: options.roles ?? [],
    memberIds: options.memberIds ?? [],
  });
  return { id: group.id, name };
}

/**
 * Creates a tag.
 *
 * @param api - A client allowed to create the tag (an Admin for an access-control one).
 * @param options.accessControl - Whether the tag gates the records it labels.
 */
export async function createTag(
  api: Api,
  options: { accessControl?: boolean; prefix?: string } = {}
): Promise<{ id: string; name: string }> {
  const name = uniq(options.prefix ?? "e2e-tag");
  const tag = await api.call<{ id: string }>("POST", "/tags", {
    name,
    accessControl: options.accessControl ?? false,
  });
  return { id: tag.id, name };
}

/** A throwaway tenant and its signed-in Admin. */
export interface SeededTenant {
  /** The tenant's id. */
  id: string;
  /** The tenant's kebab-case name, for signing in. */
  name: string;
  /** The tenant's display name. */
  displayName: string;
  /** Its Admin. */
  admin: SeededUser;
}

/**
 * Creates a tenant with an Admin, as `root`. Tests that change a tenant-wide
 * setting (lockout, required two-factor authentication, the tenant's LLM, demo
 * data) use one, so parallel tests in the Default tenant are not affected.
 */
export async function createTenant(): Promise<SeededTenant> {
  const root = await Api.root();
  const name = uniq("e2e-tenant");
  const tenant = await root.call<{ id: string }>("POST", "/tenants", {
    name,
    displayName: name,
  });
  const admin = await createUser(root, {
    roles: ["admin"],
    prefix: "e2e-admin",
    tenant: name,
    tenantId: tenant.id,
  });
  return { id: tenant.id, name, displayName: name, admin };
}

/**
 * A Python script MCP server that needs no packages: it exposes `echo`, which
 * returns its `text` argument. Script servers run in the backend's own process
 * in the e2e setup, so calls to it are real and are recorded in Tool Invocations.
 */
export const ECHO_SCRIPT = `def echo(text: str) -> str:
    """Return the text unchanged."""
    return text
`;

/** {@link ECHO_SCRIPT} plus `find_hosts`, which knows one host, `web-1`. */
export const HOSTS_SCRIPT = `${ECHO_SCRIPT}

def find_hosts(name: str) -> list[str]:
    """Return the hosts of this name."""
    return [name] if name == "web-1" else []
`;

/**
 * Registers a Python script MCP server.
 *
 * @param api - A client with the Developer (or Admin) role.
 * @param source - Its script.
 */
export async function createEchoServer(
  api: Api,
  source: string = ECHO_SCRIPT
): Promise<{ id: string; name: string }> {
  const name = uniq("e2e-echo");
  const server = await api.call<{ id: string }>("POST", "/mcp-servers", {
    name,
    transport: "script",
    language: "python",
    source,
  });
  return { id: server.id, name };
}
