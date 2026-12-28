import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import { envelope, envelopeErr } from "@/test/msw/envelope";
import { server } from "@/test/msw/server";
import { render } from "@/test/test-utils";
import VerifyEmailPage from "./page";

const URL = "http://localhost:8000/api/v1/auth/verify-email";

describe("VerifyEmailPage", () => {
  afterEach(() => {
    window.history.pushState({}, "", "/");
  });

  it("verifies only when asked, then says so", async () => {
    window.history.pushState({}, "", "/verify-email#tok-123");
    const spy = vi.fn(async ({ request }: { request: Request }) => {
      expect(await request.json()).toEqual({ token: "tok-123" });
      return envelope(null);
    });
    server.use(http.post(URL, spy));

    render(<VerifyEmailPage />);
    const button = await screen.findByTestId("verify-email-submit");
    expect(spy).not.toHaveBeenCalled();
    await userEvent.click(button);

    expect(await screen.findByTestId("verify-email-done")).toBeInTheDocument();
    expect(spy).toHaveBeenCalledTimes(1);
  });

  it("does not claim success when the link is refused", async () => {
    window.history.pushState({}, "", "/verify-email#old");
    const spy = vi.fn(() => envelopeErr("INVALID_EMAIL_VERIFICATION_LINK", "expired", 422));
    server.use(http.post(URL, spy));

    render(<VerifyEmailPage />);
    await userEvent.click(await screen.findByTestId("verify-email-submit"));

    await vi.waitFor(() => expect(screen.getByTestId("verify-email-submit")).toBeEnabled());
    expect(spy).toHaveBeenCalled();
    expect(screen.queryByTestId("verify-email-done")).not.toBeInTheDocument();
  });

  it("says so when the link carries no token", async () => {
    window.history.pushState({}, "", "/verify-email");
    render(<VerifyEmailPage />);
    expect(await screen.findByTestId("verify-email-no-token")).toBeInTheDocument();
    expect(screen.queryByTestId("verify-email-submit")).not.toBeInTheDocument();
  });
});
