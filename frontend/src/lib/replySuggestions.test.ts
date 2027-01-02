import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import { MAX_REPLY_SUGGESTIONS, parseReplySuggestions } from "./replySuggestions";

/** A list entry as a model might write it: a few replies that repeat, padded, blank or not text. */
const entry = fc.oneof(
  { weight: 3, arbitrary: fc.constantFrom("Yes", " Yes ", "No", "Skip", "Later", "Stop", "", " ") },
  { weight: 1, arbitrary: fc.string() },
  { weight: 1, arbitrary: fc.anything() }
);

describe("parseReplySuggestions", () => {
  it("offers the first distinct, trimmed, non-blank texts in the agent's order", () =>
    fc.assert(
      fc.property(fc.array(entry), (suggestions) => {
        const texts = suggestions.filter((s) => typeof s === "string").map((s) => s.trim());
        expect(parseReplySuggestions({ suggestions })).toEqual(
          [...new Set(texts)].filter((text) => text !== "").slice(0, MAX_REPLY_SUGGESTIONS)
        );
      }),
      { examples: [[[" Yes ", 42, "", "   ", null, { text: "x" }, "No", "Yes"]]] }
    ));

  it("yields nothing when the argument is not an array", () =>
    fc.assert(
      fc.property(
        fc.anything().filter((value) => !Array.isArray(value)),
        (suggestions) => {
          expect(parseReplySuggestions({ suggestions })).toEqual([]);
        }
      ),
      { examples: [["Yes"], [null], [undefined]] }
    ));
});
