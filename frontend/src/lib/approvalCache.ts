/** @module approvalCache — Dedupes and caches per-approval GET requests. */

import { type ApprovalDetail, getApproval } from "@/lib/api";
import { store } from "@/store";

// Replaced, never cleared, by `resetApprovalCache`: a request already in flight
// keeps writing into the maps it started with, so a response fetched under the
// previous user's session cannot land in the next user's cache.
let resolvedCache = new Map<string, ApprovalDetail>();
let inFlight = new Map<string, Promise<ApprovalDetail>>();

/**
 * Fetch an approval, reusing an in-flight request for the same id and skipping
 * the network entirely once the id is known to be resolved (approved/rejected
 * approvals are immutable, so there is no reason to ever refetch them).
 * Pending approvals are never cached long-term — only the in-flight promise is
 * deduped — since their status can still change while a viewer keeps the
 * bubble mounted.
 */
export function getApprovalCached(id: string): Promise<ApprovalDetail> {
  const cache = resolvedCache;
  const pending = inFlight;
  const cached = cache.get(id);
  if (cached) return Promise.resolve(cached);

  let promise = pending.get(id);
  if (!promise) {
    promise = getApproval(id).finally(() => pending.delete(id));
    pending.set(id, promise);
  }
  return promise.then((approval) => {
    if (approval.status !== "pending") cache.set(id, approval);
    return approval;
  });
}

/**
 * Drop every cached and in-flight approval. Called whenever the effective user
 * changes (sign-out, sign-in, impersonation start/stop — see the store
 * subscription below),
 * because the cache is keyed by approval id alone and holds what the previous
 * user's session was allowed to read.
 */
export function resetApprovalCache(): void {
  resolvedCache = new Map();
  inFlight = new Map();
}

// Every sign-out, sign-in, and impersonation switch changes `auth.user`, and
// sign-out to the next sign-in is a client-side navigation that keeps this
// module alive, so without this one user's approvals would be served to the next.
let lastUserId = store.getState().auth.user?.id;
store.subscribe(() => {
  const userId = store.getState().auth.user?.id;
  if (userId !== lastUserId) {
    lastUserId = userId;
    resetApprovalCache();
  }
});
