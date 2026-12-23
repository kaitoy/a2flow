import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { envelope } from "@/test/msw/envelope";
import { server } from "@/test/msw/server";
import { render, screen } from "@/test/test-utils";
import { DataCollectionField } from "./data-collection-field";

const audit = {
  tenantId: "t1",
  createdBy: "u1",
  updatedBy: "u1",
  createdAt: "2026-12-23T00:00:00Z",
  updatedAt: "2026-12-23T00:00:00Z",
};
const field = (key: string, label: string) => ({ key, label, type: "string" });

describe("DataCollectionField", () => {
  beforeEach(() =>
    server.use(
      http.get("http://localhost:8000/api/v1/data-schemas", () =>
        envelope([
          {
            ...audit,
            id: "s1",
            name: "EC2",
            fields: [field("name", "Name"), field("size", "Size")],
          },
          { ...audit, id: "s2", name: "S3", fields: [field("bucket", "Bucket")] },
        ])
      )
    )
  );

  it("picks fields of the chosen schema", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <DataCollectionField value={{ schemaId: "s1", fieldKeys: ["name"] }} onChange={onChange} />
    );
    await user.click(await screen.findByRole("checkbox", { name: "Size" }));
    expect(onChange).toHaveBeenCalledWith({ schemaId: "s1", fieldKeys: ["name", "size"] });
  });

  it("starts over with every field of another schema", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <DataCollectionField value={{ schemaId: "s1", fieldKeys: ["name"] }} onChange={onChange} />
    );
    await screen.findByRole("checkbox", { name: "Size" });
    await user.click(screen.getByTestId("task-template-data-schema"));
    await user.click(await screen.findByRole("option", { name: "S3" }));
    expect(onChange).toHaveBeenCalledWith({ schemaId: "s2", fieldKeys: [] });
  });
});
