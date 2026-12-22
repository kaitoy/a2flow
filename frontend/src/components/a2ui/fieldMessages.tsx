import { useT } from "@/i18n/provider";
import { UNVERIFIED_CODE } from "@/lib/formCalls";

/**
 * What an input's checks found: the first failed check's message, or a note that a tool
 * could not check the value, which does not keep the user from submitting it.
 */
export function FieldMessages({
  errors,
  results,
}: {
  errors?: string[];
  results?: { code?: string }[];
}) {
  const t = useT();
  if (errors?.length) return <span className="text-xs text-error">{errors[0]}</span>;
  if (results?.some((result) => result.code === UNVERIFIED_CODE)) {
    return <span className="text-xs text-on-surface-variant">{t("a2ui.couldNotCheck")}</span>;
  }
  return null;
}
