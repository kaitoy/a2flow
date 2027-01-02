import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import type { ToolBinding, WorkflowTask } from "@/lib/api";
import {
  BRANCH_SOURCE_HANDLE,
  BRANCH_TARGET_HANDLE,
  buildLayoutedWorkflowGraph,
  buildWorkflowGraph,
  layoutWorkflowGraph,
  SERVER_NODE_HEIGHT,
  SERVER_NODE_WIDTH,
  serverNodeId,
  TASK_DEP_SOURCE_HANDLE,
  TASK_DEP_TARGET_HANDLE,
  TASK_NODE_HEIGHT,
  TASK_NODE_WIDTH,
  TASK_SKIP_SOURCE_HANDLE,
  TASK_SKIP_TARGET_HANDLE,
  TASK_TOOLS_SOURCE_HANDLE,
  TOOL_NODE_HEIGHT,
  TOOL_NODE_WIDTH,
  toolNodeId,
  type WorkflowGraphNode,
} from "@/lib/workflow-graph";

/** Build a minimal WorkflowTask for graph tests. */
function task(id: string, dependsOnIds?: string[], toolBindings: ToolBinding[] = []): WorkflowTask {
  return {
    id,
    workflowExecutionId: "execution-1",
    title: `Task ${id}`,
    status: "pending",
    dependsOnIds,
    toolBindings,
    createdAt: "2026-01-01T00:00:00Z",
    updatedAt: "2026-01-01T00:00:00Z",
    createdBy: "",
    updatedBy: "",
  };
}

/** Shorthand for a `(server, tool)` binding. */
function binding(mcpServerId: string, toolName: string): ToolBinding {
  return { mcpServerId, toolName };
}

/** Rendered size of a laid-out node, keyed off its discriminant. */
function nodeSize(node: WorkflowGraphNode): { width: number; height: number } {
  switch (node.type) {
    case "workflowTask":
      return { width: TASK_NODE_WIDTH, height: TASK_NODE_HEIGHT };
    case "mcpServer":
      return { width: SERVER_NODE_WIDTH, height: SERVER_NODE_HEIGHT };
    default:
      return { width: TOOL_NODE_WIDTH, height: TOOL_NODE_HEIGHT };
  }
}

/** A task's bindings, from few enough servers and tools that they repeat. */
const bindings = fc.array(
  fc
    .tuple(fc.constantFrom("s1", "s2", "s3"), fc.constantFrom("read", "write", "post"))
    .map(([server, tool]) => binding(server, tool)),
  { maxLength: 6 }
);

/** The ids of up to eight tasks. */
const taskIds = fc.nat(8).map((count) => Array.from({ length: count }, (_, i) => `t${i}`));

/**
 * The tasks of a run in any order, without a cycle: each depends on some of those
 * before it in `taskIds`, and maybe on one that is not in the list.
 */
const acyclicTasks = taskIds
  .chain((ids) =>
    fc.tuple(
      ...ids.map((id, i) =>
        fc
          .tuple(
            fc.option(fc.subarray([...ids.slice(0, i), "missing"]), { nil: undefined }),
            bindings
          )
          .map(([deps, tools]) => task(id, deps, tools))
      )
    )
  )
  .chain((tasks) => fc.shuffledSubarray(tasks, { minLength: tasks.length }));

/** Like {@link acyclicTasks}, but a task may depend on any other, itself included. */
const anyTasks = taskIds.chain((ids) =>
  fc.tuple(
    ...ids.map((id) =>
      fc.tuple(fc.subarray(ids), bindings).map(([deps, tools]) => task(id, deps, tools))
    )
  )
);

/** The task nodes' ids, top to bottom. */
function column(nodes: WorkflowGraphNode[]): string[] {
  return nodes.filter((n) => n.type === "workflowTask").map((n) => n.id);
}

/** A task's bindings without the repeated ones. */
function distinctBindings({ toolBindings }: WorkflowTask): ToolBinding[] {
  const all = toolBindings ?? [];
  return all.filter(
    (b, i) =>
      all.findIndex((o) => o.mcpServerId === b.mcpServerId && o.toolName === b.toolName) === i
  );
}

describe("buildWorkflowGraph", () => {
  it("shows every task once and keeps ids unique, even when dependencies form a cycle", () =>
    fc.assert(
      fc.property(anyTasks, (tasks) => {
        const { nodes, edges } = buildWorkflowGraph(tasks);
        expect(column(nodes).sort()).toEqual(tasks.map((t) => t.id).sort());
        expect(new Set(nodes.map((n) => n.id)).size).toBe(nodes.length);
        expect(new Set(edges.map((e) => e.id)).size).toBe(edges.length);
      }),
      { examples: [[[task("a", ["b"]), task("b", ["a"])]]] }
    ));

  it("orders tasks so dependencies come first, tie-broken by input order", () =>
    fc.assert(
      fc.property(acyclicTasks, (tasks) => {
        const order = column(buildWorkflowGraph(tasks).nodes);
        const placed = new Set<string>();
        for (const id of order) {
          // The next task is the first of the list whose dependencies are all placed.
          const next = tasks.find(
            (t) =>
              !placed.has(t.id) &&
              (t.dependsOnIds ?? []).every((dep) => dep === "missing" || placed.has(dep))
          );
          expect(id).toBe(next?.id);
          placed.add(id);
        }
      }),
      // "late" can't be placed until "early" is, but then still jumps ahead of "sibling".
      { examples: [[[task("late", ["early"]), task("early"), task("sibling")]]] }
    ));

  it("draws one edge per dependency, through the side handles when it skips rows", () =>
    fc.assert(
      fc.property(acyclicTasks, (tasks) => {
        const { nodes, edges } = buildWorkflowGraph(tasks);
        const order = column(nodes);
        const expected = tasks.flatMap((t) =>
          (t.dependsOnIds ?? [])
            .filter((dep) => dep !== "missing")
            .map((dep) => {
              const adjacent = order.indexOf(t.id) - order.indexOf(dep) === 1;
              return expect.objectContaining({
                source: dep,
                target: t.id,
                sourceHandle: adjacent ? TASK_DEP_SOURCE_HANDLE : TASK_SKIP_SOURCE_HANDLE,
                targetHandle: adjacent ? TASK_DEP_TARGET_HANDLE : TASK_SKIP_TARGET_HANDLE,
              });
            })
        );
        const drawn = edges.filter((e) => order.includes(e.source) && order.includes(e.target));
        expect(drawn).toHaveLength(expected.length);
        for (const edge of expected) expect(drawn).toContainEqual(edge);
      })
    ));

  it("branches each task into its own servers, and each server into its tools", () =>
    fc.assert(
      fc.property(acyclicTasks, (tasks) => {
        const { nodes, edges } = buildWorkflowGraph(tasks);
        const serverIds: string[] = [];
        const toolIds: string[] = [];
        for (const t of tasks) {
          const bound = distinctBindings(t);
          for (const serverId of new Set(bound.map((b) => b.mcpServerId))) {
            const tools = bound.filter((b) => b.mcpServerId === serverId);
            const id = serverNodeId(t.id, serverId);
            serverIds.push(id);
            expect(nodes.find((n) => n.id === id)?.data).toMatchObject({
              serverId,
              toolCount: tools.length,
            });
            expect(edges).toContainEqual(
              expect.objectContaining({
                source: t.id,
                target: id,
                sourceHandle: TASK_TOOLS_SOURCE_HANDLE,
                targetHandle: BRANCH_TARGET_HANDLE,
              })
            );
            for (const { toolName } of tools) {
              toolIds.push(toolNodeId(t.id, serverId, toolName));
              expect(edges).toContainEqual(
                expect.objectContaining({
                  source: id,
                  target: toolNodeId(t.id, serverId, toolName),
                  sourceHandle: BRANCH_SOURCE_HANDLE,
                  targetHandle: BRANCH_TARGET_HANDLE,
                })
              );
            }
          }
        }
        const ids = (type: string) => nodes.filter((n) => n.type === type).map((n) => n.id);
        expect(ids("mcpServer").sort()).toEqual(serverIds.sort());
        expect(ids("mcpTool").sort()).toEqual(toolIds.sort());
      })
    ));

  it("labels a server by name and falls back to a truncated id", () => {
    const { nodes } = buildWorkflowGraph(
      [task("a", [], [binding("known-server-id", "read"), binding("0123456789ab", "write")])],
      new Map([["known-server-id", "GitHub"]])
    );

    const names = nodes.filter((n) => n.type === "mcpServer").map((n) => n.data.serverName);
    expect(names).toEqual(["GitHub", "01234567…"]);
  });
});

describe("layoutWorkflowGraph", () => {
  it("returns positioned copies without mutating its input", () =>
    fc.assert(
      fc.property(acyclicTasks, (tasks) => {
        const graph = buildWorkflowGraph(tasks);
        const before = structuredClone(graph);
        expect(layoutWorkflowGraph(graph).map((n) => n.id)).toEqual(graph.nodes.map((n) => n.id));
        expect(graph).toEqual(before);
      })
    ));

  it("stacks tasks in one straight column, with servers and then tools to their right", () =>
    // A hierarchical layout would spread independent tasks across a rank. This is
    // the whole point of the column, so pin it.
    fc.assert(
      fc.property(acyclicTasks, (tasks) => {
        const { nodes } = buildLayoutedWorkflowGraph(tasks);
        const positions = (type: string) =>
          nodes.filter((n) => n.type === type).map((n) => n.position);

        const rows = positions("workflowTask");
        for (const [i, { x, y }] of rows.entries()) {
          expect(x).toBe(rows[0].x);
          if (i > 0) expect(y).toBeGreaterThan(rows[i - 1].y);
        }
        for (const server of positions("mcpServer")) {
          expect(server.x).toBeGreaterThan(rows[0].x);
          for (const tool of positions("mcpTool")) expect(tool.x).toBeGreaterThan(server.x);
        }
      })
    ));

  it("stacks a server's tools in binding order", () =>
    fc.assert(
      fc.property(bindings, (tools) => {
        const only = task("a", [], tools);
        const { nodes } = buildLayoutedWorkflowGraph([only]);
        for (const serverId of new Set(tools.map((b) => b.mcpServerId))) {
          const ys = distinctBindings(only)
            .filter((b) => b.mcpServerId === serverId)
            .map((b) => nodes.find((n) => n.id === toolNodeId("a", serverId, b.toolName)))
            .map((node) => node?.position.y ?? Number.NaN);
          expect(ys).toEqual([...ys].sort((a, b) => a - b));
        }
      })
    ));

  it("never overlaps two nodes", () =>
    fc.assert(
      fc.property(acyclicTasks, (tasks) => {
        const { nodes } = buildLayoutedWorkflowGraph(tasks);
        for (const [i, a] of nodes.entries()) {
          for (const b of nodes.slice(i + 1)) {
            const sa = nodeSize(a);
            const sb = nodeSize(b);
            const overlaps =
              a.position.x < b.position.x + sb.width &&
              b.position.x < a.position.x + sa.width &&
              a.position.y < b.position.y + sb.height &&
              b.position.y < a.position.y + sa.height;
            if (overlaps) expect.fail(`${a.id} overlaps ${b.id}`);
          }
        }
      })
    ));
});
