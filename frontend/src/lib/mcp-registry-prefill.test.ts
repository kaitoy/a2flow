import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import type { McpRegistryServerEntry } from "@/lib/api";
import { buildPrefillHref, parsePrefill } from "@/lib/mcp-registry-prefill";

/** Free text as a registry may hold it, beyond ASCII too. */
const text = fc.string({ unit: "grapheme" });

/** A header or environment variable; a secret one comes without a value. */
const variable = fc.record(
  { name: text, isRequired: fc.boolean(), isSecret: fc.boolean(), value: text },
  { requiredKeys: ["name", "isRequired", "isSecret"] }
);

const identity = { name: fc.string({ minLength: 1 }), version: text };

const remoteEntry: fc.Arbitrary<McpRegistryServerEntry> = fc.record(
  {
    ...identity,
    title: text,
    transport: fc.constant("streamable_http" as const),
    url: text,
    headers: fc.array(variable),
  },
  { requiredKeys: ["name", "version", "transport"] }
);

const stdioEntry: fc.Arbitrary<McpRegistryServerEntry> = fc.record(
  {
    ...identity,
    title: text,
    transport: fc.constant("stdio" as const),
    command: fc.constantFrom("npx" as const, "uvx" as const),
    args: fc.array(text),
    env: fc.array(variable),
  },
  { requiredKeys: ["name", "version", "transport", "command"] }
);

/** Open the href `buildPrefillHref` made, as the create form's route does. */
function open(entry: McpRegistryServerEntry): URL {
  return new URL(buildPrefillHref(entry), "http://localhost");
}

/** The editable rows a list of registry variables becomes. */
function rows(variables: McpRegistryServerEntry["headers"]) {
  return (variables ?? []).map(({ name, value }) => ({ key: name, value: value ?? "" }));
}

describe("buildPrefillHref / parsePrefill", () => {
  it("carries a remote entry to the create form", () =>
    fc.assert(
      fc.property(remoteEntry, (entry) => {
        const { pathname, searchParams } = open(entry);
        expect(pathname).toBe("/mcp-servers/new");
        expect(parsePrefill(searchParams)).toEqual({
          name: entry.title || entry.name,
          transport: "streamable_http",
          url: entry.url ?? "",
          headers: rows(entry.headers),
          command: "npx",
          args: [],
          env: [],
        });
      })
    ));

  it("carries a stdio entry to the create form", () =>
    fc.assert(
      fc.property(stdioEntry, (entry) => {
        const { pathname, searchParams } = open(entry);
        expect(pathname).toBe("/mcp-servers/new");
        expect(parsePrefill(searchParams)).toEqual({
          name: entry.title || entry.name,
          transport: "stdio",
          url: "",
          headers: [],
          command: entry.command,
          args: entry.args ?? [],
          env: rows(entry.env),
        });
      })
    ));
});

describe("parsePrefill", () => {
  it("returns empty values when params are absent", () => {
    expect(parsePrefill(new URLSearchParams())).toEqual({
      name: "",
      transport: "streamable_http",
      url: "",
      headers: [],
      command: "npx",
      args: [],
      env: [],
    });
  });

  it("gives the form well-shaped values whatever the URL holds", () =>
    fc.assert(
      fc.property(
        fc.dictionary(
          fc.constantFrom<string[]>(
            "name",
            "transport",
            "url",
            "headers",
            "command",
            "args",
            "env"
          ),
          fc.oneof(fc.string(), fc.json())
        ),
        (params) => {
          const prefill = parsePrefill(new URLSearchParams(params));
          expect(["streamable_http", "stdio"]).toContain(prefill.transport);
          expect(["npx", "uvx"]).toContain(prefill.command);
          expect(prefill.args.every((arg) => typeof arg === "string")).toBe(true);
          for (const row of [...prefill.headers, ...prefill.env]) {
            expect(row).toMatchObject({ key: expect.any(String), value: expect.any(String) });
          }
        }
      ),
      { examples: [[{ transport: "sse" }], [{ name: "x", url: "y", headers: "{bad" }]] }
    ));

  it("drops header entries with the wrong shape", () => {
    const params = new URLSearchParams({
      headers: JSON.stringify([{ key: "ok", value: "1" }, { key: 5 }, "nope"]),
    });
    expect(parsePrefill(params).headers).toEqual([{ key: "ok", value: "1" }]);
  });

  it("drops non-string argv entries", () => {
    const params = new URLSearchParams({ args: JSON.stringify(["-y", 3, null, "pkg"]) });
    expect(parsePrefill(params).args).toEqual(["-y", "pkg"]);
  });
});
