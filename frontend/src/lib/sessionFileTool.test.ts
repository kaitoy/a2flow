import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import { latestEditOf } from "./sessionFileTool";

/** A stored file of the given id, name and origin. */
const file = (id: string, name: string, origin = "user") => ({ id, name, origin, sizeBytes: 1 });

describe("latestEditOf", () => {
  it("returns the last participant upload of the name before the agent's next file of it", () =>
    fc.assert(
      fc.property(
        fc.string({ minLength: 1 }),
        fc.constantFrom("", ".md", ".tar.gz"),
        fc.array(fc.constantFrom("user", "agent", "other name")),
        (stem, suffix, later) => {
          const name = `${stem}${suffix}`;
          const dot = name.lastIndexOf(".");
          const [base, ext] = dot > 0 ? [name.slice(0, dot), name.slice(dot)] : [name, ""];
          // The server numbers a name that is already taken.
          const files = [
            file("first", name, "agent"),
            ...later.map((origin, i) =>
              origin === "other name"
                ? file(`f${i}`, `${base}-notes${ext}`)
                : file(`f${i}`, `${base} (${i + 2})${ext}`, origin)
            ),
          ];

          const nextDraft = later.indexOf("agent");
          const edits = nextDraft < 0 ? later : later.slice(0, nextDraft);
          const last = edits.lastIndexOf("user");
          expect(latestEditOf("first", name, files)?.id).toBe(last < 0 ? undefined : `f${last}`);
        }
      )
    ));

  it("follows the edits of a numbered file under their own numbering", () => {
    const files = [file("c", "report (3).md", "agent"), file("e", "report (3) (2).md")];
    expect(latestEditOf("c", "report (3).md", files)?.id).toBe("e");
  });

  it("returns null when the file is not listed", () => {
    expect(latestEditOf("a", "report.md", [file("b", "report (2).md")])).toBeNull();
  });
});
