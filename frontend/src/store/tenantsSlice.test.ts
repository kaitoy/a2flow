import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import reducer, { tenantsChanged } from "./tenantsSlice";

describe("tenantsSlice", () => {
  it("counts the tenantsChanged dispatches, from 0", () =>
    fc.assert(
      fc.property(fc.nat(50), (changes) => {
        let state = reducer(undefined, { type: "@@INIT" });
        for (let i = 0; i < changes; i += 1) state = reducer(state, tenantsChanged());
        expect(state.version).toBe(changes);
      })
    ));
});
