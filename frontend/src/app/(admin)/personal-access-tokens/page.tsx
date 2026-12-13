/** @module PersonalAccessTokensPage — Admin list of every personal access token (PAT) in the tenant. */
"use client";

import { KeySquare } from "lucide-react";
import { AdminPageContainer } from "@/components/admin/admin-page-container";
import { AdminPageHeader } from "@/components/admin/admin-page-header";
import { Breadcrumbs } from "@/components/admin/breadcrumbs";
import { PersonalAccessTokensSection } from "@/components/admin/personal-access-tokens-section";
import { useT } from "@/i18n/provider";

/**
 * Every personal access token of the tenant, with its owner, for an admin to
 * review and revoke. Tokens are issued from a user's own page instead, where
 * the owner is already chosen.
 */
export default function PersonalAccessTokensPage() {
  const t = useT();
  return (
    <AdminPageContainer>
      <Breadcrumbs
        items={[
          { label: t("common.home"), href: "/" },
          { label: t("common.personalAccessTokens") },
        ]}
      />
      <AdminPageHeader title={t("common.personalAccessTokens")} icon={KeySquare} />
      <p className="text-sm text-on-surface-variant">{t("pat.adminHint")}</p>
      <PersonalAccessTokensSection />
    </AdminPageContainer>
  );
}
