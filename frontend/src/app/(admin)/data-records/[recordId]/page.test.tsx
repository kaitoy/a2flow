import { http } from "msw";
import { describe, expect, it, vi } from "vitest";
import { envelope } from "@/test/msw/envelope";
import { server } from "@/test/msw/server";
import { render, screen } from "@/test/test-utils";
import DataRecordDetailPage from "./page";

const BASE = "http://localhost:8000/api/v1";

vi.mock("next/navigation", () => ({ useParams: () => ({ recordId: "r1" }) }));

const SCHEMA = {
  id: "s1",
  tenantId: "t1",
  name: "EC2",
  description: null,
  fields: [
    { key: "name", label: "Host name", type: "string", required: true, options: [] },
    {
      key: "size",
      label: "Size",
      type: "choice",
      required: true,
      options: ["small", "large"],
      filledBy: "tool",
    },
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
  data: { name: "web-1", size: "small" },
  sources: {
    size: { userId: "u1", taskId: "task-1", at: "2026-12-23T00:00:00Z", toolName: "run_instances" },
    name: { userId: "u1", taskId: "task-1", at: "2026-12-23T00:00:00Z" },
  },
  createdBy: "u1",
  updatedBy: "u1",
  createdAt: "2026-12-23T00:00:00Z",
  updatedAt: "2026-12-23T00:00:00Z",
};

describe("DataRecordDetailPage", () => {
  it("says who entered each value", async () => {
    server.use(
      http.get(`${BASE}/data-records/r1`, () => envelope(RECORD)),
      http.get(`${BASE}/data-schemas/s1`, () => envelope(SCHEMA)),
      http.get(`${BASE}/workflow-executions/exec-1/workflow-tasks`, () =>
        envelope([
          {
            id: "task-1",
            workflowExecutionId: "exec-1",
            title: "Request an instance",
            createdBy: "u1",
            updatedBy: "u1",
            createdAt: "2026-12-23T00:00:00Z",
            updatedAt: "2026-12-23T00:00:00Z",
          },
        ])
      ),
      http.post(`${BASE}/users/resolve-names`, () =>
        envelope([{ id: "u1", displayName: "Ada Lovelace" }])
      )
    );
    render(<DataRecordDetailPage />);
    const value = (await screen.findByText("web-1")).closest("dd");
    await vi.waitFor(() => expect(value).toHaveTextContent("Ada Lovelace"));
    await vi.waitFor(() => expect(value).toHaveTextContent("in Request an instance"));
    const size = screen.getByText("Size").nextElementSibling;
    expect(size).toHaveTextContent(/^smallrun_instances, /);
    expect(size).not.toHaveTextContent("Ada Lovelace");
  });
});
