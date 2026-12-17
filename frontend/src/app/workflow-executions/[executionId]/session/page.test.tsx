import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { User } from "@/lib/api";
import type { RootState } from "@/store";
import { store } from "@/store";
import { envelope, envelopeErr } from "@/test/msw/envelope";
import { APPROVAL_1, USER_1 } from "@/test/msw/handlers";
import { server } from "@/test/msw/server";
import { render, screen, waitFor, within } from "@/test/test-utils";
import WorkflowSessionPage from "./page";

/** The default `/workflow-executions/execution-1/session` handler's payload, for `server.use` overrides. */
const WORKFLOW_EXECUTION_1 = {
  id: "execution-1",
  tenantId: "tenant-1",
  sessionId: "executed-session-id",
  workflowId: "wf-1",
  name: "My Workflow",
  description: null,
  agentSkillId: "skill-1",
  agentSkillName: "My Skill",
  agentSkillRepoUrl: "https://github.com/example/repo",
  agentSkillRepoPath: "",
  skillDir: "/tmp/skill",
  initiatorId: "user",
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
  createdBy: "",
  updatedBy: "",
};

vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => (
    <a href={href}>{children}</a>
  ),
}));

const useExecutionSessionChatMock = vi.fn();

vi.mock("@/hooks/useExecutionSessionChat", () => ({
  useExecutionSessionChat: (...args: unknown[]) => useExecutionSessionChatMock(...args),
}));

vi.mock("@/components/MessageList", () => ({
  MessageList: ({ surfaceLockedNote }: { surfaceLockedNote?: string }) => (
    <div data-testid="message-list-mock" data-can-act={String(!surfaceLockedNote)}>
      {surfaceLockedNote}
    </div>
  ),
}));

vi.mock("@/components/ChatInput", () => ({
  ChatInput: ({
    onSend,
    disabled,
  }: {
    onSend: (message: string, files: File[]) => void;
    disabled?: boolean;
  }) => (
    <button
      type="button"
      data-testid="chat-input-mock"
      disabled={disabled}
      onClick={() => onSend("How much?", [])}
    >
      Send
    </button>
  ),
}));

/** A session row as `GET /workflow-executions/{id}/sessions` lists it. */
function sessionRow(fields: Record<string, unknown>) {
  return {
    parentId: null,
    kind: "task",
    workflowExecutionId: "execution-1",
    tenantId: "tenant-1",
    waitingOn: [],
    createdAt: "2026-01-01T00:00:00Z",
    updatedAt: "2026-01-01T00:00:00Z",
    createdBy: "user",
    updatedBy: "user",
    ...fields,
  };
}

/** Builds a preloaded auth slice so `AuthProvider` renders its children immediately. */
function authState(roles: string[]): Partial<RootState> {
  return {
    auth: {
      user: { id: "user", roles } as User,
      status: "authenticated",
      selectedTenantId: null,
      impersonatedUserId: null,
      impersonatedBy: null,
    },
  };
}

const AUTH_STATE = authState(["developer"]);

beforeEach(() => {
  vi.mocked(useParams).mockReturnValue({ workflowExecutionId: "execution-1" });
  useExecutionSessionChatMock.mockReturnValue({
    messages: [],
    isRunning: false,
    isStreaming: false,
    error: null,
    pendingRenderCalls: [],
    suggestions: [],
    sendMessage: vi.fn(),
    sendA2uiAction: vi.fn(),
    messageSenders: new Map(),
    senderUsers: new Map(),
    locallySentMessageIds: new Set(),
    messageTasks: new Map(),
    tasks: [],
  });
});

describe("WorkflowSessionPage", () => {
  it("renders a breadcrumb trail ending in Session, with the workflow name linking back to it", async () => {
    render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });
    const nav = await screen.findByRole("navigation", { name: "Breadcrumb" });
    expect(within(nav).getByRole("link", { name: "My Workflow" })).toHaveAttribute(
      "href",
      "/workflow-executions/execution-1"
    );
    expect(within(nav).getByText("Session")).toHaveAttribute("aria-current", "page");
  });

  it("keeps the workflow-execution crumb linked even when the parent workflow design has been deleted", async () => {
    server.use(
      http.get("http://localhost:8000/api/v1/workflow-executions/:id", () =>
        envelope({ ...WORKFLOW_EXECUTION_1, workflowId: null })
      )
    );
    render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });
    const nav = await screen.findByRole("navigation", { name: "Breadcrumb" });
    expect(within(nav).getByRole("link", { name: "My Workflow" })).toHaveAttribute(
      "href",
      "/workflow-executions/execution-1"
    );
  });

  it("shows a tab per session once the run branches, and follows the one in ?session=", async () => {
    server.use(
      http.get("http://localhost:8000/api/v1/workflow-executions/:id/sessions", () =>
        envelope(
          [
            { id: "executed-session-id", status: "idle", parentId: null },
            { id: "branch-1", status: "waiting_for_approval", parentId: "executed-session-id" },
          ].map((session) => ({
            ...session,
            workflowExecutionId: "execution-1",
            tenantId: "tenant-1",
            pendingInput: null,
            waitingOn: [],
            activeRunId: null,
            runEventIndex: 0,
            forkEventCount: 0,
            summary: null,
            createdAt: "2026-01-01T00:00:00Z",
            updatedAt: "2026-01-01T00:00:00Z",
            createdBy: "user",
            updatedBy: "user",
          }))
        )
      )
    );
    vi.mocked(useSearchParams).mockReturnValue(new URLSearchParams("session=branch-1") as never);
    try {
      render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

      expect(
        await screen.findByRole("tab", { name: "Branch 1 · Waiting for approval" })
      ).toHaveAttribute("aria-selected", "true");
      expect(screen.getByRole("tab", { name: "Main · Idle" })).toBeInTheDocument();
      expect(useExecutionSessionChatMock).toHaveBeenLastCalledWith(
        "execution-1",
        "branch-1",
        "user"
      );
    } finally {
      vi.mocked(useSearchParams).mockReturnValue(new URLSearchParams() as never);
    }
  });

  it("shows the access-denied state and no toast when loading the execution is FORBIDDEN", async () => {
    server.use(
      http.get("http://localhost:8000/api/v1/workflow-executions/:id", () =>
        envelopeErr(
          "FORBIDDEN",
          "Only the execution initiator, a designated approver, someone asked for input, or an admin can access this workflow execution",
          403
        )
      )
    );
    const beforeCount = store.getState().toast.items.length;

    render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

    expect(await screen.findByRole("heading", { name: "Access denied" })).toBeInTheDocument();
    expect(store.getState().toast.items.length).toBe(beforeCount);
  });

  it("shows the access-denied state when the chat history load is FORBIDDEN", async () => {
    useExecutionSessionChatMock.mockReturnValue({
      messages: [],
      isRunning: false,
      isStreaming: false,
      error: null,
      pendingRenderCalls: [],
      sendMessage: vi.fn(),
      sendA2uiAction: vi.fn(),
      messageSenders: new Map(),
      senderUsers: new Map(),
      locallySentMessageIds: new Set(),
      messageTasks: new Map(),
      tasks: [],
      forbidden: true,
    });

    render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

    expect(await screen.findByRole("heading", { name: "Access denied" })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByTestId("message-list-mock")).not.toBeInTheDocument());
  });

  it("lets the initiator act on the A2UI surfaces", async () => {
    // AuthProvider replaces the preloaded user with the `/auth/me` payload (USER_1).
    server.use(
      http.get("http://localhost:8000/api/v1/workflow-executions/:id", () =>
        envelope({ ...WORKFLOW_EXECUTION_1, initiatorId: "user-1" })
      )
    );
    render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });
    const list = await screen.findByTestId("message-list-mock");
    await waitFor(() => expect(list).toHaveAttribute("data-can-act", "true"));
  });

  it("locks the A2UI surfaces for a viewer who is not the initiator", async () => {
    server.use(
      http.get("http://localhost:8000/api/v1/workflow-executions/:id", () =>
        envelope({ ...WORKFLOW_EXECUTION_1, initiatorId: "someone-else" })
      )
    );
    render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });
    expect(await screen.findByTestId("message-list-mock")).toHaveAttribute("data-can-act", "false");
  });

  it("lets the initiator resume a session held back for them, by sending a message", async () => {
    const sendMessage = vi.fn();
    useExecutionSessionChatMock.mockReturnValue({
      ...useExecutionSessionChatMock(),
      sendMessage,
      tasks: [{ id: "task-1", title: "Rotate secret", status: "pending" }],
    });
    server.use(
      http.get("http://localhost:8000/api/v1/workflow-executions/:id", () =>
        envelope({ ...WORKFLOW_EXECUTION_1, initiatorId: "user-1" })
      ),
      http.get("http://localhost:8000/api/v1/workflow-executions/:id/sessions", () =>
        envelope([
          {
            id: "executed-session-id",
            status: "waiting_for_initiator",
            initiatorTaskId: "task-1",
            parentId: null,
            workflowExecutionId: "execution-1",
            tenantId: "tenant-1",
            waitingOn: [],
            createdAt: "2026-01-01T00:00:00Z",
            updatedAt: "2026-01-01T00:00:00Z",
            createdBy: "user",
            updatedBy: "user",
          },
        ])
      )
    );
    render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

    expect(await screen.findByText(/“Rotate secret” will ask you/)).toBeInTheDocument();
    screen.getByRole("button", { name: "Resume" }).click();

    expect(sendMessage).toHaveBeenCalledWith("I'm here — resume the workflow.");
  });

  it("sends a question to a consultation while the session awaits a decision", async () => {
    const sendMessage = vi.fn();
    const asked = vi.fn();
    useExecutionSessionChatMock.mockReturnValue({ ...useExecutionSessionChatMock(), sendMessage });
    server.use(
      http.get("http://localhost:8000/api/v1/workflow-executions/:id", () =>
        envelope({ ...WORKFLOW_EXECUTION_1, initiatorId: "user-1" })
      ),
      http.get("http://localhost:8000/api/v1/workflow-executions/:id/sessions", () =>
        envelope([sessionRow({ id: "executed-session-id", status: "waiting_for_approval" })])
      ),
      http.post(
        "http://localhost:8000/api/v1/workflow-executions/:id/sessions/:sid/consultation",
        async ({ params, request }) => {
          asked(params.sid, await request.json());
          return envelope(
            sessionRow({
              id: "consultation-1",
              kind: "consultation",
              parentId: "executed-session-id",
              status: "queued",
            }),
            202
          );
        }
      )
    );
    render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

    expect(await screen.findByText(/opens a consultation/)).toBeInTheDocument();
    screen.getByTestId("chat-input-mock").click();

    await waitFor(() =>
      expect(asked).toHaveBeenCalledWith("executed-session-id", { message: "How much?" })
    );
    expect(await screen.findByRole("tab", { name: "Consultation 1 · Queued" })).toBeInTheDocument();
    expect(sendMessage).not.toHaveBeenCalled();
  });

  describe("for someone who did not start the run", () => {
    // The signed-in user is USER_1 (`user-1`), to whom APPROVAL_1 is addressed.
    const API = "http://localhost:8000/api/v1";

    /** Serve a run someone else started, whose one session has the given status. */
    function serveRun(status: string) {
      server.use(
        http.get(`${API}/workflow-executions/:id`, () =>
          envelope({ ...WORKFLOW_EXECUTION_1, initiatorId: "someone-else" })
        ),
        http.get(`${API}/workflow-executions/:id/sessions`, () =>
          envelope([sessionRow({ id: "executed-session-id", status })])
        )
      );
    }

    it("lets an approver ask while the session awaits a decision", async () => {
      serveRun("waiting_for_approval");
      render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

      expect(await screen.findByText(/opens a consultation/)).toBeInTheDocument();
      expect(screen.getByTestId("chat-input-mock")).toBeEnabled();
      expect(screen.queryByText(/You can read this run/)).not.toBeInTheDocument();
    });

    it("does not say the chat is closed before it is known whether they may ask", async () => {
      let answer = () => {};
      const answered = new Promise<void>((resolve) => {
        answer = resolve;
      });
      const asked = vi.fn();
      serveRun("waiting_for_approval");
      server.use(
        http.get(`${API}/approvals`, async () => {
          asked();
          await answered;
          return envelope([]);
        })
      );
      render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

      await waitFor(() => expect(asked).toHaveBeenCalled());
      expect(screen.getByTestId("chat-input-mock")).toBeDisabled();
      expect(screen.queryByText(/You can read this run/)).not.toBeInTheDocument();
      answer();
      // Announced to screen readers, like the session's other notices.
      expect(await screen.findByRole("status")).toHaveTextContent(/You can read this run/);
    });

    it("looks again when the run's approvals could not be read", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      try {
        const asked = vi.fn();
        serveRun("waiting_for_approval");
        server.use(
          http.get(`${API}/approvals`, () => {
            asked();
            return asked.mock.calls.length === 1
              ? new HttpResponse(null, { status: 500 })
              : envelope([APPROVAL_1]);
          })
        );
        render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

        await waitFor(() => expect(asked).toHaveBeenCalledTimes(1));
        await vi.advanceTimersByTimeAsync(1_000);
        expect(screen.getByTestId("chat-input-mock")).toBeDisabled();
        expect(screen.queryByText(/You can read this run/)).not.toBeInTheDocument();

        await vi.advanceTimersByTimeAsync(5_000);
        await waitFor(() => expect(screen.getByTestId("chat-input-mock")).toBeEnabled());
      } finally {
        vi.useRealTimers();
      }
    });

    it("closes the chat to an approver once the run has moved on", async () => {
      serveRun("waiting_for_approval");
      const idle = useExecutionSessionChatMock();
      const { rerender } = render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });
      await waitFor(() => expect(screen.getByTestId("chat-input-mock")).toBeEnabled());

      // A turn starting re-reads the sessions, as each poll does.
      serveRun("running");
      useExecutionSessionChatMock.mockReturnValue({ ...idle, isRunning: true });
      rerender(<WorkflowSessionPage />);
      expect(await screen.findByText(/You can read this run/)).toBeInTheDocument();
      expect(screen.getByTestId("chat-input-mock")).toBeDisabled();
    });

    it("keeps the chat closed to a viewer who approves nothing in it", async () => {
      serveRun("waiting_for_approval");
      server.use(http.get(`${API}/approvals`, () => envelope([])));
      render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

      expect(await screen.findByText(/You can read this run/)).toBeInTheDocument();
      expect(screen.getByTestId("chat-input-mock")).toBeDisabled();
      expect(screen.queryByText(/opens a consultation/)).not.toBeInTheDocument();
    });
  });

  describe("with a form addressed to someone", () => {
    // The signed-in user is USER_1 (`user-1`, no role, in `group-1`), whatever is
    // preloaded: a participant in no way but being asked.
    const API = "http://localhost:8000/api/v1/workflow-executions/:id";

    /** Serve a run waiting on one request, overridden by `fields`. */
    function serveRequest(fields: Record<string, unknown>, initiatorId = "someone-else") {
      server.use(
        http.get(API, () => envelope({ ...WORKFLOW_EXECUTION_1, initiatorId })),
        http.get("http://localhost:8000/api/v1/approvals", () => envelope([])),
        http.get(`${API}/sessions`, () =>
          envelope([sessionRow({ id: "executed-session-id", status: "waiting_for_answer" })])
        ),
        http.get(`${API}/input-requests`, () =>
          envelope([
            {
              id: "req-1",
              workflowExecutionId: "execution-1",
              sessionId: "executed-session-id",
              tenantId: "tenant-1",
              title: "Budget code",
              assignee: "user-1",
              assigneeGroupId: null,
              status: "pending",
              toolCallId: "form-1",
              createdBy: "user",
              updatedBy: "user",
              ...fields,
            },
          ])
        )
      );
    }

    it("lets whoever was asked fill it in, or say why they cannot", async () => {
      const declineForm = vi.fn();
      useExecutionSessionChatMock.mockReturnValue({
        ...useExecutionSessionChatMock(),
        declineForm,
      });
      serveRequest({});
      render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

      expect(await screen.findByText(/You are asked for input: Budget code/)).toBeInTheDocument();
      expect(screen.getByTestId("message-list-mock")).toHaveAttribute("data-can-act", "true");
      // They may ask about it: what they type opens a consultation.
      expect(screen.getByTestId("chat-input-mock")).toBeEnabled();

      await userEvent.click(screen.getByRole("button", { name: "I can't answer" }));
      await userEvent.type(screen.getByRole("textbox"), "Ask Erin");
      await userEvent.click(screen.getByRole("button", { name: "Send reason" }));
      expect(declineForm).toHaveBeenCalledWith("form-1", "Ask Erin");
    });

    it("locks it for the initiator, naming whom the run waits for", async () => {
      serveRequest({ assignee: "dan" }, "user-1");
      server.use(
        http.post("http://localhost:8000/api/v1/users/resolve-names", () =>
          envelope([{ id: "dan", displayName: "Dan Test" }])
        )
      );
      render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

      expect(await screen.findByText(/Waiting for Dan Test to answer/)).toBeInTheDocument();
      const list = screen.getByTestId("message-list-mock");
      expect(list).toHaveAttribute("data-can-act", "false");
      expect(list).toHaveTextContent("Waiting for Dan Test to respond.");
      expect(screen.queryByRole("button", { name: "I can't answer" })).not.toBeInTheDocument();
    });

    it("locks it for the initiator before the server has linked the form", async () => {
      serveRequest({ assignee: "dan", toolCallId: null }, "user-1");
      render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

      const list = await screen.findByTestId("message-list-mock");
      await waitFor(() => expect(list).toHaveTextContent(/Waiting for .* to respond/));
      expect(list).toHaveAttribute("data-can-act", "false");
    });

    it("offers it to whoever was asked before the server has linked the form", async () => {
      serveRequest({ toolCallId: null });
      render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

      const list = await screen.findByTestId("message-list-mock");
      await waitFor(() => expect(list).toHaveAttribute("data-can-act", "true"));
      // Declining names the form, so it waits until that is known.
      expect(screen.queryByRole("button", { name: "I can't answer" })).not.toBeInTheDocument();
    });

    it("offers no form to the initiator until it is known whose they are", async () => {
      let answer = () => {};
      const answered = new Promise<void>((resolve) => {
        answer = resolve;
      });
      const asked = vi.fn();
      serveRequest({}, "user-1");
      server.use(
        http.get(`${API}/input-requests`, async () => {
          asked();
          await answered;
          return envelope([]);
        })
      );
      render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

      const list = await screen.findByTestId("message-list-mock");
      await waitFor(() => expect(asked).toHaveBeenCalled());
      expect(list).toHaveAttribute("data-can-act", "false");
      answer();
      await waitFor(() => expect(list).toHaveAttribute("data-can-act", "true"));
    });

    it("re-reads the requests when a turn ends, even if no session shows a change yet", async () => {
      let requestReads = 0;
      server.use(
        http.get(`${API}/sessions`, () => envelope([sessionRow({ id: "executed-session-id" })])),
        http.get(`${API}/input-requests`, () => {
          requestReads += 1;
          return envelope([]);
        })
      );
      const idle = useExecutionSessionChatMock();
      const { rerender } = render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });
      await waitFor(() => expect(requestReads).toBe(1));

      useExecutionSessionChatMock.mockReturnValue({ ...idle, isRunning: true });
      rerender(<WorkflowSessionPage />);
      useExecutionSessionChatMock.mockReturnValue({ ...idle, isRunning: false });
      rerender(<WorkflowSessionPage />);
      await waitFor(() => expect(requestReads).toBe(2));
    });

    describe("to someone who holds the approver role", () => {
      /** Sign in as USER_1 with the role, in a run whose one approval is `approver`'s. */
      function serveApprover(approver: string) {
        serveRequest({ status: "answered" });
        server.use(
          http.get("http://localhost:8000/api/v1/auth/me", () =>
            envelope({
              user: { ...USER_1, roles: ["approver"] },
              impersonatedBy: null,
              totpRequiredByTenant: false,
            })
          ),
          http.get("http://localhost:8000/api/v1/approvals", ({ request }) => {
            expect(new URL(request.url).searchParams.getAll("q")).toEqual([
              "workflowExecutionId:eq:execution-1",
            ]);
            return envelope([{ ...APPROVAL_1, approver, approverGroupId: null }]);
          })
        );
      }

      it("closes the chat when no approval of this run is theirs", async () => {
        serveApprover("someone-else");
        render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

        expect(await screen.findByText(/You can read this run/)).toBeInTheDocument();
        expect(screen.getByTestId("chat-input-mock")).toBeDisabled();
      });

      it("opens it for questions when one is", async () => {
        serveApprover("user-1");
        render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

        await screen.findByTestId("chat-input-mock");
        await waitFor(() => expect(screen.getByTestId("chat-input-mock")).toBeEnabled());
      });
    });

    it("leaves the chat readable but closed once they have answered", async () => {
      serveRequest({ status: "answered" });
      // The run has moved on to an approval, which others may ask about.
      server.use(
        http.get(`${API}/sessions`, () =>
          envelope([sessionRow({ id: "executed-session-id", status: "waiting_for_approval" })])
        )
      );
      render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

      expect(await screen.findByText(/You can read this run/)).toBeInTheDocument();
      expect(screen.getByTestId("chat-input-mock")).toBeDisabled();
      expect(screen.queryByText(/You are asked for input/)).not.toBeInTheDocument();
      expect(screen.queryByText(/opens a consultation/)).not.toBeInTheDocument();
    });

    it("re-reads the requests only once a session has changed", async () => {
      let updatedAt = "2026-12-16T00:00:00Z";
      let sessionReads = 0;
      let requestReads = 0;
      server.use(
        http.get(`${API}/sessions`, () => {
          sessionReads += 1;
          return envelope([sessionRow({ id: "executed-session-id", updatedAt })]);
        }),
        http.get(`${API}/input-requests`, () => {
          requestReads += 1;
          return envelope([]);
        })
      );
      const idle = useExecutionSessionChatMock();
      const { rerender } = render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });
      await waitFor(() => expect(requestReads).toBe(1));

      // A turn starting re-reads the sessions, as each poll does.
      useExecutionSessionChatMock.mockReturnValue({ ...idle, isRunning: true });
      rerender(<WorkflowSessionPage />);
      await waitFor(() => expect(sessionReads).toBe(2));

      updatedAt = "2026-12-16T00:00:01Z";
      useExecutionSessionChatMock.mockReturnValue({ ...idle, isRunning: false });
      rerender(<WorkflowSessionPage />);
      await waitFor(() => expect(sessionReads).toBe(3));
      await waitFor(() => expect(requestReads).toBe(2));
    });

    it("opens the branch that asks when the link names none", async () => {
      const replace = vi.fn();
      vi.mocked(useRouter).mockReturnValue({ replace } as never);
      serveRequest({ sessionId: "branch-1" });
      render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

      await waitFor(() =>
        expect(replace).toHaveBeenCalledWith(
          "/workflow-executions/execution-1/session?session=branch-1"
        )
      );
    });
  });

  it("names a branch's task in the timeline and opens that branch when it is clicked", async () => {
    const replace = vi.fn();
    vi.mocked(useRouter).mockReturnValue({ replace } as never);
    const task = (id: string, title: string, sessionId: string) => ({
      id,
      title,
      sessionId,
      status: "completed",
      workflowExecutionId: "execution-1",
      dependsOnIds: [],
      toolBindings: [],
    });
    useExecutionSessionChatMock.mockReturnValue({
      ...useExecutionSessionChatMock(),
      tasks: [task("t1", "Gather", "executed-session-id"), task("t2", "Estimate", "branch-1")],
    });
    server.use(
      http.get("http://localhost:8000/api/v1/workflow-executions/:id/sessions", () =>
        envelope([
          sessionRow({ id: "executed-session-id", status: "idle" }),
          sessionRow({ id: "branch-1", status: "done", parentId: "executed-session-id" }),
        ])
      )
    );
    render(<WorkflowSessionPage />, { preloadedState: AUTH_STATE });

    // The desktop sidebar and the drawer each render the timeline.
    const [branch] = await screen.findAllByTestId("workflow-task-branch");
    expect(branch).toHaveTextContent("Branch 1");

    screen.getAllByRole("button", { name: /Estimate/ })[0].click();
    expect(replace).toHaveBeenCalledWith(
      "/workflow-executions/execution-1/session?session=branch-1"
    );
  });
});
