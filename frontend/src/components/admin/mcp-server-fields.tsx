/**
 * @module McpServerFields — Shared schema and field set for the MCP server
 * create and edit forms.
 *
 * Both forms edit the same record through the same transport-discriminated
 * shape, so the schema, the empty/reset values, the request-body builder, and
 * the fields themselves live here rather than being duplicated per page.
 */
"use client";

import type { EditorView } from "@codemirror/view";
import { FileCode, Globe, Terminal } from "lucide-react";
import { useMemo } from "react";
import type { Control, FieldErrors, UseFormRegister } from "react-hook-form";
import { Controller, useWatch } from "react-hook-form";
import { z } from "zod";
import { FormField } from "@/components/admin/form-field";
import {
  KeyValueEditor,
  type KeyValuePair,
  pairsToRecord,
} from "@/components/admin/key-value-editor";
import { ReadOnlyField } from "@/components/admin/read-only-field";
import { ScriptTestPanel } from "@/components/admin/script-test-panel";
import { nonEmpty, StringListEditor } from "@/components/admin/string-list-editor";
import { CodeEditor } from "@/components/ui/code-editor";
import { Input } from "@/components/ui/input";
import { SegmentedControl, type SegmentedOption } from "@/components/ui/segmented-control";
import { Textarea } from "@/components/ui/textarea";
import {
  zMcpCommand,
  zMcpServerCreate,
  zMcpTransport,
  zScriptLanguage,
} from "@/generated/api/zod.gen";
import { useT } from "@/i18n/provider";
import { getActiveTranslator } from "@/i18n/translate";
import type { McpServer, McpServerCreate } from "@/lib/api";
import { EMPTY_VALUE, formatChoice, formatLines, formatPairs } from "@/lib/read-only-display";
import { lintJavaScript, lintPython } from "@/lib/script-lint";

/**
 * Run a generated field schema against a value that the form keeps as a plain
 * string, reporting the first failure on `path`.
 *
 * The generated `url` schema is nullish, so a hidden empty input would pass
 * it even though the active transport requires a value. The form therefore
 * holds it as a plain string and checks requiredness itself, then defers to
 * the generated schema for the format constraints.
 */
function validateRequired(
  value: string,
  schema: z.ZodType,
  ctx: z.RefinementCtx,
  path: string,
  emptyMessage: string
): void {
  if (value === "") {
    ctx.addIssue({ code: "custom", path: [path], message: emptyMessage });
    return;
  }
  const result = schema.safeParse(value);
  if (!result.success) {
    ctx.addIssue({ code: "custom", path: [path], message: result.error.issues[0].message });
  }
}

/**
 * Validation schema shared by the create and edit forms: the generated
 * constraints, with `headers`/`env` edited as ordered key/value pair lists and
 * the per-transport requiredness enforced the way the backend enforces it
 * against a merged PATCH.
 */
export const mcpServerFormSchema = z
  .object({
    name: zMcpServerCreate.shape.name,
    description: z.string(),
    transport: zMcpTransport,
    url: z.string(),
    headers: z.array(z.object({ key: z.string(), value: z.string() })),
    command: zMcpCommand,
    args: z.array(z.string()),
    env: z.array(z.object({ key: z.string(), value: z.string() })),
    language: zScriptLanguage,
    source: z.string(),
    packages: z.array(z.string()),
  })
  .superRefine((values, ctx) => {
    if (values.transport === "streamable_http") {
      validateRequired(values.url, zMcpServerCreate.shape.url, ctx, "url", "admin.urlIsRequired");
    }
    if (values.transport === "script") {
      validateRequired(
        values.source,
        zMcpServerCreate.shape.source,
        ctx,
        "source",
        "admin.sourceIsRequired"
      );
    }
  });

/** Form values for the MCP server create and edit forms. */
export type McpServerFormValues = z.infer<typeof mcpServerFormSchema>;

/**
 * The selectable transports. Module-level so the editable control and the
 * read-only label resolution share one list, and so the control is not handed a
 * fresh array literal on every render.
 */
const TRANSPORT_OPTIONS: ReadonlyArray<SegmentedOption<McpServerFormValues["transport"]>> = [
  { value: "streamable_http", label: "Streamable HTTP", icon: Globe },
  { value: "stdio", label: "stdio", icon: Terminal },
  { value: "script", label: "admin.script", icon: FileCode },
];

/**
 * Every transport a stored server can have, for read-only display: the
 * selectable ones plus `builtin`, which only A2Flow's own server carries and
 * nobody can choose.
 */
const TRANSPORT_LABELS: ReadonlyArray<{ value: McpServerFormValues["transport"]; label: string }> =
  [...TRANSPORT_OPTIONS, { value: "builtin", label: "admin.builtIn" }];

/** The launchers a stdio server may be started with. See {@link TRANSPORT_OPTIONS}. */
const COMMAND_OPTIONS: ReadonlyArray<SegmentedOption<McpServerFormValues["command"]>> = [
  { value: "npx", label: "npx" },
  { value: "uvx", label: "uvx" },
];

/** The languages a script server may be written in. See {@link TRANSPORT_OPTIONS}. */
const LANGUAGE_OPTIONS: ReadonlyArray<SegmentedOption<McpServerFormValues["language"]>> = [
  { value: "python", label: "Python" },
  { value: "javascript", label: "JavaScript" },
];

/**
 * Short label for a server's transport, as shown in a badge.
 *
 * @param transport - The server's transport.
 * @returns `HTTP`, `stdio`, `Script`, or the translated "Built-in".
 */
export function mcpTransportLabel(transport: McpServer["transport"]): string {
  if (transport === "stdio") return "stdio";
  if (transport === "script") return "Script";
  if (transport === "builtin") return getActiveTranslator()("admin.builtIn");
  return "HTTP";
}

/**
 * One-line summary of where a server is reached: its URL, its stdio command
 * line, or the language of its script.
 *
 * @param server - The registered server.
 * @returns The summary text.
 */
export function mcpServerEndpoint(server: McpServer): string {
  if (server.transport === "stdio") return [server.command, ...(server.args ?? [])].join(" ");
  if (server.transport === "script") {
    return getActiveTranslator()("admin.valueScript", {
      value: formatChoice(LANGUAGE_OPTIONS, server.language ?? "python"),
    });
  }
  return server.url ?? "";
}

/** Blank form values, used as the create form's fallback and the edit form's reset base. */
export function emptyMcpServerFormValues(): McpServerFormValues {
  return {
    name: "",
    description: "",
    transport: "streamable_http",
    url: "",
    headers: [] as KeyValuePair[],
    command: "npx",
    args: [],
    env: [] as KeyValuePair[],
    language: "python",
    source: "",
    packages: [],
  };
}

/**
 * Build the request body for the active transport, dropping the other
 * transport's fields entirely so a PATCH that switches transport lets the
 * backend clear the stale ones.
 *
 * @param values - Current form values.
 * @returns The `POST`/`PATCH` body for the registered server.
 */
export function toMcpServerBody(values: McpServerFormValues): McpServerCreate {
  if (values.transport === "streamable_http") {
    return {
      name: values.name,
      description: values.description || null,
      transport: "streamable_http",
      url: values.url,
      headers: pairsToRecord(values.headers),
    };
  }
  if (values.transport === "script") {
    return {
      name: values.name,
      description: values.description || null,
      transport: "script",
      language: values.language,
      source: values.source,
      packages: nonEmpty(values.packages),
      env: pairsToRecord(values.env),
    };
  }
  return {
    name: values.name,
    description: values.description || null,
    transport: "stdio",
    command: values.command,
    args: nonEmpty(values.args),
    env: pairsToRecord(values.env),
  };
}

/** Props for the editable rendering of {@link McpServerFields}. */
export interface McpServerEditableFieldsProps {
  /** `register` from the page's `useForm`. */
  register: UseFormRegister<McpServerFormValues>;
  /** `control` from the page's `useForm`, for the pair/list editors. */
  control: Control<McpServerFormValues>;
  /** `formState.errors` from the page's `useForm`. */
  errors: FieldErrors<McpServerFormValues>;
  /** Currently selected transport, watched by the page so the fields re-render. */
  transport: McpServerFormValues["transport"];
  /** Whether to show input placeholders (the create form does, the edit form does not). */
  showPlaceholders?: boolean;
}

/** Props for the read-only rendering of {@link McpServerFields}. */
export interface McpServerReadOnlyFieldsProps {
  /** Renders every field as a value instead of a control. */
  readOnly: true;
  /** The values to display, e.g. the edit form's `getValues()`. */
  values: McpServerFormValues;
}

/**
 * Props for {@link McpServerFields}: either the form handles to edit with, or
 * the values to display. A read-only rendering has no control to register
 * against and no errors to report, so the two shapes are kept apart rather than
 * left as optional props that only make sense in one mode.
 */
export type McpServerFieldsProps =
  | ({ readOnly?: false } & McpServerEditableFieldsProps)
  | McpServerReadOnlyFieldsProps;

/**
 * Note shown under the header and environment editors about secret references,
 * including the Google-token variant a Google Cloud MCP server needs.
 */
function SecretReferenceHint() {
  const t = useT();
  return (
    <p className="mt-1 text-xs text-on-surface-variant">
      {t("admin.valuesMayReferenceOneEntryOfA")}
    </p>
  );
}

/** Note shown under the script editor about which functions become tools, per language. */
function ScriptConventionHint({ language }: { language: McpServerFormValues["language"] }) {
  const t = useT();
  return (
    <p className="mt-1 text-xs text-on-surface-variant">
      {language === "python"
        ? t("admin.everyTopLevelFunctionWhoseNameDoes")
        : t("admin.everyExportedFunctionWhoseNameDoesNot")}{" "}
      {t("admin.importFromTheStandardLibraryOrThe")}
    </p>
  );
}

/**
 * The script's source in a code editor, highlighted and linted for the
 * language currently selected on the form. Python linting also sends the
 * declared packages, which lift the standard-library-only import check.
 */
function ScriptSourceEditor({
  control,
  invalid,
}: {
  control: Control<McpServerFormValues>;
  invalid: boolean;
}) {
  const [language, packages] = useWatch({ control, name: ["language", "packages"] });
  // Keyed on the joined list so the lint source keeps its identity, and the
  // editor its marks, until the packages actually change.
  const declared = nonEmpty(packages).join("\n");
  const lint = useMemo(
    () =>
      language === "python"
        ? (view: EditorView) => lintPython(view, declared ? declared.split("\n") : [])
        : lintJavaScript,
    [language, declared]
  );
  return (
    <Controller
      control={control}
      name="source"
      render={({ field }) => (
        <CodeEditor
          id="source"
          labelledBy="source-label"
          value={field.value}
          onChange={field.onChange}
          language={language}
          lint={lint}
          invalid={invalid}
        />
      )}
    />
  );
}

/** Note shown under the arguments editor about referencing this server's own env vars. */
function EnvArgReferenceHint() {
  const t = useT();
  return (
    <p className="mt-1 text-xs text-on-surface-variant">
      {t("admin.anArgumentMayReuseThisServersOwn")}
    </p>
  );
}

/**
 * The transport-specific part of {@link McpServerFieldValues}: the built-in
 * server's note, a remote server's URL and headers, or a local server's launch
 * fields and environment.
 */
function ConnectionFieldValues({ values }: { values: McpServerFormValues }) {
  const t = useT();
  if (values.transport === "builtin") {
    return <p className="text-sm text-on-surface-variant">{t("admin.builtInServerNote")}</p>;
  }
  if (values.transport === "streamable_http") {
    return (
      <>
        <FormField htmlFor="url" label="URL" required>
          <ReadOnlyField>{values.url || EMPTY_VALUE}</ReadOnlyField>
        </FormField>

        <FormField htmlFor="headers" label={t("admin.httpHeaders")}>
          <ReadOnlyField className="whitespace-pre-wrap">
            {formatLines(formatPairs(values.headers))}
          </ReadOnlyField>
        </FormField>
      </>
    );
  }
  return (
    <>
      {values.transport === "stdio" ? (
        <>
          <FormField htmlFor="command" label={t("admin.command")} required>
            <ReadOnlyField>{formatChoice(COMMAND_OPTIONS, values.command)}</ReadOnlyField>
          </FormField>

          <FormField htmlFor="args" label={t("common.arguments")}>
            <ReadOnlyField className="whitespace-pre-wrap">
              {formatLines(nonEmpty(values.args))}
            </ReadOnlyField>
          </FormField>
        </>
      ) : (
        <>
          <FormField htmlFor="language" label={t("admin.language")} required>
            <ReadOnlyField>{formatChoice(LANGUAGE_OPTIONS, values.language)}</ReadOnlyField>
          </FormField>

          <FormField htmlFor="source" label={t("admin.source")} required>
            {values.source ? (
              <ReadOnlyField as="div">
                <CodeEditor
                  id="source"
                  labelledBy="source-label"
                  value={values.source}
                  language={values.language}
                  readOnly
                />
              </ReadOnlyField>
            ) : (
              <ReadOnlyField>{EMPTY_VALUE}</ReadOnlyField>
            )}
          </FormField>

          <FormField htmlFor="packages" label={t("admin.packages")}>
            <ReadOnlyField className="whitespace-pre-wrap">
              {formatLines(nonEmpty(values.packages))}
            </ReadOnlyField>
          </FormField>
        </>
      )}

      <FormField htmlFor="env" label={t("admin.environmentVariables")}>
        <ReadOnlyField className="whitespace-pre-wrap">
          {formatLines(formatPairs(values.env))}
        </ReadOnlyField>
      </FormField>
    </>
  );
}

/**
 * The same fields as values on a recessed surface, for a viewer who may see the
 * server but not edit it, and for everyone on the built-in server, which shows
 * a note in place of connection fields it does not have.
 *
 * The hints the editable fields carry are all about *how to type a value in*
 * (secret and env-var reference syntax, how `args` is passed to the process), so
 * they are dropped here — the stored values already show whatever references
 * they use.
 */
function McpServerFieldValues({ values }: { values: McpServerFormValues }) {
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

      <FormField htmlFor="transport" label={t("common.transport")} required>
        <ReadOnlyField>{formatChoice(TRANSPORT_LABELS, values.transport)}</ReadOnlyField>
      </FormField>

      <ConnectionFieldValues values={values} />
    </>
  );
}

/**
 * Name, transport switch, and the transport-specific fields of a registered
 * MCP server: URL plus HTTP headers for a remote server, command and arguments
 * for one launched over stdio, or language, source, and packages for a script —
 * the last two with environment variables. A script also gets a {@link ScriptTestPanel}
 * to try its tools before saving.
 *
 * Pass `readOnly` with the current `values` to render the same fields as plain
 * values instead, for a viewer whose role cannot write MCP servers.
 */
export function McpServerFields(props: McpServerFieldsProps) {
  const t = useT();
  if (props.readOnly) {
    return <McpServerFieldValues values={props.values} />;
  }
  const { register, control, errors, transport, showPlaceholders = false } = props;

  return (
    <>
      <FormField htmlFor="name" label={t("common.name")} required error={errors.name?.message}>
        <Input
          id="name"
          placeholder={showPlaceholders ? t("admin.eGWebSearch") : undefined}
          {...register("name")}
        />
      </FormField>

      <FormField
        htmlFor="description"
        label={t("common.description")}
        error={errors.description?.message}
      >
        <Textarea
          id="description"
          rows={4}
          placeholder={showPlaceholders ? t("admin.whatThisServerIsForOptional") : undefined}
          {...register("description")}
        />
      </FormField>

      <FormField htmlFor="transport" label={t("common.transport")} required>
        <Controller
          control={control}
          name="transport"
          render={({ field }) => (
            <SegmentedControl
              aria-label={t("common.transport")}
              options={TRANSPORT_OPTIONS}
              value={field.value}
              onChange={field.onChange}
            />
          )}
        />
      </FormField>

      {transport === "streamable_http" ? (
        <>
          <FormField htmlFor="url" label="URL" required error={errors.url?.message}>
            <Input
              id="url"
              placeholder={
                showPlaceholders
                  ? t("common.exampleValue", { value: "https://mcp.example.com/mcp" })
                  : undefined
              }
              {...register("url")}
            />
          </FormField>

          <FormField htmlFor="headers" label={t("admin.httpHeaders")}>
            <Controller
              control={control}
              name="headers"
              render={({ field }) => (
                <KeyValueEditor
                  name="headers"
                  pairs={field.value}
                  onChange={field.onChange}
                  keyPlaceholder={t("common.exampleValue", { value: "Authorization" })}
                  valuePlaceholder={t("common.exampleValue", { value: "Bearer …" })}
                />
              )}
            />
            <SecretReferenceHint />
          </FormField>
        </>
      ) : (
        <>
          {transport === "stdio" ? (
            <>
              <FormField htmlFor="command" label={t("admin.command")} required>
                <Controller
                  control={control}
                  name="command"
                  render={({ field }) => (
                    <SegmentedControl
                      aria-label={t("admin.command")}
                      options={COMMAND_OPTIONS}
                      value={field.value}
                      onChange={field.onChange}
                    />
                  )}
                />
                <p className="mt-1 text-xs text-on-surface-variant">
                  {t("admin.launchedAsAChildProcessOfThe")}
                </p>
              </FormField>

              <FormField htmlFor="args" label={t("common.arguments")}>
                <Controller
                  control={control}
                  name="args"
                  render={({ field }) => (
                    <StringListEditor
                      name="args"
                      values={field.value}
                      onChange={field.onChange}
                      placeholder={t("common.exampleValue", { value: "-y" })}
                      addLabel={t("admin.addArgument")}
                    />
                  )}
                />
                <p className="mt-1 text-xs text-on-surface-variant">
                  {t("admin.oneEntryPerArgumentInOrderPassed")}
                </p>
                <EnvArgReferenceHint />
              </FormField>
            </>
          ) : (
            <>
              <FormField htmlFor="language" label={t("admin.language")} required>
                <Controller
                  control={control}
                  name="language"
                  render={({ field }) => (
                    <>
                      <SegmentedControl
                        aria-label={t("admin.language")}
                        options={LANGUAGE_OPTIONS}
                        value={field.value}
                        onChange={field.onChange}
                      />
                      <ScriptConventionHint language={field.value} />
                    </>
                  )}
                />
              </FormField>

              <FormField
                htmlFor="source"
                label={t("admin.source")}
                required
                error={errors.source?.message}
              >
                <ScriptSourceEditor control={control} invalid={Boolean(errors.source)} />
              </FormField>

              <FormField htmlFor="packages" label={t("admin.packages")}>
                <Controller
                  control={control}
                  name="packages"
                  render={({ field }) => (
                    <StringListEditor
                      name="packages"
                      values={field.value}
                      onChange={field.onChange}
                      placeholder={t("common.exampleValue", { value: "boto3==1.40.0" })}
                      addLabel={t("admin.addPackage")}
                    />
                  )}
                />
                <p className="mt-1 text-xs text-on-surface-variant">
                  {t("admin.installedBeforeTheScriptRunsAPip")}
                </p>
              </FormField>
            </>
          )}

          <FormField htmlFor="env" label={t("admin.environmentVariables")}>
            <Controller
              control={control}
              name="env"
              render={({ field }) => (
                <KeyValueEditor
                  name="env"
                  pairs={field.value}
                  onChange={field.onChange}
                  keyPlaceholder={t("common.exampleValue", { value: "API_KEY" })}
                  valuePlaceholder="…"
                />
              )}
            />
            <SecretReferenceHint />
          </FormField>

          {transport === "script" && <ScriptTestPanel control={control} />}
        </>
      )}
    </>
  );
}
