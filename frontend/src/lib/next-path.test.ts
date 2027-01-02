import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import { changePasswordPath, loginPath, safeNextPath } from "./next-path";

const ORIGIN = "https://app.example";

/** A `next` value built from the pieces an attacker would use, beside ordinary ones. */
const hostilePath = fc
  .array(
    fc.constantFrom(
      ...["/", "//", "\\", ".", "..", "%2e", "%2E", "%2f", "%5c", "%61", "%zz", "%"],
      ...["api", "API", "openapi.json", "evil.example", "https:", "@", ":", "?", "#"],
      ...["\t", "\n", "\u0000", " ", "workflows", "w1", "x=1"]
    ),
    { maxLength: 8 }
  )
  .map((parts) => `/${parts.join("")}`);

/** A page of this app with an optional query. */
const appPath = fc
  .tuple(fc.webPath(), fc.option(fc.webQueryParameters(), { nil: undefined }))
  .map(([path, query]) => (query === undefined ? path : `${path}?${query}`));

describe("safeNextPath", () => {
  it.each([
    ["/workflows/w1?x=1", "/workflows/w1?x=1"],
    ["/", "/"],
    [null, "/"],
    [undefined, "/"],
    ["", "/"],
    ["workflows", "/"],
    ["//evil.example", "/"],
    ["/\\evil.example", "/"],
    ["https://evil.example/", "/"],
    ["/a\nb", "/"],
    ["/api/v1/auth/sso/start?tenant=evil-x", "/"],
    ["/api", "/"],
    ["/openapi.json", "/"],
    ["/openapi.json ", "/"],
    ["/./api/v1/auth/sso/start", "/"],
    ["/%2e/api/v1/x", "/"],
    ["/%61pi/v1/x", "/"],
    ["/x/../api/v1/x", "/"],
    ["/%zz", "/"],
    ["/api-doc", "/api-doc"],
    ["/apis", "/apis"],
  ])("maps %j to %j", (value, expected) => {
    expect(safeNextPath(value)).toBe(expected);
  });

  it("only ever leads a browser to a page of this app", () =>
    fc.assert(
      fc.property(fc.oneof(hostilePath, fc.string({ unit: "binary" })), (value) => {
        const safe = safeNextPath(value);
        expect(["/", value]).toContain(safe);

        const url = new URL(safe, ORIGIN);
        expect(url.origin).toBe(ORIGIN);
        expect(decodeURIComponent(url.pathname)).not.toMatch(/^\/(api(\/|$)|openapi\.json$)/i);
      }),
      { numRuns: 1_000 }
    ));
});

describe.each([
  ["loginPath", loginPath, "/login"],
  ["changePasswordPath", changePasswordPath, "/change-password"],
])("%s", (_name, build, page) => {
  it("carries a safe page to return to, and nothing for the welcome page or an unsafe value", () =>
    fc.assert(
      fc.property(fc.oneof(appPath, hostilePath), (next) => {
        const url = new URL(build(next), ORIGIN);
        const safe = safeNextPath(next);
        expect(url.pathname).toBe(page);
        expect(url.searchParams.get("next")).toBe(safe === "/" ? null : safe);
      }),
      { examples: [["/workflows/w1?x=1"], ["/"], ["//evil.example"]] }
    ));
});
