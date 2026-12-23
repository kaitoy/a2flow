import { describe, expect, it } from "vitest";
import { defaultTranslator } from "@/i18n/translate";
import { formatDataValue } from "./data-value";

describe("formatDataValue", () => {
  it("tells an empty value from a false or zero one", () => {
    const shown = [undefined, null, false, true, 0, "web"].map((v) =>
      formatDataValue(v, defaultTranslator)
    );
    expect(shown).toEqual(["—", "—", "No", "Yes", "0", "web"]);
  });

  it("shows a datetime as a local timestamp", () => {
    const shown = formatDataValue("2026-12-23T00:00:00Z", defaultTranslator, "datetime");
    expect(shown).toMatch(/^2026\/12\/2[23] \d\d:\d\d:00 /);
  });
});
