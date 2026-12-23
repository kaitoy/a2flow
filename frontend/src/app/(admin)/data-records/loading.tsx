"use client";

import { Database } from "lucide-react";
import { AdminLoading } from "@/components/admin/admin-loading";
import { useT } from "@/i18n/provider";

/** Route loading fallback for the collected data page. */
export default function Loading() {
  const t = useT();
  return (
    <AdminLoading
      crumbs={[{ label: t("common.collectedData") }]}
      icon={Database}
      title={t("common.collectedData")}
      columns={[t("common.workflowExecution"), t("common.createdAt"), t("common.actions")]}
    />
  );
}
