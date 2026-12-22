/**
 * Canonical id of the A2UI basic catalog used across the app.
 *
 * Kept in a dependency-free module so the Redux store and API layer can
 * reference it without importing the `@a2ui/*` renderer stack. Must match the
 * id the `tailwindCatalog` is registered under (`src/components/a2uiCatalog.tsx`)
 * and the `$id` of the catalog `scripts/generate-a2ui-catalog.mjs` writes: the A2UI message
 * processor resolves each `createSurface.catalogId` strictly against the
 * registered catalog ids, so every path that fabricates or defaults a
 * `catalogId` has to agree on this value.
 */
export const A2UI_CATALOG_ID = "https://a2ui.org/specification/v1_0/catalogs/basic/catalog.json";

/**
 * A2UI protocol version the catalog above targets, stamped on every operation the
 * app builds itself. `A2UIMiddleware` stamps the same one on the operations it
 * streams, reading it from the catalog document's `protocolVersion`.
 */
export const A2UI_PROTOCOL_VERSION = "1.0";
