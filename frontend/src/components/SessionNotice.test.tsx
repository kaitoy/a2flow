import { Hand } from "lucide-react";
import { describe, expect, it } from "vitest";
import { render, screen } from "@/test/test-utils";
import { SessionNotice } from "./SessionNotice";

describe("SessionNotice", () => {
  it("announces the message alone, leaving the action and the content out of the status", () => {
    render(
      <SessionNotice icon={Hand} message="Waiting" action={<button type="button">Resume</button>}>
        <textarea aria-label="Reason" />
      </SessionNotice>
    );
    const status = screen.getByRole("status");
    expect(status).toHaveTextContent(/^Waiting$/);
    expect(status).not.toContainElement(screen.getByRole("button", { name: "Resume" }));
    expect(status).not.toContainElement(screen.getByRole("textbox", { name: "Reason" }));
  });
});
