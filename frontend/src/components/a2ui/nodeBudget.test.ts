import type { ReactCatalogComponent } from "@a2ui/react";
import { MessageProcessor, type SurfaceModel } from "@a2ui/web_core";
import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import { buildSurfaceOperations } from "@/lib/a2uiAction";
import { tailwindCatalog } from "../a2uiCatalog";
import { expandedNodeCount, MAX_SURFACE_NODES } from "./nodeBudget";

/** Run `components` (and optional `data`) through the real processor and return the surface. */
function surfaceOf(
  components: Record<string, unknown>[],
  data?: unknown
): SurfaceModel<ReactCatalogComponent> {
  const processor = new MessageProcessor<ReactCatalogComponent>([tailwindCatalog]);
  let surface: SurfaceModel<ReactCatalogComponent> | undefined;
  processor.onSurfaceCreated((s) => {
    surface = s;
  });
  const ops = buildSurfaceOperations({ surfaceId: "s1", components, data });
  processor.processMessages(ops as Parameters<typeof processor.processMessages>[0]);
  if (!surface) throw new Error("no surface created");
  return surface;
}

describe("expandedNodeCount", () => {
  it("counts what the surface expands into, shared children once per reference", () =>
    fc.assert(
      // Component i lists some of the later ones, any of them repeatedly.
      fc.property(
        fc.array(fc.array(fc.nat(6), { maxLength: 3 }), { minLength: 1, maxLength: 7 }),
        (offsets) => {
          const children = offsets.map((row, i) =>
            row.map((offset) => i + 1 + offset).filter((child) => child < offsets.length)
          );
          const id = (i: number) => (i === 0 ? "root" : `c${i}`);
          const expand = (i: number): number =>
            children[i].reduce((total, child) => total + expand(child), 1);

          const surface = surfaceOf(
            children.map((row, i) => ({ id: id(i), component: "Column", children: row.map(id) }))
          );
          expect(expandedNodeCount(surface)).toBe(expand(0));
        }
      )
    ));

  it("counts an exponential surface without expanding it itself", () => {
    // c0..c29, each listing the next twice: about 2 KB that renders 2^31 nodes.
    const components: Record<string, unknown>[] = [];
    for (let i = 0; i < 30; i++) {
      const next = i === 29 ? "leaf" : `c${i + 1}`;
      components.push({
        id: i === 0 ? "root" : `c${i}`,
        component: "Column",
        children: [next, next],
      });
    }
    components.push({ id: "leaf", component: "Text", text: "x" });

    const started = performance.now();
    const nodes = expandedNodeCount(surfaceOf(components));
    expect(nodes).toBe(2 ** 31 - 1);
    expect(nodes).toBeGreaterThan(MAX_SURFACE_NODES);
    expect(performance.now() - started).toBeLessThan(1_000);
  });

  it("charges a template once per element of the data array", () => {
    const surface = surfaceOf(
      [
        { id: "root", component: "Column", children: { componentId: "row", path: "/items" } },
        { id: "row", component: "Text", text: { "@path": "name" } },
      ],
      { items: [{ name: "a" }, { name: "b" }, { name: "c" }] }
    );
    expect(expandedNodeCount(surface)).toBe(1 + 3);
  });
});
