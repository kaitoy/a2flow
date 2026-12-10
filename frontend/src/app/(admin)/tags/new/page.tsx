/**
 * @module NewTagPage — Admin form for creating a tag.
 *
 * The tenant a tag belongs to is not picked here — it comes from the app bar's
 * tenant picker (`auth.selectedTenantId`), the same tenant every other request
 * already acts as, exactly as the new-user-group form does it.
 */
"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Tags } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { AdminPageContainer } from "@/components/admin/admin-page-container";
import { AdminPageHeader } from "@/components/admin/admin-page-header";
import { Breadcrumbs } from "@/components/admin/breadcrumbs";
import { FormColumn } from "@/components/admin/form-column";
import { TagColorField } from "@/components/admin/tag-color-field";
import {
  emptyTagFormValues,
  TagFields,
  type TagFormValues,
  tagFormSchema,
  toTagCreateBody,
} from "@/components/admin/tag-fields";
import { AccessDeniedState } from "@/components/ui/access-denied-state";
import { Button } from "@/components/ui/button";
import { useAsyncAction } from "@/hooks/useAsyncAction";
import { useT } from "@/i18n/provider";
import { createTag, type TagColor } from "@/lib/api";
import { Role, useCanWrite, useHasRole } from "@/lib/roles";
import { DEFAULT_TAG_COLOR } from "@/lib/tag-palette";
import { useAppDispatch, useAppSelector } from "@/store/hooks";
import { showToast } from "@/store/toastSlice";

export default function NewTagPage() {
  const t = useT();
  const router = useRouter();
  const dispatch = useAppDispatch();
  const [color, setColor] = useState<TagColor>(DEFAULT_TAG_COLOR);
  const isSuperAdminViewer = useHasRole(Role.SUPER_ADMIN);
  const canEdit = useCanWrite(Role.ADMIN, Role.DEVELOPER);
  // Only an admin may turn a tag into an access-control gate; a developer sees
  // the flag as a fixed "No" and the backend would 403 anything else.
  const canSetAccessControl = useHasRole(Role.ADMIN);
  const selectedTenantId = useAppSelector((s) => s.auth.selectedTenantId);
  // A tenant-scoped viewer's own tenant is applied server-side regardless, so
  // only a super admin's app-bar selection is ever meaningful here.
  const tenantMissing = isSuperAdminViewer && selectedTenantId === null;

  const save = useAsyncAction({ showDone: false });
  const {
    register,
    handleSubmit,
    watch,
    formState: { errors },
  } = useForm({
    resolver: zodResolver(tagFormSchema),
    mode: "onTouched",
    defaultValues: emptyTagFormValues(),
  });

  async function onSubmit(values: TagFormValues) {
    try {
      await save.run(async () => {
        await createTag({ ...toTagCreateBody(values), color });
        dispatch(showToast({ message: t("tags.tagCreated") }));
        router.push("/tags");
      });
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  }

  const breadcrumbItems = [
    { label: t("common.home"), href: "/" },
    { label: t("common.tags"), href: "/tags" },
    { label: t("common.new") },
  ];

  // The list page hides the Add button for this viewer, so reaching the form at
  // all means a deep link; refuse it here rather than let the submit 403.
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
      <AdminPageHeader title={t("tags.newTag")} icon={Tags} />

      <FormColumn>
        <form
          onSubmit={handleSubmit(onSubmit)}
          className="flex flex-col gap-5 rounded-2xl glass-panel-strong p-6"
        >
          <TagFields
            register={register}
            errors={errors}
            showPlaceholders
            accessControlValue={canSetAccessControl ? undefined : false}
          />

          <TagColorField value={color} onChange={setColor} previewLabel={watch("name")} />

          {tenantMissing && (
            <p className="text-xs text-error">{t("tags.selectATenantInTheHeaderBefore")}</p>
          )}

          <div className="flex gap-2">
            <Button
              type="submit"
              variant="primary"
              disabled={save.inFlight || tenantMissing}
              status={save.status}
              pendingLabel={t("common.saving")}
              data-testid="tag-save"
            >
              {t("common.save")}
            </Button>
            <Button type="button" variant="ghost" onClick={() => router.push("/tags")}>
              {t("common.cancel")}
            </Button>
          </div>
        </form>
      </FormColumn>
    </AdminPageContainer>
  );
}
