/**
 * @module nodeBudget — Counts how many nodes an A2UI surface expands into when
 * rendered, so a payload that would freeze the tab can be refused before it is.
 */
import type { ReactComponentImplementation } from "@a2ui/react/v0_9";
import type { SurfaceModel } from "@a2ui/web_core/v0_9";

/**
 * Most nodes one surface may expand into. Everyday surfaces stay far below it:
 * a form is a few dozen nodes, a 100-row list of five-component rows about 500.
 */
export const MAX_SURFACE_NODES = 2_000;

/**
 * Count the nodes `surface` expands into when rendered from its root.
 *
 * The renderer builds a separate node for every reference to a component, so
 * components that share children multiply: a chain of 30 Columns that each list
 * the next one twice is about 2 KB of payload and 2^30 nodes. Counting is memoised
 * per component id, so it stays linear in the payload's size however far the
 * surface would expand. Child references come from the library's own
 * `getChildReferences`, which follows the catalog's schema and keeps duplicates.
 *
 * A template reference (`{componentId, path}`) renders once per element of a
 * data-model array. Resolving which array a relative path names is the
 * renderer's job, so this charges every template the length of the longest array
 * anywhere in the data model: an upper bound, which also bounds nested templates
 * multiplying each other.
 *
 * @param surface - A surface the `MessageProcessor` has finished processing.
 * @returns The node count, or an upper bound on it when the surface has templates.
 */
export function expandedNodeCount(surface: SurfaceModel<ReactComponentImplementation>): number {
  const model = surface.componentsModel;
  const templateWeight = longestArray(surface.dataModel.get("/"));
  const sizes = new Map<string, number>();

  const size = (id: string): number => {
    const known = sizes.get(id);
    if (known !== undefined) return known;
    // Reached again before finishing: a cycle. The renderer cuts that edge too.
    sizes.set(id, 0);
    let total = 1;
    for (const [childId, path] of model.getChildReferences(id)) {
      if (!model.has(childId)) continue;
      total += (path.endsWith(".componentId") ? templateWeight : 1) * size(childId);
    }
    sizes.set(id, total);
    return total;
  };

  return model.has(surface.rootId) ? size(surface.rootId) : 0;
}

/** Length of the longest array anywhere in `root`, walked without recursion. */
function longestArray(root: unknown): number {
  let longest = 0;
  const stack: unknown[] = [root];
  while (stack.length > 0) {
    const value = stack.pop();
    if (Array.isArray(value)) {
      longest = Math.max(longest, value.length);
      stack.push(...value);
    } else if (value !== null && typeof value === "object") {
      stack.push(...Object.values(value));
    }
  }
  return longest;
}
