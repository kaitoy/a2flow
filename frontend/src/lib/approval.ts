/** @module approval — Who an approval is addressed to. */
import type { User } from "@/lib/api";
import { effectiveRoles, Role } from "@/lib/roles";

/**
 * Whether an approval is the user's to decide: it names them, or a group they
 * belong to while they hold the `approver` role.
 *
 * Mirrors `ApprovalService.resolve`. `effectiveRoles` rather than `hasRole` is
 * deliberate: `hasRole` lets a super admin pass every role check, but the
 * backend grants no super-admin bypass here. This only decides what the UI
 * offers; the backend re-checks it.
 *
 * @param approval - The approval's destination.
 * @param user - The signed-in user, or null before they are known.
 * @returns Whether they may decide it.
 */
export function isApproverOf(
  approval: { approver?: string | null; approverGroupId?: string | null },
  user: User | null
): boolean {
  if (!user) return false;
  if (approval.approver != null) return approval.approver === user.id;
  return (
    approval.approverGroupId != null &&
    (user.groupIds ?? []).includes(approval.approverGroupId) &&
    effectiveRoles(user).includes(Role.APPROVER)
  );
}
