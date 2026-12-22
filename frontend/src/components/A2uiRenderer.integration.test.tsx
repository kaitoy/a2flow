import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { A2UI_CATALOG_ID, A2UI_PROTOCOL_VERSION } from "@/lib/a2uiCatalogId";
import basicCatalogJson from "../generated/basic_catalog.json";
import { A2uiRenderer } from "./A2uiRenderer";
import { tailwindCatalog } from "./a2uiCatalog";

// Unlike A2uiRenderer.test.tsx, nothing is mocked here: the payload goes through the
// real processor, catalog and prop binder, so a protocol mismatch between them shows.

const version = A2UI_PROTOCOL_VERSION;
const surfaceId = "ask";

/** Operations for a one-field form, with `fieldProps` added to its text field. */
function form(fieldProps: Record<string, unknown> = {}) {
  return [
    { version, createSurface: { surfaceId, catalogId: A2UI_CATALOG_ID } },
    {
      version,
      updateComponents: {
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
      },
    },
    { version, updateDataModel: { surfaceId, value: { name: "Al" } } },
  ];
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
