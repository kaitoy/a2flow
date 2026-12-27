/** @module csp — The Content-Security-Policy every page is served with. */

/**
 * Images and media load only from this origin (avatars come through the /api
 * proxy) or in-memory sources (avatar upload previews). Agent output can carry
 * attacker-chosen URLs, and an `<img>` or A2UI Image/Video that loads one leaks
 * data to that host with no click. Scripts and styles are left to the browser
 * defaults, except on `/api-doc`, which adds its own `script-src`.
 *
 * `next.config.ts` sends this on every path except `/api-doc` and `/signup`. A
 * route handler cannot extend a header that `next.config.ts` sets, because the
 * config's value replaces the handler's, so `/api-doc` sends its full policy
 * itself and `/signup` uses {@link SIGNUP_CSP}.
 */
export const BASE_CSP = "img-src 'self' data: blob:; media-src 'self' data: blob:";

/**
 * Content-Security-Policy scoped strictly to `/signup`. Extends {@link BASE_CSP}
 * with the image hosts used by Cloudflare Turnstile, hCaptcha, and Google Cloud
 * reCAPTCHA Enterprise while preserving `media-src 'self' data: blob:`.
 */
export const SIGNUP_CSP =
  "img-src 'self' data: blob: https://challenges.cloudflare.com https://hcaptcha.com https://*.hcaptcha.com https://www.google.com https://www.gstatic.com; media-src 'self' data: blob:";
