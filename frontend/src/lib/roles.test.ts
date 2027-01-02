import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import type { User } from "@/lib/api";
import { ALL_ROLES, effectiveRoles, hasRole, Role, roleLabel } from "@/lib/roles";

/** Any set of roles. */
const roles = fc.subarray(ALL_ROLES);
/** Any set of roles without `super_admin`, which passes every check. */
const ordinaryRoles = fc.subarray<Role>(ALL_ROLES.filter((role) => role !== Role.SUPER_ADMIN));
/** What a user's groups grant; absent on a user from an API that does not send it. */
const groupRoles = fc.option(ordinaryRoles, { nil: undefined });

/** Build a minimal signed-in user holding the given roles. */
function user(direct: Role[], inherited?: Role[]): User {
  return { id: "u1", roles: direct, groupRoles: inherited } as User;
}

describe("hasRole", () => {
  it("passes exactly when one of the asked roles is held, directly or through a group", () =>
    fc.assert(
      fc.property(ordinaryRoles, groupRoles, roles, (direct, inherited, asked) => {
        const held = new Set([...direct, ...(inherited ?? [])]);
        expect(hasRole(user(direct, inherited), ...asked)).toBe(asked.some((r) => held.has(r)));
      })
    ));

  it("lets a super admin pass any role check", () =>
    fc.assert(
      fc.property(roles, groupRoles, roles, (direct, inherited, asked) => {
        expect(hasRole(user([...direct, Role.SUPER_ADMIN], inherited), ...asked)).toBe(true);
      })
    ));

  it("returns false when no user is signed in", () =>
    fc.assert(
      fc.property(fc.constantFrom(null, undefined), roles, (nobody, asked) => {
        expect(hasRole(nobody, ...asked)).toBe(false);
      })
    ));
});

describe("effectiveRoles", () => {
  it("unions the direct grants with the inherited ones", () =>
    fc.assert(
      fc.property(roles, groupRoles, (direct, inherited) => {
        expect(new Set(effectiveRoles(user(direct, inherited)))).toEqual(
          new Set([...direct, ...(inherited ?? [])])
        );
      })
    ));
});

describe("role metadata", () => {
  it("labels every role", () => {
    for (const role of ALL_ROLES) {
      expect(roleLabel(role)).toBeTruthy();
    }
  });
});
