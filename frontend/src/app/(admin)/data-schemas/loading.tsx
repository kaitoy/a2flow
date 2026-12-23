"use client";

import { TableProperties } from "lucide-react";
import { AdminLoading } from "@/components/admin/admin-loading";
import { useT } from "@/i18n/provider";

/** Route loading fallback for the data schemas list page. */
export default function Loading() {
  const t = useT();
  return (
    <AdminLoading
      crumbs={[{ label: t("common.dataSchemas") }]}
      icon={TableProperties}
      title={t("common.dataSchemas")}
      addHref="/data-schemas/new"
      addLabel={t("dataSchemas.addSchema")}
      columns={[
        t("common.name"),
        t("common.description"),
        t("dataSchemas.fields"),
        t("common.actions"),
      ]}
    />
  );
}
