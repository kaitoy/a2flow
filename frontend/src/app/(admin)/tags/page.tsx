/**
 * @module TagsPage — Admin list page for the tenant's tags.
 *
 * Tags are the label vocabulary the taggable resources draw from, so this page
 * is where the vocabulary itself is curated — attaching a tag happens on the
 * record. Writes need `admin` or `developer` (secrets are administered by the
 * former, MCP servers / skills / workflows by the latter, and both need to be
 * able to mint a label); reads stay open, so a viewer with neither role sees
 * the list but neither the Add button nor the per-row Delete. A tag whose
 * **Access control** flag is on is `admin`-only to delete too, so a
 * developer's per-row Delete is hidden for those rows specifically.
 */
"use client";

import { Tags } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { AdminPageContainer } from "@/components/admin/admin-page-container";
import { AdminPageHeader } from "@/components/admin/admin-page-header";
import { auditColumns, idColumn } from "@/components/admin/audit-columns";
import { Breadcrumbs } from "@/components/admin/breadcrumbs";
import { ColumnPicker } from "@/components/admin/column-picker";
import { DeleteIconButton } from "@/components/admin/delete-icon-button";
import { PaginationControls } from "@/components/admin/pagination-controls";
import { tenantColumn } from "@/components/admin/tenant-columns";
import { Chip } from "@/components/ui/chip";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import {
  BOOL_FILTER_OPTIONS,
  boolCell,
  type ColumnDef,
  DataTable,
} from "@/components/ui/data-table";
import { DateTime } from "@/components/ui/date-time";
import { useColumnVisibility } from "@/hooks/useColumnVisibility";
import { useIsAllTenantsView } from "@/hooks/useIsAllTenantsView";
import { useTenantNames, useUserNames } from "@/hooks/useNames";
import { useTableQuery } from "@/hooks/useTableQuery";
import { useT } from "@/i18n/provider";
import { deleteTag, listTags, type Tag } from "@/lib/api";
import { Role, useCanWrite, useHasRole } from "@/lib/roles";
import { resolveTagColor, tagColorLabel } from "@/lib/tag-palette";

const LIMIT = 20;

function buildColumns(
  names: Map<string, string>,
  tenantNames: Map<string, string>,
  isAllTenantsView: boolean
): ColumnDef<Tag>[] {
  return [
    ...(isAllTenantsView ? [tenantColumn<Tag>(tenantNames)] : []),
    idColumn<Tag>(),
    {
      header: "common.name" as const,
      sortField: "name",
      filterField: "name",
      visibility: "always",
      cell: (tag) => (
        <Link
          href={`/tags/${tag.id}`}
          data-testid="tag-link"
          className="font-medium text-accent transition-colors hover:underline"
        >
          {tag.name}
        </Link>
      ),
    },
    {
      header: "common.description" as const,
      cell: (tag) => tag.description || "—",
    },
    {
      header: "tags.preview" as const,
      // The chip is what a tag looks like everywhere else, so the list shows the
      // real thing rather than naming a color the reader has to imagine.
      noTruncate: true,
      cell: (tag) => (
        <Chip label={tag.name} color={resolveTagColor(tag.color)} locked={tag.accessControl} />
      ),
    },
    {
      header: "common.accessControl" as const,
      sortField: "accessControl",
      filterField: "accessControl",
      filterOp: "eq",
      filterOptions: BOOL_FILTER_OPTIONS,
      visibility: "optional",
      className: "text-center",
      cell: (tag) => boolCell(tag.accessControl ?? false),
    },
    {
      header: "common.color" as const,
      sortField: "color",
      visibility: "optional",
      cell: (tag) => (
        <span className="text-on-surface-variant">{tagColorLabel(resolveTagColor(tag.color))}</span>
      ),
    },
    {
      header: "common.createdAt" as const,
      sortField: "createdAt",
      visibility: "optional",
      cell: (tag) => <DateTime value={tag.createdAt} className="text-on-surface-variant" />,
    },
    ...auditColumns<Tag>(names),
  ];
}

export default function TagsPage() {
  const t = useT();
  const canEdit = useCanWrite(Role.ADMIN, Role.DEVELOPER);
  const isAdmin = useHasRole(Role.ADMIN);
  const {
    rows,
    loading,
    refreshing,
    offset,
    sort,
    filters,
    setOffset,
    setSort,
    setFilters,
    reload,
  } = useTableQuery<Tag>(listTags, { limit: LIMIT });
  const names = useUserNames(rows.flatMap((tag) => [tag.createdBy, tag.updatedBy]));
  const isAllTenantsView = useIsAllTenantsView();
  // Only resolved when the Tenant column is actually rendered: the lookup goes
  // through the super_admin-only tenants list, so asking for it as a plain
  // admin spends a request that can only come back 403 — and toasts.
  const tenantNames = useTenantNames(isAllTenantsView ? rows.map((tag) => tag.tenantId) : []);
  const [confirmTarget, setConfirmTarget] = useState<{ id: string; name: string } | null>(null);

  async function executeDelete() {
    if (!confirmTarget) return;
    try {
      await deleteTag(confirmTarget.id);
      setConfirmTarget(null);
      await reload();
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
      setConfirmTarget(null);
    }
  }

  const columns: ColumnDef<Tag>[] = [
    ...buildColumns(names, tenantNames, isAllTenantsView),
    ...(canEdit
      ? [
          {
            header: "common.actions" as const,
            noTruncate: true,
            visibility: "always" as const,
            cell: (tag: Tag) => (
              <div className="flex justify-center gap-2">
                {(isAdmin || !tag.accessControl) && (
                  <DeleteIconButton
                    onClick={() => setConfirmTarget({ id: tag.id, name: tag.name })}
                  />
                )}
              </div>
            ),
          },
        ]
      : []),
  ];

  const { visibleColumns, options, selected, setSelected, reset, customized } = useColumnVisibility(
    "tags",
    columns
  );

  return (
    <AdminPageContainer>
      <Breadcrumbs items={[{ label: t("common.home"), href: "/" }, { label: t("common.tags") }]} />
      <AdminPageHeader
        title={t("common.tags")}
        icon={Tags}
        addHref={canEdit ? "/tags/new" : undefined}
        addLabel={t("tags.addTag")}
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
        emptyMessage={t("tags.noTagsCreatedYet")}
        emptyIcon={Tags}
        getRowKey={(tag) => tag.id}
        sort={sort}
        onSortChange={setSort}
        filters={filters}
        onFilterChange={setFilters}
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
        title={t("tags.deleteTag")}
        description={
          confirmTarget
            ? t("tags.deleteNameItIsRemovedFromEvery", { name: confirmTarget.name })
            : ""
        }
        onConfirm={executeDelete}
        onCancel={() => setConfirmTarget(null)}
      />
    </AdminPageContainer>
  );
}
