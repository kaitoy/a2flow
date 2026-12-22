import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { buildSurfaceOperations } from "@/lib/a2uiAction";
import { A2UI_CATALOG_ID, A2UI_PROTOCOL_VERSION } from "@/lib/a2uiCatalogId";
import type { FormToolCaller } from "@/lib/formCalls";
import basicCatalogJson from "../generated/basic_catalog.json";
import { A2uiRenderer } from "./A2uiRenderer";
import { tailwindCatalog } from "./a2uiCatalog";

// Unlike A2uiRenderer.test.tsx, nothing is mocked here: the payload goes through the
// real processor, catalog and prop binder, so a protocol mismatch between them shows.

const surfaceId = "ask";

/** Operations for a one-field form, with `fieldProps` added to its text field. */
function form(fieldProps: Record<string, unknown> = {}) {
  return buildSurfaceOperations({
    surfaceId,
    components: [
      { id: "root", component: "Column", children: ["title", "name", "submit"] },
      { id: "title", component: "Text", text: "## Your details" },
      {
        id: "name",
        component: "TextField",
        label: "Name",
        value: { "@path": "/name" },
        ...fieldProps,
      },
      {
        id: "submit",
        component: "Button",
        child: "submit_label",
        action: { event: { name: "submit", context: { who: { "@path": "/name" } } } },
      },
      { id: "submit_label", component: "Text", text: "Send" },
    ],
    data: { name: "Al" },
  });
}

describe("A2uiRenderer with the real A2UI libraries", () => {
  it("agrees on one protocol version and catalog id everywhere", () => {
    expect(tailwindCatalog.protocolVersion).toBe(A2UI_PROTOCOL_VERSION);
    expect(basicCatalogJson.protocolVersion).toBe(A2UI_PROTOCOL_VERSION);
    expect(basicCatalogJson.catalogId).toBe(A2UI_CATALOG_ID);
  });

  it("shows bound values, captures input and submits the whole data model", async () => {
    const user = userEvent.setup();
    const onAction = vi.fn();
    const payload = form();
    render(<A2uiRenderer payload={payload} onAction={onAction} />);

    expect(await screen.findByRole("heading", { level: 2, name: "Your details" })).toBeVisible();
    const field = screen.getByLabelText("Name");
    expect(field).toHaveValue("Al");
    await user.type(field, "ice");
    await waitFor(() => expect(field).toHaveValue("Alice"));
    await user.click(await screen.findByRole("button", { name: "Send" }));

    await waitFor(() => expect(onAction).toHaveBeenCalledTimes(1));
    expect(onAction).toHaveBeenCalledWith(
      expect.objectContaining({
        name: "submit",
        surfaceId,
        sourceComponentId: "submit",
        context: { who: "Alice" },
      }),
      { name: "Alice" }
    );
  });

  it("shows the message of a failing check until the input passes it", async () => {
    const user = userEvent.setup();
    const payload = form({
      "@checks": [
        {
          condition: { "@call": "required", args: { value: { "@path": "/name" } } },
          message: "Name is required",
        },
      ],
    });
    render(<A2uiRenderer payload={payload} />);

    const field = await screen.findByLabelText("Name");
    expect(screen.queryByText("Name is required")).not.toBeInTheDocument();
    await user.clear(field);
    expect(await screen.findByText("Name is required")).toBeInTheDocument();
    await user.type(field, "Bo");
    await waitFor(() => expect(screen.queryByText("Name is required")).not.toBeInTheDocument());
  });
});

/** A `render_a2ui` form whose name is checked by a tool, for `button.click` to submit. */
const checkedForm = () =>
  form({
    "@checks": [
      {
        condition: {
          "@call": "checkWithTool",
          args: {
            serverId: "srv",
            toolName: "find",
            arguments: { name: { "@path": "/name" } },
            validWhen: "falsy",
          },
        },
        message: "Name is taken",
      },
    ],
  });

/** A form whose networks depend on the region typed above them. */
const optionsForm = (picker: object = {}) =>
  buildSurfaceOperations({
    surfaceId,
    components: [
      { id: "root", component: "Column", children: ["region", "vpc"] },
      { id: "region", component: "TextField", label: "Region", value: { "@path": "/region" } },
      {
        id: "vpc",
        component: "ChoicePicker",
        label: "VPC",
        displayStyle: "chips",
        value: { "@path": "/vpc" },
        options: [],
        optionsFrom: {
          "@call": "optionsFromTool",
          args: {
            serverId: "srv",
            toolName: "list",
            arguments: { region: { "@path": "/region" } },
          },
        },
        ...picker,
      },
    ],
    data: { region: "tokyo", vpc: ["t1"] },
  });

describe("a form that calls tools", () => {
  it("keeps the button disabled until the tool has judged the latest text", async () => {
    const user = userEvent.setup();
    const answers: Record<string, (valid: boolean) => void> = {};
    const onToolCall = vi.fn<FormToolCaller>(
      (call) =>
        new Promise((resolve) => {
          const name = String(call.arguments?.name);
          answers[name] = (valid) => resolve({ available: true, valid });
        })
    );
    const payload = checkedForm();
    render(<A2uiRenderer payload={payload} onAction={vi.fn()} onToolCall={onToolCall} />);
    const button = await screen.findByRole("button", { name: "Send" });
    await waitFor(() => expect(button).toBeDisabled());
    expect(screen.getByRole("status")).toHaveTextContent("Checking...");

    await user.type(screen.getByLabelText("Name"), "ice");
    await waitFor(() => expect(answers.Alice).toBeDefined());
    // One call for the initial value and one for the finished word, none per keystroke.
    expect(onToolCall).toHaveBeenCalledTimes(2);
    expect(onToolCall).toHaveBeenLastCalledWith({
      function: "checkWithTool",
      serverId: "srv",
      toolName: "find",
      arguments: { name: "Alice" },
      validWhen: "falsy",
    });

    answers.Alice(false);
    expect(await screen.findByText("Name is taken")).toBeInTheDocument();
    expect(button).toBeDisabled();
    // The answer about the earlier text comes last and says nothing about this one.
    answers.Al(true);
    await waitFor(() => expect(button).toBeEnabled());
    expect(screen.getByText("Name is taken")).toBeInTheDocument();
  });

  it("lets the user submit a value the tool could not check", async () => {
    const user = userEvent.setup();
    const onAction = vi.fn();
    const payload = checkedForm();
    const onToolCall = vi.fn<FormToolCaller>().mockRejectedValue(new Error("down"));
    vi.spyOn(console, "error").mockImplementation(() => {});
    render(<A2uiRenderer payload={payload} onAction={onAction} onToolCall={onToolCall} />);

    expect(await screen.findByText(/could not be checked/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(onAction).toHaveBeenCalledTimes(1));
  });

  it("does not call a tool about an empty value", async () => {
    const user = userEvent.setup();
    const onToolCall = vi.fn<FormToolCaller>().mockResolvedValue({ available: true, valid: true });
    const payload = checkedForm();
    render(<A2uiRenderer payload={payload} onAction={vi.fn()} onToolCall={onToolCall} />);
    await waitFor(() => expect(onToolCall).toHaveBeenCalledTimes(1));

    await user.clear(screen.getByLabelText("Name"));
    await user.tab();
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeEnabled());
    expect(onToolCall).toHaveBeenCalledTimes(1);
  });

  it("calls nothing from a form that is not the viewer's, until it is", async () => {
    const onToolCall = vi.fn<FormToolCaller>().mockResolvedValue({ available: true, valid: true });
    const payload = checkedForm();
    const { rerender } = render(<A2uiRenderer payload={payload} resolved />);
    await screen.findByLabelText("Name");
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(onToolCall).not.toHaveBeenCalled();

    rerender(<A2uiRenderer payload={payload} onAction={vi.fn()} onToolCall={onToolCall} />);
    await waitFor(() => expect(onToolCall).toHaveBeenCalledTimes(1));
  });

  it("lists new options when the value they depend on changes, dropping a stale choice", async () => {
    const user = userEvent.setup();
    const onToolCall = vi.fn<FormToolCaller>(async (call) => {
      const id = call.arguments?.region === "tokyo" ? "t1" : "o1";
      return { available: true, options: [{ value: id, label: `VPC ${id}` }] };
    });
    const payload = optionsForm();
    render(<A2uiRenderer payload={payload} onAction={vi.fn()} onToolCall={onToolCall} />);
    expect(await screen.findByRole("button", { name: "VPC t1" })).toHaveClass("bg-accent");

    await user.clear(screen.getByLabelText("Region"));
    await user.type(screen.getByLabelText("Region"), "osaka");
    const option = await screen.findByRole("button", { name: "VPC o1" });
    expect(screen.queryByRole("button", { name: "VPC t1" })).not.toBeInTheDocument();
    expect(option).not.toHaveClass("bg-accent");
    await user.click(option);
    await waitFor(() => expect(option).toHaveClass("bg-accent"));
  });

  it("takes the value as text when the options cannot be loaded", async () => {
    const payload = optionsForm({
      variant: "mutuallyExclusive",
      options: [{ value: "none", label: "No VPC" }],
    });
    const onToolCall = vi.fn<FormToolCaller>().mockResolvedValue({ available: false });
    render(<A2uiRenderer payload={payload} onAction={vi.fn()} onToolCall={onToolCall} />);

    expect(await screen.findByText(/options could not be loaded/)).toBeInTheDocument();
    const field = screen.getByRole("textbox", { name: "VPC" });
    expect(field).toHaveValue("t1");
    await userEvent.type(field, "0");
    await userEvent.tab();
    await waitFor(() => expect(field).toHaveValue("t10"));

    // The options the form itself lists stay available.
    await userEvent.click(screen.getByRole("button", { name: "No VPC" }));
    await waitFor(() => expect(field).toHaveValue("none"));
  });

  it("keeps and adds several values when the options cannot be loaded", async () => {
    const payload = optionsForm();
    const onToolCall = vi.fn<FormToolCaller>().mockResolvedValue({ available: false });
    render(<A2uiRenderer payload={payload} onAction={vi.fn()} onToolCall={onToolCall} />);

    const field = await screen.findByRole("textbox", { name: "VPC" });
    expect(screen.getByRole("button", { name: "t1" })).toHaveClass("bg-accent");
    await userEvent.type(field, "t2{Enter}");
    expect(await screen.findByRole("button", { name: "t2" })).toHaveClass("bg-accent");
    await userEvent.type(field, "t3");
    await userEvent.tab();
    expect(await screen.findByRole("button", { name: "t3" })).toHaveClass("bg-accent");
    expect(screen.getByRole("button", { name: "t1" })).toHaveClass("bg-accent");
    expect(field).toHaveValue("");

    await userEvent.click(screen.getByRole("button", { name: "t2" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "t2" })).toBeNull());
  });

  it("shows what was chosen in an answered form without calling the tool", async () => {
    const payload = optionsForm();
    render(<A2uiRenderer payload={payload} resolved />);
    expect(await screen.findByRole("button", { name: "t1" })).toBeDisabled();
  });
});
