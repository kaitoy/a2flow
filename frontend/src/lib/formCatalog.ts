/**
 * @module formCatalog — The A2UI basic catalog plus what lets a form call a tool.
 *
 * The agent is offered this catalog (`scripts/generate-a2ui-catalog.mjs` writes it out)
 * and the app draws forms with it (`src/components/a2uiCatalog.tsx`). It keeps the basic
 * catalog's id. Node runs this file as it is, so it imports only packages and uses no
 * TypeScript syntax that needs more than type stripping.
 */
import { AgentFunction } from "@a2ui/web_core";
import { BASIC_FUNCTIONS, basicCatalog, ChoicePickerApi } from "@a2ui/web_core/catalogs/basic/v1";
import { DynamicValueSchema } from "@a2ui/web_core/v1_0";

const TOOL_ARGUMENTS = {
  serverId: { type: "string", description: "Id of the MCP server, from the task's tool_bindings." },
  toolName: { type: "string", description: "Name of the tool on that server." },
  arguments: {
    type: "object",
    description:
      'The tool\'s arguments. Bind what the user enters with {"@path": "/name"}; a ChoicePicker\'s value is a list, so bind its choice with {"@path": "/region/0"}. The tool is not called while an argument is empty.',
  },
  select: {
    type: "string",
    description:
      'JSON Pointer to the part of the tool\'s result to use, such as "/items". The whole result when omitted. It must exist in every result: the value cannot be checked otherwise.',
  },
};

/** The functions a form calls on the server. The app answers them, not a handler here. */
const formFunctions = [
  new AgentFunction({
    name: "checkWithTool",
    returnType: "validationResult",
    description:
      "Checks a value with an MCP tool while the user fills in the form. Use it as the condition of a check, only in a workflow session, and only with a tool whose binding has callable_from_forms: true.",
    schema: {
      type: "object",
      properties: {
        ...TOOL_ARGUMENTS,
        validWhen: {
          type: "string",
          enum: ["truthy", "falsy"],
          default: "truthy",
          description:
            '"truthy": the value is valid when the selected result is not null, false, 0 or empty. "falsy": valid when it is null, false, 0 or empty, as when a search for a taken name finds nothing.',
        },
      },
      required: ["serverId", "toolName", "arguments"],
      additionalProperties: false,
    },
    handler: () => undefined as never,
  }),
  new AgentFunction({
    name: "optionsFromTool",
    returnType: "any",
    description:
      "Lists the options of a ChoicePicker with an MCP tool, again whenever a bound argument changes. Use it only as a ChoicePicker's optionsFrom, only in a workflow session, and only with a tool whose binding has callable_from_forms: true. The selected result must be a list of values or of objects.",
    schema: {
      type: "object",
      properties: {
        ...TOOL_ARGUMENTS,
        valueKey: {
          type: "string",
          default: "value",
          description: "Field of each object that holds the option's value.",
        },
        labelKey: {
          type: "string",
          description: "Field of each object that holds the text to display.",
        },
      },
      required: ["serverId", "toolName", "arguments"],
      additionalProperties: false,
    },
    handler: () => undefined as never,
  }),
];

/** Every function a form may use. */
export const FORM_CATALOG_FUNCTIONS = [...BASIC_FUNCTIONS, ...formFunctions];

const OPTIONS_FROM_DESCRIPTION =
  "A call to optionsFromTool that supplies the options, after any listed in `options`. Set `options` to [] when all come from it.";

/** The basic catalog's ChoicePicker, able to get its options from a tool. */
export const FormChoicePickerApi = {
  ...ChoicePickerApi,
  schema: ChoicePickerApi.schema.extend({
    optionsFrom: DynamicValueSchema.optional().describe(OPTIONS_FROM_DESCRIPTION),
  }),
};

/** The catalog a form is checked against. */
export const formCatalog = basicCatalog.withEntries(
  [...basicCatalog.components.values()].map((component) =>
    component.name === FormChoicePickerApi.name ? FormChoicePickerApi : component
  ),
  FORM_CATALOG_FUNCTIONS
);

/**
 * The catalog as the JSON document the agent is given.
 *
 * `toJson` writes the extended ChoicePicker from its Zod schema, in a layout the backend's
 * A2UI library cannot read, so the basic catalog's own definition is extended instead.
 */
export function formCatalogDocument(): Record<string, unknown> {
  const document = formCatalog.toJson() as { components: Record<string, unknown> };
  const basic = basicCatalog.toJson() as {
    components: { ChoicePicker: { allOf: { properties?: Record<string, unknown> }[] } };
  };
  const picker = basic.components.ChoicePicker;
  const own = picker.allOf.find((part) => part.properties)?.properties;
  if (!own) throw new Error("the basic catalog's ChoicePicker has no properties to extend");
  own.optionsFrom = {
    $ref: "common_types.json#/$defs/DynamicValue",
    description: OPTIONS_FROM_DESCRIPTION,
  };
  document.components.ChoicePicker = picker;
  return document;
}
