/**
 * @module roles — Client-side role helpers mirroring the backend's authorization rules.
 *
 * The backend gates writes behind roles (see `dependencies/authz.py`); these
 * helpers let the UI hide actions the API would reject with HTTP 403. They are
 * a usability layer only — the backend remains the enforcement point.
 */

import { Role } from "@/generated/api/types.gen";
import { useIsAllTenantsView } from "@/hooks/useIsAllTenantsView";
import type { MessageKey } from "@/i18n/messages/en";
import { getActiveTranslator } from "@/i18n/translate";
import type { User } from "@/lib/api";
import { useAppSelector } from "@/store/hooks";

export { Role };

const ROLE_LABELS: Record<Role, MessageKey> = {
  [Role.SUPER_ADMIN]: "roles.super_admin",
  [Role.ADMIN]: "roles.admin",
  [Role.DEVELOPER]: "roles.developer",
  [Role.REVIEWER]: "roles.reviewer",
  [Role.REQUESTER]: "roles.requester",
  [Role.APPROVER]: "roles.approver",
};

/**
 * A role's name in the language on screen.
 *
 * @param role - The role.
 * @returns Its display name.
 */
export function roleLabel(role: Role): string {
  return getActiveTranslator()(ROLE_LABELS[role]);
}

/** Every role, in descending order of privilege — the order shown in the UI. */
export const ALL_ROLES: Role[] = [
  Role.SUPER_ADMIN,
  Role.ADMIN,
  Role.DEVELOPER,
  Role.REVIEWER,
  Role.REQUESTER,
  Role.APPROVER,
];

/**
 * Return a user's effective roles: their direct grants plus everything
 * inherited from the user groups they belong to.
 *
 * The backend applies the same union at every authorization check (see
 * `dependencies/auth.py`'s `get_effective_roles`), so the UI has to as well —
 * otherwise a user whose only `developer` grant comes from a group would see
 * an empty admin nav and read-only forms for actions the API would allow.
 */
export function effectiveRoles(user: User | null | undefined): Role[] {
  return [...(user?.roles ?? []), ...(user?.groupRoles ?? [])];
}

/**
 * Return whether `user` holds any of the given roles, directly or through a group.
 *
 * A `super_admin` always passes, mirroring the backend's `has_any_role` bypass.
 * That check reads the direct grants only, again mirroring the backend: a user
 * group can never grant `super_admin`. A `null` user (not yet loaded, or signed
 * out) never passes.
 */
export function hasRole(user: User | null | undefined, ...roles: Role[]): boolean {
  if ((user?.roles ?? []).includes(Role.SUPER_ADMIN)) return true;
  const held = effectiveRoles(user);
  return roles.some((role) => held.includes(role));
}

/**
 * React hook returning whether the signed-in user holds any of the given roles.
 *
 * Reads the authenticated user from the Redux auth slice, so it re-renders when
 * the session (and therefore the roles) changes.
 */
export function useHasRole(...roles: Role[]): boolean {
  const user = useAppSelector((s) => s.auth.user);
  return hasRole(user, ...roles);
}

/**
 * React hook returning whether the signed-in user may *write* where any of the
 * given roles may: they hold one, and they are not browsing **All tenants**.
 *
 * A Super Admin's All tenants selection is read-only — the backend refuses
 * every write and agent call made under it — so the pages it reaches render as
 * they would for a reader: no Add button, no row actions, and read-only detail
 * forms. Gate reads on {@link useHasRole} and writes on this.
 */
export function useCanWrite(...roles: Role[]): boolean {
  const holds = useHasRole(...roles);
  const allTenants = useIsAllTenantsView();
  return holds && !allTenants;
}
