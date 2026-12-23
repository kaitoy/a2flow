/** @module useDataSchemas — loads the tenant's data schemas for pickers. */
"use client";

import { useEffect, useState } from "react";
import { type DataSchema, listDataSchemas } from "@/lib/api";

/** Page size for the fetch: the API's maximum, since a picker needs them all. */
const SCHEMA_FETCH_LIMIT = 1000;

/**
 * Load the tenant's data schemas, by name.
 *
 * @returns The schemas, or `null` until they are loaded. A failed fetch surfaces
 * as the global red toast (see `api.ts`) and leaves it `null`.
 */
export function useDataSchemas(): DataSchema[] | null {
  const [schemas, setSchemas] = useState<DataSchema[] | null>(null);

  useEffect(() => {
    let active = true;
    listDataSchemas({ limit: SCHEMA_FETCH_LIMIT, sort: { field: "name", descending: false } })
      .then((loaded) => {
        if (active) setSchemas(loaded);
      })
      .catch(() => {
        // Failure toast is shown globally by api.ts.
      });
    return () => {
      active = false;
    };
  }, []);

  return schemas;
}
