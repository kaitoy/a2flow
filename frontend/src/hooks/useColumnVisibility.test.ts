import { act, renderHook } from "@testing-library/react";
import * as fc from "fast-check";
import { afterEach, describe, expect, it } from "vitest";
import type { ColumnDef } from "@/components/ui/data-table";
import type { MessageKey } from "@/i18n/messages/en";
import { useColumnVisibility } from "./useColumnVisibility";

interface Row {
  id: string;
}

const cell = (r: Row) => r.id;

/** A table with one column of each visibility, plus an unlabeled always-on column. */
const COLUMNS: ColumnDef<Row>[] = [
  { header: "", visibility: "always", cell },
  { header: "Name" as MessageKey, visibility: "always", cell },
  { header: "Type" as MessageKey, cell },
  { header: "Reference" as MessageKey, visibility: "optional", cell },
  { header: "Actions" as MessageKey, visibility: "always", cell },
];

/** A table of distinct columns of any visibility, and some of those the picker offers. */
const columnsWithSelection = fc
  .uniqueArray(
    fc.record({
      header: fc.stringMatching(/^[a-z]{1,6}$/),
      visibility: fc.constantFrom("always" as const, "default" as const, "optional" as const),
    }),
    { selector: (column) => column.header, maxLength: 8 }
  )
  .chain((drawn) => {
    const columns = drawn.map((c) => ({ ...c, header: c.header as MessageKey, cell }));
    return fc.record({
      columns: fc.constant<ColumnDef<Row>[]>(columns),
      selection: fc.shuffledSubarray(
        columns.filter((c) => c.visibility !== "always").map((c): string => c.header)
      ),
    });
  });

/** Headers of the columns the hook says to render. */
function headers(columns: ColumnDef<Row>[]): string[] {
  return columns.map((col) => col.header);
}

/** The raw stored value for a table, or null when nothing is stored. */
function stored(key: string): string | null {
  return window.localStorage.getItem(`a2flow.columns.${key}`);
}

afterEach(() => window.localStorage.clear());

describe("useColumnVisibility", () => {
  it("shows default columns and hides optional ones when nothing is stored", () => {
    const { result } = renderHook(() => useColumnVisibility("secrets", COLUMNS));
    expect(headers(result.current.visibleColumns)).toEqual(["", "Name", "Type", "Actions"]);
    expect(result.current.selected).toEqual(["Type"]);
    expect(result.current.customized).toBe(false);
  });

  it("offers every column except the always-visible ones", () => {
    const { result } = renderHook(() => useColumnVisibility("secrets", COLUMNS));
    expect(result.current.options).toEqual([
      { value: "Type", label: "Type" },
      { value: "Reference", label: "Reference" },
    ]);
  });

  it("shows the selection, in the table's order, now and on the next visit", () =>
    fc.assert(
      fc.property(columnsWithSelection, ({ columns, selection }) => {
        window.localStorage.clear();
        const first = renderHook(() => useColumnVisibility("secrets", columns));
        act(() => first.result.current.setSelected(selection));
        const second = renderHook(() => useColumnVisibility("secrets", columns));

        const offered = columns
          .filter((c) => c.visibility !== "always")
          .map((c): string => c.header);
        const defaults = offered.filter(
          (header) => columns.find((c) => c.header === header)?.visibility !== "optional"
        );
        const selected = offered.filter((header) => selection.includes(header));
        for (const { result } of [first, second]) {
          expect(result.current.selected).toEqual(selected);
          expect(headers(result.current.visibleColumns)).toEqual(
            headers(columns).filter((h) => !offered.includes(h) || selected.includes(h))
          );
          expect(result.current.customized).toBe(selected.join() !== defaults.join());
        }
        // Nothing is stored while the selection matches the defaults.
        expect(stored("secrets") === null).toBe(selected.join() === defaults.join());

        first.unmount();
        second.unmount();
      })
    ));

  it("stores only the departures from the declared defaults", () => {
    const { result } = renderHook(() => useColumnVisibility("secrets", COLUMNS));
    act(() => result.current.setSelected(["Reference"]));
    expect(JSON.parse(stored("secrets") as string)).toEqual({ Type: false, Reference: true });
  });

  it("scopes the stored selection to its own key", () => {
    window.localStorage.setItem("a2flow.columns.users", JSON.stringify({ Reference: true }));
    const { result } = renderHook(() => useColumnVisibility("secrets", COLUMNS));
    expect(result.current.selected).toEqual(["Type"]);
  });

  it("leaves a column added after the preference was stored at its declared default", () => {
    window.localStorage.setItem("a2flow.columns.secrets", JSON.stringify({ Type: false }));
    const { result } = renderHook(() => useColumnVisibility("secrets", COLUMNS));
    // "Reference" predates nothing in the stored map, so it keeps its own default.
    expect(headers(result.current.visibleColumns)).toEqual(["", "Name", "Actions"]);
  });

  it("ignores a stored entry for a column the table no longer has", () => {
    window.localStorage.setItem("a2flow.columns.secrets", JSON.stringify({ Retired: true }));
    const { result } = renderHook(() => useColumnVisibility("secrets", COLUMNS));
    expect(headers(result.current.visibleColumns)).toEqual(["", "Name", "Type", "Actions"]);
    expect(result.current.customized).toBe(false);
  });

  it("falls back to the defaults on a malformed stored value", () => {
    window.localStorage.setItem("a2flow.columns.secrets", "not json");
    const { result } = renderHook(() => useColumnVisibility("secrets", COLUMNS));
    expect(result.current.selected).toEqual(["Type"]);
  });

  it("clears the stored preference on reset", () => {
    const { result } = renderHook(() => useColumnVisibility("secrets", COLUMNS));
    act(() => result.current.setSelected(["Reference"]));
    expect(stored("secrets")).not.toBeNull();

    act(() => result.current.reset());
    expect(stored("secrets")).toBeNull();
    expect(result.current.selected).toEqual(["Type"]);
    expect(result.current.customized).toBe(false);
  });

  it("keeps working when localStorage throws", () => {
    const getItem = Storage.prototype.getItem;
    Storage.prototype.getItem = () => {
      throw new Error("denied");
    };
    try {
      const { result } = renderHook(() => useColumnVisibility("secrets", COLUMNS));
      expect(result.current.selected).toEqual(["Type"]);
    } finally {
      Storage.prototype.getItem = getItem;
    }
  });
});
