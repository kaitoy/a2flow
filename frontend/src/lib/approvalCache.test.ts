import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ApprovalDetail, Me, User } from "@/lib/api";
import * as api from "@/lib/api";
import { getApprovalCached, resetApprovalCache } from "@/lib/approvalCache";
import { store } from "@/store";
import { clearUser, setMe } from "@/store/authSlice";

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  getApproval: vi.fn(),
}));

const approved = { id: "ap-1", status: "approved" } as ApprovalDetail;

/** Build a `getMe` result for a non-impersonating user with the given id. */
function me(id: string): Me {
  return { user: { id } as User, impersonatedBy: null, totpRequiredByTenant: false };
}

beforeEach(() => {
  resetApprovalCache();
  vi.mocked(api.getApproval).mockReset();
  vi.mocked(api.getApproval).mockResolvedValue(approved);
});

describe("approvalCache", () => {
  it("serves a resolved approval from the cache while the user stays the same", async () => {
    store.dispatch(setMe(me("user-a")));
    await getApprovalCached("ap-1");
    await getApprovalCached("ap-1");
    expect(api.getApproval).toHaveBeenCalledTimes(1);
  });

  it("refetches once a different user signs in on the same tab", async () => {
    store.dispatch(setMe(me("user-a")));
    await getApprovalCached("ap-1");

    store.dispatch(clearUser());
    store.dispatch(setMe(me("user-b")));
    await getApprovalCached("ap-1");

    expect(api.getApproval).toHaveBeenCalledTimes(2);
  });

  it("keeps a request started before a reset out of the new cache", async () => {
    let resolveFirst: (a: ApprovalDetail) => void = () => {};
    vi.mocked(api.getApproval).mockReturnValueOnce(
      new Promise((resolve) => {
        resolveFirst = resolve;
      })
    );
    const first = getApprovalCached("ap-1");

    resetApprovalCache();
    resolveFirst(approved);
    await first;
    await getApprovalCached("ap-1");

    expect(api.getApproval).toHaveBeenCalledTimes(2);
  });
});
