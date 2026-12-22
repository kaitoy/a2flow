import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import { SurfaceResolvedContext } from "./surfaceResolvedContext";
import { customTextField } from "./textField";

// See button.test.tsx for why `createComponentImplementation` is mocked to
// expose the render function directly instead of driving the full `@a2ui/web_core` binder.
vi.mock("@a2ui/react", () => ({
  createComponentImplementation: (
    _api: unknown,
    RenderComponent: (p: {
      props: {
        variant?: string;
        value?: string;
        setValue?: (v: string) => void;
        validationErrors?: string[];
        label?: string;
        placeholder?: string;
      };
    }) => unknown
  ) => ({ render: RenderComponent }),
}));

const Render = customTextField.render as unknown as (p: {
  props: {
    variant?: string;
    value?: string;
    setValue?: (v: string) => void;
    validationErrors?: string[];
    label?: string;
    placeholder?: string;
  };
}) => ReactNode;

describe("customTextField", () => {
  it("is editable when the surface is not resolved", () => {
    render(
      <SurfaceResolvedContext.Provider value={false}>
        <Render props={{ value: "hi", setValue: vi.fn(), label: "Name" }} />
      </SurfaceResolvedContext.Provider>
    );
    expect(screen.getByLabelText("Name")).not.toBeDisabled();
  });

  it("is disabled when the surface is resolved", () => {
    render(
      <SurfaceResolvedContext.Provider value={true}>
        <Render props={{ value: "hi", setValue: vi.fn(), label: "Name" }} />
      </SurfaceResolvedContext.Provider>
    );
    expect(screen.getByLabelText("Name")).toBeDisabled();
  });

  it("disables the multi-line Textarea variant too", () => {
    render(
      <SurfaceResolvedContext.Provider value={true}>
        <Render props={{ variant: "longText", value: "hi", setValue: vi.fn(), label: "Notes" }} />
      </SurfaceResolvedContext.Provider>
    );
    expect(screen.getByLabelText("Notes")).toBeDisabled();
  });

  it.each(["shortText", "longText"])(
    "shows the placeholder in the %s variant while empty",
    (variant) => {
      render(
        <SurfaceResolvedContext.Provider value={false}>
          <Render props={{ variant, value: "", setValue: vi.fn(), placeholder: "e.g. Alice" }} />
        </SurfaceResolvedContext.Provider>
      );
      expect(screen.getByPlaceholderText("e.g. Alice")).toBeInTheDocument();
    }
  );

  it("drops a label or value bound to an object instead of throwing", () => {
    // An agent can bind both to a data-model path that holds an object.
    const obj = { a: 1 } as never;
    render(
      <SurfaceResolvedContext.Provider value={false}>
        <Render props={{ value: obj, setValue: vi.fn(), label: obj }} />
      </SurfaceResolvedContext.Provider>
    );
    expect(screen.getByRole("textbox")).toHaveValue("");
    expect(screen.queryByText("[object Object]")).not.toBeInTheDocument();
  });
});
