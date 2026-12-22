import { createComponentImplementation } from "@a2ui/react";
import { useEffect, useId, useState } from "react";
import { useT } from "@/i18n/provider";
import type { ToolOptions } from "@/lib/formCalls";
import { FormChoicePickerApi } from "@/lib/formCatalog";
import { Input } from "../ui/input";
import { Select } from "../ui/select";
import { FieldMessages } from "./fieldMessages";
import { useSurfaceResolved } from "./surfaceResolvedContext";
import { useDeferredText } from "./useDeferredText";

/**
 * Option count at or above which a single-choice picker is collapsed into a
 * dropdown instead of a radio list. A2UI has no dropdown component and its
 * `displayStyle` enum is only `checkbox` | `chips`, so the presentation is
 * decided here from the option count rather than declared by the agent.
 */
const DROPDOWN_OPTION_THRESHOLD = 5;

/** Trigger text shown by the dropdown while nothing is selected yet. */
const DROPDOWN_PLACEHOLDER = "ui.selectAnOption";

/**
 * A2UI ChoicePicker implementation with dropdown, chips and radio/checkbox display styles
 * and optional filtering. A single-choice picker (`mutuallyExclusive`) that is not
 * explicitly styled as chips renders as the design-system {@link Select} dropdown once it
 * offers {@link DROPDOWN_OPTION_THRESHOLD} options or more, so a long list of allowed
 * values (EC2 instance types, regions, …) does not bury the conversation under radio
 * buttons; shorter lists and multi-select stay as radios/checkboxes. Options are inert when
 * the surface is already resolved (see {@link useSurfaceResolved}), so an already-answered
 * surface's selection can never change.
 *
 * With `optionsFrom` a tool supplies the options, and does so again when a value they
 * depend on changes; a selection the new options lack is then dropped. Such a single
 * choice is always a dropdown, so that it does not change shape with their number. When
 * the tool gives no answer the user types the value instead, beside any options the form
 * itself lists. Where several may be chosen, each typed value becomes a checked option
 * once the user presses Enter or leaves the field.
 */
export const customChoicePicker = createComponentImplementation(
  FormChoicePickerApi,
  ({ props, context }) => {
    const t = useT();
    const [filter, setFilter] = useState("");
    const resolved = useSurfaceResolved();
    const values = Array.isArray(props.value) ? props.value : [];
    const isMutuallyExclusive = props.variant === "mutuallyExclusive";
    const isChips = props.displayStyle === "chips";
    // Unique per rendered instance: component ids are only unique within a
    // surface, so radios of two surfaces would otherwise share one group.
    const name = `choice-${useId()}`;
    const usesTool = context.componentModel.properties?.optionsFrom !== undefined;
    // Undefined until the tool has answered, null when it could not.
    const toolOptions = (props.optionsFrom as ToolOptions | undefined)?.options;
    const unavailable = toolOptions === null;
    const allOptions = [...(props.options ?? []), ...(toolOptions ?? [])];
    const known = new Set(allOptions.map((opt) => opt.value));
    if (usesTool && !toolOptions && (resolved || (unavailable && !isMutuallyExclusive))) {
      // An answered form calls no tool, and one whose tool failed has no list, so beyond
      // the form's own options only what was chosen is known.
      const others = values.map(String).filter((value) => !known.has(value));
      allOptions.push(...others.map((value) => ({ value, label: value })));
    }

    const { setValue } = props;
    const kept = values.map(String).filter((value) => known.has(value));
    const isStale = !!toolOptions && !resolved && kept.length < values.length;
    useEffect(() => {
      if (isStale) setValue(kept);
    });
    // Decided from the unfiltered count so typing in the filter box cannot flip
    // the control back to radios halfway through choosing.
    const isDropdown =
      isMutuallyExclusive &&
      !isChips &&
      (usesTool || allOptions.length >= DROPDOWN_OPTION_THRESHOLD);

    const onToggle = (val: string) => {
      if (resolved) return;
      if (isMutuallyExclusive) {
        props.setValue([val] as string[]);
      } else {
        const strValues = values as string[];
        const next = strValues.includes(val)
          ? strValues.filter((v) => v !== val)
          : [...strValues, val];
        props.setValue(next);
      }
    };

    const options = allOptions.filter(
      (opt) =>
        !props.filterable ||
        filter === "" ||
        String(opt.label).toLowerCase().includes(filter.toLowerCase())
    );

    const selected = String(values[0] ?? "");
    const typed = useDeferredText(selected, (text) => setValue(text === "" ? [] : [text]));
    const [added, setAdded] = useState("");
    const add = () => {
      const text = added.trim();
      setAdded("");
      if (text !== "" && !values.map(String).includes(text)) setValue([...values, text]);
    };
    const selectOptions = options.map((opt) => ({
      value: opt.value,
      label: String(opt.label),
    }));
    // The filter narrows what the dropdown lists, so re-add the selected option
    // when it is filtered out — otherwise the trigger would blank out and read
    // as "nothing selected" while a value is in fact bound.
    if (selected !== "" && !selectOptions.some((opt) => opt.value === selected)) {
      const hidden = allOptions.find((opt) => opt.value === selected);
      if (hidden) {
        selectOptions.unshift({ value: hidden.value, label: String(hidden.label) });
      }
    }

    return (
      <div className="flex flex-col gap-2 w-full">
        {props.label && <strong className="text-label">{String(props.label)}</strong>}
        {usesTool && !resolved && !toolOptions && (
          <span className="text-xs text-on-surface-variant">
            {t(unavailable ? "a2ui.couldNotLoadOptions" : "a2ui.loadingOptions")}
          </span>
        )}
        {toolOptions && allOptions.length === 0 && (
          <span className="text-xs text-on-surface-variant">{t("a2ui.noOptions")}</span>
        )}
        {props.filterable && (!unavailable || allOptions.length > 0) && (
          <input
            type="text"
            placeholder={t("a2ui.filterOptions")}
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            className="rounded-xl glass-panel px-3 py-2 text-sm text-on-surface placeholder:text-on-surface-variant/50 focus:outline-none focus:ring-2 focus:ring-accent/50"
          />
        )}
        {unavailable && !resolved && (
          <Input
            type="text"
            {...(isMutuallyExclusive
              ? typed
              : {
                  value: added,
                  onChange: (e) => setAdded(e.target.value),
                  onBlur: add,
                  onKeyDown: (e) => {
                    // Enter that confirms an IME conversion is not the end of the value.
                    if (e.key === "Enter" && !e.nativeEvent.isComposing) add();
                  },
                })}
            aria-label={props.label ? String(props.label) : undefined}
          />
        )}
        {unavailable && allOptions.length === 0 ? null : isDropdown ? (
          <Select
            options={selectOptions}
            value={selected}
            onChange={onToggle}
            disabled={resolved}
            aria-label={props.label ? String(props.label) : undefined}
            placeholder={DROPDOWN_PLACEHOLDER}
          />
        ) : (
          <div className={isChips ? "flex flex-row flex-wrap gap-2" : "flex flex-col gap-2"}>
            {options.map((opt) => {
              const isSelected = values.includes(opt.value);
              if (isChips) {
                return (
                  <button
                    type="button"
                    key={String(opt.value)}
                    disabled={resolved}
                    onClick={() => onToggle(String(opt.value))}
                    className={[
                      "cursor-pointer rounded-full px-3.5 py-1.5 text-sm tracking-tight transition-all duration-150",
                      "disabled:cursor-not-allowed disabled:opacity-50",
                      isSelected
                        ? "bg-accent text-on-primary shadow-[inset_0_1px_0_var(--inner-top-highlight)]"
                        : "glass-panel text-on-surface hover:text-accent",
                    ].join(" ")}
                  >
                    {String(opt.label)}
                  </button>
                );
              }
              return (
                <label
                  key={String(opt.value)}
                  className={[
                    "flex items-center gap-2",
                    resolved ? "cursor-not-allowed opacity-50" : "cursor-pointer",
                  ].join(" ")}
                >
                  <input
                    type={isMutuallyExclusive ? "radio" : "checkbox"}
                    checked={isSelected}
                    disabled={resolved}
                    onChange={() => onToggle(String(opt.value))}
                    name={isMutuallyExclusive ? name : undefined}
                    className="h-4 w-4 accent-accent"
                  />
                  <span className="text-sm text-on-surface">{String(opt.label)}</span>
                </label>
              );
            })}
          </div>
        )}
        <FieldMessages errors={props.validationErrors} results={props.validationResults} />
      </div>
    );
  }
);
