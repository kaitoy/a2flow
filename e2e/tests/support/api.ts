import type { Browser } from "@e2e-dev/web";

/** The app's origin, as in e2e.config.ts. The frontend forwards `/api/` to the backend. */
export const BASE_URL = "http://127.0.0.1:3099";

/** The seeded Default tenant admin's password; e2e/start.sh sets it as ADMIN_PASSWORD. */
export const ADMIN_PASSWORD = "e2e-admin-pass-123";

/** The seeded platform `root` (Super Admin) password; e2e/start.sh sets it as ROOT_PASSWORD. */
export const ROOT_PASSWORD = "e2e-root-pass-123";

/** The password every user the suite creates ends up with, after its forced first change. */
export const USER_PASSWORD = "e2e-user-pass-123";

/**
 * Returns `prefix` with a suffix unique to this call. The suite's tests share one
 * database, run in parallel, and are retried against the same state, so every
 * name a test creates goes through this.
 */
export function uniq(prefix: string): string {
  return `${prefix}-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
}

/** A failed API call, with the envelope's error code. */
export class ApiError extends Error {
  /**
   * @param status - The HTTP status.
   * @param code - The envelope's `error.code`, such as `FORBIDDEN`.
   * @param message - The envelope's `error.message`.
   */
  constructor(
    readonly status: number,
    readonly code: string,
    message: string
  ) {
    super(`${status} ${code}: ${message}`);
  }
}

/**
 * A signed-in API client: it holds the session and CSRF cookies of one sign-in
 * and sends them, with the CSRF header, on every call. Tests use it to put the
 * data a check needs in place quickly, then check the behaviour in the browser.
 */
export class Api {
  private constructor(
    private readonly cookies: ReadonlyMap<string, string>,
    private readonly extraHeaders: Readonly<Record<string, string>> = {}
  ) {}

  /**
   * Signs in and returns a client for that session.
   *
   * @param username - The account's username.
   * @param password - Its password.
   * @param tenant - The tenant's name; omit it for a platform account such as `root`.
   */
  static async login(username: string, password: string, tenant?: string): Promise<Api> {
    const response = await fetch(`${BASE_URL}/api/v1/auth/login`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ username, password, tenantName: tenant ?? null }),
    });
    await unwrap(response);
    const cookies = new Map<string, string>();
    for (const header of response.headers.getSetCookie()) {
      const [pair] = header.split(";");
      const at = pair.indexOf("=");
      cookies.set(pair.slice(0, at), pair.slice(at + 1));
    }
    return new Api(cookies);
  }

  /** Signs in as the seeded Default tenant `admin`. */
  static admin(): Promise<Api> {
    return Api.login("admin", ADMIN_PASSWORD, "default");
  }

  /** Signs in as the seeded platform `root`, a Super Admin. */
  static root(): Promise<Api> {
    return Api.login("root", ROOT_PASSWORD);
  }

  /** Returns a client on the same session that acts in `tenantId` (for a Super Admin). */
  inTenant(tenantId: string): Api {
    return new Api(this.cookies, { ...this.extraHeaders, "X-Tenant-Id": tenantId });
  }

  /**
   * Returns a client on the same session that acts as `userId`, the way the GUI
   * does once an impersonation has been started.
   */
  actingAs(userId: string): Api {
    return new Api(this.cookies, { ...this.extraHeaders, "X-Impersonate-User-Id": userId });
  }

  /**
   * Sends a request and returns the response unread, for a test that checks a failure.
   *
   * @param method - The HTTP method.
   * @param path - The path from `/api/v1`, such as `/tags`.
   * @param body - A JSON body, or a `FormData` for an upload.
   */
  async raw(method: string, path: string, body?: unknown): Promise<Response> {
    const headers = new Headers({
      cookie: [...this.cookies].map(([name, value]) => `${name}=${value}`).join("; "),
    });
    const csrf = this.cookies.get("a2flow_csrf");
    if (csrf) headers.set("X-CSRF-Token", csrf);
    for (const [name, value] of Object.entries(this.extraHeaders)) headers.set(name, value);
    let payload: BodyInit | undefined;
    if (body instanceof FormData) payload = body;
    else if (body !== undefined) {
      headers.set("content-type", "application/json");
      payload = JSON.stringify(body);
    }
    return fetch(`${BASE_URL}/api/v1${path}`, { method, headers, body: payload });
  }

  /**
   * Sends a request and returns the envelope's `data`; throws {@link ApiError} on failure.
   *
   * @param method - The HTTP method.
   * @param path - The path from `/api/v1`.
   * @param body - A JSON body, or a `FormData` for an upload.
   */
  async call<T = Record<string, unknown>>(method: string, path: string, body?: unknown): Promise<T> {
    return (await unwrap(await this.raw(method, path, body))) as T;
  }

  /**
   * Puts this session's cookies in the browser, so the next `app.open()` starts signed
   * in as this client's user.
   */
  async signIn(browser: Browser): Promise<void> {
    await browser.setCookies(
      [...this.cookies].map(([name, value]) => ({ url: BASE_URL, name, value }))
    );
  }
}

/** Reads an API envelope, returning `data` or throwing {@link ApiError}. */
async function unwrap(response: Response): Promise<unknown> {
  const envelope = (await response.json().catch(() => null)) as {
    data?: unknown;
    error?: { code: string; message: string; details?: unknown } | null;
  } | null;
  if (!response.ok || envelope?.error) {
    throw new ApiError(
      response.status,
      envelope?.error?.code ?? `HTTP_${response.status}`,
      [envelope?.error?.message ?? response.statusText, JSON.stringify(envelope?.error?.details)]
        .filter((part) => part && part !== "undefined")
        .join(" ")
    );
  }
  return envelope?.data;
}
