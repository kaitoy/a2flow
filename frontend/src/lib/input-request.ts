/** @module input-request — Who a run's request for input is addressed to. */
import type { InputRequest, User } from "@/lib/api";

/**
 * Whether a request for input is the user's to answer: it names them, or a group
 * they belong to.
 *
 * Mirrors the backend's rule (`repositories/input_request.py::addressed_to`),
 * which takes no role and makes no exception for the run's initiator or a super
 * admin. This only decides what the chat offers; the backend re-checks it.
 *
 * @param request - The request.
 * @param user - The signed-in user, or null before they are known.
 * @returns Whether they may answer it.
 */
export function isAddressedTo(request: InputRequest, user: User | null): boolean {
  if (!user) return false;
  if (request.assignee) return request.assignee === user.id;
  return request.assigneeGroupId != null && (user.groupIds ?? []).includes(request.assigneeGroupId);
}
