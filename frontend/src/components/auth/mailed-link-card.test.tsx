import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { render } from "@/test/test-utils";
import { MailedLinkCard } from "./mailed-link-card";

/** Open the card at `path` and return its submit handler. */
function open(path: string, onSubmit = vi.fn(async (_token: string) => {})) {
  window.history.pushState({}, "", path);
  render(
    <MailedLinkCard
      title="Confirm"
      message="Choose the button"
      submitLabel="Go"
      pendingLabel="Going"
      incompleteMessage="Incomplete link"
      incompleteAction={<a href="/again">Start again</a>}
      onSubmit={onSubmit}
    />
  );
  return onSubmit;
}

describe("MailedLinkCard", () => {
  afterEach(() => {
    window.history.pushState({}, "", "/");
  });

  it("submits the token from the fragment only when asked", async () => {
    const onSubmit = open("/link#tok-123");
    expect(screen.getByRole("heading", { name: "Confirm" })).toBeInTheDocument();
    const button = await screen.findByTestId("mailed-link-submit");
    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.queryByText("Start again")).not.toBeInTheDocument();
    await userEvent.click(button);
    expect(onSubmit).toHaveBeenCalledExactlyOnceWith("tok-123");
  });

  it("can be tried again after a failure", async () => {
    const onSubmit = open(
      "/link#old",
      vi.fn(async () => {
        throw new Error("refused");
      })
    );
    await userEvent.click(await screen.findByTestId("mailed-link-submit"));
    await waitFor(() => expect(screen.getByTestId("mailed-link-submit")).toBeEnabled());
    expect(onSubmit).toHaveBeenCalledOnce();
  });

  it("shows the incomplete message and action without a token", async () => {
    open("/link");
    expect(await screen.findByTestId("mailed-link-no-token")).toHaveTextContent("Incomplete link");
    expect(screen.getByText("Start again")).toBeInTheDocument();
    expect(screen.queryByTestId("mailed-link-submit")).not.toBeInTheDocument();
  });
});
