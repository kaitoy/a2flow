/**
 * @module api-doc — Scalar API reference viewer.
 *
 * Renders an interactive OpenAPI reference at `/api-doc`. The spec is fetched
 * in-browser from `/openapi.json`, which reaches the FastAPI backend's live
 * spec through the reverse proxy or, without one, `proxy.ts`'s rewrite. `proxy.ts` requires a session cookie to reach
 * this route at all; the `GET` handler below additionally requires the
 * `admin` or `super_admin` role, since this route has no read/write split to
 * fall back to like the admin section's other pages.
 *
 * Scalar's own script comes from this origin, never from a CDN: left to its
 * defaults, the page would import the latest `@scalar/api-reference` from
 * cdn.jsdelivr.net, with no version pin and no integrity check, and run it as
 * the admin viewing it. The page also sends a `script-src` policy so that no
 * other origin's script can load there.
 */

import { ApiReference } from "@scalar/nextjs-api-reference";
import { type NextRequest, NextResponse } from "next/server";
import { BASE_CSP } from "@/lib/csp";
import { loginPath } from "@/lib/next-path";
import { hasRole, Role } from "@/lib/roles";

/** Scalar configuration pointing at the backend's live OpenAPI document. */
const config = {
  url: "/openapi.json",
  // Browser tab / document title for the reference page.
  pageTitle: "A2Flow API Reference",
  // Hide the "Ask AI" assistant (Scalar Agent).
  agent: {
    disabled: true,
  },
};

/**
 * Where the page loads Scalar's browser bundle from. `scripts/copy-scalar-bundle.mjs`
 * copies it there from the lockfile-pinned `@scalar/api-reference` before every
 * dev and production build.
 */
const SCALAR_BUNDLE_PATH = "/scalar/standalone.js";

/**
 * Serve the Scalar API reference HTML page under a fresh CSP nonce. With
 * `cdn` or `nonce` set, Scalar loads its single-file bundle with a plain
 * `<script src>` and starts it from an inline script carrying the nonce, so
 * `script-src 'self' 'nonce-…'` admits both and nothing from elsewhere.
 * `next.config.ts` leaves this path out of its own CSP, so the policy here is
 * {@link BASE_CSP} plus that `script-src`.
 */
function serveReference(): Response {
  const nonce = crypto.randomUUID();
  return ApiReference(
    { ...config, cdn: SCALAR_BUNDLE_PATH, nonce },
    {
      headers: {
        "Content-Security-Policy": `${BASE_CSP}; script-src 'self' 'nonce-${nonce}'`,
      },
    }
  )();
}

/** Backend origin for server-to-server calls, the same one `proxy.ts` rewrites to. */
const BACKEND_BASE_URL = process.env.BACKEND_BASE_URL ?? "http://localhost:8000";

/**
 * Route handler that serves the Scalar API reference to admins and super
 * admins only. Forwards the incoming session cookie to the backend's
 * `/auth/me` to resolve the caller's roles (no CSRF token is required since
 * this is a `GET`), redirecting to `/login` (and back here afterwards) if the session is missing or
 * invalid, and responding `403` for any other authenticated role.
 *
 * The redirect is relative on purpose. `request.url` carries the origin the
 * server listens on (`http://0.0.0.0:3000` in the standalone Docker image),
 * not the one the browser used, so an absolute URL built from it sends the
 * browser to an address it cannot reach.
 */
export async function GET(request: NextRequest): Promise<Response> {
  const meResponse = await fetch(`${BACKEND_BASE_URL}/api/v1/auth/me`, {
    headers: { cookie: request.headers.get("cookie") ?? "" },
  });
  if (!meResponse.ok) {
    return new NextResponse(null, { status: 307, headers: { location: loginPath("/api-doc") } });
  }
  const { data } = await meResponse.json();
  if (!hasRole(data.user, Role.ADMIN)) {
    return new NextResponse("Forbidden", { status: 403 });
  }
  return serveReference();
}
