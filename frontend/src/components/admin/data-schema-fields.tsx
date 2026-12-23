/**
 * @module DataSchemaFields — Shared schema and field set for the data schema create and edit forms.
 */
"use client";

import {
  type Control,
  Controller,
  type FieldErrors,
  type UseFormRegister,
  type UseFormSetValue,
  useFieldArray,
  useWatch,
} from "react-hook-form";
import { z } from "zod";
import { FormField } from "@/components/admin/form-field";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Select, type SelectOption } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { zDataFieldType, zDataFilledBy, zDataSchemaCreate } from "@/generated/api/zod.gen";
import { useT } from "@/i18n/provider";
import type { DataSchema, DataSchemaCreate } from "@/lib/api";

/** Options of the origin select, translated by `Select` like the types'. */
const FILLED_BY_OPTIONS: SelectOption[] = [
  { value: "form", label: "dataSchemas.filledByForm" },
  { value: "tool", label: "dataSchemas.filledByTool" },
  { value: "submission_time", label: "dataSchemas.filledBySubmissionTime" },
];

/** Options of the type select; the labels are catalog keys, translated by `Select`. */
const TYPE_OPTIONS: SelectOption[] = [
  { value: "string", label: "dataSchemas.typeText" },
  { value: "number", label: "dataSchemas.typeNumber" },
  { value: "boolean", label: "dataSchemas.typeBoolean" },
  { value: "date", label: "dataSchemas.typeDate" },
  { value: "datetime", label: "dataSchemas.typeDatetime" },
  { value: "choice", label: "dataSchemas.typeChoice" },
];

/** Split the options text into its non-empty lines. */
function toOptions(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

const fieldSchema = z
  .object({
    key: z.string().regex(/^[a-z][a-z0-9_]{0,63}$/, "dataSchemas.keyInvalid"),
    label: z.string().trim().min(1, "dataSchemas.labelRequired").max(200),
    type: zDataFieldType,
    filledBy: zDataFilledBy,
    required: z.boolean(),
    // Edited as text, one option per line.
    options: z.string(),
  })
  .superRefine((field, ctx) => {
    const options = toOptions(field.options);
    if (field.type === "choice" && (!options.length || new Set(options).size < options.length)) {
      ctx.addIssue({ code: "custom", path: ["options"], message: "dataSchemas.optionsRequired" });
    }
  });

/** Validation schema shared by the create and edit forms. */
export const dataSchemaFormSchema = zDataSchemaCreate.omit({ fields: true }).extend({
  fields: z
    .array(fieldSchema)
    .min(1)
    .superRefine((fields, ctx) => {
      fields.forEach((field, index) => {
        if (fields.findIndex((other) => other.key === field.key) < index) {
          ctx.addIssue({
            code: "custom",
            path: [index, "key"],
            message: "dataSchemas.duplicateKey",
          });
        }
      });
    }),
});

/** Form values for the data schema create and edit forms. */
export type DataSchemaFormValues = z.input<typeof dataSchemaFormSchema>;

/** A blank field, as **Add field** appends it. */
const BLANK_FIELD: DataSchemaFormValues["fields"][number] = {
  key: "",
  label: "",
  type: "string",
  filledBy: "form",
  required: true,
  options: "",
};

/** Form values for an existing schema, or blank ones for a new schema. */
export function dataSchemaFormValues(schema?: DataSchema): DataSchemaFormValues {
  return {
    name: schema?.name ?? "",
    description: schema?.description ?? "",
    fields: schema?.fields?.map((field) => ({
      key: field.key,
      label: field.label,
      type: field.type ?? "string",
      filledBy: field.filledBy ?? "form",
      required: field.required ?? true,
      options: (field.options ?? []).join("\n"),
    })) ?? [BLANK_FIELD],
  };
}

/** Build the request body; the same one creates and updates a schema. */
export function toDataSchemaBody(values: DataSchemaFormValues): DataSchemaCreate {
  return {
    name: values.name,
    description: values.description || null,
    fields: values.fields.map((field) => ({
      key: field.key,
      label: field.label.trim(),
      type: field.type,
      filledBy: field.filledBy,
      required: field.required,
      options: field.type === "choice" ? toOptions(field.options) : [],
    })),
  };
}

/** Props for {@link DataSchemaFields}. */
export interface DataSchemaFieldsProps {
  /** `register` from the page's `useForm`. */
  register: UseFormRegister<DataSchemaFormValues>;
  /** `control` from the page's `useForm`. */
  control: Control<DataSchemaFormValues>;
  /** `setValue` from the page's `useForm`. */
  setValue: UseFormSetValue<DataSchemaFormValues>;
  /** `formState.errors` from the page's `useForm`. */
  errors: FieldErrors<DataSchemaFormValues>;
  /** Shows everything without letting it be changed, for a viewer who may not write. */
  disabled?: boolean;
}

/** Name, description, and field list of a data schema. */
export function DataSchemaFields({
  register,
  control,
  setValue,
  errors,
  disabled = false,
}: DataSchemaFieldsProps) {
  const t = useT();
  const { fields, append, remove } = useFieldArray({ control, name: "fields" });
  const values = useWatch({ control, name: "fields" });

  /** Change where a field comes from, and its type where the old one no longer fits. */
  function changeOrigin(
    index: number,
    filledBy: DataSchemaFormValues["fields"][number]["filledBy"]
  ) {
    setValue(`fields.${index}.filledBy`, filledBy, { shouldDirty: true });
    const type = values?.[index]?.type;
    if (filledBy === "submission_time") setValue(`fields.${index}.type`, "datetime");
    else if (filledBy === "form" && type === "datetime") setValue(`fields.${index}.type`, "string");
  }

  return (
    <fieldset disabled={disabled} className="contents">
      <FormField htmlFor="name" label={t("common.name")} required error={errors.name?.message}>
        <Input id="name" data-testid="data-schema-name" {...register("name")} />
      </FormField>
      <FormField
        htmlFor="description"
        label={t("common.description")}
        error={errors.description?.message}
      >
        <Textarea id="description" rows={3} {...register("description")} />
      </FormField>

      <div className="flex flex-col gap-3">
        <span className="text-label">
          {t("dataSchemas.fields")} <span className="text-accent">*</span>
        </span>
        {fields.map((field, index) => {
          const id = `fields.${index}` as const;
          const error = errors.fields?.[index];
          const origin = values?.[index]?.filledBy ?? "form";
          return (
            <fieldset
              key={field.id}
              aria-label={t("dataSchemas.fieldNumber", { number: index + 1 })}
              data-testid={`data-schema-field-${index}`}
              className="flex min-w-0 flex-col gap-3 rounded-xl glass-panel p-4"
            >
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <FormField
                  htmlFor={`${id}.label`}
                  label={t("dataSchemas.label")}
                  required
                  error={error?.label?.message}
                >
                  <Input
                    id={`${id}.label`}
                    data-testid={`data-schema-label-${index}`}
                    {...register(`${id}.label`)}
                  />
                </FormField>
                <FormField
                  htmlFor={`${id}.key`}
                  label={t("dataSchemas.key")}
                  required
                  error={error?.key?.message}
                >
                  <Input
                    id={`${id}.key`}
                    data-testid={`data-schema-key-${index}`}
                    className="font-mono"
                    {...register(`${id}.key`)}
                  />
                </FormField>
              </div>
              <FormField htmlFor={`${id}.filledBy`} label={t("dataSchemas.filledBy")}>
                <Select
                  id={`${id}.filledBy`}
                  data-testid={`data-schema-filled-by-${index}`}
                  options={FILLED_BY_OPTIONS}
                  value={origin}
                  onChange={(next) => changeOrigin(index, next as typeof origin)}
                  disabled={disabled}
                />
              </FormField>
              {origin !== "submission_time" && (
                <FormField htmlFor={`${id}.type`} label={t("common.type")}>
                  <Controller
                    control={control}
                    name={`${id}.type`}
                    render={({ field: type }) => (
                      <Select
                        id={`${id}.type`}
                        data-testid={`data-schema-type-${index}`}
                        // Nobody enters a date and time in a form.
                        options={TYPE_OPTIONS.filter(
                          (o) => origin === "tool" || o.value !== "datetime"
                        )}
                        value={type.value}
                        onChange={type.onChange}
                        disabled={disabled}
                      />
                    )}
                  />
                </FormField>
              )}
              {values?.[index]?.type === "choice" && (
                <FormField
                  htmlFor={`${id}.options`}
                  label={t("dataSchemas.options")}
                  required
                  error={error?.options?.message}
                >
                  <Textarea id={`${id}.options`} rows={3} {...register(`${id}.options`)} />
                </FormField>
              )}
              <div className="flex items-center justify-between gap-2">
                {origin === "submission_time" ? (
                  <span />
                ) : (
                  <Checkbox label={t("dataSchemas.required")} {...register(`${id}.required`)} />
                )}
                {!disabled && fields.length > 1 && (
                  <Button
                    type="button"
                    variant="danger"
                    aria-label={t("dataSchemas.removeFieldNumber", { number: index + 1 })}
                    onClick={() => remove(index)}
                  >
                    ✕
                  </Button>
                )}
              </div>
            </fieldset>
          );
        })}
        {!disabled && (
          <div>
            <Button
              type="button"
              variant="secondary"
              onClick={() => append(BLANK_FIELD)}
              data-testid="data-schema-add-field"
            >
              {t("dataSchemas.addField")}
            </Button>
          </div>
        )}
      </div>
    </fieldset>
  );
}
