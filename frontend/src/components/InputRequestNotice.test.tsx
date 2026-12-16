import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@/test/test-utils";
import { InputRequestNotice } from "./InputRequestNotice";

describe("InputRequestNotice", () => {
  it("tells everyone else whom the run waits for, without a way to decline", () => {
    render(
      <InputRequestNotice
        title="Budget code"
        recipient="Finance"
        canAnswer={false}
        onDecline={vi.fn()}
      />
    );
    expect(screen.getByRole("status")).toHaveTextContent("Waiting for Finance to answer");
    expect(screen.getByRole("status")).toHaveTextContent("Budget code");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("lets whoever was asked decline, but only with a reason", async () => {
    const user = userEvent.setup();
    const onDecline = vi.fn();
    render(
      <InputRequestNotice title="Budget code" recipient="Dan" canAnswer onDecline={onDecline} />
    );
    expect(screen.getByRole("status")).toHaveTextContent("You are asked for input: Budget code");

    await user.click(screen.getByRole("button", { name: "I can't answer" }));
    const send = screen.getByRole("button", { name: "Send reason" });
    const reason = screen.getByRole("textbox", { name: "Why can't you answer?" });
    await user.type(reason, "   ");
    expect(send).toBeDisabled();

    await user.type(reason, "Ask Erin");
    await user.click(send);
    expect(onDecline).toHaveBeenCalledExactlyOnceWith("Ask Erin");
  });

  it("goes back to the plain notice on cancel", async () => {
    const user = userEvent.setup();
    const onDecline = vi.fn();
    render(
      <InputRequestNotice title="Budget code" recipient="Dan" canAnswer onDecline={onDecline} />
    );
    await user.click(screen.getByRole("button", { name: "I can't answer" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(onDecline).not.toHaveBeenCalled();
  });
});
