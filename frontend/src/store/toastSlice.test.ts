import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import reducer, { dismissToast, showToast, type Toast, type ToastVariant } from "./toastSlice";

/** Toasts to show in turn, with few enough messages that some repeat. */
const shown = fc.array(
  fc.record(
    {
      message: fc.constantFrom("Saved", "Failed to load", "Failed to save"),
      variant: fc.constantFrom<ToastVariant[]>("success", "error"),
    },
    { requiredKeys: ["message"] }
  )
);

/** The state after showing each toast in turn. */
function stateAfter(toasts: { message: string; variant?: ToastVariant }[]) {
  return toasts.reduce(
    (state, toast) => reducer(state, showToast(toast)),
    reducer(undefined, { type: "@@INIT" })
  );
}

describe("toastSlice", () => {
  it("stacks toasts in order, merging a repeated error into the first one", () =>
    fc.assert(
      fc.property(shown, (toasts) => {
        const expected = toasts.flatMap<Omit<Toast, "id">>(
          ({ message, variant = "success" }, i) => {
            if (variant === "success") return [{ message, variant }];
            const isSame = (t: (typeof toasts)[number]) =>
              t.variant === "error" && t.message === message;
            if (toasts.findIndex(isSame) !== i) return [];
            const count = toasts.filter(isSame).length;
            return [{ message, variant, ...(count > 1 && { count }) }];
          }
        );

        const { items } = stateAfter(toasts);
        expect(items.map(({ id: _id, ...toast }) => toast)).toEqual(expected);
        expect(new Set(items.map((t) => t.id)).size).toBe(items.length);
      })
    ));

  it("removes only the toast dismissed, and nothing for an unknown id", () =>
    fc.assert(
      fc.property(shown, fc.nat(), (toasts, pick) => {
        const state = stateAfter(toasts);
        expect(reducer(state, dismissToast("does-not-exist"))).toEqual(state);

        fc.pre(state.items.length > 0);
        const { id } = state.items[pick % state.items.length];
        expect(reducer(state, dismissToast(id)).items).toEqual(
          state.items.filter((t) => t.id !== id)
        );
      })
    ));
});
