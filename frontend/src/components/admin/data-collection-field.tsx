/** @module DataCollectionField — What data a task template has a person fill in. */
"use client";

import { FormField } from "@/components/admin/form-field";
import { CheckboxGroup } from "@/components/ui/checkbox-group";
import { Select } from "@/components/ui/select";
import { useDataSchemas } from "@/hooks/useDataSchemas";
import { useT } from "@/i18n/provider";

/** The data a task collects. */
export interface DataCollection {
  /** Id of the data schema, or `""` when the task collects none. */
  schemaId: string;
  /** Keys of the schema's fields the task collects; empty for all of them. */
  fieldKeys: string[];
}

/** Props for {@link DataCollectionField}. */
export interface DataCollectionFieldProps {
  /** The current choice. */
  value: DataCollection;
  /** Called with the whole new choice. */
  onChange: (next: DataCollection) => void;
  /** Shows the choice without letting it be changed. */
  disabled?: boolean;
}

/**
 * Picks the data schema a task collects data for, and which of its fields.
 * Choosing another schema starts over with all of its fields.
 */
export function DataCollectionField({
  value,
  onChange,
  disabled = false,
}: DataCollectionFieldProps) {
  const t = useT();
  const schemas = useDataSchemas() ?? [];

  const schema = schemas.find((s) => s.id === value.schemaId);

  return (
    <FormField htmlFor="dataSchemaId" label={t("workflows.dataToCollect")}>
      <Select
        id="dataSchemaId"
        data-testid="task-template-data-schema"
        options={[
          { value: "", label: t("common.none") },
          ...schemas.map((s) => ({ value: s.id, label: s.name })),
        ]}
        value={value.schemaId}
        onChange={(schemaId) => {
          if (schemaId !== value.schemaId) onChange({ schemaId, fieldKeys: [] });
        }}
        disabled={disabled}
      />
      {schema && (
        <fieldset disabled={disabled} className="contents">
          <CheckboxGroup
            name="dataFieldKeys"
            data-testid="task-template-data-field"
            options={(schema.fields ?? []).map((f) => ({ value: f.key, label: f.label }))}
            value={value.fieldKeys}
            onChange={(fieldKeys) => onChange({ ...value, fieldKeys })}
          />
          <p className="text-xs text-on-surface-variant">{t("workflows.dataFieldsHint")}</p>
        </fieldset>
      )}
    </FormField>
  );
}
