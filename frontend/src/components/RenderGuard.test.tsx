import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { RenderGuard } from "./RenderGuard";

function Boom(): never {
  throw new Error("boom");
}

describe("RenderGuard", () => {
  it("renders its children when they render cleanly", () => {
    render(
      <RenderGuard label="test">
        <p>fine</p>
      </RenderGuard>
    );
    expect(screen.getByText("fine")).toBeInTheDocument();
  });

  it("renders nothing and logs under its label when a child throws", () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    const { container } = render(
      <div>
        <RenderGuard label="failed to render thing">
          <Boom />
        </RenderGuard>
        <p>sibling</p>
      </div>
    );
    expect(screen.getByText("sibling")).toBeInTheDocument();
    expect(container.querySelector("div")?.childElementCount).toBe(1);
    expect(consoleError).toHaveBeenCalledWith(
      "failed to render thing",
      expect.objectContaining({ err: expect.any(Error) })
    );
    consoleError.mockRestore();
  });
});
