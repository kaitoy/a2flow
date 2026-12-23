"use client";

import { Database } from "lucide-react";
import { AdminLoading } from "@/components/admin/admin-loading";
import { useT } from "@/i18n/provider";

/** Route loading fallback for the collected record page. */
export default function Loading() {
  const t = useT();
  return (
    <AdminLoading
      crumbs={[{ label: t("common.collectedData"), href: "/data-records" }, { label: "…" }]}
      icon={Database}
      fields={4}
    />
  );
}
