---
title: Sessions
sidebar_position: 4
---

# Sessions

A session is a chat several parties share: the agent, the person who opened it, and whoever else the work brings in. It is also where the agent draws interactive surfaces, so an exchange can be a form to fill in rather than a paragraph to answer in prose.

## Who shares one

| Session | Shared by | Everyone else |
|---|---|---|
| **Workflow session** | The run's initiator, and, to read and decide, the designated approver of any of its [approvals](./approvals.md) | An Admin of the tenant, and anyone the run [asked for input](../guides/workflow-executions.md#input-requests), sees it read-only; nobody else has access |
| **Design session** | Every Developer in the tenant, plus Super Admins and the workflow's creator | No access |

An approval addressed to a group brings in every member holding `approver`, so the chat follows the group's membership — deciding is what that access exists to enable. Because several people post into one conversation, every message carries a **sender avatar**, and each participant sees every reply as it is written, without reloading.

## How a turn runs

![Sequence diagram of one chat turn: the user's message travels from Frontend to Backend to the Model, the model's streamed reply and any render_a2ui surface flow back, and the user's filled-in surface makes the same round trip again.](./img/sessions-turn-flow.svg#gh-light-mode-only)
![Sequence diagram of one chat turn: the user's message travels from Frontend to Backend to the Model, the model's streamed reply and any render_a2ui surface flow back, and the user's filled-in surface makes the same round trip again.](./img/sessions-turn-flow-dark.svg#gh-dark-mode-only)

The backend bridges the AG-UI protocol to the agent: it translates events both ways, keeps the conversation in step, and streams events back to the browser as they arrive, so text appears incrementally rather than in one block at the end. Conversation state is kept under the chat's id, so reopening it continues where it left off.

Neither kind of session needs anyone's chat to be open: every one of their turns is run by A2Flow itself. In a workflow session that is the run's **kickoff**, as soon as the run is created; the turn that **resumes** it once an [approval](../guides/approvals.md) is decided or a form addressed to someone is answered; and the turn that resumes it once the time a task [had to wait for](../guides/workflows.md#how-the-agent-works-through-the-tasks) has come. In a design session it is the **generation** that writes the first draft, as soon as the workflow is generated. In both, it is also the turn that answers whatever a participant sends. The chat only hands A2Flow the message and shows the turn as it runs, to everyone watching, on whichever server it runs — closing the chat or reloading the page does not stop a turn, and reopening it picks the turn up where it is.

## Interactive surfaces

The `render_a2ui` tool is attached by the frontend — or, on a turn A2Flow runs itself, by the backend with the very same definition — and it carries the schema of the [A2UI](https://a2ui.org) component catalog the agent may draw from. When the model calls it the backend executes nothing — it forwards the call, and the browser is what draws the result.

| Component | Used for |
|---|---|
| `Text`, `Card`, `Row`, `Column` | Structure and copy |
| `TextField` | Free input |
| A choice picker | Selecting among allowed values. A single-choice picker with five or more options collapses into a dropdown, so the agent can list every EC2 instance type or region without burying the conversation |
| `Button` | Submitting the surface |

Clicking a button sends the surface's **whole data model** back — every value typed or selected, not just the button that was pressed. That is what lets the agent respond to what the user actually entered, and what lets a reloaded chat redisplay an answered surface filled in with the user's own values rather than the agent's defaults.

A surface too large to display safely is not drawn. In its place the chat shows an error banner — *This interactive surface was too large to display, so it was not shown.* — and everything around it stays usable, so you can ask the agent for a smaller one.

A surface the agent wrote incorrectly is not drawn either: the banner reads *This interactive surface could not be displayed because it is not valid.* The agent is told and writes it again by itself, once any other surface it drew in the same turn has been answered; the banner disappears when the new surface arrives. If no working surface follows, ask it to try again.

### A server's question, mid-call {#a-servers-question-mid-call}

One surface is not drawn by the agent at all. An MCP server may stop partway through a tool call to ask a person something — an *elicitation* — and the call stays open while it waits. Only a tool the workflow's design marks as asking may do this, and a task that uses one does not start until the run's initiator is in the chat: the session pauses in **Waiting for initiator**, the initiator is notified, and the task starts on the turn their **Resume** begins. A2Flow then records the question and appends it to the running turn's stream as an activity of its own, so every viewer sees it at once. The answer goes through a dedicated route rather than the chat input, because the session is still mid-turn: it is the waiting tool call, not a new turn, that picks it up. See [Confirmations from an MCP server](../guides/workflow-executions.md#mcp-server-confirmations) for what the person sees.

## Agent activity in the chat {#agent-activity-in-the-chat}

So you can see what the agent is doing between replies, its intermediate work is surfaced inline in the chat stream:

- **Working indicator** — while a run is in flight but nothing is on screen yet, a subtle pulse appears at the bottom of the message list.
- **Tool-call lines** — every backend tool call (e.g. `list_workflow_tasks`, `update_workflow_task`) becomes a compact status line that transitions from a spinner (`running…`) to a check (`done`). Calls routed through the [MCP gateway](./mcp-gateway-and-proxy.md) are shown under the **real MCP tool name** with an `MCP` tag. The `render_a2ui` and `render_approval` client tools, the tool that writes a session file, and the one that proposes [suggested replies](../guides/workflow-executions.md#suggested-replies) keep their dedicated UI and are not shown as tool lines.
- **Call details** — a tool line with arguments or a result **expands on click** to show both as formatted JSON, so what the agent actually sent and got back is inspectable without leaving the chat. A line answered by a [tool mock](./mcp-gateway-and-proxy.md#tool-mocks-and-dry-runs) carries a `Mocked` badge — and the chat is the *only* place to inspect one, since a stubbed call never reaches the proxy and so leaves no audit record.
- **Reasoning** — when a thinking-capable model streams its reasoning, the thoughts render as a muted "Thinking" panel. A model that reasons internally without emitting thought summaries produces no panel.

On session resume, **MCP tool calls**, **file cards** and the **suggested replies** of the last turn are reconstructed from history; other internal A2Flow tool calls and reasoning are live-only. A file card is rebuilt because the file outlives the run that produced it and the chat is the only place its download link appears; the suggestions are rebuilt because the question they answer is still open.

## Files in a session {#files-in-a-session}

A workflow session carries files as well as messages: ones a participant attached from the chat input, and ones the agent wrote while working. A design session has none.

Three rules define them:

- **Scope.** A file belongs to exactly one run. Nothing addresses a file without naming the run it is in, so one session's files are unreachable from another.
- **Lifetime.** Files live as long as their run and are removed with it. There is no separate cleanup and no expiry.
- **Access.** No permission of their own: attaching needs the standing to drive the run, downloading the standing to read its chat. Those are the same two rules the chat itself uses.

The agent may read and add, never replace or remove — a write under a name already taken is stored under a numbered variant. So a file a participant attached stays exactly as they attached it, whatever the run does afterwards.

What the agent knows about the files does not come from the browser. The server reads the session's file list and injects it into the run's context alongside the workflow prompt, the same way and for the same reason: a client-supplied list would be a client-supplied instruction.

Files are stored in the database, so they inherit its durability and its backup, and need no shared volume across replicas. Downloads are always served as an attachment under a generic content type, so nothing a participant or the agent stored can be rendered by a browser.
