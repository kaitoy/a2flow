/** @module DataRecordDetailPage — One collected record, with who entered each value. */
"use client";

import { Database } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { AdminPageContainer } from "@/components/admin/admin-page-container";
import { AdminPageHeader } from "@/components/admin/admin-page-header";
import { AuditMeta } from "@/components/admin/audit-meta";
import { Breadcrumbs } from "@/components/admin/breadcrumbs";
import { FormLayout } from "@/components/admin/form-layout";
import { FormSkeleton } from "@/components/admin/form-skeleton";
import { DateTime } from "@/components/ui/date-time";
import { DetailItem, DetailList } from "@/components/ui/detail-list";
import { useUserNames, useWorkflowExecutionNames } from "@/hooks/useNames";
import { useT } from "@/i18n/provider";
import {
  type DataRecord,
  type DataSchema,
  getDataRecord,
  getDataSchema,
  listWorkflowTasks,
} from "@/lib/api";
import { formatDataValue } from "@/lib/data-value";

/**
 * Read-only detail of a collected record. Several people may have filled it in,
 * so each value names who entered it, or the tool it came from, when, and in which
 * task.
 */
export default function DataRecordDetailPage() {
  const t = useT();
  const { recordId } = useParams<{ recordId: string }>();
  const [loaded, setLoaded] = useState<{ record: DataRecord; schema: DataSchema } | null>(null);

  const [tasks, setTasks] = useState<Map<string, string>>(new Map());

  useEffect(() => {
    let active = true;
    getDataRecord(recordId)
      .then(async (record) => {
        await Promise.all([
          getDataSchema(record.dataSchemaId).then((schema) => {
            if (active) setLoaded({ record, schema });
          }),
          // The run's own list: looking tasks up across runs is an admin's.
          listWorkflowTasks(record.workflowExecutionId, { limit: 1000 }).then((runTasks) => {
            if (active) setTasks(new Map(runTasks.map((task) => [task.id, task.title])));
          }),
        ]);
      })
      .catch(() => {
        // Failure toast is shown globally by api.ts; what did load stays.
      });
    return () => {
      active = false;
    };
  }, [recordId]);

  const sources = Object.values(loaded?.record.sources ?? {});
  const users = useUserNames(sources.map((s) => s.userId));
  const executionId = loaded?.record.workflowExecutionId;
  const executions = useWorkflowExecutionNames([executionId]);
  const executionName = executionId && (executions.get(executionId) ?? executionId);

  const breadcrumbs = (
    <Breadcrumbs
      items={[
        { label: t("common.home"), href: "/" },
        { label: t("common.collectedData"), href: "/data-records" },
        ...(loaded
          ? [{ label: loaded.schema.name, href: `/data-records?schema=${loaded.schema.id}` }]
          : []),
        { label: loaded ? t("dataRecords.record") : "…" },
      ]}
    />
  );

  if (!loaded) {
    return (
      <AdminPageContainer>
        {breadcrumbs}
        <FormLayout header={<AdminPageHeader icon={Database} />}>
          <FormSkeleton fields={4} />
        </FormLayout>
      </AdminPageContainer>
    );
  }

  const { record, schema } = loaded;
  return (
    <AdminPageContainer>
      {breadcrumbs}
      <FormLayout
        header={<AdminPageHeader title={schema.name} icon={Database} />}
        aside={
          <AuditMeta
            createdBy={record.createdBy}
            updatedBy={record.updatedBy}
            createdAt={record.createdAt}
            updatedAt={record.updatedAt}
          />
        }
      >
        <div className="flex flex-col gap-5 rounded-2xl glass-panel-strong p-6">
          <DetailList singleColumn>
            <DetailItem
              label={t("common.workflowExecution")}
              value={
                <Link
                  href={`/workflow-executions/${record.workflowExecutionId}`}
                  className="text-accent transition-colors hover:underline"
                >
                  {executionName}
                </Link>
              }
            />
            {(schema.fields ?? []).map((field) => {
              const source = record.sources?.[field.key];
              return (
                <DetailItem
                  key={field.key}
                  label={field.label}
                  value={
                    <>
                      <span className="whitespace-pre-wrap">
                        {formatDataValue(record.data?.[field.key], t, field.type)}
                      </span>
                      {source && (
                        <span className="block text-xs font-normal text-on-surface-variant">
                          {t.rich("dataRecords.enteredByUserInTask", {
                            // A tool's value names the tool, not whom the run acted for.
                            user:
                              (field.filledBy === "tool" && source.toolName) ||
                              (users.get(source.userId) ?? source.userId),
                            date: <DateTime value={source.at} />,
                            task: tasks.get(source.taskId) ?? source.taskId,
                          })}
                        </span>
                      )}
                    </>
                  }
                />
              );
            })}
          </DetailList>
        </div>
      </FormLayout>
    </AdminPageContainer>
  );
}
