/**
 * @module WorkflowSessionPage — the workflow session: the LLM chat a workflow
 * execution runs in, the run-time counterpart of the design session.
 *
 * A workflow session has no record of its own; it exists one-to-one with its
 * WorkflowExecution, so the `[executionId]` route segment identifies it and the
 * page loads that execution to render the chat.
 */
"use client";

import { AlertTriangle, Eye } from "lucide-react";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppHeader } from "@/components/AppHeader";
import { Breadcrumbs } from "@/components/admin/breadcrumbs";
import { AuthProvider } from "@/components/auth/auth-provider";
import { ChatInput } from "@/components/ChatInput";
import { ConsultationNotice } from "@/components/ConsultationNotice";
import { ExecutionSessionTabs, sessionNames } from "@/components/ExecutionSessionTabs";
import { InitiatorResumeNotice } from "@/components/InitiatorResumeNotice";
import { InputRequestNotice } from "@/components/InputRequestNotice";
import { MessageList } from "@/components/MessageList";
import { SessionNotice } from "@/components/SessionNotice";
import { AccessDeniedState } from "@/components/ui/access-denied-state";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorBanner } from "@/components/ui/error-banner";
import { SidebarDrawer } from "@/components/ui/sidebar-drawer";
import { WorkflowSessionSkeleton } from "@/components/WorkflowSessionSkeleton";
import { WorkflowTaskTimeline } from "@/components/WorkflowTaskTimeline";
import { useExecutionSessionChat } from "@/hooks/useExecutionSessionChat";
import { useGroupNames, useUserNames } from "@/hooks/useNames";
import { useSessionSenderRenderer } from "@/hooks/useSessionSenderRenderer";
import { useT } from "@/i18n/provider";
import {
  type ExecutionSession,
  getWorkflowExecution,
  type InputRequest,
  isForbiddenError,
  listApprovals,
  listExecutionSessions,
  listInputRequests,
  SUPPRESS_FORBIDDEN_TOAST,
  startSessionConsultation,
  type User,
  type WorkflowExecution,
} from "@/lib/api";
import { isApproverOf } from "@/lib/approval";
import { createFormToolCaller, FormToolContext } from "@/lib/formCalls";
import { isAddressedTo } from "@/lib/input-request";
import { hasRole, Role } from "@/lib/roles";
import { clearError } from "@/store/chatSlice";
import { useAppDispatch, useAppSelector } from "@/store/hooks";

/** How often (ms) to re-read the run's sessions, so new branches and status changes show. */
const SESSIONS_POLL_MS = 5_000;

/**
 * The run's sessions and its requests for input, re-read every
 * {@link SESSIONS_POLL_MS}, and the session the viewer is looking at — kept in
 * the `?session=` query parameter so a link can open a particular branch.
 * Defaults to the main session. `inputRequests` is null until first read.
 *
 * The requests are re-read only when a session's row changed: one is linked to
 * its form, answered, or cancelled just before its session's own state is
 * written, so `updatedAt` moves with every such change. Making one moves
 * nothing, so `reload(true)`, for when a turn has ended, re-reads them anyway.
 */
function useSessionSelection(execution: WorkflowExecution) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [sessions, setSessions] = useState<ExecutionSession[]>([]);
  const [inputRequests, setInputRequests] = useState<InputRequest[] | null>(null);
  const requested = searchParams.get("session");
  const selected = requested ?? execution.sessionId;

  const readFor = useRef<string | null>(null);
  const reload = useCallback(
    async (always = false) => {
      try {
        const list = await listExecutionSessions(execution.id);
        const versions = list.map((s) => `${s.id}:${s.updatedAt}`).join();
        if (always || versions !== readFor.current) {
          setInputRequests(await listInputRequests(execution.id));
          readFor.current = versions;
        }
        setSessions(list);
      } catch (err) {
        console.error("failed to list sessions", err);
      }
    },
    [execution.id]
  );

  useEffect(() => {
    const id = setInterval(() => void reload(), SESSIONS_POLL_MS);
    return () => clearInterval(id);
  }, [reload]);

  const select = useCallback(
    (sessionId: string) => {
      const query = sessionId === execution.sessionId ? "" : `?session=${sessionId}`;
      router.replace(`/workflow-executions/${execution.id}/session${query}`);
    },
    [router, execution.id, execution.sessionId]
  );

  /** Show a session the server just returned, without waiting for the next poll. */
  const add = useCallback((session: ExecutionSession) => {
    setSessions((list) => [...list.filter((s) => s.id !== session.id), session]);
  }, []);
  return { sessions, inputRequests, requested, selected, select, add, reload };
}

/**
 * Whether an approval of the run is addressed to the viewer, which lets them
 * ask about a request the run waits on -- unlike the `approver` role alone.
 * Null until known; a read that fails is tried again every
 * {@link SESSIONS_POLL_MS}, since nothing else changes while the run waits.
 *
 * @param executionId - The run.
 * @param viewer - The signed-in user.
 * @param inputRequests - The run's requests for input. Read again with them,
 *   since the turn that changed them may have asked for an approval too; null
 *   to not look at all.
 */
function useApprovesRun(
  executionId: string,
  viewer: User | null,
  inputRequests: InputRequest[] | null
): boolean | null {
  const [approves, setApproves] = useState<boolean | null>(null);
  useEffect(() => {
    if (!viewer || !inputRequests) return;
    let active = true;
    let retry: ReturnType<typeof setTimeout> | undefined;
    const read = () => {
      listApprovals({
        limit: 1000,
        filters: [{ field: "workflowExecutionId", op: "eq", value: executionId }],
      })
        .then((approvals) => {
          if (active) setApproves(approvals.some((a) => isApproverOf(a, viewer)));
        })
        .catch((err: unknown) => {
          console.error("failed to list the run's approvals", err);
          if (active) retry = setTimeout(read, SESSIONS_POLL_MS);
        });
    };
    read();
    return () => {
      active = false;
      clearTimeout(retry);
    };
  }, [executionId, viewer, inputRequests]);
  return approves;
}

/** Renders the chat UI for an already-loaded WorkflowExecution, including the task timeline and message list. */
function WorkflowSessionView({ execution }: { execution: WorkflowExecution }) {
  const t = useT();
  const dispatch = useAppDispatch();
  const currentUser = useAppSelector((s) => s.auth.user);
  const { sessions, inputRequests, requested, selected, select, add, reload } =
    useSessionSelection(execution);
  const {
    messages,
    isRunning,
    isStreaming,
    error,
    pendingRenderCalls,
    suggestions,
    sendMessage,
    sendA2uiAction,
    declineForm,
    messageSenders,
    senderUsers,
    locallySentMessageIds,
    messageTasks,
    tasks,
    forbidden: chatForbidden,
  } = useExecutionSessionChat(execution.id, selected, execution.initiatorId);
  const callTool = useMemo(
    () => createFormToolCaller(execution.id, selected),
    [execution.id, selected]
  );
  // A turn starting or ending changes what the sessions wait on: read it then,
  // rather than on the next poll, so a form is never offered to the wrong person.
  useEffect(() => {
    void reload(!isRunning);
  }, [isRunning, reload]);
  const [timelineCollapsed, setTimelineCollapsed] = useState(false);
  const [timelineDrawerOpen, setTimelineDrawerOpen] = useState(false);
  // Focus state shared by the timeline and chat: a hovered entry wins over the
  // scroll-spy position so a deliberate hover always drives the highlight.
  const [hoveredTaskId, setHoveredTaskId] = useState<string | null>(null);
  const [scrolledTaskId, setScrolledTaskId] = useState<string | null>(null);
  const highlightedTaskId = hoveredTaskId ?? scrolledTaskId;

  // Task lookup for labelling the chat groups, a shared task-id -> ordinal map so
  // the timeline and chat badges match, and the in-progress task to highlight in
  // the timeline (the latest by createdAt when several are running — `tasks` is
  // already in createdAt order, so that's simply the last one).
  const tasksById = useMemo(() => new Map(tasks.map((t) => [t.id, t])), [tasks]);
  const taskIndexById = useMemo(() => new Map(tasks.map((t, i) => [t.id, i + 1])), [tasks]);
  const activeTaskId = useMemo(() => {
    const running = tasks.filter((t) => t.status === "in_progress");
    return running.at(-1)?.id ?? null;
  }, [tasks]);

  // How the timeline tells the run's sessions apart: the tab names of every
  // session but the main one (only a branch ever works a task), and the session
  // whose tasks are on screen — for a consultation, which works none, the
  // session it was opened from.
  const branchNames = useMemo(() => {
    const names = sessionNames(sessions, execution.sessionId, t);
    names.delete(execution.sessionId);
    return names;
  }, [sessions, execution.sessionId, t]);
  const viewedSession = sessions.find((s) => s.id === selected);
  const viewedSessionId =
    viewedSession?.kind === "consultation" ? (viewedSession.parentId ?? selected) : selected;

  /**
   * Scroll the chat to the group that introduces the selected task — or, when
   * another session works that task, switch to that session, whose chat has it.
   */
  const handleSelectTask = (taskId: string) => {
    const owner = tasksById.get(taskId)?.sessionId;
    if (owner && owner !== selected) {
      select(owner);
      return;
    }
    document
      .getElementById(`wf-task-group-${taskId}`)
      ?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  // Who sent each message: the workflow agent for its own messages, and the
  // resolved human (applicant or approver) for everything a person said or acted
  // on. Drives both the avatar beside the message and which side of the thread
  // it takes. Shared with the design session — see the hook.
  const { renderAvatar, isOwnMessage } = useSessionSenderRenderer({
    agentLabel: execution.name,
    ownerUserId: execution.initiatorId,
    messageSenders,
    senderUsers,
    locallySentMessageIds,
    currentUser,
  });

  // The form the selected session waits on, when it is addressed to someone. The
  // server links the two (`toolCallId`) a moment after the turn's stream ends:
  // until then the request alone says the form is not the initiator's.
  const openRequests = (inputRequests ?? []).filter((r) => r.status === "pending");
  const request = openRequests.find((r) => r.sessionId === selected);
  const userNames = useUserNames([request?.assignee]);
  const groupNames = useGroupNames([request?.assigneeGroupId]);
  const recipientId = request?.assignee ?? request?.assigneeGroupId ?? "";
  const recipient = userNames.get(recipientId) ?? groupNames.get(recipientId) ?? recipientId;

  // An approver shares the chat but only their approval is theirs to act on;
  // the forms the agent renders belong to the initiator, or to whoever the form
  // is addressed to. The backend rejects anyone else's submission, so this only
  // keeps the UI honest. Nobody's, until it is known which.
  const isInitiator = currentUser?.id === execution.initiatorId;
  const canActOnSurfaces =
    inputRequests !== null && (request ? isAddressedTo(request, currentUser) : isInitiator);
  let waitingNote = t("app.waitingForTheInitiatorToRespond");
  if (inputRequests === null) waitingNote = t("common.loading");
  else if (request) waitingNote = t("app.waitingForRecipientToRespond", { recipient });

  // Only the initiator (or a super admin) drives the run. Everyone else reads
  // the chat; while the viewed session waits on someone, an approver of the run
  // and whoever that request is addressed to may also ask about it -- from the
  // session or in its consultation. Mirrors `WorkflowExecutionAccessPolicy`.
  const canDrive = isInitiator || hasRole(currentUser, Role.SUPER_ADMIN);
  const waitingStatus = sessions.find((s) => s.id === viewedSessionId)?.status;
  const waitsOnSomeone =
    waitingStatus === "waiting_for_approval" || waitingStatus === "waiting_for_answer";
  const approvesRun = useApprovesRun(
    execution.id,
    currentUser,
    canDrive || !waitsOnSomeone ? null : inputRequests
  );
  const canConsult =
    openRequests.some((r) => r.sessionId === viewedSessionId && isAddressedTo(r, currentUser)) ||
    (approvesRun === true && waitsOnSomeone);
  const readOnly = !canDrive && !canConsult;
  // Said, and announced, only once it is known that they may not ask either.
  const showsReadOnly =
    readOnly &&
    inputRequests !== null &&
    waitingStatus !== undefined &&
    (!waitsOnSomeone || approvesRun !== null);

  // A notification links to the run, not to the branch that asks: open that one.
  const routedToRequest = useRef(false);
  useEffect(() => {
    if (routedToRequest.current || inputRequests === null || !currentUser) return;
    routedToRequest.current = true;
    const mine = inputRequests.find((r) => r.status === "pending" && isAddressedTo(r, currentUser));
    if (!requested && mine && mine.sessionId !== selected) select(mine.sessionId);
  }, [inputRequests, currentUser, requested, selected, select]);

  // The selected session, while it holds a task back for its initiator.
  const waitingForInitiator =
    viewedSession?.status === "waiting_for_initiator" ? viewedSession : undefined;
  // While the selected session waits on an approval or someone's answer it takes
  // no messages: a question opens (or continues) its consultation, shown in a
  // tab of its own.
  const awaitingApproval = viewedSession?.status === "waiting_for_approval";
  const asksInConsultation = awaitingApproval || request != null;
  const askInConsultation = useCallback(
    async (message: string) => {
      try {
        const consultation = await startSessionConsultation(execution.id, selected, message);
        add(consultation);
        select(consultation.id ?? selected);
      } catch (err) {
        // The error toast already explains it.
        console.error("failed to open a consultation", err);
      }
    },
    [execution.id, selected, add, select]
  );

  if (chatForbidden) {
    return <AccessDeniedState fill="screen" />;
  }

  return (
    <div className="flex h-dvh overflow-hidden">
      <WorkflowTaskTimeline
        tasks={tasks}
        activeTaskId={activeTaskId}
        taskIndexById={taskIndexById}
        highlightedTaskId={highlightedTaskId}
        branchNames={branchNames}
        viewedSessionId={viewedSessionId}
        onSelectTask={handleSelectTask}
        onHoverTask={setHoveredTaskId}
        collapsed={timelineCollapsed}
        onToggle={() => setTimelineCollapsed((c) => !c)}
        className="max-md:hidden"
      />
      <SidebarDrawer
        open={timelineDrawerOpen}
        onClose={() => setTimelineDrawerOpen(false)}
        label={t("workflowExecutions.workflowTasks2")}
      >
        <WorkflowTaskTimeline
          tasks={tasks}
          activeTaskId={activeTaskId}
          taskIndexById={taskIndexById}
          highlightedTaskId={highlightedTaskId}
          branchNames={branchNames}
          viewedSessionId={viewedSessionId}
          onSelectTask={(taskId) => {
            setTimelineDrawerOpen(false);
            handleSelectTask(taskId);
          }}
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
              { label: t("common.workflowExecutions"), href: "/workflow-executions" },
              // Links to this session's own execution record. Unlike the
              // (nullable) design-time workflow id, the execution id always
              // exists — even after its parent workflow design has been deleted.
              { label: execution.name, href: `/workflow-executions/${execution.id}` },
              { label: t("common.session") },
            ]}
          />
          <ExecutionSessionTabs
            sessions={sessions}
            mainSessionId={execution.sessionId}
            value={selected}
            onChange={select}
          />
        </div>

        {error && (
          <div className="shrink-0 mx-4 mt-3">
            <ErrorBanner error={error} onDismiss={() => dispatch(clearError())} />
          </div>
        )}

        <FormToolContext.Provider value={callTool}>
          <MessageList
            messages={messages}
            isStreaming={isStreaming}
            isRunning={isRunning}
            renderAvatar={renderAvatar}
            isOwnMessage={isOwnMessage}
            messageTasks={messageTasks}
            tasksById={tasksById}
            taskIndexById={taskIndexById}
            highlightedTaskId={highlightedTaskId}
            onVisibleTaskChange={setScrolledTaskId}
            onHoverTask={setHoveredTaskId}
            onAction={sendA2uiAction}
            pendingRenderCalls={pendingRenderCalls}
            surfaceLockedNote={canActOnSurfaces ? undefined : waitingNote}
            canEditFiles={canDrive}
          />
        </FormToolContext.Provider>
        {waitingForInitiator && !isRunning && (
          <InitiatorResumeNotice
            taskTitle={tasksById.get(waitingForInitiator.initiatorTaskId ?? "")?.title ?? null}
            canResume={isInitiator}
            onSend={sendMessage}
          />
        )}
        {awaitingApproval && !isRunning && !readOnly && <ConsultationNotice />}
        {request?.toolCallId && !isRunning && !readOnly && (
          <InputRequestNotice
            key={request.id}
            title={request.title}
            recipient={recipient}
            canAnswer={canActOnSurfaces}
            onDecline={(reason) => void declineForm(request.toolCallId ?? "", reason)}
          />
        )}
        {showsReadOnly && (
          <SessionNotice
            icon={Eye}
            message={t("app.youCanReadThisRunButNot")}
            testId="chat-read-only"
          />
        )}
        <ChatInput
          onSend={asksInConsultation ? askInConsultation : sendMessage}
          disabled={isRunning || readOnly}
          allowAttachments={canDrive && !asksInConsultation}
          suggestions={suggestions}
        />
      </div>
    </div>
  );
}

/** Full-screen error state shown when the WorkflowExecution record fails to load, with a retry action. */
function WorkflowSessionLoadError({ onRetry }: { onRetry: () => void }) {
  const t = useT();
  return (
    <div className="flex h-dvh flex-col items-center justify-center gap-4">
      <EmptyState
        icon={AlertTriangle}
        animation="wiggle"
        title={t("workflowExecutions.couldntLoadThisWorkflow")}
        description={t("workflowExecutions.somethingWentWrongWhileLoadingThisWorkflow")}
      />
      <Button variant="secondary" onClick={onRetry}>
        {t("common.retry")}
      </Button>
    </div>
  );
}

export default function WorkflowSessionPage() {
  const params = useParams<{ executionId: string }>();
  const executionId = params.executionId;
  const [workflowExecution, setWorkflowExecution] = useState<WorkflowExecution | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [forbidden, setForbidden] = useState(false);
  const [retryCount, setRetryCount] = useState(0);

  // biome-ignore lint/correctness/useExhaustiveDependencies: retryCount is a bump counter that re-triggers the fetch, not a data dependency
  useEffect(() => {
    setLoadFailed(false);
    setForbidden(false);
    getWorkflowExecution(executionId, SUPPRESS_FORBIDDEN_TOAST)
      .then(setWorkflowExecution)
      .catch((err: unknown) => {
        if (isForbiddenError(err)) {
          setForbidden(true);
          return;
        }
        console.error("failed to load workflow execution", err);
        setLoadFailed(true);
      });
  }, [executionId, retryCount]);

  const retry = useCallback(() => setRetryCount((c) => c + 1), []);

  return (
    <AuthProvider>
      {workflowExecution ? (
        <WorkflowSessionView execution={workflowExecution} />
      ) : forbidden ? (
        <AccessDeniedState fill="screen" />
      ) : loadFailed ? (
        <WorkflowSessionLoadError onRetry={retry} />
      ) : (
        <WorkflowSessionSkeleton />
      )}
    </AuthProvider>
  );
}
