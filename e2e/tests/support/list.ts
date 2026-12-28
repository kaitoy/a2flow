import type { Screen } from "e2e";
import { expect } from "e2e";

/** Returns the list row whose text matches `text`. */
export function row(screen: Screen, text: string | RegExp) {
  return screen.getByTestId("data-table-row").filter({ hasText: text });
}

/**
 * Filters the list on screen by one column, so the rows a test looks for are
 * on the first page. A list shows 20 rows a page, and the suite's shared
 * database keeps growing as tests run, so a row picked by its text alone can
 * land on page two — and a row expected to be absent can seem absent only
 * because it is there.
 *
 * @param screen - The test's screen, on a list page.
 * @param field - The column's filter field, such as `username` or `name`.
 * @param text - The text to filter on.
 */
export async function filterList(screen: Screen, field: string, text: string): Promise<void> {
  const header = screen.getByTestId(`data-table-header-${field}`);
  await expect(header).toBeVisible({ timeout: 15_000 });
  await header.click();
  const input = screen.getByTestId(`data-table-header-${field}-filter`);
  await input.fill(text);
  await input.press("Escape");
}
