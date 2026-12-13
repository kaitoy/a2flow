import userEvent from "@testing-library/user-event";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { envelope } from "@/test/msw/envelope";
import { PAT_1 } from "@/test/msw/handlers";
import { server } from "@/test/msw/server";
import { render, screen, waitFor, within } from "@/test/test-utils";
import { PersonalAccessTokensSection } from "./personal-access-tokens-section";

const API = "http://localhost:8000/api/v1/personal-access-tokens";

describe("PersonalAccessTokensSection", () => {
  it("lists one user's tokens with their scopes", async () => {
    let query = "";
    server.use(
      http.get(API, ({ request }) => {
        query = new URL(request.url).search;
        return envelope([PAT_1]);
      })
    );
    render(<PersonalAccessTokensSection userId="user-1" />);

    expect(await screen.findByText("ci")).toBeInTheDocument();
    expect(screen.getByText("workflows:read, tags:write")).toBeInTheDocument();
    expect(screen.getByText("a2fpat_abcd…")).toBeInTheDocument();
    expect(decodeURIComponent(query)).toContain("q=userId:eq:user-1");
    // Issuing is offered only when asked for.
    expect(screen.queryByTestId("pat-issue")).not.toBeInTheDocument();
  });

  it("issues a token and shows it once", async () => {
    let body: Record<string, unknown> | undefined;
    server.use(
      http.post(API, async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return envelope({ ...PAT_1, id: "pat-new", token: "a2fpat_abcdSECRET" }, 201);
      })
    );
    render(<PersonalAccessTokensSection userId="user-1" canIssue />);

    await userEvent.click(await screen.findByTestId("pat-issue"));
    const dialog = screen.getByTestId("pat-issue-dialog");
    const submit = within(dialog).getByTestId("pat-issue-submit");
    expect(submit).toBeDisabled();

    await userEvent.type(within(dialog).getByTestId("pat-name"), "deploy");
    await userEvent.click(within(dialog).getByTestId("pat-no-expiry"));
    const workflows = within(dialog).getByRole("tablist", { name: "workflows" });
    await userEvent.click(within(workflows).getByRole("tab", { name: "Write" }));
    await userEvent.click(submit);

    await waitFor(() =>
      expect(body).toEqual({
        userId: "user-1",
        name: "deploy",
        scopes: { workflows: "write" },
        expiresAt: null,
      })
    );
    expect(await screen.findByTestId("pat-issued-token")).toHaveTextContent("a2fpat_abcdSECRET");
  });

  it("revokes a token after confirming", async () => {
    let deleted = "";
    server.use(
      http.delete(`${API}/:tokenId`, ({ params }) => {
        deleted = String(params.tokenId);
        return envelope(null);
      })
    );
    render(<PersonalAccessTokensSection />);

    await userEvent.click(await screen.findByTestId("pat-revoke-pat-1"));
    await userEvent.click(screen.getByTestId("confirm-dialog-confirm"));
    await waitFor(() => expect(deleted).toBe("pat-1"));
  });
});
