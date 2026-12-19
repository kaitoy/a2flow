import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { render, screen, waitFor } from "@/test/test-utils";
import { SessionFileCard } from "./SessionFileCard";

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  getSessionFileText: vi.fn(),
  listSessionFiles: vi.fn(),
  uploadSessionFile: vi.fn(),
}));

const FILE = {
  fileId: "file-1",
  workflowExecutionId: "exec-1",
  name: "error-summary.csv",
  sizeBytes: 2048,
};

const DOC = { ...FILE, name: "loan-form.md" };

beforeEach(() => {
  vi.mocked(api.getSessionFileText).mockReset().mockResolvedValue("# PC loan\n");
  vi.mocked(api.uploadSessionFile).mockReset();
  vi.mocked(api.listSessionFiles).mockReset().mockResolvedValue([]);
});

describe("SessionFileCard", () => {
  it("names the file and its size", () => {
    render(<SessionFileCard content={FILE} />);
    expect(screen.getByText("error-summary.csv")).toBeInTheDocument();
    expect(screen.getByText("2.0 KB")).toBeInTheDocument();
  });

  it("links to the file's download endpoint", () => {
    render(<SessionFileCard content={FILE} />);
    const link = screen.getByRole("link", { name: "Download error-summary.csv" });
    expect(link).toHaveAttribute(
      "href",
      "http://localhost:8000/api/v1/workflow-executions/exec-1/files/file-1/content"
    );
    expect(link).toHaveAttribute("download", "error-summary.csv");
  });

  it("builds the link from the card's own content, not from the surrounding chat", () => {
    // The run id travels in the tool result, which is what lets a reloaded
    // session rebuild a working link from the transcript alone.
    render(<SessionFileCard content={{ ...FILE, workflowExecutionId: "other-run" }} />);
    expect(screen.getByRole("link", { name: /Download/ })).toHaveAttribute(
      "href",
      expect.stringContaining("/workflow-executions/other-run/")
    );
  });

  it("offers neither view nor edit for a file that is not Markdown", () => {
    render(<SessionFileCard content={FILE} canEdit />);
    expect(screen.queryByRole("button", { name: /^View / })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Edit / })).not.toBeInTheDocument();
  });

  it("shows a Markdown file in place", async () => {
    render(<SessionFileCard content={DOC} />);
    await userEvent.click(screen.getByRole("button", { name: "View loan-form.md" }));
    expect(await screen.findByRole("heading", { name: "PC loan" })).toBeInTheDocument();
    expect(api.getSessionFileText).toHaveBeenCalledWith("exec-1", "file-1");
  });

  it("offers edit only when the viewer may", () => {
    render(<SessionFileCard content={DOC} />);
    expect(screen.queryByRole("button", { name: "Edit loan-form.md" })).not.toBeInTheDocument();
  });

  it("saves an edit as a new file and then points at it", async () => {
    vi.mocked(api.uploadSessionFile).mockResolvedValue({
      id: "file-2",
      name: "loan-form (2).md",
      sizeBytes: 20,
    } as never);
    render(<SessionFileCard content={DOC} canEdit />);

    await userEvent.click(screen.getByRole("button", { name: "Edit loan-form.md" }));
    const editor = await screen.findByRole("textbox", { name: "Edit loan-form.md" });
    expect(editor).toHaveValue("# PC loan\n");
    await userEvent.type(editor, "Two weeks");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.uploadSessionFile).toHaveBeenCalledTimes(1));
    const [run, file] = vi.mocked(api.uploadSessionFile).mock.calls[0];
    expect(run).toBe("exec-1");
    // Uploaded under the original name: the server picks the numbered variant.
    expect(file.name).toBe("loan-form.md");
    expect(await file.text()).toBe("# PC loan\nTwo weeks");
    expect(await screen.findByText("Saved as loan-form (2).md")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Download/ })).toHaveAttribute(
      "href",
      expect.stringContaining("/files/file-2/content")
    );
  });

  it("comes back to the latest saved edit after a reload", async () => {
    // The chat only replays the agent's file; the edit is found among the
    // session's files.
    vi.mocked(api.listSessionFiles).mockResolvedValue([
      { id: "file-1", name: "loan-form.md", sizeBytes: 10, origin: "agent" },
      { id: "file-2", name: "loan-form (2).md", sizeBytes: 20, origin: "user" },
      { id: "file-3", name: "loan-form (3).md", sizeBytes: 30, origin: "user" },
      { id: "file-4", name: "loan-form (4).md", sizeBytes: 40, origin: "agent" },
      { id: "file-5", name: "loan-form (5).md", sizeBytes: 50, origin: "user" },
    ] as never);
    render(<SessionFileCard content={DOC} canEdit />);

    // file-4 is the agent's next draft, with a card of its own: the edits of
    // file-1 stop before it.
    expect(await screen.findByText("Saved as loan-form (3).md")).toBeInTheDocument();
    expect(api.listSessionFiles).toHaveBeenCalledWith(
      "exec-1",
      { filters: [{ field: "name", op: "like", value: "loan-form" }], limit: 1000 },
      { silent: true }
    );
    await userEvent.click(screen.getByRole("button", { name: "Edit loan-form (3).md" }));
    await waitFor(() => expect(api.getSessionFileText).toHaveBeenCalledWith("exec-1", "file-3"));
  });

  it("stays on the given file when pinned", async () => {
    render(<SessionFileCard content={DOC} pinned />);
    expect(screen.getByText("loan-form.md")).toBeInTheDocument();
    expect(api.listSessionFiles).not.toHaveBeenCalled();
  });

  it("keeps the editor open and says so when the save fails", async () => {
    vi.mocked(api.uploadSessionFile).mockRejectedValue(new Error("nope"));
    render(<SessionFileCard content={DOC} canEdit />);

    await userEvent.click(screen.getByRole("button", { name: "Edit loan-form.md" }));
    await screen.findByRole("textbox", { name: "Edit loan-form.md" });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(
      await screen.findByText("Failed to save the file. Please try again.")
    ).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Edit loan-form.md" })).toBeInTheDocument();
  });
});
