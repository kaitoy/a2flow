/**
 * @module SystemSettingsPage — Admin page for the platform-wide system settings.
 *
 * A single record rather than a collection, so there is no create/edit split and
 * no shared `*-fields.tsx`: this page is the only consumer of the shape.
 */
"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Settings2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Controller, useForm, useWatch } from "react-hook-form";
import { z } from "zod";
import { AdminPageContainer } from "@/components/admin/admin-page-container";
import { AdminPageHeader } from "@/components/admin/admin-page-header";
import { AuditMeta, type AuditMetaProps } from "@/components/admin/audit-meta";
import { Breadcrumbs } from "@/components/admin/breadcrumbs";
import {
  CaptchaSettingsFields,
  CLEARED_CAPTCHA_BODY,
  captchaShape,
  EMPTY_CAPTCHA_VALUES,
  refineCaptcha,
  toCaptchaBody,
  toCaptchaFormValues,
} from "@/components/admin/captcha-settings-fields";
import { FormField } from "@/components/admin/form-field";
import { FormLayout } from "@/components/admin/form-layout";
import { FormSkeleton } from "@/components/admin/form-skeleton";
import {
  LlmModeField,
  LlmSettingsFields,
  llmShape,
  toLlmBody,
  toLlmFormValues,
} from "@/components/admin/llm-settings-fields";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Input } from "@/components/ui/input";
import { PasswordInput } from "@/components/ui/password-input";
import { SegmentedControl, type SegmentedOption } from "@/components/ui/segmented-control";
import { zSystemSettingsUpdate } from "@/generated/api/zod.gen";
import { useAsyncAction } from "@/hooks/useAsyncAction";
import { useT } from "@/i18n/provider";
import {
  type CaptchaProvider,
  getSystemSettings,
  type SmtpSecurity,
  SUPPRESS_FORBIDDEN_TOAST,
  type SystemSettings,
  type SystemSettingsUpdate,
  sendSmtpTestEmail,
  updateSystemSettings,
} from "@/lib/api";
import { useAppDispatch } from "@/store/hooks";
import { showToast } from "@/store/toastSlice";

/** How the connection to the relay is secured, in the order operators reach for them. */
const SECURITY_OPTIONS: ReadonlyArray<SegmentedOption<SmtpSecurity>> = [
  { value: "starttls", label: "STARTTLS" },
  { value: "ssl", label: "SSL/TLS" },
  { value: "none", label: "common.none" },
];

/**
 * Check a value the form keeps as a plain string against a generated field
 * schema, skipping the check when it is empty.
 *
 * The generated schemas are all nullish, so an empty input passes them by
 * definition. The form holds these fields as plain strings and decides
 * requiredness itself (see {@link buildSchema}), deferring to the generated
 * schema only for the format constraints.
 */
function validateOptional(
  value: string,
  schema: z.ZodType,
  ctx: z.RefinementCtx,
  path: string
): void {
  if (value === "") return;
  const result = schema.safeParse(value);
  if (!result.success) {
    ctx.addIssue({ code: "custom", path: [path], message: result.error.issues[0].message });
  }
}

/**
 * Build the validation schema, mirroring the merged-result rules the backend
 * applies in `SystemSettingsService`.
 *
 * `passwordSet` is a parameter rather than a form field: whether a password is
 * already stored decides whether leaving the field blank is acceptable, and the
 * value itself is never sent to the client.
 */
function buildSchema(
  passwordSet: boolean,
  captchaSecretSet: boolean,
  savedCaptchaProvider: CaptchaProvider
) {
  return z
    .object({
      smtpEnabled: z.boolean(),
      smtpHost: z.string(),
      smtpPort: z.string(),
      smtpSecurity: z.enum(["none", "starttls", "ssl"]),
      smtpUsername: z.string(),
      smtpPassword: z.string(),
      smtpFromEmail: z.string(),
      smtpFromName: z.string(),
      vaultAddr: z.string(),
      maxTenants: z.string(),
      knowledgeConversionsPerTenant: z.string(),
      privacyPolicyUrl: z.string(),
      defaultTenantLlmMode: z.enum(["system_default", "super_admin", "tenant_admin"]),
      ...llmShape,
      ...captchaShape,
    })
    .superRefine((values, ctx) => {
      validateOptional(values.smtpHost, zSystemSettingsUpdate.shape.smtpHost, ctx, "smtpHost");
      validateOptional(
        values.smtpUsername,
        zSystemSettingsUpdate.shape.smtpUsername,
        ctx,
        "smtpUsername"
      );
      validateOptional(
        values.smtpFromEmail,
        zSystemSettingsUpdate.shape.smtpFromEmail,
        ctx,
        "smtpFromEmail"
      );
      validateOptional(
        values.smtpFromName,
        zSystemSettingsUpdate.shape.smtpFromName,
        ctx,
        "smtpFromName"
      );

      const port = Number(values.smtpPort);
      if (!Number.isInteger(port) || port < 1 || port > 65535) {
        ctx.addIssue({
          code: "custom",
          path: ["smtpPort"],
          message: "systemSettings.portMustBeAWholeNumberBetween",
        });
      }

      if (values.smtpEnabled) {
        if (values.smtpHost === "") {
          ctx.addIssue({
            code: "custom",
            path: ["smtpHost"],
            message: "systemSettings.hostIsRequiredWhenEmailDeliveryIs",
          });
        }
        if (values.smtpFromEmail === "") {
          ctx.addIssue({
            code: "custom",
            path: ["smtpFromEmail"],
            message: "systemSettings.fromAddressIsRequiredWhenEmailDelivery",
          });
        }
      }

      if (values.smtpUsername !== "" && values.smtpPassword === "" && !passwordSet) {
        ctx.addIssue({
          code: "custom",
          path: ["smtpPassword"],
          message: "systemSettings.passwordIsRequiredWhenAUsernameIs",
        });
      }

      validateOptional(values.vaultAddr, zSystemSettingsUpdate.shape.vaultAddr, ctx, "vaultAddr");
      validateOptional(
        values.privacyPolicyUrl,
        zSystemSettingsUpdate.shape.privacyPolicyUrl,
        ctx,
        "privacyPolicyUrl"
      );

      // Empty means "no limit"; otherwise a whole number of at least 1.
      if (values.maxTenants !== "") {
        const max = Number(values.maxTenants);
        if (!Number.isInteger(max) || max < 1) {
          ctx.addIssue({
            code: "custom",
            path: ["maxTenants"],
            message: "systemSettings.maximumNumberOfTenantsMustBeAWhole",
          });
        }
      }

      // Required: a whole number of at least 1.
      const conversions = Number(values.knowledgeConversionsPerTenant);
      if (
        values.knowledgeConversionsPerTenant.trim() === "" ||
        !Number.isInteger(conversions) ||
        conversions < 1
      ) {
        ctx.addIssue({
          code: "custom",
          path: ["knowledgeConversionsPerTenant"],
          message: "systemSettings.documentConversionsPerTenantMustBeAWhole",
        });
      }

      refineCaptcha(
        values,
        { secretSaved: captchaSecretSet, savedProvider: savedCaptchaProvider },
        ctx
      );
    });
}

type FormValues = z.infer<ReturnType<typeof buildSchema>>;

/** The SMTP fields at their defaults, as "Clear SMTP settings" leaves them. */
const EMPTY_SMTP_VALUES = {
  smtpEnabled: false,
  smtpHost: "",
  smtpPort: "587",
  smtpSecurity: "starttls",
  smtpUsername: "",
  smtpPassword: "",
  smtpFromEmail: "",
  smtpFromName: "",
} satisfies Partial<FormValues>;

/**
 * Convert the stored settings into form values. Every field is listed: one
 * left out here would be silently cleared on the next save, since `toBody`
 * sends the whole record.
 */
function toFormValues(settings: Partial<SystemSettings>): FormValues {
  return {
    smtpEnabled: settings.smtpEnabled ?? false,
    smtpHost: settings.smtpHost ?? "",
    smtpPort: String(settings.smtpPort ?? 587),
    smtpSecurity: settings.smtpSecurity ?? "starttls",
    smtpUsername: settings.smtpUsername ?? "",
    smtpPassword: "",
    smtpFromEmail: settings.smtpFromEmail ?? "",
    smtpFromName: settings.smtpFromName ?? "",
    vaultAddr: settings.vaultAddr ?? "",
    maxTenants: settings.maxTenants == null ? "" : String(settings.maxTenants),
    knowledgeConversionsPerTenant: String(settings.knowledgeConversionsPerTenant ?? 2),
    privacyPolicyUrl: settings.privacyPolicyUrl ?? "",
    defaultTenantLlmMode: settings.defaultTenantLlmMode ?? "system_default",
    ...toLlmFormValues(settings),
    ...toCaptchaFormValues(settings),
  };
}

/**
 * Build the PATCH body.
 *
 * Cleared text fields are sent as `null` so clearing one actually clears it,
 * while an untouched password field is omitted entirely — the backend then keeps
 * the ciphertext it already holds.
 */
function toBody(values: FormValues): SystemSettingsUpdate {
  const body: SystemSettingsUpdate = {
    smtpEnabled: values.smtpEnabled,
    smtpHost: values.smtpHost || null,
    smtpPort: Number(values.smtpPort),
    smtpSecurity: values.smtpSecurity,
    smtpUsername: values.smtpUsername || null,
    smtpFromEmail: values.smtpFromEmail || null,
    smtpFromName: values.smtpFromName || null,
    vaultAddr: values.vaultAddr || null,
    maxTenants: values.maxTenants === "" ? null : Number(values.maxTenants),
    knowledgeConversionsPerTenant: Number(values.knowledgeConversionsPerTenant),
    privacyPolicyUrl: values.privacyPolicyUrl || null,
    defaultTenantLlmMode: values.defaultTenantLlmMode,
    ...toLlmBody(values),
    ...toCaptchaBody(values),
  };
  if (values.smtpPassword !== "") {
    body.smtpPassword = values.smtpPassword;
  }
  return body;
}

/**
 * The PATCH body for "Clear SMTP settings": every SMTP field back to its
 * default, delivery disabled, and the stored password explicitly wiped.
 *
 * `vaultAddr` is deliberately absent — it isn't an SMTP field, so it is left
 * untouched. `smtpPassword: null` only reaches the backend through this
 * dedicated action: a blank form field always omits the key instead (see
 * {@link toBody}), so `null` is unambiguously "clear it" here.
 */
const CLEARED_SMTP_BODY: SystemSettingsUpdate = {
  smtpEnabled: false,
  smtpHost: null,
  smtpPort: 587,
  smtpSecurity: "starttls",
  smtpUsername: null,
  smtpPassword: null,
  smtpFromEmail: null,
  smtpFromName: null,
};

/**
 * The platform-wide settings: the SMTP relay notification email is delivered
 * through and the address of the global Vault every tenant without a Vault of
 * its own reads from. Reachable only by `super_admin` — `layout.tsx` blocks every other viewer before this page
 * mounts.
 */
export default function SystemSettingsPage() {
  const t = useT();
  const dispatch = useAppDispatch();
  const [loading, setLoading] = useState(true);
  const [denied, setDenied] = useState(false);
  const [audit, setAudit] = useState<AuditMetaProps | null>(null);
  // Whether a password is stored. Drives both the placeholder and the
  // "username needs a password" rule, since the value itself never arrives.
  const [passwordSet, setPasswordSet] = useState(false);
  // Whether an LLM API key is stored; drives only the placeholder.
  const [llmKeySet, setLlmKeySet] = useState(false);
  // Whether a CAPTCHA secret/API key is stored and which provider owns it.
  const [captchaSecretSet, setCaptchaSecretSet] = useState(false);
  const [savedCaptchaProvider, setSavedCaptchaProvider] = useState<CaptchaProvider>("none");
  const [confirmClearOpen, setConfirmClearOpen] = useState(false);
  const [confirmClearCaptchaOpen, setConfirmClearCaptchaOpen] = useState(false);

  const save = useAsyncAction({ showDone: false });
  const test = useAsyncAction();
  const clear = useAsyncAction({ showDone: false });
  const clearCaptcha = useAsyncAction({ showDone: false });
  const schema = useMemo(
    () => buildSchema(passwordSet, captchaSecretSet, savedCaptchaProvider),
    [passwordSet, captchaSecretSet, savedCaptchaProvider]
  );

  const {
    register,
    handleSubmit,
    reset,
    getValues,
    setValue,
    clearErrors,
    control,
    formState: { errors },
  } = useForm({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: toFormValues({}),
  });

  const captchaProvider = useWatch({ control, name: "captchaProvider" });
  const captchaRecaptchaMode = useWatch({ control, name: "captchaRecaptchaMode" });

  useEffect(() => {
    getSystemSettings(SUPPRESS_FORBIDDEN_TOAST)
      .then((settings) => {
        setPasswordSet(settings.smtpPasswordSet ?? false);
        setLlmKeySet(settings.llmApiKeySet ?? false);
        setCaptchaSecretSet(settings.captchaSecretKeySet ?? false);
        setSavedCaptchaProvider(settings.captchaProvider ?? "none");
        reset(toFormValues(settings));
        setAudit({
          createdBy: settings.createdBy,
          updatedBy: settings.updatedBy,
          createdAt: settings.createdAt,
          updatedAt: settings.updatedAt,
        });
      })
      .catch(() => {
        setDenied(true);
      })
      .finally(() => setLoading(false));
  }, [reset]);

  async function onSubmit(values: FormValues) {
    try {
      await save.run(async () => {
        const saved = await updateSystemSettings(toBody(values));
        setPasswordSet(saved.smtpPasswordSet ?? false);
        setLlmKeySet(saved.llmApiKeySet ?? false);
        setCaptchaSecretSet(saved.captchaSecretKeySet ?? false);
        setSavedCaptchaProvider(saved.captchaProvider ?? "none");
        // The password is write-only, so the field goes back to blank: what is
        // stored is reported by the placeholder, not by the input's value.
        reset(toFormValues(saved));
        dispatch(showToast({ message: t("systemSettings.systemSettingsUpdated") }));
      });
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  }

  async function onSendTest() {
    try {
      await test.run(async () => {
        await sendSmtpTestEmail();
        dispatch(showToast({ message: t("systemSettings.testEmailSent") }));
      });
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  }

  async function executeClear() {
    setConfirmClearOpen(false);
    try {
      await clear.run(async () => {
        const saved = await updateSystemSettings(CLEARED_SMTP_BODY);
        setPasswordSet(saved.smtpPasswordSet ?? false);
        reset({ ...getValues(), ...EMPTY_SMTP_VALUES });
        dispatch(showToast({ message: t("systemSettings.smtpSettingsCleared") }));
      });
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  }

  async function executeClearCaptcha() {
    setConfirmClearCaptchaOpen(false);
    try {
      await clearCaptcha.run(async () => {
        const saved = await updateSystemSettings(CLEARED_CAPTCHA_BODY);
        setCaptchaSecretSet(saved.captchaSecretKeySet ?? false);
        setSavedCaptchaProvider(saved.captchaProvider ?? "none");
        clearErrors(["captchaSiteKey", "captchaSecretKey", "captchaProjectId", "captchaMinScore"]);
        reset({ ...getValues(), ...EMPTY_CAPTCHA_VALUES });
        dispatch(showToast({ message: t("systemSettings.captcha.cleared") }));
      });
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  }

  const breadcrumbItems = [
    { label: t("common.home"), href: "/" },
    { label: t("common.systemSettings") },
  ];
  const header = <AdminPageHeader title={t("common.systemSettings")} icon={Settings2} />;

  if (loading) {
    return (
      <AdminPageContainer>
        <Breadcrumbs items={breadcrumbItems} />
        <FormLayout header={header}>
          <FormSkeleton fields={12} />
        </FormLayout>
      </AdminPageContainer>
    );
  }

  if (denied) {
    return (
      <AdminPageContainer>
        <Breadcrumbs items={breadcrumbItems} />
        <FormLayout header={header}>
          <p className="rounded-2xl glass-panel-strong p-6 text-on-surface-variant">
            {t("systemSettings.theSystemSettingsCouldNotBeLoaded")}
          </p>
        </FormLayout>
      </AdminPageContainer>
    );
  }

  return (
    <AdminPageContainer>
      <Breadcrumbs items={breadcrumbItems} />
      <FormLayout header={header} aside={audit && <AuditMeta {...audit} />}>
        <form
          onSubmit={handleSubmit(onSubmit)}
          className="flex flex-col gap-5 rounded-2xl glass-panel-strong p-6"
        >
          <FormField
            htmlFor="vaultAddr"
            label={t("systemSettings.globalVaultAddress")}
            error={errors.vaultAddr?.message}
          >
            <Input
              id="vaultAddr"
              data-testid="system-settings-vault-addr"
              placeholder={t("common.exampleValue", { value: "https://vault.example.com:8200" })}
              {...register("vaultAddr")}
            />
            <p className="text-xs text-on-surface-variant">
              {t("systemSettings.theHashicorpVaultEveryTenantWithoutA")}
            </p>
          </FormField>

          <hr className="border-outline-variant" />

          <FormField
            htmlFor="maxTenants"
            label={t("systemSettings.maximumNumberOfTenants")}
            error={errors.maxTenants?.message}
          >
            <Input
              id="maxTenants"
              inputMode="numeric"
              data-testid="system-settings-max-tenants"
              {...register("maxTenants")}
            />
            <p className="text-xs text-on-surface-variant">
              {t("systemSettings.leaveEmptyForNoLimitEveryTenantCounts")}
            </p>
          </FormField>

          <hr className="border-outline-variant" />

          <FormField
            htmlFor="knowledgeConversionsPerTenant"
            label={t("systemSettings.documentConversionsPerTenant")}
            error={errors.knowledgeConversionsPerTenant?.message}
          >
            <Input
              id="knowledgeConversionsPerTenant"
              inputMode="numeric"
              {...register("knowledgeConversionsPerTenant")}
            />
            <p className="text-xs text-on-surface-variant">
              {t("systemSettings.documentConversionsPerTenantHint")}
            </p>
          </FormField>

          <hr className="border-outline-variant" />

          <FormField
            htmlFor="privacyPolicyUrl"
            label={t("systemSettings.privacyPolicyUrl")}
            error={errors.privacyPolicyUrl?.message}
          >
            <Input
              id="privacyPolicyUrl"
              placeholder={t("common.exampleValue", { value: "https://example.com/privacy" })}
              {...register("privacyPolicyUrl")}
            />
            <p className="text-xs text-on-surface-variant">
              {t("systemSettings.privacyPolicyUrlHint")}
            </p>
          </FormField>

          <hr className="border-outline-variant" />

          <LlmSettingsFields
            model={register("llmModel")}
            apiKey={register("llmApiKey")}
            apiKeySaved={llmKeySet}
            errors={{
              llmModel: errors.llmModel?.message,
              llmApiKey: errors.llmApiKey?.message,
            }}
          />

          <Controller
            control={control}
            name="defaultTenantLlmMode"
            render={({ field }) => (
              <LlmModeField
                mode={field.value}
                onModeChange={field.onChange}
                withTitle={false}
                label="systemSettings.whoSetsTheLlmForNewTenants"
                hint="systemSettings.aNewTenantStartsWithThisChoiceIncluding"
              />
            )}
          />

          <hr className="border-outline-variant" />

          <CaptchaSettingsFields
            provider={captchaProvider}
            onProviderChange={(value) => {
              const prev = captchaProvider;
              setValue("captchaProvider", value, { shouldDirty: true });
              if (prev !== "none" && value !== "none" && value !== prev) {
                setValue("captchaSiteKey", "", { shouldDirty: true });
                setValue("captchaSecretKey", "", { shouldDirty: true });
              }
              if (prev === "recaptcha_enterprise" && value !== "recaptcha_enterprise") {
                setValue("captchaProjectId", "", { shouldDirty: true });
              }
              clearErrors([
                "captchaSiteKey",
                "captchaSecretKey",
                "captchaProjectId",
                "captchaMinScore",
              ]);
            }}
            siteKey={register("captchaSiteKey")}
            secretKey={register("captchaSecretKey")}
            projectId={register("captchaProjectId")}
            recaptchaMode={captchaRecaptchaMode}
            onRecaptchaModeChange={(value) => {
              setValue("captchaRecaptchaMode", value, { shouldDirty: true });
              clearErrors("captchaMinScore");
            }}
            minScore={register("captchaMinScore")}
            secretSaved={captchaSecretSet}
            savedProvider={savedCaptchaProvider}
            errors={{
              captchaSiteKey: errors.captchaSiteKey?.message,
              captchaSecretKey: errors.captchaSecretKey?.message,
              captchaProjectId: errors.captchaProjectId?.message,
              captchaMinScore: errors.captchaMinScore?.message,
            }}
          />

          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              variant="danger"
              data-testid="system-settings-captcha-clear"
              onClick={() => setConfirmClearCaptchaOpen(true)}
              disabled={clearCaptcha.inFlight}
              status={clearCaptcha.status}
              pendingLabel={t("systemSettings.clearing")}
            >
              {t("systemSettings.captcha.clearButton")}
            </Button>
          </div>

          <hr className="border-outline-variant" />

          <Checkbox
            label={t("systemSettings.sendNotificationsByEmail")}
            {...register("smtpEnabled")}
          />

          <FormField
            htmlFor="smtpHost"
            label={t("systemSettings.smtpHost")}
            error={errors.smtpHost?.message}
          >
            <Input
              id="smtpHost"
              placeholder={t("common.exampleValue", { value: "smtp.example.com" })}
              {...register("smtpHost")}
            />
          </FormField>

          <FormField
            htmlFor="smtpPort"
            label={t("systemSettings.smtpPort")}
            error={errors.smtpPort?.message}
          >
            <Input id="smtpPort" inputMode="numeric" {...register("smtpPort")} />
          </FormField>

          <FormField htmlFor="smtpSecurity" label={t("systemSettings.security")}>
            <Controller
              name="smtpSecurity"
              control={control}
              render={({ field }) => (
                <SegmentedControl
                  options={SECURITY_OPTIONS}
                  value={field.value}
                  onChange={field.onChange}
                  aria-label={t("systemSettings.connectionSecurity")}
                />
              )}
            />
          </FormField>

          <FormField
            htmlFor="smtpUsername"
            label={t("systemSettings.smtpUsername")}
            error={errors.smtpUsername?.message}
          >
            <Input id="smtpUsername" {...register("smtpUsername")} />
            <p className="text-xs text-on-surface-variant">
              {t("systemSettings.leaveEmptyForARelayThatDoes")}
            </p>
          </FormField>

          <FormField
            htmlFor="smtpPassword"
            label={t("systemSettings.smtpPassword")}
            error={errors.smtpPassword?.message}
          >
            <PasswordInput
              id="smtpPassword"
              autoComplete="new-password"
              placeholder={passwordSet ? t("common.savedLeaveEmptyToKeepIt") : ""}
              {...register("smtpPassword")}
            />
          </FormField>

          <FormField
            htmlFor="smtpFromEmail"
            label={t("systemSettings.fromAddress")}
            error={errors.smtpFromEmail?.message}
          >
            <Input
              id="smtpFromEmail"
              placeholder={t("common.exampleValue", { value: "a2flow@example.com" })}
              {...register("smtpFromEmail")}
            />
          </FormField>

          <FormField
            htmlFor="smtpFromName"
            label={t("systemSettings.fromName")}
            error={errors.smtpFromName?.message}
          >
            <Input
              id="smtpFromName"
              placeholder={t("common.exampleValue", { value: "A2Flow" })}
              {...register("smtpFromName")}
            />
          </FormField>

          <div className="flex flex-wrap gap-2">
            <Button
              type="submit"
              data-testid="system-settings-save"
              variant="primary"
              disabled={save.inFlight}
              status={save.status}
              pendingLabel={t("common.saving")}
            >
              {t("common.save")}
            </Button>
            <Button
              type="button"
              variant="ghost"
              onClick={onSendTest}
              data-testid="system-settings-test-email"
              disabled={test.inFlight}
              status={test.status}
              pendingLabel={t("common.sending")}
              doneLabel={t("common.sent")}
            >
              {t("systemSettings.sendTestEmail")}
            </Button>
            <Button
              type="button"
              variant="danger"
              onClick={() => setConfirmClearOpen(true)}
              disabled={clear.inFlight}
              status={clear.status}
              pendingLabel={t("systemSettings.clearing")}
            >
              {t("systemSettings.clearSmtpSettings")}
            </Button>
          </div>
          <p className="text-xs text-on-surface-variant">
            {t.rich("systemSettings.theTestMessageUsesTheEm1Settings", { em1: <em>saved</em> })}
          </p>
        </form>
      </FormLayout>
      <ConfirmDialog
        open={confirmClearOpen}
        title={t("systemSettings.clearSmtpSettings2")}
        description={t("systemSettings.thisClearsTheSmtpHostCredentialsAnd")}
        onConfirm={executeClear}
        onCancel={() => setConfirmClearOpen(false)}
        confirmLabel={t("systemSettings.clear")}
      />
      <ConfirmDialog
        open={confirmClearCaptchaOpen}
        title={t("systemSettings.captcha.clearDialogTitle")}
        description={t("systemSettings.captcha.clearDialogDescription")}
        onConfirm={executeClearCaptcha}
        onCancel={() => setConfirmClearCaptchaOpen(false)}
        confirmLabel={t("systemSettings.clear")}
      />
    </AdminPageContainer>
  );
}
