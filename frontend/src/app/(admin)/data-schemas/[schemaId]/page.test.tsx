import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DEVELOPER, REVIEWER } from "@/test/auth-state";
import { envelope } from "@/test/msw/envelope";
import { server } from "@/test/msw/server";
import { render, screen, waitFor } from "@/test/test-utils";
import DataSchemaDetailPage from "./page";

const URL = "http://localhost:8000/api/v1/data-schemas/s1";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  useParams: () => ({ schemaId: "s1" }),
}));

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

describe("DataSchemaDetailPage", () => {
  beforeEach(() => server.use(http.get(URL, () => envelope(SCHEMA))));

  it("saves a removed field", async () => {
    const user = userEvent.setup();
    let body: { fields?: { key: string }[] } | undefined;
    server.use(
      http.patch(URL, async ({ request }) => {
        body = (await request.json()) as typeof body;
        return envelope(SCHEMA);
      })
    );
    render(<DataSchemaDetailPage />, { preloadedState: DEVELOPER });
    await user.click(await screen.findByRole("button", { name: "Remove field 1" }));
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(body?.fields?.map((f) => f.key)).toEqual(["size"]));
  });

  it("is read-only without a writing role", async () => {
    render(<DataSchemaDetailPage />, { preloadedState: REVIEWER });
    expect(await screen.findByTestId("data-schema-name")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });
});
