import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { A2uiRenderer } from "./A2uiRenderer";

// The real dependency chain (catalog + markdown + surface binder) is mocked at
// the `A2uiRenderer` boundary, per frontend-patterns.md. `processMessages` is
// driven by `processImpl`, so each test decides whether the payload processes
// cleanly or throws the way `MessageProcessor` does on invalid A2UI.
const { processImpl } = vi.hoisted(() => ({
  processImpl: vi.fn<(payload: unknown, emit: (surface: unknown) => void) => void>(),
}));

vi.mock("@a2ui/web_core", () => ({
  MessageProcessor: class {
    private emit: (surface: unknown) => void = () => {};
    onSurfaceCreated(cb: (surface: unknown) => void) {
      this.emit = cb;
      return { unsubscribe: () => {} };
    }
    processMessages(payload: unknown) {
      processImpl(payload, this.emit);
    }
  },
}));

vi.mock("@a2ui/react", () => ({
  // A surface with id "bad" throws while rendering, the way a TextField label
  // bound to an object in the data model does.
  A2uiSurface: ({ surface }: { surface: { id: string } }) => {
    if (surface.id === "bad") throw new Error("Objects are not valid as a React child");
    return <div data-testid="a2ui-surface" data-surface-id={surface.id} />;
  },
  MarkdownContext: { Provider: ({ children }: { children: React.ReactNode }) => children },
}));

vi.mock("@a2ui/markdown-it", () => ({ renderMarkdown: (s: string) => s }));
vi.mock("./a2uiCatalog", () => ({ tailwindCatalog: { id: "test-catalog" } }));
// The mocked surfaces carry no component model, so the count is driven per test;
// nodeBudget.test.ts covers counting against the real library.
const { nodeCount } = vi.hoisted(() => ({
  nodeCount: vi.fn<(surface: { id: string }) => number>(),
}));
vi.mock("./a2ui/nodeBudget", () => ({ expandedNodeCount: nodeCount, MAX_SURFACE_NODES: 100 }));

/** A surface the mocked processor hands to `onSurfaceCreated`. */
const makeSurface = (id: string) => ({
  id,
  onAction: { subscribe: () => ({ unsubscribe: () => {} }) },
  dataModel: { get: () => ({}) },
});

describe("A2uiRenderer", () => {
  beforeEach(() => {
    processImpl.mockReset();
    nodeCount.mockReset();
    nodeCount.mockReturnValue(1);
  });

  it("shows a banner in place of a surface past the node budget, keeping its siblings", () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    nodeCount.mockImplementation((surface) => (surface.id === "huge" ? 101 : 100));
    processImpl.mockImplementation((_payload, emit) => {
      emit(makeSurface("huge"));
      emit(makeSurface("ok"));
    });
    render(<A2uiRenderer payload={[{ version: "1.0" }]} />);
    expect(screen.getByTestId("a2ui-surface")).toHaveAttribute("data-surface-id", "ok");
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This interactive surface was too large to display"
    );
    expect(consoleError).toHaveBeenCalledWith("A2UI surface exceeds the node budget", {
      surfaceId: "huge",
      nodes: 101,
    });
    consoleError.mockRestore();
  });

  it("renders a surface for a payload that processes cleanly", () => {
    processImpl.mockImplementation((_payload, emit) => {
      emit(makeSurface("s1"));
    });
    render(<A2uiRenderer payload={[{ version: "1.0" }]} />);
    expect(screen.getByTestId("a2ui-surface")).toHaveAttribute("data-surface-id", "s1");
  });

  it("renders nothing for a nullish payload", () => {
    render(<A2uiRenderer payload={null} />);
    expect(screen.queryByTestId("a2ui-surface")).not.toBeInTheDocument();
    expect(processImpl).not.toHaveBeenCalled();
  });

  it("shows a banner when the payload is invalid A2UI, instead of throwing", () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    // What MessageProcessor does with an agent-authored payload whose component
    // has no type: the surface is created, then the components op throws. The
    // half-built surface must not survive, and the throw must not escape into
    // the surrounding message list.
    processImpl.mockImplementation((_payload, emit) => {
      emit(makeSurface("s1"));
      throw new Error("Cannot create component root without a type.");
    });
    expect(() => render(<A2uiRenderer payload={[{ version: "1.0" }]} />)).not.toThrow();
    expect(screen.queryByTestId("a2ui-surface")).not.toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This interactive surface could not be displayed"
    );
    consoleError.mockRestore();
  });

  it("shows no banner for an invalid payload the agent has since replaced", () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    processImpl.mockImplementation(() => {
      throw new Error("Cannot create component root without a type.");
    });
    render(<A2uiRenderer payload={[{ version: "1.0" }]} superseded />);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    consoleError.mockRestore();
  });

  it("drops only the surface that throws while rendering, keeping its siblings", () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    processImpl.mockImplementation((_payload, emit) => {
      emit(makeSurface("bad"));
      emit(makeSurface("good"));
    });
    expect(() => render(<A2uiRenderer payload={[{ version: "1.0" }]} />)).not.toThrow();
    expect(screen.getByTestId("a2ui-surface")).toHaveAttribute("data-surface-id", "good");
    consoleError.mockRestore();
  });
});
