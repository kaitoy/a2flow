/** @module WorkflowsPage — Admin list page for managing workflows. */
"use client";

import { Loader2, MessageSquareText, Play, Workflow as WorkflowIcon } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ActionIconButton } from "@/components/admin/action-icon-button";
import { AdminPageContainer } from "@/components/admin/admin-page-container";
import { AdminPageHeader } from "@/components/admin/admin-page-header";
import { auditColumns, idColumn } from "@/components/admin/audit-columns";
import { Breadcrumbs } from "@/components/admin/breadcrumbs";
import { ColumnPicker } from "@/components/admin/column-picker";
import { DeleteIconButton } from "@/components/admin/delete-icon-button";
import { PaginationControls } from "@/components/admin/pagination-controls";
import { type RunWorkflowChoice, RunWorkflowDialog } from "@/components/admin/run-workflow-dialog";
import { tagsColumn } from "@/components/admin/tag-columns";
import { tenantColumn } from "@/components/admin/tenant-columns";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { type ColumnDef, DataTable } from "@/components/ui/data-table";
import { DateTime } from "@/components/ui/date-time";
import { StatusDot } from "@/components/ui/status-dot";
import { Tooltip } from "@/components/ui/tooltip";
import { useColumnVisibility } from "@/hooks/useColumnVisibility";
import { useIsAllTenantsView } from "@/hooks/useIsAllTenantsView";
import { useTenantNames, useUserNames } from "@/hooks/useNames";
import { useTableQuery } from "@/hooks/useTableQuery";
import { useTags } from "@/hooks/useTags";
import { useT } from "@/i18n/provider";
import type { Translator } from "@/i18n/translate";
import { formatRevision } from "@/lib/agent-skill-sync-status";
import {
  deleteWorkflow,
  executeWorkflow,
  listAgentSkills,
  listWorkflows,
  type Tag,
  type Workflow,
  type WorkflowStatus,
} from "@/lib/api";
import { Role, useCanWrite, useHasRole } from "@/lib/roles";
import {
  canExecuteWorkflow,
  formatWorkflowStatusLabel,
  visibleWorkflowStatuses,
  WORKFLOW_STATUS_DOT_CLASS,
  type WorkflowExecutePermissions,
} from "@/lib/workflow-status";

const LIMIT = 20;

/**
 * How often the list re-fetches while any workflow is still generating its
 * task templates. Generation runs in the background on the server, so nothing
 * its result here.
 */
const POLL_INTERVAL_MS = 2000;

/** Status dot plus label, matching the agent-skill table's status treatment. */
function StatusCell({ workflow }: { workflow: Workflow }) {
  const status = (workflow.status ?? "draft") as WorkflowStatus;
  const label = (
    <StatusDot
      dotClass={WORKFLOW_STATUS_DOT_CLASS[status]}
      label={formatWorkflowStatusLabel(status)}
    />
  );
  // The failure reason is the whole point of the failed state, but it is a raw
  // error message — too long for a cell, so it lives in the tooltip. The trigger
  // has to be a DOM element: Tooltip clones its child to attach a ref and mouse
  // handlers, which a component would silently drop.
  return workflow.generationError ? (
    <Tooltip label={workflow.generationError}>
      <span className="inline-flex">{label}</span>
    </Tooltip>
  ) : (
    label
  );
}

function buildColumns(
  skillMap: Map<string, string>,
  names: Map<string, string>,
  onRun: (workflow: Workflow) => void,
  runningId: string | null,
  onDelete: (id: string, name: string) => void,
  onOpenDesign: (id: string) => void,
  permissions: WorkflowExecutePermissions,
  canPublish: boolean,
  tagsById: Map<string, Tag>,
  tenantNames: Map<string, string>,
  isAllTenantsView: boolean,
  canViewPrompt: boolean,
  t: Translator
): ColumnDef<Workflow>[] {
  return [
    ...(isAllTenantsView ? [tenantColumn<Workflow>(tenantNames)] : []),
    idColumn<Workflow>(),
    {
      header: "common.name" as const,
      sortField: "name",
      filterField: "name",
      visibility: "always",
      // Anyone who can edit, run, or review a workflow has a reason to open
      // its detail page; everyone else sees a plain name.
      cell: (w) =>
        permissions.canEdit || permissions.canRun || canPublish ? (
          <Link
            href={`/workflows/${w.id}`}
            className="font-medium text-accent transition-colors hover:underline"
          >
            {w.name}
          </Link>
        ) : (
          <span className="font-medium text-on-surface">{w.name}</span>
        ),
    },
    {
      // Resolved from agentSkillId to a display name; not a real column, so no sort/filter.
      header: "common.agentSkill",
      cell: (w) => (
        <Link
          href={`/agent-skills/${w.agentSkillId}`}
          className="font-medium text-accent transition-colors hover:underline"
        >
          {skillMap.get(w.agentSkillId) ?? w.agentSkillId}
        </Link>
      ),
    },
    {
      header: "common.status" as const,
      sortField: "status",
      filterField: "status",
      filterOp: "eq",
      filterOptions: visibleWorkflowStatuses(permissions.canEdit || canPublish).map((s) => ({
        label: formatWorkflowStatusLabel(s),
        value: s,
      })),
      noTruncate: true,
      cell: (w) => <StatusCell workflow={w} />,
    },
    {
      header: "common.description" as const,
      sortField: "description",
      filterField: "description",
      cell: (w) => w.description || "—",
    },
    // The backend blanks prompts for anyone else, so the column would be empty.
    ...(canViewPrompt
      ? [
          {
            header: "common.prompt" as const,
            sortField: "prompt",
            filterField: "prompt",
            visibility: "optional" as const,
            // Falls back to the AI-generated summary, mirroring the workflow
            // execution's own fallback rule (see WorkflowDetailPage).
            cell: (w: Workflow) => w.prompt || w.generatedPrompt || "—",
          },
        ]
      : []),
    {
      header: "common.createdAt" as const,
      sortField: "createdAt",
      cell: (w) => <DateTime value={w.createdAt} className="text-on-surface-variant" />,
    },
    {
      header: "workflows.agentSkillCommitSha" as const,
      visibility: "optional",
      className: "font-mono",
      cell: (w) => formatRevision(w.agentSkillCommitSha),
    },
    ...auditColumns<Workflow>(names),
    tagsColumn<Workflow>((w) => w.tagIds, tagsById),
    {
      header: "common.actions" as const,
      noTruncate: true,
      visibility: "always",
      cell: (w) => (
        <div className="flex justify-center gap-2">
          {permissions.canEdit && (
            <ActionIconButton
              icon={MessageSquareText}
              label={t("workflows.openDesignSession")}
              onClick={() => onOpenDesign(w.id)}
              disabled={w.status === "generating"}
            />
          )}
          {permissions.canRun && (
            <ActionIconButton
              icon={runningId === w.id ? Loader2 : Play}
              label={t("common.run")}
              onClick={() => onRun(w)}
              // Published workflows are executable by anyone with Run access;
              // drafts are executable only by someone who can also edit
              // workflows (developer/super_admin), for pre-publish testing.
              disabled={runningId !== null || !canExecuteWorkflow(w.status, permissions)}
              spinning={runningId === w.id}
            />
          )}
          {permissions.canEdit && <DeleteIconButton onClick={() => onDelete(w.id, w.name)} />}
        </div>
      ),
    },
  ];
}

export default function WorkflowsPage() {
  const t = useT();
  const router = useRouter();
  const canRun = useCanWrite(Role.REQUESTER, Role.DEVELOPER);
  const canEdit = useCanWrite(Role.DEVELOPER);
  const canPublish = useCanWrite(Role.REVIEWER);
  const canViewPrompt = useHasRole(Role.ADMIN, Role.DEVELOPER, Role.REVIEWER);
  const {
    rows,
    loading,
    refreshing,
    offset,
    sort,
    filters,
    setOffset,
    setSort,
    setFilters,
    tagIds,
    setTagIds,
    reload,
  } = useTableQuery<Workflow>(listWorkflows, { limit: LIMIT });
  const { byId: tagsById } = useTags();
  const [skillMap, setSkillMap] = useState<Map<string, string>>(new Map());
  const names = useUserNames(rows.flatMap((w) => [w.createdBy, w.updatedBy]));
  const isAllTenantsView = useIsAllTenantsView();
  // Only resolved when the Tenant column is actually rendered: the lookup goes
  // through the super_admin-only tenants list, so asking for it as a plain
  // admin spends a request that can only come back 403 — and toasts.
  const tenantNames = useTenantNames(isAllTenantsView ? rows.map((w) => w.tenantId) : []);
  const [confirmTarget, setConfirmTarget] = useState<{ id: string; name: string } | null>(null);
  const [runTarget, setRunTarget] = useState<Workflow | null>(null);
  const [runningId, setRunningId] = useState<string | null>(null);

  // Load the agent-skill name map once, to label the Agent Skill column.
  useEffect(() => {
    listAgentSkills({ limit: 1000 })
      .then((skills) => setSkillMap(new Map(skills.map((s) => [s.id, s.name]))))
      .catch(() => {
        // Non-fatal: the column falls back to showing the raw skill id.
      });
  }, []);

  const anyGenerating = rows.some((w) => w.status === "generating");

  // Design generation settles server-side with nothing to notify us, so poll
  // until every row has landed on draft or failed, then stop. Silently: only
  // the cells that changed re-render.
  useEffect(() => {
    if (!anyGenerating) return;
    const timer = setInterval(() => {
      void reload({ silent: true });
    }, POLL_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [anyGenerating, reload]);

  function handleDelete(id: string, name: string) {
    setConfirmTarget({ id, name });
  }

  async function executeDelete() {
    if (!confirmTarget) return;
    try {
      await deleteWorkflow(confirmTarget.id);
      setConfirmTarget(null);
      await reload();
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
      setConfirmTarget(null);
    }
  }

  async function executeRun({ designSource, toolMockIds }: RunWorkflowChoice) {
    if (!runTarget) return;
    const id = runTarget.id;
    setRunTarget(null);
    setRunningId(id);
    try {
      // `toolMockIds` is only ever non-empty for a draft run — the dialog hides
      // the tool-mock picker otherwise and hands back an empty list.
      const workflowExecution = await executeWorkflow(id, { designSource, toolMockIds });
      router.push(`/workflow-executions/${workflowExecution.id}/session`);
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
      setRunningId(null);
    }
  }

  function handleOpenDesign(id: string) {
    // A design session has no id of its own — it is addressed by its workflow.
    router.push(`/workflows/${encodeURIComponent(id)}/design-session`);
  }

  const columns = buildColumns(
    skillMap,
    names,
    setRunTarget,
    runningId,
    handleDelete,
    handleOpenDesign,
    { canRun, canEdit },
    canPublish,
    tagsById,
    tenantNames,
    isAllTenantsView,
    canViewPrompt,
    t
  );
  const { visibleColumns, options, selected, setSelected, reset, customized } = useColumnVisibility(
    "workflows",
    columns
  );

  return (
    <AdminPageContainer>
      <Breadcrumbs
        items={[{ label: t("common.home"), href: "/" }, { label: t("common.workflows") }]}
      />
      <AdminPageHeader
        title={t("common.workflows")}
        icon={WorkflowIcon}
        onRefresh={reload}
        refreshing={loading || refreshing}
        columnPicker={
          <ColumnPicker
            options={options}
            value={selected}
            onChange={setSelected}
            onReset={reset}
            customized={customized}
          />
        }
      />
      <DataTable
        columns={visibleColumns}
        rows={rows}
        loading={loading}
        emptyMessage={t("workflows.noWorkflowsRegisteredYet")}
        emptyIcon={WorkflowIcon}
        getRowKey={(w) => w.id}
        sort={sort}
        onSortChange={setSort}
        filters={filters}
        onFilterChange={setFilters}
        tagIds={tagIds}
        onTagIdsChange={setTagIds}
      />
      <PaginationControls
        offset={offset}
        limit={LIMIT}
        count={rows.length}
        onPrev={() => setOffset((o) => Math.max(0, o - LIMIT))}
        onNext={() => setOffset((o) => o + LIMIT)}
      />
      <ConfirmDialog
        open={confirmTarget !== null}
        title={t("workflows.deleteWorkflow")}
        description={confirmTarget ? t("common.deleteName", { name: confirmTarget.name }) : ""}
        onConfirm={executeDelete}
        onCancel={() => setConfirmTarget(null)}
      />
      <RunWorkflowDialog
        open={runTarget !== null}
        workflowId={runTarget?.id ?? ""}
        workflowName={runTarget?.name ?? ""}
        workflowDescription={runTarget?.description}
        isDraft={runTarget?.status === "draft"}
        // Only a developer ever sees `modified` — for everyone else the backend
        // reports the workflow as `published` — so the status alone is the gate.
        canChooseDesign={runTarget?.status === "modified" && canEdit}
        onConfirm={executeRun}
        onCancel={() => setRunTarget(null)}
      />
    </AdminPageContainer>
  );
}
