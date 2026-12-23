"use client";

import { TableProperties } from "lucide-react";
import { AdminLoading } from "@/components/admin/admin-loading";
import { useT } from "@/i18n/provider";

/** Route loading fallback for the new data schema form. */
export default function Loading() {
  const t = useT();
  return (
    <AdminLoading
      crumbs={[
        { label: t("common.dataSchemas"), href: "/data-schemas" },
        { label: t("common.new") },
      ]}
      icon={TableProperties}
      title={t("dataSchemas.newDataSchema")}
      fields={3}
      form="column"
    />
  );
}
