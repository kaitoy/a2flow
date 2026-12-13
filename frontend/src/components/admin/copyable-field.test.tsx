import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@/test/test-utils";
import { CopyableField } from "./copyable-field";

describe("CopyableField", () => {
  it("shows the value and copies it", async () => {
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, "writeText");
    render(<CopyableField id="x" label="Token" hint="Keep it safe" value="secret-1" />);

    expect(screen.getByText("secret-1")).toBeInTheDocument();
    expect(screen.getByText("Keep it safe")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("secret-1"));
  });
});
