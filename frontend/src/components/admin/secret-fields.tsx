/**
 * @module SecretFields — Shared schema and field set for the secret create and
 * edit forms.
 *
 * Both forms edit the same record through the same type-discriminated shape, so
 * the schema, the empty/reset values, the request-body builder, and the fields
 * themselves live here rather than being duplicated per page.
 *
 * A secret holds a map of entries the way a Vault KV path does, so `local`
 * secrets are edited as a key/value list. Values are write-only: the API never
 * returns them, so on the edit form every row starts blank and a blank value
 * means "keep the stored one" — the sentinel the backend's PATCH understands.
 */
"use client";

import type { Control, FieldErrors, UseFormRegister } from "react-hook-form";
import { Controller } from "react-hook-form";
import { z } from "zod";
import { FormField } from "@/components/admin/form-field";
import {
  KeyValueEditor,
  type KeyValuePair,
  pairsToRecord,
} from "@/components/admin/key-value-editor";
import { ReadOnlyField } from "@/components/admin/read-only-field";
import { Input } from "@/components/ui/input";
import { SegmentedControl, type SegmentedOption } from "@/components/ui/segmented-control";
import { Textarea } from "@/components/ui/textarea";
import { zSecretCreate } from "@/generated/api/zod.gen";
import { useT } from "@/i18n/provider";
import type { SecretCreate } from "@/lib/api";
import { EMPTY_VALUE, formatChoice, formatLines } from "@/lib/read-only-display";

/** Charset a secret entry key must use, mirroring the backend's slug rule. */
const ENTRY_KEY_PATTERN = /^[a-zA-Z0-9._-]+$/;

/**
 * Build the validation schema shared by both forms.
 *
 * The generated schema marks the per-type fields nullish with a minimum length,
 * so a hidden empty input would fail validation. The form instead keeps them as
 * plain strings and enforces the per-type requiredness itself, mirroring the
 * backend's shape validation against a merged PATCH.
 *
 * @param requireEntryValues - Whether every entry must carry a value. The
 *   create form requires them; the edit form does not, because a blank value
 *   there keeps the stored one.
 * @returns The zod schema for the form values.
 */
export function buildSecretFormSchema(requireEntryValues: boolean) {
  return z
    .object({
      name: zSecretCreate.shape.name,
      description: z.string(),
      type: zSecretCreate.shape.type,
      entries: z.array(z.object({ key: z.string(), value: z.string().max(8192) })),
      vaultMount: z.string().max(256),
      vaultPath: z.string().max(1024),
    })
    .superRefine((values, ctx) => {
      if (values.type === "local") {
        validateEntries(values.entries, ctx, requireEntryValues);
        return;
      }
      for (const field of ["vaultMount", "vaultPath"] as const) {
        if (values[field] === "") {
          ctx.addIssue({
            code: "custom",
            path: [field],
            message: "admin.requiredForAVaultSecret",
          });
        }
      }
    });
}

/**
 * Report the first problem with the entry rows of a `local` secret.
 *
 * @param entries - Current entry rows.
 * @param ctx - Refinement context the issue is reported on.
 * @param requireValues - Whether a blank value is an error.
 */
function validateEntries(
  entries: KeyValuePair[],
  ctx: z.RefinementCtx,
  requireValues: boolean
): void {
  const named = entries.filter((entry) => entry.key.trim() !== "");
  if (named.length === 0) {
    ctx.addIssue({
      code: "custom",
      path: ["entries"],
      message: "admin.atLeastOneEntryIsRequired",
    });
    return;
  }
  const keys = named.map((entry) => entry.key.trim());
  if (new Set(keys).size !== keys.length) {
    ctx.addIssue({ code: "custom", path: ["entries"], message: "admin.keysMustBeUnique" });
    return;
  }
  if (keys.some((key) => !ENTRY_KEY_PATTERN.test(key))) {
    ctx.addIssue({
      code: "custom",
      path: ["entries"],
      message: "admin.keysMayUseLettersDigitsAndOnly",
    });
    return;
  }
  if (requireValues && named.some((entry) => entry.value === "")) {
    ctx.addIssue({
      code: "custom",
      path: ["entries"],
      message: "admin.everyEntryRequiresAValue",
    });
  }
}

/** Form values for the secret create and edit forms. */
export type SecretFormValues = z.infer<ReturnType<typeof buildSecretFormSchema>>;

/**
 * The storage backings a secret may use. Module-level so the editable control
 * and the read-only label resolution share one list, and so the control is not
 * handed a fresh array literal on every render.
 */
const SECRET_TYPE_OPTIONS: ReadonlyArray<SegmentedOption<SecretFormValues["type"]>> = [
  { value: "local", label: "admin.localEncrypted" },
  { value: "vault", label: "HashiCorp Vault" },
];

/** Blank form values, used as the create form's fallback and the edit form's reset base. */
export function emptySecretFormValues(): SecretFormValues {
  return {
    name: "",
    description: "",
    type: "local",
    entries: [{ key: "", value: "" }],
    vaultMount: "",
    vaultPath: "",
  };
}

/**
 * Build the request body for the active type, dropping the other type's fields
 * entirely so a PATCH that switches type lets the backend clear the stale ones.
 *
 * @param values - Current form values.
 * @returns The `POST`/`PATCH` body for the secret.
 */
export function toSecretBody(values: SecretFormValues): SecretCreate {
  if (values.type === "local") {
    return {
      name: values.name,
      description: values.description || null,
      type: "local",
      entries: pairsToRecord(values.entries),
    };
  }
  return {
    name: values.name,
    description: values.description || null,
    type: "vault",
    vaultMount: values.vaultMount,
    vaultPath: values.vaultPath,
  };
}

/** Props for the editable rendering of {@link SecretFields}. */
export interface SecretEditableFieldsProps {
  /** `register` from the page's `useForm`. */
  register: UseFormRegister<SecretFormValues>;
  /** `control` from the page's `useForm`, for the entry editor. */
  control: Control<SecretFormValues>;
  /** `formState.errors` from the page's `useForm`. */
  errors: FieldErrors<SecretFormValues>;
  /** Currently selected type, watched by the page so the fields re-render. */
  type: SecretFormValues["type"];
  /** Whether to show input placeholders (the create form does, the edit form does not). */
  showPlaceholders?: boolean;
  /**
   * Whether the viewer may choose the HashiCorp Vault type. Only an admin may
   * write a Vault secret, so for anyone else the type shows as a value with a
   * note saying why, rather than a switch whose Vault side would fail to save.
   * Defaults to `true`.
   */
  vaultAllowed?: boolean;
}

/** Props for the read-only rendering of {@link SecretFields}. */
export interface SecretReadOnlyFieldsProps {
  /** Renders every field as a value instead of a control. */
  readOnly: true;
  /** The values to display, e.g. the edit form's `getValues()`. */
  values: SecretFormValues;
}

/**
 * Props for {@link SecretFields}: either the form handles to edit with, or the
 * values to display. A read-only rendering has no control to register against
 * and no errors to report, so the two shapes are kept apart rather than left as
 * optional props that only make sense in one mode.
 */
export type SecretFieldsProps =
  | ({ readOnly?: false } & SecretEditableFieldsProps)
  | SecretReadOnlyFieldsProps;

/**
 * The same fields as values on a recessed surface, for a viewer who may see the
 * secret but not edit it.
 *
 * Entries list their **keys only**: the API never returns a stored value, so
 * there is nothing else to show — the edit form's blank value column exists to
 * *set* a new one, which is exactly what this viewer may not do.
 */
function SecretFieldValues({ values }: { values: SecretFormValues }) {
  const t = useT();
  return (
    <>
      <FormField htmlFor="name" label={t("common.name")} required>
        <ReadOnlyField>{values.name || EMPTY_VALUE}</ReadOnlyField>
      </FormField>

      <FormField htmlFor="description" label={t("common.description")}>
        <ReadOnlyField className="whitespace-pre-wrap">
          {values.description || EMPTY_VALUE}
        </ReadOnlyField>
      </FormField>

      <FormField htmlFor="type" label={t("common.type")} required>
        <ReadOnlyField>{formatChoice(SECRET_TYPE_OPTIONS, values.type)}</ReadOnlyField>
      </FormField>

      {values.type === "local" ? (
        <FormField htmlFor="entries" label={t("admin.entries")} required>
          <ReadOnlyField className="whitespace-pre-wrap">
            {formatLines(
              values.entries.map((entry) => entry.key.trim()).filter((key) => key !== "")
            )}
          </ReadOnlyField>
        </FormField>
      ) : (
        <>
          <FormField htmlFor="vaultMount" label={t("admin.vaultMount")} required>
            <ReadOnlyField>{values.vaultMount || EMPTY_VALUE}</ReadOnlyField>
          </FormField>
          <FormField htmlFor="vaultPath" label={t("admin.vaultPath")} required>
            <ReadOnlyField>{values.vaultPath || EMPTY_VALUE}</ReadOnlyField>
          </FormField>
        </>
      )}
    </>
  );
}

/**
 * Name, type switch, and the type-specific fields of a secret: the key/value
 * entries of a locally encrypted secret, or the mount and path of a Vault KV
 * reference whose keys are read live from Vault.
 *
 * Pass `readOnly` with the current `values` to render the same fields as plain
 * values instead, for a viewer whose role cannot write secrets — or cannot
 * write this one, a Vault secret being the admin's alone. Pass
 * `vaultAllowed={false}` to keep a non-admin's editable form on the local type.
 */
export function SecretFields(props: SecretFieldsProps) {
  const t = useT();
  if (props.readOnly) {
    return <SecretFieldValues values={props.values} />;
  }
  const { register, control, errors, type, showPlaceholders = false, vaultAllowed = true } = props;

  return (
    <>
      <FormField htmlFor="name" label={t("common.name")} required error={errors.name?.message}>
        <Input
          id="name"
          placeholder={showPlaceholders ? t("admin.eGAwsCredentials") : undefined}
          {...register("name")}
        />
        <p className="mt-1 text-xs text-on-surface-variant">
          {t.rich("admin.oneEntryIsReferencedAsSecretName", { code1: <code>name/key</code> })}
        </p>
      </FormField>

      <FormField
        htmlFor="description"
        label={t("common.description")}
        error={errors.description?.message}
      >
        <Textarea
          id="description"
          rows={4}
          placeholder={showPlaceholders ? t("admin.whatThisSecretIsForOptional") : undefined}
          {...register("description")}
        />
      </FormField>

      <FormField htmlFor="type" label={t("common.type")} required>
        {vaultAllowed ? (
          <Controller
            control={control}
            name="type"
            render={({ field }) => (
              <SegmentedControl
                aria-label={t("admin.secretType")}
                options={SECRET_TYPE_OPTIONS}
                value={field.value}
                onChange={field.onChange}
              />
            )}
          />
        ) : (
          <>
            <ReadOnlyField>{formatChoice(SECRET_TYPE_OPTIONS, type)}</ReadOnlyField>
            <p
              className="mt-1 text-xs text-on-surface-variant"
              data-testid="secret-vault-admin-only"
            >
              {t("admin.onlyAnAdminCanRegisterAVaultSecret")}
            </p>
          </>
        )}
      </FormField>

      {type === "local" ? (
        <FormField
          htmlFor="entries"
          label={t("admin.entries")}
          required
          error={errors.entries?.message}
        >
          <Controller
            control={control}
            name="entries"
            render={({ field }) => (
              <KeyValueEditor
                name="entries"
                pairs={field.value}
                onChange={field.onChange}
                valueType="password"
                keyPlaceholder={t("common.exampleValue", { value: "AWS_ACCESS_KEY_ID" })}
                valuePlaceholder={
                  showPlaceholders
                    ? t("admin.valueStoredEncrypted")
                    : t("common.savedLeaveEmptyToKeepIt")
                }
              />
            )}
          />
          <p className="mt-1 text-xs text-on-surface-variant">
            {showPlaceholders
              ? t("admin.eachValueIsEncryptedBeforeItIs")
              : t("admin.valuesAreNeverReturnedByTheApi")}
          </p>
        </FormField>
      ) : (
        <>
          <FormField
            htmlFor="vaultMount"
            label={t("admin.vaultMount")}
            required
            error={errors.vaultMount?.message}
          >
            <Input
              id="vaultMount"
              placeholder={
                showPlaceholders ? t("common.exampleValue", { value: "secret" }) : undefined
              }
              {...register("vaultMount")}
            />
          </FormField>
          <FormField
            htmlFor="vaultPath"
            label={t("admin.vaultPath")}
            required
            error={errors.vaultPath?.message}
          >
            <Input
              id="vaultPath"
              placeholder={
                showPlaceholders ? t("common.exampleValue", { value: "myapp/aws" }) : undefined
              }
              {...register("vaultPath")}
            />
            <p className="mt-1 text-xs text-on-surface-variant">
              {t("admin.everyKeyStoredAtThisKvV2")}
            </p>
          </FormField>
        </>
      )}
    </>
  );
}
