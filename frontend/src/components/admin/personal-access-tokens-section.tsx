/**
 * @module PersonalAccessTokensSection — Lists personal access tokens (PAT),
 * issues one, and revokes them. Used on the profile page (the user's own
 * tokens), on a user's admin detail page (that user's tokens), and on the
 * admin Personal Access Tokens page (every token of the tenant).
 */
"use client";

import { KeySquare } from "lucide-react";
import { useCallback, useMemo, useState } from "react";
import { CopyableField } from "@/components/admin/copyable-field";
import { DeleteIconButton } from "@/components/admin/delete-icon-button";
import { FormField } from "@/components/admin/form-field";
import { PaginationControls } from "@/components/admin/pagination-controls";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { type ColumnDef, DataTable } from "@/components/ui/data-table";
import { DateTime } from "@/components/ui/date-time";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { SectionCard } from "@/components/ui/section-card";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { PatResource } from "@/generated/api/types.gen";
import { useAsyncAction } from "@/hooks/useAsyncAction";
import { useUserNames } from "@/hooks/useNames";
import { useTableQuery } from "@/hooks/useTableQuery";
import { useT } from "@/i18n/provider";
import {
  createPersonalAccessToken,
  deletePersonalAccessToken,
  type ListQuery,
  listPersonalAccessTokens,
  type PatAccess,
  type PersonalAccessToken,
} from "@/lib/api";

/** Every resource a token can be granted, in the backend's order. */
const RESOURCES = Object.values(PatResource);

/** What a scope row can be set to; `none` leaves the resource out. */
type ScopeChoice = PatAccess | "none";

/** Options of each scope row's segmented control. */
const SCOPE_OPTIONS = [
  { value: "none", label: "pat.access.none" },
  { value: "read", label: "pat.access.read" },
  { value: "write", label: "pat.access.write" },
] as const;

/** Props for {@link PersonalAccessTokensSection}. */
export interface PersonalAccessTokensSectionProps {
  /**
   * List only this user's tokens and issue new ones to them. Omitted, every
   * token the caller may see is listed, with an Owner column, and none can be
   * issued here.
   */
  userId?: string;
  /** Offer the Issue token button; only takes effect with {@link userId}. */
  canIssue?: boolean;
}

/** Page size of the token list. */
const LIMIT = 20;

/**
 * A section card listing personal access tokens, with a revoke button on each
 * row and, when allowed, a dialog issuing a new one. A freshly issued token is
 * shown once, in a dialog with a Copy button: it can never be read again.
 */
export function PersonalAccessTokensSection({
  userId,
  canIssue = false,
}: PersonalAccessTokensSectionProps) {
  const t = useT();
  // A list spanning several users needs to say whose each token is.
  const showOwner = !userId;
  const issueTo = canIssue ? userId : undefined;
  const fetcher = useCallback(
    (query: ListQuery) =>
      listPersonalAccessTokens({
        ...query,
        filters: [
          ...(query.filters ?? []),
          ...(userId ? [{ field: "userId", op: "eq", value: userId }] : []),
        ],
      }),
    [userId]
  );
  const { rows, loading, offset, setOffset, reload } = useTableQuery<PersonalAccessToken>(fetcher, {
    limit: LIMIT,
  });
  const owners = useUserNames(showOwner ? rows.map((r) => r.userId) : []);
  const [issuing, setIssuing] = useState(false);
  const [issued, setIssued] = useState<string | null>(null);
  const [revoking, setRevoking] = useState<PersonalAccessToken | null>(null);

  const columns = useMemo<ColumnDef<PersonalAccessToken>[]>(
    () => [
      { header: "common.name", visibility: "always", cell: (r) => r.name },
      ...(showOwner
        ? [
            {
              header: "pat.owner",
              cell: (r: PersonalAccessToken) => owners.get(r.userId) ?? r.userId,
            } satisfies ColumnDef<PersonalAccessToken>,
          ]
        : []),
      {
        header: "pat.token",
        cell: (r) => <code className="font-mono text-xs">{r.tokenPrefix}…</code>,
      },
      {
        header: "pat.scopes",
        cell: (r) =>
          Object.entries(r.scopes ?? {})
            .map(([resource, access]) => `${resource}:${access}`)
            .join(", "),
      },
      {
        header: "pat.expiresAt",
        cell: (r) => (r.expiresAt ? <DateTime value={r.expiresAt} /> : t("pat.never")),
      },
      {
        header: "pat.lastUsedAt",
        cell: (r) => (r.lastUsedAt ? <DateTime value={r.lastUsedAt} /> : t("pat.neverUsed")),
      },
      {
        header: "common.actions",
        noTruncate: true,
        visibility: "always",
        cell: (r) => (
          <div className="flex justify-center">
            <DeleteIconButton
              label="pat.revoke"
              onClick={() => setRevoking(r)}
              data-testid={`pat-revoke-${r.id}`}
            />
          </div>
        ),
      },
    ],
    [showOwner, owners, t]
  );

  async function revoke() {
    if (!revoking) return;
    const id = revoking.id;
    setRevoking(null);
    try {
      await deletePersonalAccessToken(id);
    } catch {
      return; // Toasted by api.ts.
    }
    await reload();
  }

  return (
    <SectionCard icon={KeySquare} title={t("pat.title")}>
      <p className="text-sm text-on-surface-variant">{t("pat.description")}</p>
      {issueTo && (
        <div>
          <Button type="button" onClick={() => setIssuing(true)} data-testid="pat-issue">
            {t("pat.issue")}
          </Button>
        </div>
      )}
      <DataTable
        columns={columns}
        rows={rows}
        loading={loading}
        emptyMessage={t("pat.empty")}
        emptyIcon={KeySquare}
        getRowKey={(r) => r.id}
      />
      <PaginationControls
        offset={offset}
        limit={LIMIT}
        count={rows.length}
        onPrev={() => setOffset((o) => Math.max(0, o - LIMIT))}
        onNext={() => setOffset((o) => o + LIMIT)}
      />
      {issueTo && (
        <IssueDialog
          open={issuing}
          userId={issueTo}
          onClose={() => setIssuing(false)}
          onIssued={(token) => {
            setIssuing(false);
            setIssued(token);
            void reload();
          }}
        />
      )}
      <Dialog
        open={issued !== null}
        onClose={() => setIssued(null)}
        panelId="pat-issued-dialog"
        title={t("pat.issuedTitle")}
        description={t("pat.issuedDescription")}
        footer={
          <Button type="button" onClick={() => setIssued(null)}>
            {t("common.close")}
          </Button>
        }
      >
        <CopyableField
          id="pat-issued-token"
          label={t("pat.token")}
          value={issued ?? ""}
          data-testid="pat-issued-token"
        />
      </Dialog>
      <ConfirmDialog
        open={revoking !== null}
        title={t("pat.revokeTitle")}
        description={t("pat.revokeDescription", { name: revoking?.name ?? "" })}
        confirmLabel="pat.revoke"
        onConfirm={revoke}
        onCancel={() => setRevoking(null)}
      />
    </SectionCard>
  );
}

/** Props for {@link IssueDialog}. */
interface IssueDialogProps {
  open: boolean;
  /** The user the token is issued to. */
  userId: string;
  onClose: () => void;
  /** Called with the raw token once it is issued. */
  onIssued: (token: string) => void;
}

/**
 * The issue form: a name, an expiry date (or none), and read/write access per
 * resource. The expiry is the end of the chosen day in the browser's time zone.
 */
function IssueDialog({ open, userId, onClose, onIssued }: IssueDialogProps) {
  const t = useT();
  const [name, setName] = useState("");
  const [noExpiry, setNoExpiry] = useState(false);
  const [expiryDate, setExpiryDate] = useState("");
  const [scopes, setScopes] = useState<Partial<Record<PatResource, PatAccess>>>({});
  const submit = useAsyncAction({ showDone: false });
  const valid =
    name.trim() !== "" && (noExpiry || expiryDate !== "") && Object.keys(scopes).length > 0;

  function setScope(resource: PatResource, choice: ScopeChoice) {
    setScopes(({ [resource]: _, ...rest }) =>
      choice === "none" ? rest : { ...rest, [resource]: choice }
    );
  }

  function reset() {
    setName("");
    setNoExpiry(false);
    setExpiryDate("");
    setScopes({});
  }

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    let token: string;
    try {
      const created = await submit.run(() =>
        createPersonalAccessToken({
          userId,
          name: name.trim(),
          scopes,
          expiresAt: noExpiry ? null : new Date(`${expiryDate}T23:59:59`).toISOString(),
        })
      );
      token = created.token;
    } catch {
      return; // Toasted by api.ts.
    }
    reset();
    onIssued(token);
  }

  return (
    <Dialog
      open={open}
      onClose={onClose}
      panelId="pat-issue-dialog"
      title={t("pat.issue")}
      size="lg"
      scrollable
    >
      <form onSubmit={onSubmit} className="flex min-h-0 flex-1 flex-col gap-4">
        {/* The fields scroll as one, so the action row below stays in view. */}
        <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto pr-1">
          <FormField htmlFor="pat-name" label={t("common.name")} required>
            <Input
              id="pat-name"
              data-testid="pat-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
            />
          </FormField>
          <FormField htmlFor="pat-expiry" label={t("pat.expiresAt")} required={!noExpiry}>
            <Input
              id="pat-expiry"
              type="date"
              data-testid="pat-expiry"
              value={expiryDate}
              min={new Date().toISOString().slice(0, 10)}
              onChange={(e) => setExpiryDate(e.target.value)}
              disabled={noExpiry}
              required={!noExpiry}
            />
            <Checkbox
              label={t("pat.noExpiry")}
              data-testid="pat-no-expiry"
              checked={noExpiry}
              onChange={(e) => setNoExpiry(e.target.checked)}
            />
          </FormField>
          <fieldset className="flex flex-col gap-2">
            <legend className="text-label">{t("pat.scopes")}</legend>
            <p className="text-xs text-on-surface-variant">{t("pat.scopesHint")}</p>
            <div>
              {RESOURCES.map((resource) => (
                <div
                  key={resource}
                  className="flex items-center justify-between gap-3 border-b border-outline-variant/50 py-1.5"
                >
                  <code className="font-mono text-xs text-on-surface">{resource}</code>
                  <SegmentedControl
                    aria-label={resource}
                    data-testid={`pat-scope-${resource}`}
                    options={SCOPE_OPTIONS}
                    value={scopes[resource] ?? "none"}
                    onChange={(choice) => setScope(resource, choice)}
                  />
                </div>
              ))}
            </div>
          </fieldset>
        </div>
        <div className="flex items-center justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" disabled={!valid || submit.inFlight} data-testid="pat-issue-submit">
            {t("pat.issue")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
