/**
 * @module a2uiRejection — Asks the real A2UI processor whether it would accept a form.
 *
 * Kept apart from `api.ts`, which imports it on demand, so that pages with no chat do
 * not load the A2UI renderer stack.
 */
import { MessageProcessor } from "@a2ui/web_core";
import { basicCatalog } from "@a2ui/web_core/catalogs/basic/v1";
import { buildSurfaceOperations } from "./a2uiAction";

/**
 * Find out why the renderer would reject the form a `render_a2ui` call describes.
 *
 * `A2UIMiddleware` validates a form more loosely than the processor that draws it: it
 * checks neither the syntax of component ids nor most property values. The basic catalog
 * stands in for the app's `tailwindCatalog`, whose components reuse its schemas.
 *
 * @param toolArguments - The call's arguments, as the JSON the agent wrote.
 * @returns The processor's error message, or `null` when it accepts the form.
 */
export function getFormRejection(toolArguments: string): string | null {
  try {
    const processor = new MessageProcessor([basicCatalog]);
    const operations = buildSurfaceOperations(JSON.parse(toolArguments));
    processor.processMessages(operations as Parameters<typeof processor.processMessages>[0]);
    return null;
  } catch (err) {
    return err instanceof Error ? err.message : String(err);
  }
}
