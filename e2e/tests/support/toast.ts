import type { Screen } from "e2e";

/** Returns the toast whose text matches `text`. */
export function toast(screen: Screen, text: RegExp) {
  return screen.getByTestId("toast").filter({ hasText: text });
}
