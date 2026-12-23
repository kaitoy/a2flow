/** @module DataRecordsPage — The data workflow executions collected, listed across them. */
"use client";

import { Database, Eye, MessageSquareText } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ActionIconButton } from "@/components/admin/action-icon-button";
import { AdminPageContainer } from "@/components/admin/admin-page-container";
import { AdminPageHeader } from "@/components/admin/admin-page-header";
import { auditColumns, idColumn } from "@/components/admin/audit-columns";
import { Breadcrumbs } from "@/components/admin/breadcrumbs";
import { ColumnPicker } from "@/components/admin/column-picker";
import { FormField } from "@/components/admin/form-field";
import { PaginationControls } from "@/components/admin/pagination-controls";
import { type ColumnDef, DataTable } from "@/components/ui/data-table";
import { DateTime } from "@/components/ui/date-time";
import { EmptyState } from "@/components/ui/empty-state";
import { Select } from "@/components/ui/select";
import { useColumnVisibility } from "@/hooks/useColumnVisibility";
import { useDataSchemas } from "@/hooks/useDataSchemas";
import { useUserNames, useWorkflowExecutionNames } from "@/hooks/useNames";
import { useTableQuery } from "@/hooks/useTableQuery";
import { useT } from "@/i18n/provider";
import { type DataField, type DataRecord, type DataSchema, listDataRecords } from "@/lib/api";
import { formatDataValue } from "@/lib/data-value";

/** Page size of the record list. */
const LIMIT = 20;

/** Text can be searched, and a choice picked; other types cannot be filtered on. */
function filterOf(field: DataField): Partial<ColumnDef<DataRecord>> {
  const filterField = `data.${field.key}`;
  if (field.type === "choice") {
    const options = field.options ?? [];
    return {
      filterField,
      filterOp: "eq",
      filterOptions: options.map((o) => ({ label: o, value: o })),
    };
  }
  return field.type === "string" ? { filterField } : {};
}

/** The records of one schema, with a column for each of its fields. */
function DataRecordsTable({ schema, picker }: { schema: DataSchema; picker: React.ReactNode }) {
  const t = useT();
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
  } = useTableQuery<DataRecord>((query) => listDataRecords(schema.id, query), { limit: LIMIT });
  const names = useUserNames(rows.flatMap((r) => [r.createdBy, r.updatedBy]));
  const executionNames = useWorkflowExecutionNames(rows.map((r) => r.workflowExecutionId));

  const columns: ColumnDef<DataRecord>[] = [
    idColumn<DataRecord>(),
    {
      header: "common.workflowExecution",
      visibility: "always",
      cell: (r) => (
        <Link
          href={`/workflow-executions/${r.workflowExecutionId}`}
          className="font-medium text-accent transition-colors hover:underline"
        >
          {executionNames.get(r.workflowExecutionId) ?? r.workflowExecutionId}
        </Link>
      ),
    },
    ...(schema.fields ?? []).map(
      (field): ColumnDef<DataRecord> => ({
        header: `data.${field.key}`,
        label: field.label,
        cell: (r) => formatDataValue(r.data?.[field.key], t, field.type),
        ...filterOf(field),
      })
    ),
    {
      header: "common.createdAt",
      sortField: "createdAt",
      cell: (r) => <DateTime value={r.createdAt} className="text-on-surface-variant" />,
    },
    ...auditColumns<DataRecord>(names),
    {
      header: "common.actions",
      noTruncate: true,
      visibility: "always",
      cell: (r) => (
        <div className="flex justify-center gap-2">
          <ActionIconButton
            icon={Eye}
            label={t("dataRecords.viewRecord")}
            href={`/data-records/${r.id}`}
          />
          <ActionIconButton
            icon={MessageSquareText}
            label={t("common.openWorkflowSession")}
            href={`/workflow-executions/${r.workflowExecutionId}/session`}
          />
        </div>
      ),
    },
  ];
  const { visibleColumns, options, selected, setSelected, reset, customized } = useColumnVisibility(
    `data-records.${schema.id}`,
    columns
  );

  return (
    <>
      <AdminPageHeader
        title={t("common.collectedData")}
        icon={Database}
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
      {picker}
      <DataTable
        columns={visibleColumns}
        rows={rows}
        loading={loading}
        emptyMessage={t("dataRecords.noDataCollectedYet")}
        emptyIcon={Database}
        getRowKey={(r) => r.id}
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
    </>
  );
}

/** Picks the schema, kept in the URL so that a list can be linked to. */
function DataRecordsContent() {
  const t = useT();
  const router = useRouter();
  const requested = useSearchParams().get("schema");
  const schemas = useDataSchemas();

  const schema = schemas?.find((s) => s.id === requested) ?? schemas?.[0];
  if (!schema) {
    return (
      <>
        <AdminPageHeader title={t("common.collectedData")} icon={Database} />
        {schemas && <EmptyState icon={Database} title={t("dataSchemas.noDataSchemasYet")} />}
      </>
    );
  }
  return (
    <DataRecordsTable
      key={schema.id}
      schema={schema}
      picker={
        <div className="mb-4 max-w-sm">
          <FormField htmlFor="schema" label={t("dataRecords.chooseASchema")}>
            <Select
              id="schema"
              data-testid="data-records-schema"
              options={(schemas ?? []).map((s) => ({ value: s.id, label: s.name }))}
              value={schema.id}
              onChange={(id) => router.replace(`/data-records?schema=${encodeURIComponent(id)}`)}
            />
          </FormField>
        </div>
      }
    />
  );
}

/**
 * The records collected for one data schema at a time, one row per workflow
 * execution. A viewer sees the executions they see in the execution list.
 */
export default function DataRecordsPage() {
  const t = useT();
  return (
    <AdminPageContainer>
      <Breadcrumbs
        items={[{ label: t("common.home"), href: "/" }, { label: t("common.collectedData") }]}
      />
      <Suspense>
        <DataRecordsContent />
      </Suspense>
    </AdminPageContainer>
  );
}
