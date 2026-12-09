import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { User } from "@/lib/api";
import type { Role } from "@/lib/roles";
import type { RootState } from "@/store";
import { render, screen } from "@/test/test-utils";
import AdminLayout from "./layout";

vi.mock("@/components/auth/auth-provider", () => ({
  AuthProvider: ({ children }: { children: React.ReactNode }) => children,
}));

vi.mock("@/components/AppHeader", () => ({
  AppHeader: () => <div data-testid="app-header-mock" />,
}));

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

/** Build a preloaded auth slice for a signed-in user holding the given roles. */
function authState(roles: Role[]): Partial<RootState> {
  return {
    auth: {
      user: { id: "u1", roles } as User,
      status: "authenticated",
      selectedTenantId: null,
      impersonatedUserId: null,
      impersonatedBy: null,
    },
  };
}

/** Render the layout for a signed-in user holding the given roles. */
function renderAs(roles: Role[]) {
  render(
    <AdminLayout>
      <div />
    </AdminLayout>,
    { preloadedState: authState(roles) }
  );
}

describe("AdminLayout", () => {
  it("shows the API Docs link for an admin, opening /api-doc in a new tab", () => {
    renderAs(["admin"]);
    const link = screen.getByRole("link", { name: /API Docs/ });
    expect(link).toHaveAttribute("href", "/api-doc");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noreferrer");
  });

  it("shows the API Docs link for a super_admin", () => {
    renderAs(["super_admin"]);
    expect(screen.getByRole("link", { name: /API Docs/ })).toBeInTheDocument();
  });

  it.each(["developer", "requester", "approver"] as const)(
    "hides the API Docs link from a %s",
    (role) => {
      renderAs([role]);
      expect(screen.queryByRole("link", { name: /API Docs/ })).not.toBeInTheDocument();
    }
  );

  it("groups a super_admin's nav items under headed lists", () => {
    renderAs(["super_admin"]);
    for (const name of ["Workflows", "Build", "Access", "Administration"]) {
      expect(screen.getByRole("list", { name })).toBeInTheDocument();
    }
    expect(screen.getByRole("list", { name: "Access" })).toContainElement(
      screen.getByRole("link", { name: /User Groups/ })
    );
  });

  it("drops groups left empty by the user's roles", () => {
    renderAs(["requester"]);
    expect(screen.getByRole("list", { name: "Workflows" })).toBeInTheDocument();
    for (const name of ["Build", "Access", "Administration"]) {
      expect(screen.queryByRole("list", { name })).not.toBeInTheDocument();
      expect(screen.queryByText(name)).not.toBeInTheDocument();
    }
  });

  it("draws dividers only between groups in the collapsed rail, keeping group names for screen readers", async () => {
    // A reviewer cannot see Dashboard, so Workflows is the first group shown.
    renderAs(["reviewer"]);
    await userEvent.click(screen.getByRole("button", { name: "Collapse sidebar" }));
    expect(document.querySelectorAll("hr")).toHaveLength(2);
    expect(screen.getByRole("list", { name: "Workflows" }).previousElementSibling).toHaveClass(
      "sr-only"
    );
    expect(screen.getByRole("list", { name: "Access" })).toBeInTheDocument();
  });

  it("still renders regular nav items alongside the footer", () => {
    renderAs(["admin"]);
    expect(screen.getByRole("link", { name: /Users/ })).toBeInTheDocument();
  });
});
