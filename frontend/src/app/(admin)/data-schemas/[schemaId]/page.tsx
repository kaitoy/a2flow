/** @module DataSchemaDetailPage — Admin detail page for an existing data schema. */
"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { TableProperties } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { AdminPageContainer } from "@/components/admin/admin-page-container";
import { AdminPageHeader } from "@/components/admin/admin-page-header";
import { AuditMeta } from "@/components/admin/audit-meta";
import { Breadcrumbs } from "@/components/admin/breadcrumbs";
import {
  DataSchemaFields,
  type DataSchemaFormValues,
  dataSchemaFormSchema,
  dataSchemaFormValues,
  toDataSchemaBody,
} from "@/components/admin/data-schema-fields";
import { FormLayout } from "@/components/admin/form-layout";
import { FormSkeleton } from "@/components/admin/form-skeleton";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { useAsyncAction } from "@/hooks/useAsyncAction";
import { useIsAllTenantsView } from "@/hooks/useIsAllTenantsView";
import { useT } from "@/i18n/provider";
import { type DataSchema, deleteDataSchema, getDataSchema, updateDataSchema } from "@/lib/api";
import { Role, useCanWrite } from "@/lib/roles";
import { useAppDispatch } from "@/store/hooks";
import { showToast } from "@/store/toastSlice";

/**
 * Detail page of a data schema. While something uses it, only some changes
 * to its fields are accepted, which the form says. Everyone may read it, since the collected data is read by
 * it; without `admin` or `developer` its controls are disabled.
 */
export default function DataSchemaDetailPage() {
  const t = useT();
  const { schemaId } = useParams<{ schemaId: string }>();
  const router = useRouter();
  const dispatch = useAppDispatch();
  const canEdit = useCanWrite(Role.ADMIN, Role.DEVELOPER);
  const isAllTenantsView = useIsAllTenantsView();
  const [schema, setSchema] = useState<DataSchema | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const save = useAsyncAction({ showDone: false });
  const {
    register,
    control,
    setValue,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<DataSchemaFormValues>({
    resolver: zodResolver(dataSchemaFormSchema),
    mode: "onTouched",
    defaultValues: dataSchemaFormValues(),
  });

  useEffect(() => {
    getDataSchema(schemaId)
      .then((loaded) => {
        reset(dataSchemaFormValues(loaded));
        setSchema(loaded);
      })
      .catch(() => {
        // Failure toast is shown globally by api.ts; the skeleton stays.
      });
  }, [schemaId, reset]);

  async function onSubmit(values: DataSchemaFormValues) {
    try {
      await save.run(async () => {
        await updateDataSchema(schemaId, toDataSchemaBody(values));
        dispatch(showToast({ message: t("dataSchemas.dataSchemaUpdated") }));
        router.push("/data-schemas");
      });
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  }

  async function executeDelete() {
    setConfirmOpen(false);
    try {
      await deleteDataSchema(schemaId);
      router.push("/data-schemas");
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  }

  const breadcrumbs = (
    <Breadcrumbs
      items={[
        { label: t("common.home"), href: "/" },
        { label: t("common.dataSchemas"), href: "/data-schemas" },
        { label: schema?.name ?? "…" },
      ]}
    />
  );

  if (!schema) {
    return (
      <AdminPageContainer>
        {breadcrumbs}
        <FormLayout header={<AdminPageHeader icon={TableProperties} />}>
          <FormSkeleton fields={3} />
        </FormLayout>
      </AdminPageContainer>
    );
  }

  return (
    <AdminPageContainer>
      {breadcrumbs}
      <FormLayout
        header={<AdminPageHeader title={schema.name} icon={TableProperties} />}
        aside={
          <AuditMeta
            createdBy={schema.createdBy}
            updatedBy={schema.updatedBy}
            createdAt={schema.createdAt}
            updatedAt={schema.updatedAt}
            tenantId={isAllTenantsView ? schema.tenantId : undefined}
          />
        }
      >
        <form
          onSubmit={handleSubmit(onSubmit)}
          className="flex flex-col gap-5 rounded-2xl glass-panel-strong p-6"
        >
          {canEdit && (
            <p className="text-xs text-on-surface-variant">{t("dataSchemas.changesWhileInUse")}</p>
          )}
          <DataSchemaFields
            register={register}
            control={control}
            setValue={setValue}
            errors={errors}
            disabled={!canEdit}
          />
          <div className="flex gap-2">
            {canEdit && (
              <Button
                type="submit"
                variant="primary"
                disabled={save.inFlight}
                status={save.status}
                pendingLabel={t("common.saving")}
                data-testid="data-schema-save"
              >
                {t("common.save")}
              </Button>
            )}
            <Button type="button" variant="ghost" onClick={() => router.push("/data-schemas")}>
              {canEdit ? t("common.cancel") : t("common.back")}
            </Button>
            {canEdit && (
              <Button
                type="button"
                variant="danger"
                onClick={() => setConfirmOpen(true)}
                className="ml-auto"
                data-testid="data-schema-delete"
              >
                {t("common.delete")}
              </Button>
            )}
          </div>
        </form>
      </FormLayout>
      <ConfirmDialog
        open={confirmOpen}
        title={t("dataSchemas.deleteDataSchema")}
        description={t("common.deleteValue", { value: schema.name })}
        onConfirm={executeDelete}
        onCancel={() => setConfirmOpen(false)}
      />
    </AdminPageContainer>
  );
}
