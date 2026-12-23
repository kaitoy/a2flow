---
title: Workflow Executions
sidebar_position: 4
---

# Workflow Executions

A workflow execution is one run of a [workflow](./workflows.md). It holds its own copy of the workflow's name, description, tasks and tags, so a run's history stays faithful to what actually ran even after the workflow it came from is edited or deleted.

Open **Workflow Executions** in the admin sidebar to browse them. Unlike the other sections, a run is a history rather than a record to edit, so there is no edit form — its screens either show the run or let you join it. Its **Tags** column and field are read-only for the same reason — see [Workflow execution and approval tags](./tags.md#execution-and-approval-tags).

| Screen | How to get there | What it shows |
|---|---|---|
| **Workflow Executions** list | Admin sidebar → Workflow Executions | Every run, with its status, and per-row actions |
| **Workflow session** | The Open Workflow Session action on a row | The chat the run happens in — join it, watch it, answer it |
| **Workflow Tasks** | A row's tasks link | The run's tasks and their statuses, read-only, as a Table or a Graph |
| **Tool Invocations** | The run detail header | The MCP tool calls the run made, and how each was decided |

**Mocked** marks a run that stubbed any of its tools with a [tool mock](./tool-mocks.md).

The [**Columns** menu](./admin-ui.md#choosing-columns) offers two more columns that start hidden. **Workflow** shows the run's parent workflow under its current name and links to it — each row's own name is a snapshot fixed when the run started, so this column is how you see what that workflow is called today. **Draft** shows a checkmark for a [test run](./workflows.md#running-a-workflow) — one started from a workflow that was still `draft`, or from the [unpublished edits](./workflows.md#trying-the-edits-out) of a `modified` one. Either way it exercised a design nobody had approved, so it is left out of the [operations metrics](../operations/metrics.md); the column works as a Yes/No filter to hide them.

A run's detail page shows its **Version**: the published version of the workflow it copied its tasks from, such as `v3`, or `—` for a test run, which ran a design no version recorded. See [Version history and rolling back](./workflows.md#version-history).

## Run status

![State machine showing a run starting as running, moving to scheduled while it only waits on a time and back when it resumes, then settling completed once every task has ended with none failed, or failed once every task has ended with at least one failure.](./img/workflow-executions-status.svg#gh-light-mode-only)
![State machine showing a run starting as running, moving to scheduled while it only waits on a time and back when it resumes, then settling completed once every task has ended with none failed, or failed once every task has ended with at least one failure.](./img/workflow-executions-status-dark.svg#gh-dark-mode-only)

A run starts `running` and settles once it has at least one task and every task has reached a terminal state — `completed`, `failed` or `skipped`. A run whose tasks include a failure ends `failed`. The finish time is stamped at that moment and is never moved by a later edit, and a run with no tasks at all stays `running`. These are the numbers the [operations metrics](../operations/metrics.md) count.

While an unfinished run has nothing to do but wait for a time — a task asked to wait, its session shows **Scheduled until …**, and every other session is idle or done — the run shows `scheduled` instead of `running`. It goes back to `running` as soon as a session resumes, whether the time has come or someone sent it a message. The [operations metrics](../operations/metrics.md) count a `scheduled` run as active, just like a `running` one.

When a task fails, any task still waiting on it — directly or down the chain — is set to `skipped`, since it can no longer run; that is what lets the run settle rather than hang on a task that will never start. Tasks on branches that do not depend on the failed one are unaffected, so a run can still be `running` for a while after a failure until they too finish.

## The workflow session screen {#the-workflow-session-screen}

The workflow session is the chat one run happens in. It opens with the run's kickoff message and the agent already working — the run starts as soon as it is created, whether or not anyone opens this screen.

![Flowchart showing the workflow session screen layout: the task timeline and the messages grouped by task sit side by side, and messages lead into the chat input.](./img/workflow-executions-layout.svg#gh-light-mode-only)
![Flowchart showing the workflow session screen layout: the task timeline and the messages grouped by task sit side by side, and messages lead into the chat input.](./img/workflow-executions-layout-dark.svg#gh-dark-mode-only)

### Who shares it

A run's chat is **shared by its participants**, not private to whoever started it:

| Who | What they get |
|---|---|
| The **initiator** who started the run | The full conversation, and the chat input |
| A **designated approver** of one of its [approvals](./approvals.md) | The same conversation and state, to read — approving resumes the original run rather than starting a fresh, empty one. Their approval is the one thing that is theirs to act on: they cannot send messages to the run, before or after deciding, but may ask about a request in a [consultation](#consultations) while a session waits. An input form the agent renders for any other step — or a [confirmation an MCP server asks for](#mcp-server-confirmations) — is read-only for them, with a "Waiting for the initiator to respond." note beneath it |
| Anyone the run **asked for input** (see [Input requests](#input-requests)) | The same conversation, read-only, whatever their roles. They answer the form addressed to them and, while it is open, may ask about it in a [consultation](#consultations) |
| An **Admin** of the tenant | Read-only visibility |
| Anyone else | No access |

When an approval is addressed to a **group**, every member holding `approver` is a participant, so the chat follows the group's membership: adding someone to an approver group opens every run that group has been asked to approve, and removing them closes it again. That is the direct consequence of "any member can settle it" — deciding is what the chat access exists to enable. A member who does not hold `approver` gets nothing from the membership. A group asked for **input** is different: answering takes no role, so every member can read the run.

### Sender avatars

Because several people post into one chat — the applicant, the approvers, and the agent — every message carries a **sender avatar**. Hovering it reveals the sender's name; the agent's badge reveals the workflow name. Clicking a button inside a rendered interactive surface is attributed the same way, showing the acting user's avatar beside that surface once the click resolves.

### The task timeline

A collapsible **task timeline** runs down the left edge: the run's tasks in order, each with a numbered, status-coloured badge, the in-progress one highlighted. The chat wraps each run of consecutive messages belonging to the same task in a **task group** — a status-coloured left rail with a numbered heading matching the timeline badge — so the boundary of each task is obvious at a glance.

The two are linked both ways:

- Scrolling the chat highlights the task at the top of the viewport in the timeline.
- Hovering either a timeline entry or a chat group highlights its counterpart.
- Clicking a timeline entry scrolls the chat to that task's group — or, if another session works the task, [opens that session's tab](#branch-sessions).

### Live updates

Every participant watching the run sees each reply as it is written — whoever's message started it, and also the turns A2Flow runs on its own, such as the kickoff, the resumption after an approval, and the resumption of a session that was waiting for a time. When a reply starts — to a message you sent, wherever you are scrolled to, or to anyone else's while you are near the bottom — the chat scrolls once so the latest message sits at the top of the screen, and the reply is written into the empty space below it; the view stays put while it is written, even once the reply runs past the bottom of the screen. Outside a reply, the view follows new messages to the bottom only when you are already scrolled near the bottom, and it never scrolls while you are scrolled up reading earlier messages. When a new message arrives, or a reply finishes, below the screen out of sight, a **New messages below** button appears at the bottom of the chat. Click it to jump to the latest message; if the reply is still being written, the view then follows it until it finishes.

A message you send waits for the agent: while it is still working on a turn, the message is refused and you can send it again once the reply has finished. A session waiting for an approval takes no messages, because the approval's decision is what moves it on, and neither does one waiting for someone's answer. A question you send then goes to a [consultation](#consultations) instead.

The [design session](./workflows.md#adjusting-the-task-templates) is a shared chat too, with the same avatars. It is shared by the tenant's Developers rather than by a run's participants, and it refreshes itself every few seconds rather than showing other people's replies as they are written.

### Branch sessions

When the run's task graph branches, A2Flow may split the run across several sessions so the branches move forward together — see [Parallel branches](../architecture/workflow-execution.md#parallel-branches). A row of tabs then appears under the breadcrumbs, one per session, each labelled with its status:

| Tab | What it is |
|---|---|
| **Main** | The session the run started in. It works the joins and the tasks that follow a finished branch |
| **Branch 1**, **Branch 2**, … | A branch session, forked when a branch became ready while its session was busy |
| **Consultation 1**, … | A [consultation](#consultations), opened by a question asked while a session waited for an approval or an answer |

| Status | Meaning |
|---|---|
| Queued | A turn is about to start |
| Running | The agent is working |
| Waiting for input | An input form is waiting for an answer |
| Waiting for approval | An approval this session requested is undecided |
| Waiting for answer | A form addressed to someone other than the initiator is waiting for their answer (see [Input requests](#input-requests)) |
| Waiting for initiator | The next task will [ask the initiator questions](#mcp-server-confirmations) while it runs, so it waits for them to resume it from the chat |
| Scheduled until … | A task must wait for a time; the session resumes on its own at the time shown. A message sent to it resumes it early |
| Idle | Nothing to do right now; the session waits for its next task |
| Done | The session finished its work. A finished branch leaves a summary for the main session |
| Error | The last turn failed |

Click a tab to open that session's chat; the view follows the selected session, and the URL keeps it, so a link to the page opens the same tab. A run that never branches and has no consultation shows no tabs.

The task timeline tells the sessions apart too. A task a branch session works is indented off the timeline's line and labelled with the branch's name (**Branch 1**). Tasks worked by a session other than the one whose tab is open are dimmed, and clicking one opens its session's tab instead of scrolling the chat. A task that is not ready yet belongs to no session, so it is neither indented nor dimmed.

### Consultations {#consultations}

A session waiting for an approval, or for the answer to an [input request](#input-requests), takes no messages, but the request may still raise questions, such as what the instance will cost or why this target was chosen. While the session waits, a note above the chat input says that a question goes to a consultation.

1. Type the question in the waiting session's chat and send it.
2. A **Consultation** tab opens with your question, and the agent answers there. It starts from everything the waiting session knew up to the approval request, and it can also read the [knowledge bases](./knowledge-bases.md) linked to the workflow. It cannot use the MCP servers' tools, so a question that needs a fresh look at the target system has to wait until the run continues.
3. Keep asking in that tab. Everyone who shares the chat can write there, so the approver and the person who started the run can also discuss the request with each other. Each message shows who sent it.
4. Decide the approval, or answer the form, as usual. That closes the consultation: its tab changes to **Done** and accepts no more messages.

| A consultation | |
|---|---|
| Can | Answer from the request's context, the linked knowledge bases, the run's tasks and approvals, and the files in the session |
| Cannot | Use any MCP server tool, change a task, request an approval or input, schedule a wait, or add a file |
| Leaves behind | Nothing in the run. The waiting session never sees what was said there; the conversation stays readable in its tab |

Another question asked before the same request is settled goes to the same consultation.

### Suggested replies {#suggested-replies}

When the agent stops to wait for you — it asked a question, wants a value, or needs a go-ahead — a row of **suggested replies** appears above the chat input: a few short answers it expects, such as `Yes, go ahead` or `Skip this step`.

| | |
|---|---|
| **Clicking one** | Puts that text into the chat input. Nothing is sent — edit it, or send it as it is |
| **While the agent is working** | The row is hidden; it comes back with the agent's next question |
| **After you reply** | The row goes away, and the next question brings its own suggestions |
| **After a reload** | The same row is there, for every participant who can send |

The suggestions are the agent's guess at what you would type, not a menu of the only allowed answers — a question with a fixed set of answers is asked as a choice inside the message instead. The row is a workflow session feature; the design session has none.

### Input requests {#input-requests}

The forms the agent shows are the initiator's to fill in. When a task needs something **another person or team** knows, such as a budget code from Finance, the agent asks them instead. Say who to ask when you generate the workflow or in its design session, and the question becomes a task of its own.

1. When the run reaches the task, its session shows **Waiting for answer**, and whoever is asked gets an `input_request` [notification](./notifications.md).
2. The notification opens the run's chat. The form is in the chat, and a note above the chat input names the request.
3. They fill the form in and submit it. The run goes on straight away, on behalf of its initiator, and their avatar appears beside the form.

| | |
|---|---|
| **Who can be asked** | Any user who can sign in, or a [user group](./users-and-groups.md#user-groups) with at least one such member. No role is needed, but they must hold the run's [access-control tags](./tags.md#execution-and-approval-tags) |
| **Who answers** | The person asked, or any member of the group — the **first** answer settles it. Nobody else can, not even the initiator or a Super Admin; they see whom the form waits for beneath it |
| **What they can read** | The run's **whole chat**, even after they have answered. For a group, that includes members added later |
| **What they cannot do** | Send messages to the run, attach files, or change its tasks |
| **Asking back** | A question they send while the form is open goes to a [consultation](#consultations) |
| **I can't answer** | Returns the request with a reason. The agent asks someone else, or marks the task `failed` |
| **If nobody answers** | The run keeps waiting. There is no deadline |

The answer stays in the chat. There is no separate list of input requests, unlike [approvals](./approvals.md#browsing-approvals).

Some forms collect data that is kept beyond the chat. What is submitted on them is also listed under [Collected Data](./collected-data.md), and a value that does not fit is refused, leaving the form open to correct.

### Forms that check what you enter {#forms-that-check-what-you-enter}

A form can check a value before you submit it, and can look things up while you fill it in, without a message to the agent.

| | |
|---|---|
| **A value breaks a rule** | A message under the field says what is wrong |
| **A tool checks the value** | Once you pause or leave the field, the form shows **Checking...**, and its buttons wait for the result |
| **A choice depends on another field** | The options are loaded again when that field changes. A choice that is no longer among them is cleared |
| **The tool gives no answer** | The form says so and lets you go on. Where options cannot be loaded, you can type the value; where several may be chosen, press Enter after each one |

Only a tool the workflow's design [opens to forms](./workflows.md#adjusting-the-task-templates) can be used this way, and only by whoever may submit the form. Each lookup is a real tool call: it is held to the task's approval and is listed in [Tool Invocations](./audit-logs.md).

### Confirmations from an MCP server {#mcp-server-confirmations}

Some MCP servers stop in the middle of a tool call to ask a person something before they go on — the Azure MCP Server, for one, asks for consent before every operation on a Key Vault secret. A tool like that is marked as **asking the initiator** in the workflow's design: tell the design agent which task's tool asks, when you generate the workflow or in its design session. A tool that is not marked is not allowed to ask, and its call fails instead of waiting.

A task that uses a marked tool waits for the run's initiator before it starts, so they are there when the questions come:

1. When the run reaches the task, its session shows **Waiting for initiator**, and the initiator gets an `elicitation_request` [notification](./notifications.md). Nothing waits on a clock in the meantime.
2. The initiator opens the run's chat. Above the chat input, a note names the task, with a **Resume** button. Others see only that the run waits for the initiator.
3. **Resume** sends a message in the initiator's name, and the task starts. Typing any message of their own does the same.
4. Each question appears in the chat as a card titled "*server* asks for confirmation", naming the tool that is waiting on it, with a small form underneath.


| | |
|---|---|
| **Who answers** | The run's initiator only. Approvers and Admins see the question with "Waiting for the initiator to respond." beneath it |
| **Accept** | Sends the form's values. What they mean is up to the server — the Azure MCP Server's form is a choice between **Approve** and **Reject** |
| **Decline** | Refuses to answer |
| **Cancel** | Dismisses the question without choosing |
| **While it waits** | The agent's turn is still running, so the chat input stays disabled |
| **If nobody answers** | The question expires — after 15 minutes unless the deployment [says otherwise](../operations/configuration.md#mcp-tools-and-approvals) — and the server is told it was dismissed |

The card belongs to the turn that asked. Once that turn has ended, the tool call's own line in the chat is what records the outcome.

### Files in the session {#files-in-the-session}

A workflow session carries files as well as messages. Attach one with the **paperclip** button beside the chat input, or drop it anywhere on the input box: each file appears as a chip above the box, and the × on a chip removes it. Nothing is sent until you send the message, so removing a chip simply drops that file — it never reaches the run.

The message you send names what went with it, so the transcript still shows the attachment after a reload. The agent is told about the files separately, by the server, and can:

| It can | It cannot |
|---|---|
| List the session's files | Change a file anyone attached |
| Read one, as long as it is text | Delete a file |
| Add a new file of its own | Reach another run's files |

A file the agent writes appears in the chat as a card with a **Download** button. Because the agent only ever adds, a file it writes under a name already in the session is stored under a numbered variant (`report (2).csv`) instead of replacing what is there — the card names the file as it was actually stored.

Reading is limited to text. A spreadsheet, an image or an archive is stored and downloaded intact, but the agent cannot read it; give it a text export if it needs the contents.

| | |
|---|---|
| **Who can attach** | The run's initiator, who is also the one who drives the run. A designated approver, an Admin who is only watching, or someone asked for input, cannot attach — nor save an [edited document](#documents-for-approval) |
| **Who can download** | Everyone who can read the chat, Admins included |
| **How long they last** | As long as the run. Deleting the run deletes its files |
| **Size limits** | Set per deployment — see [Configuration](../operations/configuration.md#session-files) |

Files cannot be removed one at a time once sent, so a session's files go when the run does.

### Documents for approval {#documents-for-approval}

A run can help you write a document — a PC loan application, a report for a customer — and then send it on for a decision. The workflow's Skill says what the document holds; the agent drafts it with you as a Markdown file in the session.

1. The agent writes the draft. Its card in the chat has **View**, **Edit** and **Download**.
2. **View** shows the document formatted, without leaving the chat.
3. Change it either way:
   - Ask the agent in the chat — it writes a revised file.
   - Click **Edit**, change the text yourself, and click **Save**. Your version is stored as a new file beside the original (`loan-form (2).md`), and the card switches to it. The agent works from the newest version.
4. When the document is ready, the agent asks for an [approval](./approvals.md#documents-to-decide-on) naming it. The approver reads exactly that version.
5. If the approver clicks **Return**, revise the document the same way; the agent then asks again with the new version.

**Edit** appears only for those who may [attach files](#files-in-the-session): the run's initiator, or a Super Admin. Saving never changes an existing file, so a version already sent for approval stays exactly as it was submitted.

When a step binds the built-in [`convert_session_file`](./mcp-servers.md#the-built-in-a2flow-server) tool, the agent can also add a PDF or Word copy of the document to the session — for example to attach to an approval or send to a customer.

## Workflow Tasks

The run's tasks are read-only here: the templates are edited on the [workflow](./workflows.md#adjusting-the-task-templates), and a run's statuses are advanced by the execution agent and the approval flow.

Each task carries a status — `pending`, `in_progress`, `completed`, `failed` or `skipped` — and its dependencies. A **Table / Graph** toggle switches between the list and the dependency graph, which stacks the tasks in a single vertical column in dependency order, prerequisites above the tasks that depend on them, each branching rightward into the MCP servers it binds tools from and then into the individual tools. The graph pans, zooms and fits; it does not edit.

## Tool Invocations

This page lists the MCP tool calls made during the run and what the [gateway](../architecture/mcp-gateway-and-proxy.md) decided about each one: `allowed` calls that went upstream, and `denied` ones a rule vetoed — with the tool, the server, the denial reason, and the [tool certificate](./approvals.md#human-approval) presented. Arguments appear only as a digest; the raw values are never stored.

Calls to a [mocked](./tool-mocks.md) tool are absent here whichever way they went. The gateway checks a mocked call like any other, but a call that was always going to be answered from a stored response reaches no server, so neither its approval nor its refusal belongs in this record. The run's chat transcript is where a stubbed call is inspected.

## Deleting a run

A row's **Delete** action removes the run after a confirmation prompt: the record, its tasks, and its workflow session all go with it.
