import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import {
  bindingLabel,
  bindingToValue,
  exemptValues,
  toBindings,
  valueToBinding,
} from "./mcp-tool-options";

/** A bound tool. Its name may contain the separator the composite value uses. */
const tool = fc.record({
  mcpServerId: fc.uuid(),
  toolName: fc.oneof(fc.string(), fc.constantFrom("aws::s3::list", "::", ":")),
});

/** The bindings of one record as the API returns them: each tool once, with every flag. */
const loadedBindings = fc.uniqueArray(
  fc
    .tuple(
      tool,
      fc.record({
        requiresInputApproval: fc.boolean(),
        elicits: fc.boolean(),
        callableFromForms: fc.boolean(),
      })
    )
    .map(([binding, flags]) => ({ ...binding, ...flags })),
  { selector: bindingToValue }
);

/** Composite values of distinct tools. */
const toolValues = fc.uniqueArray(tool.map(bindingToValue));

describe("bindingToValue / valueToBinding", () => {
  it("round-trips a binding through its composite value", () =>
    fc.assert(
      fc.property(tool, (binding) => {
        expect(valueToBinding(bindingToValue(binding))).toEqual(binding);
      })
    ));
});

describe("bindingLabel", () => {
  it("names the server the tool belongs to", () => {
    expect(
      bindingLabel(
        { mcpServerId: "mcp-1", toolName: "search" },
        new Map([["mcp-1", "my-mcp-server"]])
      )
    ).toBe("my-mcp-server: search");
  });

  it("falls back to a truncated id when the server name is unknown", () => {
    expect(bindingLabel({ mcpServerId: "0123456789abcdef", toolName: "search" }, new Map())).toBe(
      "01234567…: search"
    );
  });
});

describe("toBindings / exemptValues", () => {
  it("changes nothing when a form is saved as it was loaded", () =>
    // The flags the form does not edit included.
    fc.assert(
      fc.property(loadedBindings, (loaded) => {
        expect(toBindings(loaded.map(bindingToValue), exemptValues(loaded), loaded)).toEqual(
          loaded
        );
      })
    ));

  it("bounds every bound tool's input unless it was checked as exempt", () =>
    fc.assert(
      // `exempt` may also hold tools that are no longer bound: those are ignored.
      fc.property(
        toolValues.chain((all) => fc.tuple(fc.subarray(all), fc.subarray(all))),
        ([values, exempt]) => {
          expect(toBindings(values, exempt)).toEqual(
            values.map((value) => ({
              ...valueToBinding(value),
              requiresInputApproval: !exempt.includes(value),
            }))
          );
        }
      )
    ));

  it("treats a binding with no flag at all as bounded", () => {
    // What an older record looks like: absence is not an exemption.
    expect(exemptValues([{ mcpServerId: "mcp-1", toolName: "search" }])).toEqual([]);
  });

  it("keeps the flags the form does not edit, but not those of an unbound tool", () => {
    const loaded = [
      { mcpServerId: "mcp-1", toolName: "set", elicits: true },
      { mcpServerId: "mcp-1", toolName: "find", callableFromForms: true },
    ];
    expect(toBindings(["mcp-1::find", "mcp-1::get"], [], loaded)).toEqual([
      {
        mcpServerId: "mcp-1",
        toolName: "find",
        requiresInputApproval: true,
        callableFromForms: true,
      },
      { mcpServerId: "mcp-1", toolName: "get", requiresInputApproval: true },
    ]);
  });
});
