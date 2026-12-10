/** @module WorkflowExecutionDetailPage — Read-only admin detail page for an executed WorkflowExecution. */
"use client";

import { ClipboardList, ListChecks, MessageSquareText, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { AdminPageContainer } from "@/components/admin/admin-page-container";
import { AdminPageHeader } from "@/components/admin/admin-page-header";
import { AuditMeta, type AuditMetaProps } from "@/components/admin/audit-meta";
import { Breadcrumbs } from "@/components/admin/breadcrumbs";
import { FormLayout } from "@/components/admin/form-layout";
import { FormSkeleton } from "@/components/admin/form-skeleton";
import { HeaderIconButton } from "@/components/admin/header-icon-button";
import { StatusCard } from "@/components/admin/status-card";
import { WorkflowExecutionStatusLabel } from "@/components/admin/workflow-execution-status";
import { AccessDeniedState } from "@/components/ui/access-denied-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ChipRow, type ChipRowItem } from "@/components/ui/chip-row";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { DetailItem, DetailList } from "@/components/ui/detail-list";
import { useIsAllTenantsView } from "@/hooks/useIsAllTenantsView";
import { useWorkflowNames } from "@/hooks/useNames";
import { useTags } from "@/hooks/useTags";
import { useT } from "@/i18n/provider";
import {
  deleteWorkflowExecution,
  getUserNames,
  getWorkflowExecution,
  isForbiddenError,
  SUPPRESS_FORBIDDEN_TOAST,
  type WorkflowExecution,
} from "@/lib/api";
import { EMPTY_VALUE } from "@/lib/read-only-display";
import { Role, useCanWrite, useHasRole } from "@/lib/roles";
import { resolveTagColor } from "@/lib/tag-palette";

/**
 * Read-only detail page for a single executed `WorkflowExecution`: the workflow
 * and agent skill it ran, who ran it, and when — followed by the same audit
 * footer every admin detail page shows.
 *
 * The `Name` field is the run's own snapshot name, fixed when it started, and is
 * shown as plain text. The separate `Workflow` field resolves the parent
 * workflow's *current* name and links to it, mirroring the list's Workflow
 * column. `Tags` is a snapshot too -- the workflow's tags at the moment this
 * run started, copied server-side and unaffected by any retagging of the
 * workflow (or its deletion) since.
 *
 * Nothing here is editable: a session is a record of a run, not an
 * author-managed entity. The header offers quick jumps to the session's task
 * list and its live chat, mirroring the icon actions already on the
 * `workflow-executions` list page. Delete is offered for the same reason the
 * list page offers it there, restricted to admins and super admins to match
 * the backend's `require_roles(Role.admin)` gate on the delete endpoint.
 */
export default function WorkflowExecutionDetailPage() {
  const t = useT();
  const { executionId } = useParams<{ executionId: string }>();
  const router = useRouter();
  const [loading, setLoading] = useState(true);
  const [forbidden, setForbidden] = useState(false);
  const [session, setSession] = useState<WorkflowExecution | null>(null);
  const [userName, setUserName] = useState<string | null>(null);
  const [audit, setAudit] = useState<AuditMetaProps | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const isAdmin = useCanWrite(Role.ADMIN);
  // The backend blanks a run's prompt for anyone else, so the row would be empty.
  const canViewPrompt = useHasRole(Role.ADMIN, Role.DEVELOPER, Role.REVIEWER);
  const isAllTenantsView = useIsAllTenantsView();
  // Resolve the parent workflow's *current* name for the Workflow field, the
  // same way the workflow-executions list's Workflow column does.
  const workflowNames = useWorkflowNames(session?.workflowId ? [session.workflowId] : []);
  const { byId: tagsById } = useTags();

  useEffect(() => {
    let active = true;
    getWorkflowExecution(executionId, SUPPRESS_FORBIDDEN_TOAST)
      .then(async (s) => {
        if (!active) return;
        setSession(s);
        setAudit({
          createdBy: s.createdBy,
          updatedBy: s.updatedBy,
          createdAt: s.createdAt,
          updatedAt: s.updatedAt,
          tenantId: isAllTenantsView ? s.tenantId : undefined,
        });
        const names = await getUserNames([s.initiatorId]);
        if (active) setUserName(names.get(s.initiatorId) ?? null);
      })
      .catch((err: unknown) => {
        if (!active) return;
        if (isForbiddenError(err)) {
          setForbidden(true);
          return;
        }
        // Failure toast is shown globally by api.ts; nothing else to do here.
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [executionId, isAllTenantsView]);

  async function executeDelete() {
    setConfirmOpen(false);
    try {
      await deleteWorkflowExecution(executionId);
      router.push("/workflow-executions");
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  }

  const breadcrumbItems = [
    { label: t("common.home"), href: "/" },
    { label: t("common.workflowExecutions"), href: "/workflow-executions" },
    { label: session?.name || "…" },
  ];

  if (forbidden) {
    return (
      <AdminPageContainer>
        <Breadcrumbs items={breadcrumbItems} />
        <AccessDeniedState fill="full" />
      </AdminPageContainer>
    );
  }

  if (loading || !session) {
    return (
      <AdminPageContainer>
        <Breadcrumbs items={breadcrumbItems} />
        <FormLayout header={<AdminPageHeader icon={ListChecks} />}>
          <FormSkeleton fields={6} />
        </FormLayout>
      </AdminPageContainer>
    );
  }

  return (
    <AdminPageContainer>
      <Breadcrumbs items={breadcrumbItems} />
      <FormLayout
        header={
          <AdminPageHeader
            title={session.name}
            icon={ListChecks}
            secondaryAction={
              <>
                <HeaderIconButton
                  label={t("workflowExecutions.viewTasks")}
                  onClick={() => router.push(`/workflow-executions/${executionId}/workflow-tasks`)}
                >
                  <ClipboardList size={18} strokeWidth={1.8} aria-hidden="true" />
                </HeaderIconButton>
                <HeaderIconButton
                  label={t("workflowExecutions.viewToolInvocations")}
                  onClick={() =>
                    router.push(`/workflow-executions/${executionId}/tool-invocations`)
                  }
                >
                  <ShieldCheck size={18} strokeWidth={1.8} aria-hidden="true" />
                </HeaderIconButton>
                <HeaderIconButton
                  label={t("common.openWorkflowSession")}
                  onClick={() => router.push(`/workflow-executions/${executionId}/session`)}
                >
                  <MessageSquareText size={18} strokeWidth={1.8} aria-hidden="true" />
                </HeaderIconButton>
              </>
            }
          />
        }
        aside={audit && <AuditMeta {...audit} />}
      >
        <StatusCard ariaLabel={t("workflowExecutions.workflowExecutionStatus")}>
          <WorkflowExecutionStatusLabel status={session.status} />
          {session.isDraft && <Badge>{t("workflowExecutions.draft")}</Badge>}
          {session.toolMocks && session.toolMocks.length > 0 && <Badge>{t("common.mocked")}</Badge>}
        </StatusCard>
        <div className="flex flex-col gap-5 rounded-2xl glass-panel-strong p-6">
          <DetailList singleColumn>
            <DetailItem label={t("common.name")} value={session.name} />
            <DetailItem
              label={t("workflowExecutions.workflow")}
              value={
                session.workflowId ? (
                  <Link
                    href={`/workflows/${session.workflowId}`}
                    className="font-medium text-accent transition-colors hover:underline"
                  >
                    {workflowNames.get(session.workflowId) ?? session.workflowId}
                  </Link>
                ) : (
                  EMPTY_VALUE
                )
              }
            />
            <DetailItem
              label={t("common.version")}
              value={session.workflowVersion != null ? `v${session.workflowVersion}` : EMPTY_VALUE}
            />
            {canViewPrompt && (
              <DetailItem label={t("common.prompt")} value={session.prompt || EMPTY_VALUE} />
            )}
            <DetailItem
              label={t("common.agentSkill")}
              value={
                <Link
                  href={`/agent-skills/${session.agentSkillId}`}
                  className="font-medium text-accent transition-colors hover:underline"
                >
                  {session.agentSkillName}
                </Link>
              }
            />
            <DetailItem
              label={t("workflowExecutions.agentSkillRepoUrl")}
              value={
                <a
                  href={session.agentSkillRepoUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="break-all text-accent transition-colors hover:underline"
                >
                  {session.agentSkillRepoUrl}
                </a>
              }
            />
            <DetailItem
              label={t("workflowExecutions.agentSkillRepoPath")}
              value={session.agentSkillRepoPath || EMPTY_VALUE}
            />
            <DetailItem
              label={t("workflowExecutions.agentSkillCommit")}
              value={
                <span className="font-mono text-xs">
                  {session.agentSkillCommitSha ?? EMPTY_VALUE}
                </span>
              }
            />
            <DetailItem
              label={t("workflowExecutions.initiator")}
              value={
                <Link
                  href={`/users/${session.initiatorId}`}
                  className="font-medium text-accent transition-colors hover:underline"
                >
                  {userName ?? session.initiatorId}
                </Link>
              }
            />
            <DetailItem
              label={t("common.tags")}
              value={(() => {
                const ids = session.tagIds ?? [];
                if (ids.length === 0) return EMPTY_VALUE;
                const items: ChipRowItem[] = ids.map((id) => ({
                  key: id,
                  label: tagsById.get(id)?.name ?? id,
                  color: resolveTagColor(tagsById.get(id)?.color),
                  description: tagsById.get(id)?.description ?? undefined,
                  locked: tagsById.get(id)?.accessControl,
                }));
                return <ChipRow items={items} title={t("common.tags")} />;
              })()}
            />
          </DetailList>

          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              variant="ghost"
              onClick={() => router.push("/workflow-executions")}
            >
              {t("common.back")}
            </Button>
            {isAdmin && (
              <Button
                type="button"
                variant="danger"
                onClick={() => setConfirmOpen(true)}
                className="ml-auto"
              >
                {t("common.delete")}
              </Button>
            )}
          </div>
        </div>
      </FormLayout>
      <ConfirmDialog
        open={confirmOpen}
        title={t("workflowExecutions.deleteWorkflowExecution")}
        description={t("common.deleteName", { name: session.name })}
        onConfirm={executeDelete}
        onCancel={() => setConfirmOpen(false)}
      />
    </AdminPageContainer>
  );
}
