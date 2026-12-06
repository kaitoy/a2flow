import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@/test/test-utils";
import { TotpStep } from "./totp-step";

const ENROLL = {
  mode: "enroll" as const,
  otpauthUri: "otpauth://totp/A2Flow:alice?secret=JBSWY3DPEHPK3PXP&issuer=A2Flow",
  secret: "JBSWY3DPEHPK3PXP",
};

describe("TotpStep", () => {
  it("shows the QR code and the secret for registering an app", () => {
    render(
      <TotpStep challenge={ENROLL} code="" onCodeChange={vi.fn()} status="idle" onBack={vi.fn()} />
    );
    expect(screen.getByTestId("login-totp-qr")).toBeInTheDocument();
    expect(screen.getByTestId("login-totp-secret")).toHaveTextContent(ENROLL.secret);
    expect(screen.getByText(/Google Authenticator/)).toBeInTheDocument();
  });

  it("asks only for the code in verify mode", () => {
    render(
      <TotpStep
        challenge={{ mode: "verify" }}
        code=""
        onCodeChange={vi.fn()}
        status="idle"
        onBack={vi.fn()}
      />
    );
    expect(screen.queryByTestId("login-totp-qr")).not.toBeInTheDocument();
    expect(screen.getByTestId("login-totp-code")).toHaveAttribute("autocomplete", "one-time-code");
  });

  it("reports typing and the back button", async () => {
    const onCodeChange = vi.fn();
    const onBack = vi.fn();
    render(
      <TotpStep
        challenge={{ mode: "verify" }}
        code=""
        onCodeChange={onCodeChange}
        status="idle"
        onBack={onBack}
      />
    );
    await userEvent.type(screen.getByTestId("login-totp-code"), "1");
    expect(onCodeChange).toHaveBeenCalledWith("1");
    await userEvent.click(screen.getByTestId("login-totp-back"));
    expect(onBack).toHaveBeenCalled();
  });
});
