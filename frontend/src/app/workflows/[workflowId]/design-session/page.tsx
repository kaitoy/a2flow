/**
 * @module DesignSessionPage — the design session: the LLM chat a workflow's task
 * templates are produced and refined in, the design-time counterpart of the
 * workflow session.
 *
 * A design session has no record of its own; it exists one-to-one with its
 * Workflow, so the `[workflowId]` route segment identifies it and the page
 * loads that workflow to render the chat.
 */
"use client";

import { AlertTriangle } from "lucide-react";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppHeader } from "@/components/AppHeader";
import { Breadcrumbs } from "@/components/admin/breadcrumbs";
import { PromptDiffDialog } from "@/components/admin/prompt-diff-dialog";
import { AuthProvider } from "@/components/auth/auth-provider";
import { ChatInput } from "@/components/ChatInput";
import { ChatInputMenu } from "@/components/ChatInputMenu";
import { MessageList } from "@/components/MessageList";
import { AccessDeniedState } from "@/components/ui/access-denied-state";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorBanner } from "@/components/ui/error-banner";
import { SidebarDrawer } from "@/components/ui/sidebar-drawer";
import { WorkflowSessionSkeleton } from "@/components/WorkflowSessionSkeleton";
import { WorkflowTaskTimeline } from "@/components/WorkflowTaskTimeline";
import { useAsyncAction } from "@/hooks/useAsyncAction";
import { useDesignSessionChat } from "@/hooks/useDesignSessionChat";
import { useSessionSenderRenderer } from "@/hooks/useSessionSenderRenderer";
import { useT } from "@/i18n/provider";
import {
  generateWorkflowPrompt,
  getWorkflow,
  isForbiddenError,
  listWorkflowTaskTemplates,
  SUPPRESS_FORBIDDEN_TOAST,
  type Workflow,
  type WorkflowTaskTemplate,
} from "@/lib/api";
import { Role, useCanWrite } from "@/lib/roles";
import { clearError } from "@/store/chatSlice";
import { useAppDispatch, useAppSelector } from "@/store/hooks";
import { showToast } from "@/store/toastSlice";

/** How often (ms) to re-fetch the workflow's task templates while designing. */
const TEMPLATE_POLL_INTERVAL_MS = 10_000;

/** How often (ms) to re-fetch the workflow itself while generation is in flight. */
const WORKFLOW_POLL_INTERVAL_MS = 2_000;

/**
 * The design chat of a workflow's design session: the template
 * timeline on the left, the conversation with the design agent on the right.
 * The chat is shared by every developer in the tenant, so each message carries
 * its sender's avatar, and every turn — theirs, or the generation run that wrote
 * the first draft — streams in live, run by the server. A Reviewer
 * may read this chat but not drive it, so no input renders for them at all.
 * Templates are re-fetched after every agent turn (and on an interval) so the
 * timeline follows the task templates the agent is editing. A developer can also open
 * the chat input's action menu to re-summarize the conversation into the
 * workflow's generated prompt; `PromptDiffDialog` opens immediately (showing
 * a loading skeleton and the live edge while the request is in flight) and
 * then reviews the change once it lands.
 *
 * Two error paths land here: a live run error from the chat stream, and — for
 * the generation run, whose outcome is decided once its turn has ended — the
 * failure recorded on the workflow itself, polled while generation is in flight.
 */
function DesignSessionView({
  workflow,
  onWorkflowUpdate,
}: {
  workflow: Workflow;
  onWorkflowUpdate: (wf: Workflow) => void;
}) {
  const t = useT();
  const dispatch = useAppDispatch();
  const canEdit = useCanWrite(Role.DEVELOPER);
  const currentUser = useAppSelector((s) => s.auth.user);
  const generatePrompt = useAsyncAction({ showDone: false });
  const [diffOpen, setDiffOpen] = useState(false);
  const {
    messages,
    isRunning,
    isStreaming,
    error,
    pendingRenderCalls,
    sendMessage,
    sendA2uiAction,
    messageSenders,
    senderUsers,
    locallySentMessageIds,
    forbidden: chatForbidden,
  } = useDesignSessionChat(workflow.id, workflow.sessionId, workflow.createdBy);

  // The design chat is shared by the tenant's developers, so each message shows
  // who sent it and takes their side of the thread — the same resolution the
  // workflow session uses. Messages with no attribution (the generation
  // run's) fall back to the workflow's creator, who the ADK session
  // is keyed by.
  const { renderAvatar, isOwnMessage } = useSessionSenderRenderer({
    agentLabel: workflow.name,
    ownerUserId: workflow.createdBy,
    messageSenders,
    senderUsers,
    locallySentMessageIds,
    currentUser,
  });
  const [timelineCollapsed, setTimelineCollapsed] = useState(false);
  const [timelineDrawerOpen, setTimelineDrawerOpen] = useState(false);
  const [templates, setTemplates] = useState<WorkflowTaskTemplate[]>([]);

  const workflowId = workflow.id;

  const refreshTemplates = useCallback(async () => {
    try {
      setTemplates(await listWorkflowTaskTemplates(workflowId));
    } catch (err) {
      console.error("failed to load task templates", err);
    }
  }, [workflowId]);

  const refreshWorkflow = useCallback(async () => {
    try {
      onWorkflowUpdate(await getWorkflow(workflowId));
    } catch (err) {
      console.error("failed to load workflow", err);
    }
  }, [workflowId, onWorkflowUpdate]);

  // Load on mount and re-fetch whenever an agent turn finishes (the design
  // agent edits the templates through its tools), plus a slow interval so
  // edits made elsewhere (the admin template editor) appear too. The workflow
  // is re-read only after a turn — the page shell has just fetched it on
  // mount, but a template write settles its status server-side (recovering it
  // from `failed`, or moving `published` to `modified`), and the failure
  // banner below would otherwise keep reporting a failure the user has just
  // repaired.
  const turnStarted = useRef(false);
  useEffect(() => {
    if (isRunning) {
      turnStarted.current = true;
      return;
    }
    void refreshTemplates();
    if (turnStarted.current) {
      turnStarted.current = false;
      void refreshWorkflow();
    }
  }, [isRunning, refreshTemplates, refreshWorkflow]);
  useEffect(() => {
    const id = setInterval(() => void refreshTemplates(), TEMPLATE_POLL_INTERVAL_MS);
    return () => clearInterval(id);
  }, [refreshTemplates]);

  // The initial design run settles server-side with nothing to notify this
  // page, so poll until the workflow leaves `generating` — otherwise a run that
  // fails while the user waits here leaves the failure banner (and the action
  // menu's disabled state) stuck on the status read at mount.
  const generating = workflow.status === "generating";
  useEffect(() => {
    if (!generating) return;
    const id = setInterval(() => void refreshWorkflow(), WORKFLOW_POLL_INTERVAL_MS);
    return () => clearInterval(id);
  }, [generating, refreshWorkflow]);

  const taskIndexById = useMemo(() => new Map(templates.map((t, i) => [t.id, i + 1])), [templates]);

  async function handleGeneratePrompt() {
    // Open the dialog immediately, before the request resolves, so the
    // skeleton + live edge give feedback the moment the action starts.
    setDiffOpen(true);
    try {
      await generatePrompt.run(async () => {
        const updated = await generateWorkflowPrompt(workflow.id);
        onWorkflowUpdate(updated);
        dispatch(showToast({ message: t("workflows.promptGenerated") }));
      });
    } catch {
      // Failure toast is shown globally by api.ts; close the dialog rather
      // than leaving it stuck on the loading skeleton.
      setDiffOpen(false);
    }
  }

  if (chatForbidden) {
    return <AccessDeniedState fill="screen" />;
  }

  return (
    <div className="flex h-dvh overflow-hidden">
      <WorkflowTaskTimeline
        tasks={templates}
        activeTaskId={null}
        taskIndexById={taskIndexById}
        onSelectTask={() => {}}
        collapsed={timelineCollapsed}
        onToggle={() => setTimelineCollapsed((c) => !c)}
        className="max-md:hidden"
      />
      <SidebarDrawer
        open={timelineDrawerOpen}
        onClose={() => setTimelineDrawerOpen(false)}
        label={t("workflows.designTasks")}
      >
        <WorkflowTaskTimeline
          tasks={templates}
          activeTaskId={null}
          taskIndexById={taskIndexById}
          onSelectTask={() => {}}
          collapsed={false}
          onToggle={() => setTimelineDrawerOpen(false)}
        />
      </SidebarDrawer>
      <div className="flex flex-col flex-1 min-w-0">
        <AppHeader onMenuClick={() => setTimelineDrawerOpen(true)} />

        <div className="shrink-0 px-4 pt-3 sm:px-6">
          <Breadcrumbs
            items={[
              { label: t("common.home"), href: "/" },
              { label: t("common.workflows"), href: "/workflows" },
              { label: workflow.name, href: `/workflows/${encodeURIComponent(workflow.id)}` },
              { label: t("workflows.designSession") },
            ]}
          />
        </div>

        {/* The background design run has no client subscribed to it, so its
            failure reaches this page only through the workflow row. Not
            dismissible: it reflects the workflow's state, not a one-off event,
            and would come straight back on the next render. */}
        {workflow.status === "failed" && workflow.generationError && (
          <div className="shrink-0 mx-4 mt-3">
            <ErrorBanner error={`Workflow generation failed: ${workflow.generationError}`} />
          </div>
        )}

        {error && (
          <div className="shrink-0 mx-4 mt-3">
            <ErrorBanner error={error} onDismiss={() => dispatch(clearError())} />
          </div>
        )}

        <MessageList
          messages={messages}
          isStreaming={isStreaming}
          isRunning={isRunning}
          renderAvatar={renderAvatar}
          isOwnMessage={isOwnMessage}
          onAction={sendA2uiAction}
          pendingRenderCalls={pendingRenderCalls}
        />
        {canEdit && (
          <ChatInput
            onSend={sendMessage}
            disabled={isRunning}
            leading={
              <ChatInputMenu
                onGeneratePrompt={handleGeneratePrompt}
                disabled={workflow.status === "generating" || generatePrompt.inFlight}
                pending={generatePrompt.inFlight}
              />
            }
          />
        )}
      </div>
      <PromptDiffDialog
        open={diffOpen}
        generated={workflow.generatedPrompt ?? ""}
        prompt={workflow.prompt ?? ""}
        onClose={() => setDiffOpen(false)}
        // Unlike the live-edge convention elsewhere (gated on the 200ms
        // `status === "pending"` stage to avoid flashing on fast responses),
        // this has to flip true the instant the dialog opens: `open`,
        // `generated`, and `prompt` above are still last render's
        // (stale, usually empty) values until the request resolves, so a
        // `pending`-gated `loading` would show a misleading "no diff" beat
        // before the skeleton ever appears.
        loading={generatePrompt.inFlight}
      />
    </div>
  );
}

/** Full-screen error state shown when the workflow fails to load, with a retry action. */
function DesignSessionLoadError({ onRetry }: { onRetry: () => void }) {
  const t = useT();
  return (
    <div className="flex h-dvh flex-col items-center justify-center gap-4">
      <EmptyState
        icon={AlertTriangle}
        animation="wiggle"
        title={t("workflows.couldntLoadThisDesignSession")}
        description={t("workflows.somethingWentWrongWhileLoadingThisDesign")}
      />
      <Button variant="secondary" onClick={onRetry}>
        {t("common.retry")}
      </Button>
    </div>
  );
}

/**
 * Page shell: loads the workflow the design session belongs to, then renders
 * the design chat (or a skeleton / retryable error state).
 */
export default function DesignSessionPage() {
  const params = useParams<{ workflowId: string }>();
  const workflowId = params.workflowId;
  const [workflow, setWorkflow] = useState<Workflow | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [forbidden, setForbidden] = useState(false);
  const [retryCount, setRetryCount] = useState(0);

  // biome-ignore lint/correctness/useExhaustiveDependencies: retryCount is a bump counter that re-triggers the fetch, not a data dependency
  useEffect(() => {
    setLoadFailed(false);
    setForbidden(false);
    getWorkflow(workflowId, SUPPRESS_FORBIDDEN_TOAST)
      .then(setWorkflow)
      .catch((err: unknown) => {
        if (isForbiddenError(err)) {
          setForbidden(true);
          return;
        }
        console.error("failed to load design session", err);
        setLoadFailed(true);
      });
  }, [workflowId, retryCount]);

  const retry = useCallback(() => setRetryCount((c) => c + 1), []);

  return (
    <AuthProvider>
      {workflow ? (
        <DesignSessionView workflow={workflow} onWorkflowUpdate={setWorkflow} />
      ) : forbidden ? (
        <AccessDeniedState fill="screen" />
      ) : loadFailed ? (
        <DesignSessionLoadError onRetry={retry} />
      ) : (
        <WorkflowSessionSkeleton />
      )}
    </AuthProvider>
  );
}
