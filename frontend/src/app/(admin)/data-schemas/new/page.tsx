/** @module NewDataSchemaPage — Admin form for registering a data schema. */
"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { TableProperties } from "lucide-react";
import { useRouter } from "next/navigation";
import { useForm } from "react-hook-form";
import { AdminPageContainer } from "@/components/admin/admin-page-container";
import { AdminPageHeader } from "@/components/admin/admin-page-header";
import { Breadcrumbs } from "@/components/admin/breadcrumbs";
import {
  DataSchemaFields,
  type DataSchemaFormValues,
  dataSchemaFormSchema,
  dataSchemaFormValues,
  toDataSchemaBody,
} from "@/components/admin/data-schema-fields";
import { FormColumn } from "@/components/admin/form-column";
import { AccessDeniedState } from "@/components/ui/access-denied-state";
import { Button } from "@/components/ui/button";
import { useAsyncAction } from "@/hooks/useAsyncAction";
import { useT } from "@/i18n/provider";
import { createDataSchema } from "@/lib/api";
import { Role, useCanWrite } from "@/lib/roles";
import { useAppDispatch } from "@/store/hooks";
import { showToast } from "@/store/toastSlice";

/** Form page registering the shape of the data a workflow collects. */
export default function NewDataSchemaPage() {
  const t = useT();
  const router = useRouter();
  const dispatch = useAppDispatch();
  const canEdit = useCanWrite(Role.ADMIN, Role.DEVELOPER);
  const save = useAsyncAction({ showDone: false });
  const {
    register,
    control,
    setValue,
    handleSubmit,
    formState: { errors },
  } = useForm<DataSchemaFormValues>({
    resolver: zodResolver(dataSchemaFormSchema),
    mode: "onTouched",
    defaultValues: dataSchemaFormValues(),
  });

  async function onSubmit(values: DataSchemaFormValues) {
    try {
      await save.run(async () => {
        await createDataSchema(toDataSchemaBody(values));
        dispatch(showToast({ message: t("dataSchemas.dataSchemaCreated") }));
        router.push("/data-schemas");
      });
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  }

  const breadcrumbItems = [
    { label: t("common.home"), href: "/" },
    { label: t("common.dataSchemas"), href: "/data-schemas" },
    { label: t("common.new") },
  ];

  if (!canEdit) {
    return (
      <AdminPageContainer>
        <Breadcrumbs items={breadcrumbItems} />
        <AccessDeniedState fill="full" />
      </AdminPageContainer>
    );
  }

  return (
    <AdminPageContainer>
      <Breadcrumbs items={breadcrumbItems} />
      <AdminPageHeader title={t("dataSchemas.newDataSchema")} icon={TableProperties} />
      <FormColumn>
        <form
          onSubmit={handleSubmit(onSubmit)}
          className="flex flex-col gap-5 rounded-2xl glass-panel-strong p-6"
        >
          <DataSchemaFields
            register={register}
            control={control}
            setValue={setValue}
            errors={errors}
          />
          <div className="flex gap-2">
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
            <Button type="button" variant="ghost" onClick={() => router.push("/data-schemas")}>
              {t("common.cancel")}
            </Button>
          </div>
        </form>
      </FormColumn>
    </AdminPageContainer>
  );
}
