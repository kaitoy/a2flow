import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@/test/test-utils";
import { TotpStep, type TotpStepProps } from "./totp-step";

const ENROLL = {
  mode: "enroll" as const,
  otpauthUri: "otpauth://totp/A2Flow:alice?secret=JBSWY3DPEHPK3PXP&issuer=A2Flow",
  secret: "JBSWY3DPEHPK3PXP",
};

/** Render the step in `verify` mode with nothing entered, overridden by `props`. */
function renderStep(props: Partial<TotpStepProps> = {}) {
  render(
    <TotpStep
      challenge={{ mode: "verify" }}
      code=""
      onCodeChange={vi.fn()}
      rememberDevice={false}
      onRememberDeviceChange={vi.fn()}
      status="idle"
      onBack={vi.fn()}
      {...props}
    />
  );
}

describe("TotpStep", () => {
  it("shows the QR code and the secret for registering an app", () => {
    renderStep({ challenge: ENROLL });
    expect(screen.getByTestId("login-totp-qr")).toBeInTheDocument();
    expect(screen.getByTestId("login-totp-secret")).toHaveTextContent(ENROLL.secret);
    expect(screen.getByText(/Google Authenticator/)).toBeInTheDocument();
  });

  it("asks only for the code in verify mode", () => {
    renderStep();
    expect(screen.queryByTestId("login-totp-qr")).not.toBeInTheDocument();
    expect(screen.getByTestId("login-totp-code")).toHaveAttribute("autocomplete", "one-time-code");
  });

  it("reports typing and the back button", async () => {
    const onCodeChange = vi.fn();
    const onBack = vi.fn();
    renderStep({ onCodeChange, onBack });
    await userEvent.type(screen.getByTestId("login-totp-code"), "1");
    expect(onCodeChange).toHaveBeenCalledWith("1");
    await userEvent.click(screen.getByTestId("login-totp-back"));
    expect(onBack).toHaveBeenCalled();
  });

  it.each([ENROLL, { mode: "verify" as const }])(
    "offers to remember the device in $mode mode",
    async (challenge) => {
      const onRememberDeviceChange = vi.fn();
      renderStep({ challenge, onRememberDeviceChange });
      const remember = screen.getByRole("checkbox", { name: "Remember this device for 30 days" });
      expect(remember).not.toBeChecked();
      await userEvent.click(remember);
      expect(onRememberDeviceChange).toHaveBeenCalledWith(true);
    }
  );
});
