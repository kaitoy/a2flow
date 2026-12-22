import { createComponentImplementation } from "@a2ui/react";
import { TextFieldApi } from "@a2ui/web_core/catalogs/basic/v1";
import { useId } from "react";
import { Input } from "../ui/input";
import { Textarea } from "../ui/textarea";
import { FieldMessages } from "./fieldMessages";
import { useSurfaceResolved } from "./surfaceResolvedContext";
import { useDeferredText } from "./useDeferredText";

/** A bound value as display text: strings and numbers as-is, anything else as empty. */
function asText(v: unknown): string {
  return typeof v === "string" || typeof v === "number" ? String(v) : "";
}

/**
 * A2UI TextField implementation that renders a single-line Input or multi-line Textarea
 * based on variant. Disabled when the surface is already resolved (see
 * {@link useSurfaceResolved}), so an already-answered surface can never be edited or resubmitted.
 *
 * What the user types reaches the data model as {@link useDeferredText} describes.
 */
export const customTextField = createComponentImplementation(TextFieldApi, ({ props }) => {
  const id = useId();
  const resolved = useSurfaceResolved();
  const isLong = props.variant === "longText";
  const type =
    props.variant === "number" ? "number" : props.variant === "obscured" ? "password" : "text";
  // All three can be bound to an arbitrary data-model value the agent wrote, and an
  // object here would throw while rendering, so only strings and numbers survive.
  const label = asText(props.label);
  const text = useDeferredText(asText(props.value), (value) => props.setValue?.(value));
  const placeholder = asText(props.placeholder) || undefined;

  return (
    <div className="flex w-full flex-col gap-1.5">
      {label && (
        <label htmlFor={id} className="text-label">
          {label}
        </label>
      )}
      {isLong ? (
        <Textarea
          data-testid="a2ui-text-field"
          id={id}
          rows={4}
          {...text}
          placeholder={placeholder}
          disabled={resolved}
        />
      ) : (
        <Input
          data-testid="a2ui-text-field"
          id={id}
          type={type}
          {...text}
          placeholder={placeholder}
          disabled={resolved}
        />
      )}
      <FieldMessages errors={props.validationErrors} results={props.validationResults} />
    </div>
  );
});
