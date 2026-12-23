/** @module DataSchemasPage — Admin list page for the tenant's data schemas. */
"use client";

import { TableProperties } from "lucide-react";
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
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { type ColumnDef, DataTable } from "@/components/ui/data-table";
import { DateTime } from "@/components/ui/date-time";
import { useColumnVisibility } from "@/hooks/useColumnVisibility";
import { useIsAllTenantsView } from "@/hooks/useIsAllTenantsView";
import { useTenantNames, useUserNames } from "@/hooks/useNames";
import { useTableQuery } from "@/hooks/useTableQuery";
import { useT } from "@/i18n/provider";
import { type DataSchema, deleteDataSchema, listDataSchemas } from "@/lib/api";
import { Role, useCanWrite } from "@/lib/roles";

const LIMIT = 20;

/** The list's columns, without the actions only writers get. */
function buildColumns(
  names: Map<string, string>,
  tenantNames: Map<string, string>,
  isAllTenantsView: boolean
): ColumnDef<DataSchema>[] {
  return [
    ...(isAllTenantsView ? [tenantColumn<DataSchema>(tenantNames)] : []),
    idColumn<DataSchema>(),
    {
      header: "common.name" as const,
      sortField: "name",
      filterField: "name",
      visibility: "always",
      cell: (schema) => (
        <Link
          href={`/data-schemas/${schema.id}`}
          data-testid="data-schema-link"
          className="font-medium text-accent transition-colors hover:underline"
        >
          {schema.name}
        </Link>
      ),
    },
    {
      header: "common.description" as const,
      cell: (schema) => schema.description || "—",
    },
    {
      header: "dataSchemas.fields" as const,
      cell: (schema) => (schema.fields ?? []).map((f) => f.label).join(", "),
    },
    {
      header: "common.createdAt" as const,
      sortField: "createdAt",
      visibility: "optional",
      cell: (schema) => <DateTime value={schema.createdAt} className="text-on-surface-variant" />,
    },
    ...auditColumns<DataSchema>(names),
  ];
}

/** Admin list of the data schemas; writes need `admin` or `developer`. */
export default function DataSchemasPage() {
  const t = useT();
  const canEdit = useCanWrite(Role.ADMIN, Role.DEVELOPER);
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
  } = useTableQuery<DataSchema>(listDataSchemas, { limit: LIMIT });
  const names = useUserNames(rows.flatMap((schema) => [schema.createdBy, schema.updatedBy]));
  const isAllTenantsView = useIsAllTenantsView();
  // Only resolved when the Tenant column is actually rendered: the lookup goes
  // through the super_admin-only tenants list, so asking for it as a plain
  // admin spends a request that can only come back 403 — and toasts.
  const tenantNames = useTenantNames(isAllTenantsView ? rows.map((schema) => schema.tenantId) : []);
  const [confirmTarget, setConfirmTarget] = useState<{ id: string; name: string } | null>(null);

  async function executeDelete() {
    if (!confirmTarget) return;
    try {
      await deleteDataSchema(confirmTarget.id);
      setConfirmTarget(null);
      await reload();
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
      setConfirmTarget(null);
    }
  }

  const columns: ColumnDef<DataSchema>[] = [
    ...buildColumns(names, tenantNames, isAllTenantsView),
    ...(canEdit
      ? [
          {
            header: "common.actions" as const,
            noTruncate: true,
            visibility: "always" as const,
            cell: (schema: DataSchema) => (
              <div className="flex justify-center gap-2">
                <DeleteIconButton
                  onClick={() => setConfirmTarget({ id: schema.id, name: schema.name })}
                />
              </div>
            ),
          },
        ]
      : []),
  ];

  const { visibleColumns, options, selected, setSelected, reset, customized } = useColumnVisibility(
    "data-schemas",
    columns
  );

  return (
    <AdminPageContainer>
      <Breadcrumbs
        items={[{ label: t("common.home"), href: "/" }, { label: t("common.dataSchemas") }]}
      />
      <AdminPageHeader
        title={t("common.dataSchemas")}
        icon={TableProperties}
        addHref={canEdit ? "/data-schemas/new" : undefined}
        addLabel={t("dataSchemas.addSchema")}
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
        emptyMessage={t("dataSchemas.noDataSchemasYet")}
        emptyIcon={TableProperties}
        getRowKey={(schema) => schema.id}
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
        title={t("dataSchemas.deleteDataSchema")}
        description={confirmTarget ? t("common.deleteValue", { value: confirmTarget.name }) : ""}
        onConfirm={executeDelete}
        onCancel={() => setConfirmTarget(null)}
      />
    </AdminPageContainer>
  );
}
