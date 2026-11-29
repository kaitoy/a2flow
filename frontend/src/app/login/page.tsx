/**
 * @module LoginRoute — Serves the sign-in page, telling it whether this
 * request came from another site.
 */
import { headers } from "next/headers";
import { LoginPage } from "./login-page";

/**
 * The `/login` route. A tenant subdomain with SSO normally sends the browser
 * straight to its identity provider, but that navigation is made by the page's
 * own script, so the backend's start route sees it as same-origin and its
 * `Sec-Fetch-Site: cross-site` guard never fires. The browser's marking of the
 * request for this page — kept across the redirect that brought an
 * unauthenticated deep link here — is the last place another site's link can
 * still be told apart, so a cross-site arrival shows the SSO button instead.
 * Only `cross-site` counts, as on the backend: a browser that sends no fetch
 * metadata keeps the automatic redirect.
 */
export default async function LoginRoute() {
  const crossSite = (await headers()).get("sec-fetch-site") === "cross-site";
  return <LoginPage autoSso={!crossSite} />;
}
