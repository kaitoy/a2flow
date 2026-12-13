/** @module CopyableField — A read-only value with a button copying it to the clipboard. */
"use client";

import { FormField } from "@/components/admin/form-field";
import { ReadOnlyField } from "@/components/admin/read-only-field";
import { Button } from "@/components/ui/button";
import { useT } from "@/i18n/provider";
import { useAppDispatch } from "@/store/hooks";
import { showToast } from "@/store/toastSlice";

/** Props for {@link CopyableField}. */
export interface CopyableFieldProps {
  /** DOM id the label points at. */
  id: string;
  /** Field label. */
  label: string;
  /** Sentence shown under the value, if any. */
  hint?: string;
  /** The value shown and copied. */
  value: string;
  /** Test id for the e2e suite, set on the value. */
  "data-testid"?: string;
}

/**
 * Shows `value` as a read-only field beside a Copy button. A refused
 * clipboard is ignored: the value is on screen to select by hand.
 */
export function CopyableField({
  id,
  label,
  hint,
  value,
  "data-testid": testId,
}: CopyableFieldProps) {
  const t = useT();
  const dispatch = useAppDispatch();

  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      dispatch(showToast({ message: t("adminSettings.sso.copied") }));
    } catch {
      // Clipboard access can be refused; the value is on screen to select by hand.
    }
  }

  return (
    <FormField htmlFor={id} label={label}>
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1" data-testid={testId}>
          <ReadOnlyField className="break-all">{value}</ReadOnlyField>
        </div>
        <Button type="button" variant="secondary" onClick={copy}>
          {t("adminSettings.sso.copy")}
        </Button>
      </div>
      {hint && <p className="text-xs text-on-surface-variant">{hint}</p>}
    </FormField>
  );
}
