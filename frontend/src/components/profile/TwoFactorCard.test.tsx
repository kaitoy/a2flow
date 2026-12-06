import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import type { User } from "@/lib/api";
import { envelope } from "@/test/msw/envelope";
import { server } from "@/test/msw/server";
import { render, screen, waitFor } from "@/test/test-utils";
import { TwoFactorCard } from "./TwoFactorCard";

const USER = {
  id: "user-1",
  username: "alice",
  firstName: "Alice",
  lastName: "Smith",
  email: "alice@example.com",
  enabled: true,
  emailVerified: true,
  hasPassword: true,
  totpEnabled: false,
  totpEnrolled: false,
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "user-1",
  updatedBy: "user-1",
} as User;

function authState({
  user = USER,
  impersonatedBy = null,
  totpRequiredByTenant = false,
}: {
  user?: User;
  impersonatedBy?: User | null;
  totpRequiredByTenant?: boolean;
} = {}) {
  return {
    auth: {
      user,
      status: "authenticated" as const,
      selectedTenantId: null,
      impersonatedUserId: impersonatedBy ? user.id : null,
      impersonatedBy,
      totpRequiredByTenant,
    },
  };
}

describe("TwoFactorCard", () => {
  it("turns two-factor sign-in on with the password", async () => {
    let body: Record<string, unknown> | undefined;
    server.use(
      http.put("http://localhost:8000/api/v1/auth/totp", async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return envelope({ ...USER, totpEnabled: true });
      })
    );
    const { store } = render(<TwoFactorCard user={USER} />, { preloadedState: authState() });
    expect(screen.getByTestId("totp-state")).toHaveTextContent(/^Off/);

    await userEvent.type(screen.getByTestId("totp-password"), "my-password-123");
    await userEvent.click(screen.getByRole("button", { name: "Turn on" }));

    await waitFor(() => expect(store.getState().auth.user?.totpEnabled).toBe(true));
    expect(body).toEqual({ enabled: true, password: "my-password-123" });
    expect(store.getState().toast.items.at(-1)?.message).toMatch(/turned on/);
  });

  it("offers turning off a registered app", () => {
    const user = { ...USER, totpEnabled: true, totpEnrolled: true };
    render(<TwoFactorCard user={user} />, { preloadedState: authState({ user }) });
    expect(screen.getByTestId("totp-state")).toHaveTextContent(/authenticator app\.$/);
    expect(screen.getByRole("button", { name: "Turn off" })).toBeInTheDocument();
  });

  it("says the app is registered at the next sign-in while none is", () => {
    const user = { ...USER, totpEnabled: true };
    render(<TwoFactorCard user={user} />, { preloadedState: authState({ user }) });
    expect(screen.getByTestId("totp-state")).toHaveTextContent(/next time you sign in/);
  });

  it("offers no way to turn it off while the tenant requires it", () => {
    render(<TwoFactorCard user={USER} />, {
      preloadedState: authState({ totpRequiredByTenant: true }),
    });
    expect(screen.getByText(/tenant requires two-factor/)).toBeInTheDocument();
    expect(screen.queryByTestId("totp-toggle")).not.toBeInTheDocument();
  });

  it("is not shown for an account without a password", () => {
    render(<TwoFactorCard user={{ ...USER, hasPassword: false }} />, {
      preloadedState: authState(),
    });
    expect(screen.queryByTestId("totp-state")).not.toBeInTheDocument();
  });

  it("is disabled while impersonating", () => {
    render(<TwoFactorCard user={USER} />, {
      preloadedState: authState({ impersonatedBy: { ...USER, id: "admin-1" } }),
    });
    expect(screen.getByTestId("totp-password")).toBeDisabled();
    expect(screen.getByTestId("totp-toggle")).toBeDisabled();
  });
});
