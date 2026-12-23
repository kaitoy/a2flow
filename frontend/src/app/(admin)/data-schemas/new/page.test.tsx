import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { describe, expect, it, vi } from "vitest";
import { DEVELOPER, REQUESTER } from "@/test/auth-state";
import { envelope } from "@/test/msw/envelope";
import { server } from "@/test/msw/server";
import { render, screen, waitFor, within } from "@/test/test-utils";
import NewDataSchemaPage from "./page";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

describe("NewDataSchemaPage", () => {
  it("submits the fields, with a choice's options read line by line", async () => {
    const user = userEvent.setup();
    let body: unknown;
    server.use(
      http.post("http://localhost:8000/api/v1/data-schemas", async ({ request }) => {
        body = await request.json();
        return envelope({ id: "s1" }, 201);
      })
    );
    render(<NewDataSchemaPage />, { preloadedState: DEVELOPER });

    await user.type(screen.getByTestId("data-schema-name"), "EC2");
    const first = within(screen.getByRole("group", { name: "Field 1" }));
    await user.type(first.getByLabelText(/Label/), "Size");
    await user.type(first.getByLabelText(/Key/), "size");
    await user.click(screen.getByTestId("data-schema-type-0"));
    await user.click(await screen.findByRole("option", { name: "Choice" }));
    await user.type(await first.findByLabelText(/Options/), "small{Enter}{Enter}large");
    await user.click(first.getByLabelText("Required"));
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(body).toEqual({
        name: "EC2",
        description: null,
        fields: [
          {
            key: "size",
            label: "Size",
            type: "choice",
            filledBy: "form",
            required: false,
            options: ["small", "large"],
          },
        ],
      })
    );
  });

  it("takes no type for a submission time, and drops it when a person enters the field", async () => {
    const user = userEvent.setup();
    const bodies: { fields: { type: string; filledBy: string }[] }[] = [];
    server.use(
      http.post("http://localhost:8000/api/v1/data-schemas", async ({ request }) => {
        bodies.push((await request.json()) as (typeof bodies)[number]);
        return envelope({ id: "s1" }, 201);
      })
    );
    render(<NewDataSchemaPage />, { preloadedState: DEVELOPER });
    await user.type(screen.getByTestId("data-schema-name"), "EC2");
    await user.type(screen.getByTestId("data-schema-label-0"), "Requested at");
    await user.type(screen.getByTestId("data-schema-key-0"), "requested_at");
    const choose = async (name: string) => {
      await user.click(screen.getByTestId("data-schema-filled-by-0"));
      await user.click(await screen.findByRole("option", { name }));
      await user.click(screen.getByRole("button", { name: "Save" }));
    };

    await choose("Time of submission");
    expect(screen.queryByTestId("data-schema-type-0")).not.toBeInTheDocument();
    await waitFor(() => expect(bodies).toHaveLength(1));
    await choose("A person, in a form");
    await waitFor(() => expect(bodies).toHaveLength(2));
    expect(bodies.map((b) => [b.fields[0].filledBy, b.fields[0].type])).toEqual([
      ["submission_time", "datetime"],
      ["form", "string"],
    ]);
  });

  it("names what is wrong with a field instead of submitting", async () => {
    const user = userEvent.setup();
    render(<NewDataSchemaPage />, { preloadedState: DEVELOPER });
    await user.type(screen.getByTestId("data-schema-name"), "EC2");
    await user.click(screen.getByRole("button", { name: "+ Add field" }));
    for (const name of ["Field 1", "Field 2"]) {
      const field = within(screen.getByRole("group", { name }));
      await user.type(field.getByLabelText(/Key/), "same");
    }
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("Another field has this key.")).toBeInTheDocument();
    expect(screen.getAllByText("Enter a label.")).toHaveLength(2);
  });

  it("is refused to a viewer who may not write", () => {
    render(<NewDataSchemaPage />, { preloadedState: REQUESTER });
    expect(screen.queryByTestId("data-schema-name")).not.toBeInTheDocument();
  });
});
