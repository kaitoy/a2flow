/** @module TenantSwitcher — Header control letting a Super Admin pick which tenant to act as. */
"use client";

import { useEffect, useState } from "react";
import { Select } from "@/components/ui/select";
import { useT } from "@/i18n/provider";
import { listTenants, type Tenant } from "@/lib/api";
import { Role, useHasRole } from "@/lib/roles";
import {
  ALL_TENANTS_SENTINEL,
  SELECTED_TENANT_STORAGE_KEY,
  setSelectedTenantId,
} from "@/store/authSlice";
import { useAppDispatch, useAppSelector } from "@/store/hooks";

/** Persist a tenant selection to localStorage, ignoring privacy-mode write failures. */
function persistSelection(tenantId: string | null): void {
  try {
    if (tenantId) {
      window.localStorage.setItem(SELECTED_TENANT_STORAGE_KEY, tenantId);
    } else {
      window.localStorage.removeItem(SELECTED_TENANT_STORAGE_KEY);
    }
  } catch {
    // Ignore -- privacy-mode browsers may throw on localStorage writes.
  }
}

/**
 * Tenant picker rendered in the app header for a signed-in Super Admin.
 *
 * A Super Admin has no tenant of their own, but nearly every resource
 * (agent skills, workflows, secrets, MCP servers, workflow executions, chat)
 * belongs to one — so this lets them pick which tenant to "act as." The
 * selection is sent as the `X-Tenant-Id` header on every API request (see
 * `lib/api.ts`), remembered across reloads, and auto-selects the first
 * available tenant the first time a Super Admin signs in (or if a previously
 * persisted tenant no longer exists). Renders nothing for any other viewer.
 *
 * An explicit change from the dropdown reloads the page: every admin list
 * page fetches its data once on mount with no dependency on the selected
 * tenant, so without a reload an already-open page (e.g. Agent Skills) would
 * keep showing the previous tenant's rows -- correct once refreshed, but
 * silently stale until then. A full reload is the simplest way to make every
 * open page's data match the newly selected tenant. The initial auto-select
 * doesn't reload: nothing has been displayed yet, so there's no stale data to
 * invalidate.
 *
 * The tenant *list* itself is re-fetched whenever `tenants.version` in Redux
 * changes, not just on mount -- tenant CRUD pages dispatch `tenantsChanged()`
 * on success so this picker (which lives in the persistent admin layout and
 * therefore doesn't remount on client-side navigation) reflects new/renamed/
 * deleted tenants without requiring a reload.
 *
 * A leading "All tenants" option (`ALL_TENANTS_SENTINEL`) lets a Super Admin
 * browse every tenant's data at once -- read-only: the backend rejects any
 * create/update/delete while it's selected (see `dependencies.auth`). Once
 * explicitly chosen, it is never overwritten by the auto-select fallback.
 */
export function TenantSwitcher() {
  const t = useT();
  const isSuperAdmin = useHasRole(Role.SUPER_ADMIN);
  const dispatch = useAppDispatch();
  const selectedTenantId = useAppSelector((s) => s.auth.selectedTenantId);
  const tenantsVersion = useAppSelector((s) => s.tenants.version);
  const [tenants, setTenants] = useState<Tenant[]>([]);

  // biome-ignore lint/correctness/useExhaustiveDependencies: tenantsVersion is a bump counter that re-triggers the fetch, not a data dependency
  useEffect(() => {
    if (!isSuperAdmin) return;
    // Every tenant, not the API's default first page of 20: a selection missing
    // from the list is reset by the effect below.
    // ponytail: one page of the API's maximum (1000), paginate past that many tenants.
    listTenants({ limit: 1000 })
      .then(setTenants)
      .catch(() => {});
  }, [isSuperAdmin, tenantsVersion]);

  useEffect(() => {
    if (!isSuperAdmin || tenants.length === 0) return;
    if (selectedTenantId === ALL_TENANTS_SENTINEL) return;
    if (selectedTenantId && tenants.some((t) => t.id === selectedTenantId)) return;
    const fallback = tenants.find((t) => t.enabled) ?? tenants[0];
    dispatch(setSelectedTenantId(fallback.id));
    persistSelection(fallback.id);
  }, [isSuperAdmin, tenants, selectedTenantId, dispatch]);

  if (!isSuperAdmin) return null;

  return (
    <Select
      aria-label={t("admin.actingTenant")}
      data-testid="tenant-switcher"
      value={selectedTenantId ?? ""}
      disabled={tenants.length === 0}
      onChange={(next) => {
        persistSelection(next || null);
        dispatch(setSelectedTenantId(next || null));
        window.location.reload();
      }}
      options={
        tenants.length === 0
          ? [{ value: "", label: t("admin.noTenants") }]
          : [
              { value: ALL_TENANTS_SENTINEL, label: t("admin.allTenants") },
              ...tenants.map((tenant) => ({
                value: tenant.id,
                label: tenant.displayName,
              })),
            ]
      }
      className="w-auto min-w-32"
    />
  );
}
