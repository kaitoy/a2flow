/** @module next-path — The page a sign-in (or a forced password change) returns to, carried as `?next=`. */

/**
 * Return `value` if it is a path on this site, else `/`. The value comes from
 * the URL, so only a path that stays on the current origin passes: one leading
 * `/`, no backslash and no control character, which rules out `//evil.example`
 * and `/\evil.example` (both read by browsers as another host). The path must
 * also be a page of this app, not one the backend serves (`/api/*`,
 * `/openapi.json`): navigating there after sign-in would let a crafted link
 * open a backend endpoint such as SSO start from this page's own script, which
 * that endpoint takes as a same-site request. Dot segments are refused too, as
 * is any percent-encoding of them, since browsers resolve `/./api/…` and
 * `/%2e/api/…` to `/api/…` before sending, and a trailing space, which they drop
 * (`/openapi.json `). The backend applies the same rule to the `next` it is
 * handed for SSO.
 */
export function safeNextPath(value: string | null | undefined): string {
  if (
    !value?.startsWith("/") ||
    value.startsWith("//") ||
    value.includes("\\") ||
    value.endsWith(" ") ||
    // biome-ignore lint/suspicious/noControlCharactersInRegex: rejecting them is the point
    /[\u0000-\u001f\u007f]/.test(value)
  ) {
    return "/";
  }
  let path: string;
  try {
    // Decoded and lowercased to err on the safe side: no app page looks like these.
    path = decodeURIComponent(value.split(/[?#]/, 1)[0]).toLowerCase();
  } catch {
    return "/";
  }
  const segments = path.split("/");
  if (
    segments.some((s) => s === "." || s === "..") ||
    segments[1] === "api" ||
    path === "/openapi.json"
  ) {
    return "/";
  }
  return value;
}

/**
 * Return the sign-in page's path, asking it to return to `next` afterwards.
 * Plain `/login` when `next` is the welcome page or not a path on this site.
 */
export function loginPath(next: string): string {
  return withNext("/login", next);
}

/**
 * Return the forced password-change page's path, asking it to return to `next`
 * once the password is changed. Same rules as {@link loginPath}.
 */
export function changePasswordPath(next: string): string {
  return withNext("/change-password", next);
}

/** `page`, carrying `next` as `?next=` unless it is the welcome page or off-site. */
function withNext(page: string, next: string): string {
  const safe = safeNextPath(next);
  return safe === "/" ? page : `${page}?next=${encodeURIComponent(safe)}`;
}
