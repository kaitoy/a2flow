/** @module data-value — Showing a value collected for a data schema's field. */

import { formatFullTimestamp } from "@/components/ui/date-time";
import type { Translator } from "@/i18n/translate";
import type { DataFieldType } from "@/lib/api";
import { EMPTY_VALUE } from "@/lib/read-only-display";

/**
 * Format a collected value for display.
 *
 * @param value - The stored value; `undefined` when nobody has entered one yet.
 * @param t - The translator to use.
 * @param type - The field's type; a `datetime` is shown in the viewer's time zone.
 */
export function formatDataValue(value: unknown, t: Translator, type?: DataFieldType): string {
  if (value === undefined || value === null) return EMPTY_VALUE;
  if (typeof value === "boolean") return t(value ? "common.yes" : "common.no");
  const text = String(value);
  return type === "datetime" ? formatFullTimestamp(text) || text : text;
}
