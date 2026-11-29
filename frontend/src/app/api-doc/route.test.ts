import { http } from "msw";
import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BASE_CSP } from "@/lib/csp";
import { envelope, envelopeErr } from "@/test/msw/envelope";
import { server } from "@/test/msw/server";
import { GET } from "./route";

const BASE = "http://localhost:8000";

/** Mock `/auth/me` to report a signed-in user holding the given roles. */
function mockMe(roles: string[]) {
  server.use(
    http.get(`${BASE}/api/v1/auth/me`, () =>
      envelope({ user: { id: "u1", roles, groupRoles: [] }, impersonatedBy: null })
    )
  );
}

function makeRequest() {
  const request = new NextRequest("http://localhost:3000/api-doc");
  request.cookies.set("a2flow_session", "abc");
  return request;
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("GET /api-doc", () => {
  it("serves the reference for an admin", async () => {
    mockMe(["admin"]);
    const res = await GET(makeRequest());
    expect(res.status).toBe(200);
  });

  it("serves the reference for a super_admin", async () => {
    mockMe(["super_admin"]);
    const res = await GET(makeRequest());
    expect(res.status).toBe(200);
  });

  it("loads Scalar from this origin only, under a nonce script-src policy", async () => {
    mockMe(["admin"]);
    const res = await GET(makeRequest());
    const html = await res.text();

    const csp = res.headers.get("content-security-policy") ?? "";
    // The whole policy, since next.config.ts sends none of its own on this path.
    expect(csp.startsWith(`${BASE_CSP}; `)).toBe(true);
    const nonce = csp.match(/; script-src 'self' 'nonce-([^']+)'$/)?.[1];
    expect(nonce).toBeDefined();
    expect(html).toContain(`<script src="/scalar/standalone.js" nonce="${nonce}"></script>`);
    expect(html).not.toMatch(/https?:\/\//);
    // Every script tag, the inline one that starts Scalar included, carries the nonce.
    const scriptTags = html.match(/<script\b[^>]*>/g) ?? [];
    expect(scriptTags.length).toBeGreaterThan(0);
    for (const tag of scriptTags) expect(tag).toContain(`nonce="${nonce}"`);
  });

  it("uses a fresh nonce for every response", async () => {
    mockMe(["admin"]);
    const first = (await GET(makeRequest())).headers.get("content-security-policy");
    const second = (await GET(makeRequest())).headers.get("content-security-policy");
    expect(first).not.toBe(second);
  });

  it.each(["developer", "requester", "approver"])("returns 403 for a %s", async (role) => {
    mockMe([role]);
    const res = await GET(makeRequest());
    expect(res.status).toBe(403);
  });

  it("forwards the caller's session cookie to the backend /auth/me request", async () => {
    mockMe(["admin"]);
    const fetchSpy = vi.spyOn(globalThis, "fetch");

    await GET(makeRequest());

    const meCall = fetchSpy.mock.calls.find(([input]) => input === `${BASE}/api/v1/auth/me`);
    expect(meCall).toBeDefined();
    const init = meCall?.[1] as RequestInit | undefined;
    expect((init?.headers as Record<string, string> | undefined)?.cookie).toBe(
      "a2flow_session=abc"
    );
  });

  it("redirects to /login, back to /api-doc, when the session cookie is missing", async () => {
    server.use(
      http.get(`${BASE}/api/v1/auth/me`, () =>
        envelopeErr("UNAUTHENTICATED", "Not authenticated", 401)
      )
    );
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    // The origin a standalone Next.js server sees behind Docker, not the one
    // the browser used: the redirect must not carry it.
    const request = new NextRequest("http://0.0.0.0:3000/api-doc");

    const res = await GET(request);

    expect(res.status).toBeGreaterThanOrEqual(300);
    expect(res.status).toBeLessThan(400);
    expect(res.headers.get("location")).toBe("/login?next=%2Fapi-doc");

    const meCall = fetchSpy.mock.calls.find(([input]) => input === `${BASE}/api/v1/auth/me`);
    const init = meCall?.[1] as RequestInit | undefined;
    expect((init?.headers as Record<string, string> | undefined)?.cookie).toBe("");
  });

  it("redirects to /login, back to /api-doc, when the session cookie is invalid", async () => {
    server.use(
      http.get(`${BASE}/api/v1/auth/me`, () =>
        envelopeErr("UNAUTHENTICATED", "Not authenticated", 401)
      )
    );
    const res = await GET(makeRequest());
    expect(res.status).toBeGreaterThanOrEqual(300);
    expect(res.status).toBeLessThan(400);
    expect(res.headers.get("location")).toBe("/login?next=%2Fapi-doc");
  });
});
