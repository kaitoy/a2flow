import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import { sampleFromJsonSchema, sampleObjectTextFromJsonSchema } from "./json-schema-sample";

/** A schema together with the skeleton it should give. */
interface Case {
  schema: Record<string, unknown>;
  sample: unknown;
}

/** A schema with no children. */
const leaf: fc.Arbitrary<Case> = fc.oneof(
  fc.constantFrom<Case[]>(
    { schema: { type: "string" }, sample: "" },
    { schema: { type: "integer" }, sample: 0 },
    { schema: { type: "number" }, sample: 0 },
    { schema: { type: "boolean" }, sample: false },
    { schema: { type: "null" }, sample: null },
    { schema: { type: ["string", "null"] }, sample: "" },
    { schema: { type: ["null", "integer"] }, sample: 0 },
    { schema: { type: "array" }, sample: [] },
    { schema: {}, sample: null }
  ),
  fc.jsonValue().map((value) => ({ schema: { const: value }, sample: value })),
  // An author's default beats the type's placeholder.
  fc.jsonValue().map((value) => ({ schema: { type: "string", default: value }, sample: value })),
  fc
    .array(fc.jsonValue(), { minLength: 1 })
    .map((values) => ({ schema: { enum: values }, sample: values[0] }))
);

/** Any schema this module models, shallow enough to be walked in full. */
const { schemaCase } = fc.letrec<{ schemaCase: Case }>((tie) => ({
  schemaCase: fc.oneof(
    { maxDepth: 3 },
    leaf,
    // Every property, required or not, and with or without `type: object`.
    fc
      .tuple(
        fc.dictionary(fc.string(), tie("schemaCase"), { maxKeys: 4, noNullPrototype: true }),
        fc.boolean()
      )
      .map(([cases, typed]) => ({
        schema: {
          ...(typed ? { type: "object" } : {}),
          required: Object.keys(cases).slice(0, 1),
          properties: mapValues(cases, (c) => c.schema),
        },
        sample: mapValues(cases, (c) => c.sample),
      })),
    // One element, so the item shape is visible.
    tie("schemaCase").map((item) => ({
      schema: { type: "array", items: item.schema },
      sample: [item.sample],
    })),
    fc
      .tuple(
        fc.constantFrom("allOf", "anyOf", "oneOf"),
        fc.array(tie("schemaCase"), { minLength: 1, maxLength: 3 })
      )
      .map(([combinator, branches]) => ({
        schema: { [combinator]: branches.map((b) => b.schema) },
        sample: branches[0].sample,
      }))
  ),
}));

/** Map an object's values, keeping even a `__proto__` key as a plain one. */
function mapValues<T, U>(object: Record<string, T>, fn: (value: T) => U): Record<string, U> {
  return Object.fromEntries(Object.entries(object).map(([key, value]) => [key, fn(value)]));
}

/** Write a name as one segment of a `$ref`'s JSON Pointer. */
function pointerSegment(name: string): string {
  return encodeURIComponent(name.replaceAll("~", "~0").replaceAll("/", "~1"));
}

describe("sampleFromJsonSchema", () => {
  it("fills in every part of a schema it models", () =>
    fc.assert(
      fc.property(schemaCase, ({ schema, sample }) => {
        expect(sampleFromJsonSchema(schema)).toEqual(sample);
      })
    ));

  it("follows a $ref into the same document, whatever the definition is called", () =>
    fc.assert(
      fc.property(fc.string({ unit: "grapheme" }), schemaCase, (name, { schema, sample }) => {
        const document = {
          $defs: Object.fromEntries([[name, schema]]),
          type: "array",
          items: { $ref: `#/$defs/${pointerSegment(name)}` },
        };
        expect(sampleFromJsonSchema(document)).toEqual([sample]);
      }),
      {
        examples: [
          ["a/b~c%d", { schema: { type: "string" }, sample: "" }],
          ["~1", { schema: { type: "string" }, sample: "" }],
        ],
      }
    ));

  it("yields null for a $ref it cannot resolve, and for a non-schema", () => {
    expect(sampleFromJsonSchema({ $ref: "#/$defs/Node" })).toBeNull();
    expect(sampleFromJsonSchema({ $ref: "https://example.com/other.json#/A" })).toBeNull();
    expect(sampleFromJsonSchema("not a schema")).toBeNull();
    expect(sampleFromJsonSchema(null)).toBeNull();
  });

  it("stops rather than hanging on a $ref that points back at itself", () => {
    const sample = sampleFromJsonSchema({
      $defs: { Node: { type: "object", properties: { child: { $ref: "#/$defs/Node" } } } },
      $ref: "#/$defs/Node",
    });
    expect(sample).toBeTypeOf("object");
    expect(JSON.stringify(sample)).toContain('"child"');
  });

  it("stops rather than hanging on a schema that nests without end", () => {
    type Nested = { type: string; properties: { child: Nested | { type: string } } };
    const leafSchema = { type: "string" };
    let schema: Nested = { type: "object", properties: { child: leafSchema } };
    for (let i = 0; i < 50; i += 1) {
      schema = { type: "object", properties: { child: schema } };
    }
    const sample = sampleFromJsonSchema(schema) as Record<string, unknown>;
    // One object per level from 0 through MAX_DEPTH, then the walk gives up.
    let node: unknown = sample;
    for (let i = 0; i <= 8; i += 1) {
      expect(node).toBeTypeOf("object");
      node = (node as Record<string, unknown>).child;
    }
    expect(node).toBeNull();
  });
});

describe("sampleObjectTextFromJsonSchema", () => {
  /** JSON made of schema keywords in the wrong places: what a careless server may advertise. */
  const { anySchema } = fc.letrec<{ anySchema: unknown }>((tie) => ({
    anySchema: fc.oneof(
      { maxDepth: 4 },
      fc.jsonValue({ maxDepth: 1 }),
      fc.record(
        {
          $ref: fc.oneof(
            fc.string(),
            fc.string().map((path) => `#/${path}`)
          ),
          type: fc.oneof(
            fc.constantFrom("object", "array", "string", "null", "tuple"),
            tie("anySchema")
          ),
          properties: fc.oneof(
            fc.dictionary(fc.string(), tie("anySchema"), { maxKeys: 3 }),
            tie("anySchema")
          ),
          items: tie("anySchema"),
          enum: tie("anySchema"),
          oneOf: fc.oneof(fc.array(tie("anySchema"), { maxLength: 3 }), tie("anySchema")),
        },
        { requiredKeys: [] }
      )
    ),
  }));

  it("gives a JSON object for any schema, however malformed", () =>
    fc.assert(
      fc.property(anySchema, (schema) => {
        const sample: unknown = JSON.parse(sampleObjectTextFromJsonSchema(schema));
        expect(sample).toBeTypeOf("object");
        expect(sample).not.toBeNull();
        expect(Array.isArray(sample)).toBe(false);
      }),
      // The last two made the walk throw, and lose the property.
      {
        examples: [
          [undefined],
          [{ type: "string" }],
          [{ $ref: "#/%" }],
          [JSON.parse('{"properties":{"__proto__":{"type":"string"}}}')],
        ],
      }
    ));

  it("returns pretty-printed JSON", () => {
    expect(
      sampleObjectTextFromJsonSchema({
        type: "object",
        properties: { total: { type: "integer" } },
      })
    ).toBe('{\n  "total": 0\n}');
  });
});
