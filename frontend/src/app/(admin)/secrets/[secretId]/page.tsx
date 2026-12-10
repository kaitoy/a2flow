/** @module SecretDetailPage — Admin detail page for a registered secret. */
"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { KeyRound } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { AdminPageContainer } from "@/components/admin/admin-page-container";
import { AdminPageHeader } from "@/components/admin/admin-page-header";
import { AuditMeta, type AuditMetaProps } from "@/components/admin/audit-meta";
import { Breadcrumbs } from "@/components/admin/breadcrumbs";
import { FormLayout } from "@/components/admin/form-layout";
import { FormSkeleton } from "@/components/admin/form-skeleton";
import {
  buildSecretFormSchema,
  emptySecretFormValues,
  SecretFields,
  type SecretFormValues,
  toSecretBody,
} from "@/components/admin/secret-fields";
import { TagPicker } from "@/components/admin/tag-picker";
import { AccessDeniedState } from "@/components/ui/access-denied-state";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { useAsyncAction } from "@/hooks/useAsyncAction";
import { useIsAllTenantsView } from "@/hooks/useIsAllTenantsView";
import { useT } from "@/i18n/provider";
import {
  deleteSecret,
  getSecret,
  isForbiddenError,
  SUPPRESS_FORBIDDEN_TOAST,
  setSecretTags,
  updateSecret,
} from "@/lib/api";
import { sameIds } from "@/lib/ids";
import { Role, useCanWrite, useHasRole } from "@/lib/roles";
import { useAppDispatch } from "@/store/hooks";
import { showToast } from "@/store/toastSlice";

/**
 * Editing allows blank entry values: the API never returns a stored value, so a
 * blank one is the sentinel that keeps it.
 */
const schema = buildSecretFormSchema(false);

/**
 * Detail page of a registered secret: its type and the entry keys it holds
 * (values are write-only). The page is titled with the secret's own name.
 *
 * A viewer with neither the admin nor developer role gets a read-only
 * rendering — reads are open to every authenticated user, but writes need one
 * of those two roles — so the fields show as plain values, with a `local`
 * secret's entries listed by key alone (see {@link SecretFields}'s `readOnly`
 * mode), and Save/Delete are hidden rather than left to fail with a 403 on
 * click. A Vault secret gets the same read-only rendering for anyone but an
 * admin, since every write to one is the admin's alone, and a developer editing
 * a local secret cannot switch it to Vault.
 */
export default function SecretDetailPage() {
  const t = useT();
  const { secretId } = useParams<{ secretId: string }>();
  const router = useRouter();
  const dispatch = useAppDispatch();
  const canWriteSecrets = useCanWrite(Role.ADMIN, Role.DEVELOPER);
  const isAdmin = useHasRole(Role.ADMIN);
  // The stored type, not the watched one: a developer may not edit a Vault
  // secret at all, and cannot switch a local one to Vault in the form.
  const [savedType, setSavedType] = useState<SecretFormValues["type"]>("local");
  const canEdit = canWriteSecrets && (isAdmin || savedType !== "vault");
  const isAllTenantsView = useIsAllTenantsView();
  const [loading, setLoading] = useState(true);
  const [forbidden, setForbidden] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [audit, setAudit] = useState<AuditMetaProps | null>(null);
  // The persisted name, which titles the page. Kept out of the form so the
  // heading names the saved record rather than following every keystroke.
  const [name, setName] = useState("");

  // Tags live outside the form state: the picker is a controlled
  // multi-select rather than a registered input. `savedTagIds` is what the
  // record carried when it loaded, so an untouched selection writes nothing.
  const [tagIds, setTagIds] = useState<string[]>([]);
  const [savedTagIds, setSavedTagIds] = useState<string[]>([]);

  const save = useAsyncAction({ showDone: false });
  const {
    register,
    handleSubmit,
    reset,
    control,
    watch,
    getValues,
    formState: { errors },
  } = useForm({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: emptySecretFormValues(),
  });
  const type = watch("type");

  useEffect(() => {
    getSecret(secretId, SUPPRESS_FORBIDDEN_TOAST)
      .then((secret) => {
        setName(secret.name);
        setSavedType(secret.type);
        setTagIds(secret.tagIds ?? []);
        setSavedTagIds(secret.tagIds ?? []);
        reset({
          name: secret.name,
          description: secret.description ?? "",
          type: secret.type,
          // Values are write-only, so each stored key comes back with a blank
          // value the user may either leave (keeping it) or overwrite.
          entries: (secret.keys ?? []).map((key) => ({ key, value: "" })),
          vaultMount: secret.vaultMount ?? "",
          vaultPath: secret.vaultPath ?? "",
        });
        setAudit({
          createdBy: secret.createdBy,
          updatedBy: secret.updatedBy,
          createdAt: secret.createdAt,
          updatedAt: secret.updatedAt,
          tenantId: isAllTenantsView ? secret.tenantId : undefined,
        });
      })
      .catch((err: unknown) => {
        if (isForbiddenError(err)) {
          setForbidden(true);
          return;
        }
        // Failure toast is shown globally by api.ts; nothing else to do here.
      })
      .finally(() => setLoading(false));
  }, [secretId, reset, isAllTenantsView]);

  async function onSubmit(values: SecretFormValues) {
    try {
      await save.run(async () => {
        await updateSecret(secretId, toSecretBody(values));
        // Tags are a separate sub-resource, so they are only written when
        // the selection actually changed.
        if (!sameIds(tagIds, savedTagIds)) {
          await setSecretTags(secretId, tagIds);
        }
        dispatch(showToast({ message: t("secrets.secretUpdated") }));
        router.push("/secrets");
      });
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  }

  function handleDelete() {
    setConfirmOpen(true);
  }

  async function executeDelete() {
    setConfirmOpen(false);
    try {
      await deleteSecret(secretId);
      router.push("/secrets");
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  }

  const breadcrumbItems = [
    { label: t("common.home"), href: "/" },
    { label: t("common.secrets"), href: "/secrets" },
    // The secret itself is the current page; an ellipsis stands in until its
    // name has loaded.
    { label: name || "…" },
  ];

  if (forbidden) {
    return (
      <AdminPageContainer>
        <Breadcrumbs items={breadcrumbItems} />
        <AccessDeniedState fill="full" />
      </AdminPageContainer>
    );
  }

  if (loading) {
    return (
      <AdminPageContainer>
        <Breadcrumbs items={breadcrumbItems} />
        <FormLayout header={<AdminPageHeader icon={KeyRound} />}>
          <FormSkeleton fields={3} />
        </FormLayout>
      </AdminPageContainer>
    );
  }

  return (
    <AdminPageContainer>
      <Breadcrumbs items={breadcrumbItems} />
      <FormLayout
        header={<AdminPageHeader title={name} icon={KeyRound} />}
        aside={audit && <AuditMeta {...audit} />}
      >
        <form
          onSubmit={handleSubmit(onSubmit)}
          className="flex flex-col gap-5 rounded-2xl glass-panel-strong p-6"
        >
          {canEdit ? (
            <SecretFields
              register={register}
              control={control}
              errors={errors}
              type={type}
              vaultAllowed={isAdmin}
            />
          ) : (
            <SecretFields readOnly values={getValues()} />
          )}

          <TagPicker value={tagIds} onChange={setTagIds} readOnly={!canEdit} />

          <div className="flex gap-2">
            {canEdit && (
              <Button
                data-testid="secret-save"
                type="submit"
                variant="primary"
                disabled={save.inFlight}
                status={save.status}
                pendingLabel={t("common.saving")}
              >
                {t("common.save")}
              </Button>
            )}
            <Button
              data-testid="secret-cancel"
              type="button"
              variant="ghost"
              onClick={() => router.push("/secrets")}
            >
              {canEdit ? t("common.cancel") : t("common.back")}
            </Button>
            {canEdit && (
              <Button
                data-testid="secret-delete"
                type="button"
                variant="danger"
                onClick={handleDelete}
                className="ml-auto"
              >
                {t("common.delete")}
              </Button>
            )}
          </div>
        </form>
      </FormLayout>
      <ConfirmDialog
        open={confirmOpen}
        title={t("secrets.deleteSecret")}
        description={t("secrets.deleteValueAnythingStillReferencingItWill", {
          value: getValues("name"),
        })}
        onConfirm={executeDelete}
        onCancel={() => setConfirmOpen(false)}
      />
    </AdminPageContainer>
  );
}
