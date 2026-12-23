"use client";

import { TableProperties } from "lucide-react";
import { AdminLoading } from "@/components/admin/admin-loading";
import { useT } from "@/i18n/provider";

/** Route loading fallback for the data schema detail page. */
export default function Loading() {
  const t = useT();
  return (
    <AdminLoading
      crumbs={[{ label: t("common.dataSchemas"), href: "/data-schemas" }, { label: "…" }]}
      icon={TableProperties}
      fields={3}
    />
  );
}
