import { describe, expect, it } from "vitest";
import { latestEditOf } from "./sessionFileTool";

/** A stored file of the given id, name and origin. */
const file = (id: string, name: string, origin = "user") => ({ id, name, origin, sizeBytes: 1 });

describe("latestEditOf", () => {
  it("returns the last participant upload of the same name after the file", () => {
    const files = [
      file("a", "report.md", "agent"),
      file("b", "report (2).md"),
      file("x", "report-notes.md"),
      file("c", "report (3).md"),
    ];
    expect(latestEditOf("a", "report.md", files)?.id).toBe("c");
  });

  it("stops at the agent's next file of the same name", () => {
    const files = [
      file("a", "report.md", "agent"),
      file("b", "report (2).md"),
      file("c", "report (3).md", "agent"),
      file("d", "report (4).md"),
    ];
    expect(latestEditOf("a", "report.md", files)?.id).toBe("b");
    expect(latestEditOf("c", "report (3).md", files)).toBeNull();
  });

  it("follows the edits of a numbered file under their own numbering", () => {
    const files = [file("c", "report (3).md", "agent"), file("e", "report (3) (2).md")];
    expect(latestEditOf("c", "report (3).md", files)?.id).toBe("e");
  });

  it("returns null when the file has no edit or is not listed", () => {
    expect(latestEditOf("a", "report.md", [file("a", "report.md", "agent")])).toBeNull();
    expect(latestEditOf("a", "report.md", [file("b", "report (2).md")])).toBeNull();
  });
});
