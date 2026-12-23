import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DEVELOPER, REQUESTER } from "@/test/auth-state";
import { envelope } from "@/test/msw/envelope";
import { server } from "@/test/msw/server";
import { render, screen, waitFor, within } from "@/test/test-utils";
import DataSchemasPage from "./page";

const URL = "http://localhost:8000/api/v1/data-schemas";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

const SCHEMA = {
  id: "s1",
  tenantId: "t1",
  name: "EC2",
  description: null,
  fields: [
    { key: "name", label: "Host name", type: "string", required: true, options: [] },
    { key: "size", label: "Size", type: "choice", required: true, options: ["small", "large"] },
  ],
  createdBy: "u1",
  updatedBy: "u1",
  createdAt: "2026-12-23T00:00:00Z",
  updatedAt: "2026-12-23T00:00:00Z",
};

describe("DataSchemasPage", () => {
  beforeEach(() => server.use(http.get(URL, () => envelope([SCHEMA]))));

  it("lists each schema with its fields, and deletes one", async () => {
    const user = userEvent.setup();
    let deleted = false;
    server.use(
      http.delete(`${URL}/s1`, () => {
        deleted = true;
        return envelope(null);
      })
    );
    render(<DataSchemasPage />, { preloadedState: DEVELOPER });
    expect(await screen.findByRole("link", { name: "EC2" })).toHaveAttribute(
      "href",
      "/data-schemas/s1"
    );
    expect(screen.getByText("Host name, Size")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Delete" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: /Delete|Confirm/ })
    );
    await waitFor(() => expect(deleted).toBe(true));
  });

  it("offers no writing to a requester", async () => {
    render(<DataSchemasPage />, { preloadedState: REQUESTER });
    await screen.findByRole("link", { name: "EC2" });
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });
});
