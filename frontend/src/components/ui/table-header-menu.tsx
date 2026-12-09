/** @module TableHeaderMenu — unified column header: a full-width trigger opening a menu with labeled sort actions and the column filter, with its state indicator parked outside the flow so it costs the column no width. */
"use client";

import { animated, useTransition } from "@react-spring/web";
import { ArrowDown, ArrowUp, ChevronDown, Funnel } from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useDialogA11y } from "@/hooks/useDialogA11y";
import { useT } from "@/i18n/provider";
import { useMotionConfig } from "@/lib/motion";
import { CheckboxGroup, type CheckboxOption } from "./checkbox-group";
import { Input } from "./input";
import { Select } from "./select";

/** A choice rendered in the filter's select variant. */
export interface FilterOption {
  /** Visible label. */
  label: string;
  /** Value submitted to {@link TableHeaderMenuProps.onFilterChange}. */
  value: string;
}

/** Props for {@link TableHeaderMenu}. */
interface TableHeaderMenuProps {
  /** Column header text; the trigger's visible label and the menu's accessible name. */
  label: string;
  /** Test id of the trigger; the text filter input gets `<id>-filter`. */
  testId?: string;
  /** Active sort direction on this column, or `null`. Omit when the column is not sortable. */
  sortDirection?: "asc" | "desc" | null;
  /** Sets or clears the column sort. Present iff the column is sortable. */
  onSortChange?: (direction: "asc" | "desc" | null) => void;
  /** Current filter value; empty string means no filter. Omit when the column is not filterable. */
  filterValue?: string;
  /** Called with the new filter value (debounced for the text variant). Present iff filterable. */
  onFilterChange?: (value: string) => void;
  /** When provided, the filter section renders a select of these options instead of a free-text input. */
  filterOptions?: FilterOption[];
  /**
   * Currently selected values for the multi-select filter variant. Supply this
   * (with {@link TableHeaderMenuProps.onFilterValuesChange} and
   * {@link TableHeaderMenuProps.filterOptions}) instead of
   * {@link TableHeaderMenuProps.filterValue} to let the user pick several
   * values at once. The variants are mutually exclusive.
   */
  filterValues?: string[];
  /** Called with the next selection for the multi-select variant. Present iff {@link TableHeaderMenuProps.filterValues} is. */
  onFilterValuesChange?: (next: string[]) => void;
  /**
   * Options for the multi-select variant, carrying an optional decorative
   * swatch. Kept separate from {@link TableHeaderMenuProps.filterOptions} so
   * the single-select variant's shape is unchanged.
   */
  filterCheckboxOptions?: CheckboxOption[];
}

const PANEL_WIDTH = 220;
const GAP = 6;
const EDGE_PADDING = 8;
const DEBOUNCE_MS = 300;

interface Coords {
  top: number;
  left: number;
  /** Rendered panel width, clamped to the viewport. */
  width: number;
}

/** Menu action row styling, mirroring the app's dropdown menu items (see UserMenu). */
const ITEM_CLASSES =
  "flex w-full cursor-pointer items-center gap-2 rounded-lg px-3 py-2 text-left text-sm transition-colors duration-150 hover:bg-glass focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/50";

/**
 * Unified header control for a sortable and/or filterable table column: the
 * whole header is one full-width button that opens a floating glass menu with
 * labeled "Sort ascending" / "Sort descending" actions and, below a divider,
 * the column filter (a debounced text input or, when `options` are given, a
 * select).
 *
 * The trigger's persistent state lives in a *single* 16px indicator slot,
 * absolutely positioned in the header cell's own right padding: an accent
 * arrow for the active sort direction, an accent funnel when only a filter is
 * applied, and a subtle chevron (strengthening on hover) when idle, with an
 * accent dot riding along whenever a filter is applied. One slot outside the
 * flow rather than two inline ones is what keeps the control from widening its
 * column — it contributes nothing to the header's intrinsic width, and the
 * label cannot shift when a filter comes or goes. See `data-table.tsx`'s
 * `TRIGGER_ALLOWANCE`, which mirrors what is left (the trigger's own padding).
 *
 * The panel renders through a portal so it is never clipped by the table's
 * overflow, uses the dialog a11y pattern (it embeds an input, which rules out
 * menu-pattern arrow-key semantics), and closes on outside click or Escape.
 * Choosing a sort closes the menu; editing the filter keeps it open so the
 * value can be refined.
 */
export function TableHeaderMenu({
  label,
  testId,
  sortDirection,
  onSortChange,
  filterValue,
  onFilterChange,
  filterOptions,
  filterValues,
  onFilterValuesChange,
  filterCheckboxOptions,
}: TableHeaderMenuProps) {
  const t = useT();
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [open, setOpen] = useState(false);
  const [coords, setCoords] = useState<Coords | null>(null);
  const [draft, setDraft] = useState(filterValue ?? "");
  const config = useMotionConfig("snappy");
  // Unique per instance: two header menus can coexist in the DOM while one is
  // still animating out, so a fixed id would break getElementById lookups.
  const panelId = `table-header-menu-${useId()}`;

  const sortable = sortDirection !== undefined && !!onSortChange;
  const multi = filterValues !== undefined && !!onFilterValuesChange;
  const filterable = (filterValue !== undefined && !!onFilterChange) || multi;
  const filterActive = (filterValue ?? "") !== "" || (filterValues?.length ?? 0) > 0;
  // Which of the four states the single indicator slot is showing. Exposed on
  // the element so tests (and anyone inspecting the DOM) can read the state
  // without matching on lucide's class names.
  const indicatorState = sortDirection
    ? filterActive
      ? "sort-filter"
      : "sort"
    : filterActive
      ? "filter"
      : "idle";

  // Keep the draft in sync when the applied value changes from outside.
  useEffect(() => {
    setDraft(filterValue ?? "");
  }, [filterValue]);

  const computeCoords = useCallback((): Coords | null => {
    const anchor = buttonRef.current;
    if (!anchor) return null;
    const rect = anchor.getBoundingClientRect();
    // Shrink below the preferred width on viewports too narrow to fit it.
    const width = Math.min(PANEL_WIDTH, window.innerWidth - EDGE_PADDING * 2);
    const left = Math.max(
      EDGE_PADDING,
      Math.min(rect.left, window.innerWidth - width - EDGE_PADDING)
    );
    return { top: rect.bottom + GAP, left, width };
  }, []);

  useEffect(() => {
    if (!open) return;
    setCoords(computeCoords());
    const onChangePos = () => setCoords(computeCoords());
    window.addEventListener("scroll", onChangePos, true);
    window.addEventListener("resize", onChangePos);
    return () => {
      window.removeEventListener("scroll", onChangePos, true);
      window.removeEventListener("resize", onChangePos);
    };
  }, [open, computeCoords]);

  useDialogA11y({
    open,
    onClose: () => setOpen(false),
    anchorRef: buttonRef,
    panelId,
    ready: coords !== null,
  });

  useEffect(() => {
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, []);

  /** Update the text draft and debounce the committed value. */
  const onText = useCallback(
    (next: string) => {
      setDraft(next);
      if (timerRef.current) clearTimeout(timerRef.current);
      timerRef.current = setTimeout(() => onFilterChange?.(next), DEBOUNCE_MS);
    },
    [onFilterChange]
  );

  /** Apply a sort direction, toggling it off when it is already active, and close the menu. */
  const chooseSort = useCallback(
    (direction: "asc" | "desc") => {
      onSortChange?.(sortDirection === direction ? null : direction);
      setOpen(false);
    },
    [onSortChange, sortDirection]
  );

  const transitions = useTransition(open, {
    from: { opacity: 0, y: -6 },
    enter: { opacity: 1, y: 0 },
    leave: { opacity: 0, y: -6 },
    config,
  });

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        data-testid={testId}
        onClick={() => setOpen((o) => !o)}
        className={`group relative flex w-full min-w-0 cursor-pointer items-center rounded-md py-0.5 pr-2.5 pl-1 text-left transition-colors hover:bg-accent-soft/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/50 ${sortDirection ? "text-accent" : "hover:text-on-surface"}`}
      >
        <span className="min-w-0 flex-1 truncate">{label}</span>
        {/* Parked mostly in the header cell's own right padding, so the
            indicator costs the column almost no width and applying a filter
            never shifts the label. `-right-2.5` stops the slot — and the dot
            that pokes 2px past it — short of the cell's 8px resize strip,
            which sits above it at `z-10` and would otherwise swallow clicks
            aimed at the icon and put a col-resize cursor on it; the trigger's
            matching `pr-2.5` is what keeps the label clear of the slot in
            return. It stays a child of the button, since an absolutely
            positioned descendant is still part of its hit area — clicking the
            icon opens the menu — while contributing nothing to the intrinsic
            width. */}
        <span
          aria-hidden="true"
          data-header-indicator={indicatorState}
          className="-right-2.5 -translate-y-1/2 absolute top-1/2 inline-flex size-4 items-center justify-center"
        >
          {sortDirection === "asc" ? (
            <ArrowUp size={16} strokeWidth={1.8} className="text-accent" />
          ) : sortDirection === "desc" ? (
            <ArrowDown size={16} strokeWidth={1.8} className="text-accent" />
          ) : filterActive ? (
            <Funnel size={14} strokeWidth={1.8} className="text-accent" />
          ) : (
            <ChevronDown
              size={16}
              strokeWidth={1.8}
              className="text-on-surface-variant/40 transition-colors group-hover:text-on-surface-variant"
            />
          )}
          {/* A sorted column shows its arrow, so "also filtered" has to ride
              along as the dot rather than as a second glyph. */}
          {filterActive ? (
            <span className="-top-0.5 -right-0.5 absolute size-1.5 rounded-full bg-accent" />
          ) : null}
        </span>
      </button>
      {typeof document !== "undefined" &&
        createPortal(
          transitions(
            (style, isOpen) =>
              isOpen &&
              coords && (
                <animated.div
                  id={panelId}
                  role="dialog"
                  tabIndex={-1}
                  aria-label={t("ui.labelColumnMenu", { label })}
                  style={{
                    position: "fixed",
                    top: coords.top,
                    left: coords.left,
                    width: coords.width,
                    opacity: style.opacity,
                    transform: style.y.to((y) => `translateY(${y}px)`),
                    zIndex: 9999,
                    boxShadow: "var(--s-overlay)",
                  }}
                  className="glass-panel-overlay rounded-xl p-2 text-on-surface"
                >
                  {sortable ? (
                    <>
                      <button
                        type="button"
                        aria-pressed={sortDirection === "asc"}
                        onClick={() => chooseSort("asc")}
                        className={`${ITEM_CLASSES} ${sortDirection === "asc" ? "bg-accent-soft/40 text-accent" : ""}`}
                      >
                        <ArrowUp size={16} strokeWidth={1.8} aria-hidden="true" />
                        {t("ui.sortAscending")}
                      </button>
                      <button
                        type="button"
                        aria-pressed={sortDirection === "desc"}
                        onClick={() => chooseSort("desc")}
                        className={`${ITEM_CLASSES} ${sortDirection === "desc" ? "bg-accent-soft/40 text-accent" : ""}`}
                      >
                        <ArrowDown size={16} strokeWidth={1.8} aria-hidden="true" />
                        {t("ui.sortDescending")}
                      </button>
                    </>
                  ) : null}
                  {sortable && filterable ? <div className="my-1 h-px bg-glass-border" /> : null}
                  {filterable ? (
                    <div>
                      <div className="px-3 pt-1 pb-1 text-xs font-medium text-on-surface-variant">
                        {/* The multi-select variant is conjunctive, which is
                            not the reading people default to — say so rather
                            than let a narrowing selection look broken. */}
                        {multi ? t("ui.filterAllOf") : t("ui.filter")}
                      </div>
                      {multi ? (
                        <div className="max-h-64 overflow-y-auto">
                          <CheckboxGroup
                            flush
                            options={filterCheckboxOptions ?? []}
                            value={filterValues ?? []}
                            onChange={(next) => onFilterValuesChange?.(next)}
                            emptyMessage={t("ui.nothingToFilterByYet")}
                          />
                        </div>
                      ) : filterOptions ? (
                        <Select
                          aria-label={t("ui.filterLabel", { label })}
                          value={filterValue ?? ""}
                          onChange={(next) => onFilterChange?.(next)}
                          options={[{ value: "", label: t("ui.all") }, ...filterOptions]}
                        />
                      ) : (
                        <Input
                          type="text"
                          data-testid={testId && `${testId}-filter`}
                          placeholder={t("ui.filterLabel2", { label })}
                          value={draft}
                          onChange={(e) => onText(e.target.value)}
                        />
                      )}
                    </div>
                  ) : null}
                </animated.div>
              )
          ),
          document.body
        )}
    </>
  );
}
