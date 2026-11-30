import type { ReactComponentImplementation } from "@a2ui/react/v0_9";
import { MessageProcessor, type SurfaceModel } from "@a2ui/web_core/v0_9";
import { describe, expect, it } from "vitest";
import { tailwindCatalog } from "../a2uiCatalog";
import { expandedNodeCount, MAX_SURFACE_NODES } from "./nodeBudget";

/** Run `components` (and optional `data`) through the real processor and return the surface. */
function surfaceOf(
  components: Record<string, unknown>[],
  data?: unknown
): SurfaceModel<ReactComponentImplementation> {
  const processor = new MessageProcessor<ReactComponentImplementation>([tailwindCatalog]);
  let surface: SurfaceModel<ReactComponentImplementation> | undefined;
  processor.onSurfaceCreated((s) => {
    surface = s;
  });
  const ops: Record<string, unknown>[] = [
    { version: "v0.9", createSurface: { surfaceId: "s1", catalogId: tailwindCatalog.id } },
    { version: "v0.9", updateComponents: { surfaceId: "s1", components } },
  ];
  if (data !== undefined)
    ops.push({ version: "v0.9", updateDataModel: { surfaceId: "s1", value: data } });
  processor.processMessages(ops as Parameters<typeof processor.processMessages>[0]);
  if (!surface) throw new Error("no surface created");
  return surface;
}

describe("expandedNodeCount", () => {
  it("counts each component once in an ordinary surface", () => {
    const surface = surfaceOf([
      { id: "root", component: "Column", children: ["a", "b"] },
      { id: "a", component: "Text", text: "a" },
      { id: "b", component: "Text", text: "b" },
    ]);
    expect(expandedNodeCount(surface)).toBe(3);
  });

  it("counts shared children once per reference, without expanding them itself", () => {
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
        { id: "row", component: "Text", text: { path: "name" } },
      ],
      { items: [{ name: "a" }, { name: "b" }, { name: "c" }] }
    );
    expect(expandedNodeCount(surface)).toBe(1 + 3);
  });
});
