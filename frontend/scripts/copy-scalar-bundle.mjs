/**
 * Copies the Scalar API reference's browser bundle into
 * `public/scalar/standalone.js`, which `/api-doc` loads.
 *
 * The bundle comes from the installed `@scalar/api-reference`, so its version
 * and integrity hash are the ones `pnpm-lock.yaml` pins. Left to its defaults,
 * Scalar would import the latest release from cdn.jsdelivr.net instead, and
 * whatever that release contains would run on this origin as the admin viewing
 * the page. The file is the one the package's `browser` field names; its
 * `exports` map leaves it out, so it is found next to the package's main entry.
 */
import { copyFileSync, mkdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const mainEntry = createRequire(import.meta.url).resolve('@scalar/api-reference');
const source = join(dirname(mainEntry), 'browser/standalone.js');
const outputPath = join(dirname(fileURLToPath(import.meta.url)), '../public/scalar/standalone.js');

mkdirSync(dirname(outputPath), { recursive: true });
copyFileSync(source, outputPath);
console.log('Copied public/scalar/standalone.js');
