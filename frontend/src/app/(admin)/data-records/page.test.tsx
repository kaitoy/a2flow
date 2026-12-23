import { http } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { REQUESTER } from "@/test/auth-state";
import { envelope } from "@/test/msw/envelope";
import { server } from "@/test/msw/server";
import { render, screen } from "@/test/test-utils";
import DataRecordsPage from "./page";

const BASE = "http://localhost:8000/api/v1";

let search = "";
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(search),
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

const RECORD = {
  id: "r1",
  tenantId: "t1",
  dataSchemaId: "s1",
  workflowExecutionId: "exec-1",
  data: { name: "web-1" },
  sources: { name: { userId: "u1", taskId: "task-1", at: "2026-12-23T00:00:00Z" } },
  createdBy: "u1",
  updatedBy: "u1",
  createdAt: "2026-12-23T00:00:00Z",
  updatedAt: "2026-12-23T00:00:00Z",
};

describe("DataRecordsPage", () => {
  beforeEach(() => {
    search = "";
  });

  it("shows a column per field, with a dash for what nobody entered yet", async () => {
    let requested: string | null = null;
    search = "schema=s1";
    server.use(
      http.get(`${BASE}/data-schemas`, () => envelope([{ ...SCHEMA, id: "s0" }, SCHEMA])),
      http.get(`${BASE}/data-records`, ({ request }) => {
        requested = new URL(request.url).searchParams.get("schema");
        return envelope([RECORD]);
      })
    );
    render(<DataRecordsPage />, { preloadedState: REQUESTER });

    const row = (await screen.findByText("web-1")).closest("tr");
    expect(row).toHaveTextContent("—");
    expect(requested).toBe("s1");
    for (const name of [/Host name/, /Size/]) {
      expect(screen.getByRole("columnheader", { name })).toBeInTheDocument();
    }
    expect(screen.getByRole("link", { name: "View record" })).toHaveAttribute(
      "href",
      "/data-records/r1"
    );
  });

  it("says so when no schema is registered", async () => {
    render(<DataRecordsPage />, { preloadedState: REQUESTER });
    expect(await screen.findByText("No data schemas registered yet.")).toBeInTheDocument();
  });
});
