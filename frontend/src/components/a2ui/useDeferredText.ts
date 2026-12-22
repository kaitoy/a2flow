import { type ChangeEvent, useEffect, useRef, useState } from "react";

/** How long after the last keystroke the text reaches the data model, in ms. */
const COMMIT_DELAY_MS = 400;

/**
 * State of a text input whose text reaches the data model once the user pauses or leaves
 * the field, not on every keystroke: a check bound to it may call a tool. Leaving comes
 * before any click, so a button always submits the latest text.
 *
 * @param value - The text in the data model.
 * @param commit - Writes text to the data model.
 * @returns The props to spread on the input.
 */
export function useDeferredText(value: string, commit: (text: string) => void) {
  // Text not yet in the data model; null when there is none.
  const [draft, setDraft] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);

  const flush = (text: string | null) => {
    clearTimeout(timer.current);
    if (text === null) return;
    commit(text);
    setDraft(null);
  };
  return {
    value: draft ?? value,
    onChange: (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      const text = e.target.value;
      clearTimeout(timer.current);
      setDraft(text);
      timer.current = setTimeout(() => flush(text), COMMIT_DELAY_MS);
    },
    onBlur: () => flush(draft),
  };
}
