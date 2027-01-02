import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import { formatDuration } from "./format-duration";

const SECONDS = { s: 1, m: 60, h: 3_600, d: 86_400 } as const;
/** The unit above each one; a duration reaching it must not be shown in the smaller unit. */
const NEXT = { s: SECONDS.m, m: SECONDS.h, h: SECONDS.d, d: Number.POSITIVE_INFINITY } as const;

describe("formatDuration", () => {
  it("shows the largest unit that fits, rounded to one decimal below ten and none above", () =>
    fc.assert(
      // Up to 999 days, so the number has no thousands separator to parse.
      fc.property(fc.nat(999 * SECONDS.d), (seconds) => {
        const [, number, decimal, unit] =
          /^(\d+(\.\d)?)([smhd])$/.exec(formatDuration(seconds, "en")) ?? [];
        const size = SECONDS[unit as keyof typeof SECONDS];

        expect(seconds).toBeLessThan(NEXT[unit as keyof typeof NEXT]);
        if (unit !== "s") expect(seconds).toBeGreaterThanOrEqual(size);

        const coarse = unit === "s" || seconds >= size * 10;
        if (coarse) expect(decimal).toBeUndefined();
        const error = Math.abs(Number(number) * size - seconds);
        expect(error).toBeLessThanOrEqual(size * (coarse ? 0.5 : 0.05) + 1e-6);
      }),
      { examples: [[45], [60], [3_600], [5_400], [11 * 3_600 + 1_800], [86_400], [3 * 86_400]] }
    ));

  it("treats zero and negative durations as zero seconds", () =>
    fc.assert(
      fc.property(fc.integer({ max: 0 }), (seconds) => {
        expect(formatDuration(seconds, "en")).toBe("0s");
      })
    ));
});
