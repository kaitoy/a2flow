/**
 * Writes the A2UI catalog document the agent is told about: the Basic Catalog plus the
 * tool functions of `src/lib/formCatalog.ts`
 * (`src/generated/basic_catalog.json`, read by `createA2UIMiddleware`).
 *
 * The document comes from the installed renderer, not from a2ui.org: the
 * renderer validates every component the agent sends against its own strict
 * schemas, so the catalog the agent sees has to be exactly those schemas.
 * The published document can run ahead of the renderer release -- it gained
 * `List.listStyle`, which `@a2ui/web_core` 0.14/0.15 rejects -- and an agent
 * following it would produce surfaces that fail to render. `Catalog.toJson()`
 * reproduces the published document for the version the renderer implements,
 * and is regenerated on every run so a dependency bump carries the catalog
 * along with it.
 */
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { formCatalogDocument } from '../src/lib/formCatalog.ts';

const outputPath = join(dirname(fileURLToPath(import.meta.url)), '../src/generated/basic_catalog.json');

mkdirSync(dirname(outputPath), { recursive: true });
writeFileSync(outputPath, JSON.stringify(formCatalogDocument(), null, 2));
console.log('Generated src/generated/basic_catalog.json');
