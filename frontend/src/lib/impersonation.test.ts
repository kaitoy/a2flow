import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import type { User } from "@/lib/api";
import { canImpersonate } from "@/lib/impersonation";
import { ALL_ROLES, Role } from "@/lib/roles";

/** A signed-in viewer in the given tenant. */
const VIEWER = { id: "viewer", tenantId: "tenant-1" } as User;

/** Any role but the two that protect their holder from impersonation. */
const ordinaryRoles = fc.subarray(
  ALL_ROLES.filter((role) => role !== Role.SUPER_ADMIN && role !== Role.ADMIN)
);

/** Another user without protected roles, in the viewer's tenant, another one, or none. */
const ordinaryTarget = fc.record({
  id: fc.constant("target"),
  roles: ordinaryRoles,
  groupRoles: ordinaryRoles,
  tenantId: fc.constantFrom("tenant-1", "tenant-2", null),
});

/** Where a grant comes from: the user's own roles, or one of their groups. */
const grantedBy = fc.constantFrom("roles" as const, "groupRoles" as const);

describe("canImpersonate", () => {
  it("lets a super admin impersonate any ordinary user, an admin only those of their tenant", () =>
    fc.assert(
      fc.property(fc.boolean(), fc.boolean(), ordinaryTarget, (isSuperAdmin, isAdmin, target) => {
        const sameTenant = target.tenantId === VIEWER.tenantId;
        expect(canImpersonate(VIEWER, isSuperAdmin, isAdmin, target)).toBe(
          isSuperAdmin || (isAdmin && sameTenant)
        );
      })
    ));

  it("lets only a super admin impersonate an admin, however the target got the role", () =>
    // Judging the target on direct roles alone would hand a plain admin exactly
    // the escalation this rule exists to block.
    fc.assert(
      fc.property(
        fc.boolean(),
        fc.boolean(),
        ordinaryTarget,
        grantedBy,
        (isSuperAdmin, isAdmin, target, source) => {
          const admin = { ...target, [source]: [...target[source], Role.ADMIN] };
          expect(canImpersonate(VIEWER, isSuperAdmin, isAdmin, admin)).toBe(isSuperAdmin);
        }
      )
    ));

  it("refuses a super_admin target, for anyone", () =>
    fc.assert(
      fc.property(fc.boolean(), fc.boolean(), ordinaryTarget, (isSuperAdmin, isAdmin, target) => {
        const superAdmin = { ...target, roles: [...target.roles, Role.SUPER_ADMIN] };
        expect(canImpersonate(VIEWER, isSuperAdmin, isAdmin, superAdmin)).toBe(false);
      })
    ));

  it("refuses the viewer themself, and anyone when nobody is signed in", () =>
    fc.assert(
      fc.property(fc.boolean(), fc.boolean(), ordinaryTarget, (isSuperAdmin, isAdmin, target) => {
        const self = { ...target, id: VIEWER.id };
        expect(canImpersonate(VIEWER, isSuperAdmin, isAdmin, self)).toBe(false);
        expect(canImpersonate(null, isSuperAdmin, isAdmin, target)).toBe(false);
      })
    ));
});
