/**
 * @module UsersPage — Admin list page for managing application users.
 *
 * Reads are open to every authenticated user within the tenant, so a viewer
 * without the admin role sees the list but neither the Add button nor the
 * Actions column — the same convention the detail page follows by rendering
 * read-only.
 */
"use client";

import { Ban, UserCog, User as UsersIcon } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ActionIconButton } from "@/components/admin/action-icon-button";
import { AdminPageContainer } from "@/components/admin/admin-page-container";
import { AdminPageHeader } from "@/components/admin/admin-page-header";
import { auditColumns, idColumn } from "@/components/admin/audit-columns";
import { Breadcrumbs } from "@/components/admin/breadcrumbs";
import { ColumnPicker } from "@/components/admin/column-picker";
import { DeleteIconButton } from "@/components/admin/delete-icon-button";
import { groupsColumn } from "@/components/admin/group-columns";
import { InheritedRoles } from "@/components/admin/inherited-roles";
import { PaginationControls } from "@/components/admin/pagination-controls";
import { inheritedTagsColumn } from "@/components/admin/tag-columns";
import { tenantColumn } from "@/components/admin/tenant-columns";
import { USER_SHARED_COLUMNS } from "@/components/admin/user-columns";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import {
  BOOL_FILTER_OPTIONS,
  boolCell,
  type ColumnDef,
  DataTable,
} from "@/components/ui/data-table";
import { DateTime } from "@/components/ui/date-time";
import { useColumnVisibility } from "@/hooks/useColumnVisibility";
import { useGroups } from "@/hooks/useGroups";
import { useIsAllTenantsView } from "@/hooks/useIsAllTenantsView";
import { useTenantNames, useUserNames } from "@/hooks/useNames";
import { useTableQuery } from "@/hooks/useTableQuery";
import { useTags } from "@/hooks/useTags";
import { useT } from "@/i18n/provider";
import type { Translator } from "@/i18n/translate";
import {
  deleteUser,
  listUsers,
  startImpersonation,
  type Tag,
  type User,
  type UserGroup,
} from "@/lib/api";
import { canImpersonate, persistImpersonatedUserId } from "@/lib/impersonation";
import { Role, roleLabel, useCanWrite, useHasRole } from "@/lib/roles";
import { setMe } from "@/store/authSlice";
import { useAppDispatch, useAppSelector } from "@/store/hooks";

const LIMIT = 20;

/**
 * Columns of the list table. Avatar, Username, Roles, Groups, Tags, Enabled,
 * Verified, and Created At are local to this page — Username links off to the
 * user's detail page, which the picker dialog never does — Name and Email are
 * shared with {@link UserPicker}'s dialog table via {@link USER_SHARED_COLUMNS}.
 * Takes `names` (rather than being a static array) because the audit columns
 * need it.
 *
 * Tags shows the union of the user's groups' tags — a user carries no tags
 * directly — display-only, since there is no list-API parameter to filter
 * users by an inherited tag.
 *
 * Enabled is an optional column: a disabled account is already called out by a
 * badge on its avatar (which is always shown) and by its muted row, so the
 * column can be hidden without losing the signal.
 */
function buildColumns(
  names: Map<string, string>,
  tenantNames: Map<string, string>,
  groupsById: Map<string, UserGroup>,
  tagsById: Map<string, Tag>,
  isAllTenantsView: boolean,
  t: Translator
): ColumnDef<User>[] {
  return [
    ...(isAllTenantsView ? [tenantColumn<User>(tenantNames)] : []),
    idColumn<User>(),
    {
      header: "" as const,
      noTruncate: true,
      visibility: "always",
      cell: (u) => (
        <span className="relative inline-flex">
          <Avatar user={u} size={28} />
          {!u.enabled && (
            <span
              title={t("users.disabled")}
              data-testid="user-disabled-badge"
              className="absolute -right-0.5 -bottom-0.5 flex size-3.5 items-center justify-center rounded-full bg-error text-on-error ring-2 ring-surface"
            >
              <Ban size={9} strokeWidth={2.5} aria-hidden="true" />
              <span className="sr-only">{t("users.disabled")}</span>
            </span>
          )}
        </span>
      ),
    },
    {
      header: "common.username" as const,
      sortField: "username",
      filterField: "username",
      visibility: "always",
      noTruncate: true,
      cell: (u) => (
        <span className="inline-flex items-center gap-1.5">
          <Link
            href={`/users/${u.id}`}
            className="font-medium text-accent transition-colors hover:underline"
          >
            {u.username}
          </Link>
          {u.ssoLinked && <Badge>{t("users.ssoLinked")}</Badge>}
        </span>
      ),
    },
    ...USER_SHARED_COLUMNS,
    {
      // Roles are stored as a JSON list, which the list API's sort/filter params
      // cannot address, so this column is display-only — and the same goes for
      // the group-inherited half. The Super Admin badge and the inherited chips
      // are chips, not plain text, so the column opts out of single-line
      // truncation. Inherited roles render as muted chips so it stays obvious
      // which grants editing the user can actually change.
      header: "common.roles",
      noTruncate: true,
      cell: (u) => {
        const isSuperAdmin = u.roles?.includes(Role.SUPER_ADMIN);
        const otherRoles = (u.roles ?? []).filter((r) => r !== Role.SUPER_ADMIN);
        const groupRoles = u.groupRoles ?? [];
        const nothingHeld = !isSuperAdmin && otherRoles.length === 0 && groupRoles.length === 0;
        return (
          <div className="flex items-center gap-1.5">
            {isSuperAdmin && <Badge>{t("users.superAdmin")}</Badge>}
            {otherRoles.length > 0 && <span>{otherRoles.map((r) => roleLabel(r)).join(", ")}</span>}
            <InheritedRoles roles={groupRoles} />
            {nothingHeld && "—"}
          </div>
        );
      },
    },
    groupsColumn<User>((u) => u.groupIds, groupsById),
    inheritedTagsColumn<User>((u) => u.groupTagIds, tagsById),
    {
      header: "common.enabled" as const,
      sortField: "enabled",
      filterField: "enabled",
      filterOp: "eq",
      filterOptions: BOOL_FILTER_OPTIONS,
      className: "text-center",
      visibility: "optional",
      cell: (u) => boolCell(u.enabled),
    },
    {
      header: "users.verified" as const,
      sortField: "emailVerified",
      filterField: "emailVerified",
      filterOp: "eq",
      filterOptions: BOOL_FILTER_OPTIONS,
      className: "text-center",
      visibility: "optional",
      cell: (u) => boolCell(u.emailVerified),
    },
    {
      header: "users.serviceAccount" as const,
      sortField: "serviceAccount",
      filterField: "serviceAccount",
      filterOp: "eq",
      filterOptions: BOOL_FILTER_OPTIONS,
      className: "text-center",
      visibility: "optional",
      cell: (u) => boolCell(u.serviceAccount ?? false),
    },
    {
      header: "common.createdAt" as const,
      sortField: "createdAt",
      visibility: "optional",
      cell: (u) => <DateTime value={u.createdAt} className="text-on-surface-variant" />,
    },
    {
      header: "users.deletedAt" as const,
      visibility: "optional",
      cell: (u) =>
        u.deletedAt ? <DateTime value={u.deletedAt} className="text-on-surface-variant" /> : "—",
    },
    ...auditColumns<User>(names),
  ];
}

export default function UsersPage() {
  const t = useT();
  const {
    rows,
    loading,
    refreshing,
    offset,
    sort,
    filters,
    groupIds,
    setOffset,
    setSort,
    setFilters,
    setGroupIds,
    reload,
  } = useTableQuery<User>(listUsers, { limit: LIMIT });
  const names = useUserNames(rows.flatMap((u) => [u.createdBy, u.updatedBy]));
  const { byId: groupsById } = useGroups();
  const { byId: tagsById } = useTags();
  const isAllTenantsView = useIsAllTenantsView();
  // Only resolved when the Tenant column is actually rendered: the lookup goes
  // through the super_admin-only tenants list, so asking for it as a plain
  // admin spends a request that can only come back 403 — and toasts.
  const tenantNames = useTenantNames(isAllTenantsView ? rows.map((u) => u.tenantId) : []);
  const [confirmTarget, setConfirmTarget] = useState<{ id: string; name: string } | null>(null);
  const [impersonateTarget, setImpersonateTarget] = useState<{ id: string; name: string } | null>(
    null
  );
  const router = useRouter();
  const dispatch = useAppDispatch();
  const viewer = useAppSelector((s) => s.auth.user);
  const isSuperAdmin = useHasRole(Role.SUPER_ADMIN);
  // `useHasRole` passes for super_admin too (its bypass), but by the time this
  // matters below `isSuperAdmin` has already been checked first, so here it
  // can only mean "genuinely holds admin, not super_admin".
  const isAdmin = useHasRole(Role.ADMIN);
  // Deleting and adding are writes, refused under All tenants; impersonating is not.
  const canWrite = useCanWrite(Role.ADMIN);

  function handleDelete(id: string, name: string) {
    setConfirmTarget({ id, name });
  }

  async function executeDelete() {
    if (!confirmTarget) return;
    try {
      await deleteUser(confirmTarget.id);
      setConfirmTarget(null);
      await reload();
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
      setConfirmTarget(null);
    }
  }

  function handleImpersonate(id: string, name: string) {
    setImpersonateTarget({ id, name });
  }

  async function executeImpersonate() {
    if (!impersonateTarget) return;
    try {
      const me = await startImpersonation(impersonateTarget.id);
      dispatch(setMe(me));
      persistImpersonatedUserId(me.user.id);
      setImpersonateTarget(null);
      router.push("/");
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
      setImpersonateTarget(null);
    }
  }

  const columns: ColumnDef<User>[] = [
    ...buildColumns(names, tenantNames, groupsById, tagsById, isAllTenantsView, t),
    // Both actions in this column need the admin role — deleting a user
    // outright, and `canImpersonate`, which already answers false without it —
    // so the whole column goes for a viewer who only holds a read role.
    ...(isAdmin
      ? [
          {
            header: "common.actions" as const,
            noTruncate: true,
            visibility: "always" as const,
            cell: (user: User) => (
              <div className="flex justify-center gap-2">
                {canImpersonate(viewer, isSuperAdmin, isAdmin, user) && (
                  <ActionIconButton
                    icon={UserCog}
                    label={t("users.impersonate")}
                    data-testid="user-impersonate"
                    onClick={() => handleImpersonate(user.id, user.username)}
                  />
                )}
                {canWrite && (
                  <DeleteIconButton onClick={() => handleDelete(user.id, user.username)} />
                )}
              </div>
            ),
          },
        ]
      : []),
  ];

  const { visibleColumns, options, selected, setSelected, reset, customized } = useColumnVisibility(
    "users",
    columns
  );

  return (
    <AdminPageContainer>
      <Breadcrumbs items={[{ label: t("common.home"), href: "/" }, { label: t("common.users") }]} />
      <AdminPageHeader
        title={t("common.users")}
        icon={UsersIcon}
        addHref={canWrite ? "/users/new" : undefined}
        addLabel={t("users.addUser")}
        onRefresh={reload}
        refreshing={loading || refreshing}
        columnPicker={
          <ColumnPicker
            options={options}
            value={selected}
            onChange={setSelected}
            onReset={reset}
            customized={customized}
          />
        }
      />
      <DataTable
        columns={visibleColumns}
        rows={rows}
        loading={loading}
        emptyMessage={t("users.noUsersRegisteredYet")}
        emptyIcon={UsersIcon}
        getRowKey={(user) => user.id}
        // A disabled account reads as inactive at a glance: the whole row is
        // muted on top of the avatar badge, which alone is small at 28px.
        rowClassName={(user) => !user.enabled && "opacity-60"}
        sort={sort}
        onSortChange={setSort}
        filters={filters}
        onFilterChange={setFilters}
        groupIds={groupIds}
        onGroupIdsChange={setGroupIds}
      />
      <PaginationControls
        offset={offset}
        limit={LIMIT}
        count={rows.length}
        onPrev={() => setOffset((o) => Math.max(0, o - LIMIT))}
        onNext={() => setOffset((o) => o + LIMIT)}
      />
      <ConfirmDialog
        open={confirmTarget !== null}
        title={t("users.deleteUser")}
        description={confirmTarget ? t("common.deleteName", { name: confirmTarget.name }) : ""}
        onConfirm={executeDelete}
        onCancel={() => setConfirmTarget(null)}
      />
      <ConfirmDialog
        open={impersonateTarget !== null}
        title={t("users.impersonateUser")}
        description={
          impersonateTarget
            ? t("users.actAsNameYouCanStopAt", { name: impersonateTarget.name })
            : ""
        }
        confirmLabel={t("users.impersonate")}
        confirmVariant="primary"
        onConfirm={executeImpersonate}
        onCancel={() => setImpersonateTarget(null)}
      />
    </AdminPageContainer>
  );
}
