---
title: Workflows
sidebar_position: 3
---

# Workflows

A workflow is a reusable unit of work: an [Agent Skill](./agent-skills.md) paired with a **pre-designed task list**, its *task templates*. The templates are settled *before* any run, so executing a workflow starts working immediately instead of redesigning the same steps every time.

Open **Workflows** in the admin sidebar to manage them.

![Flowchart showing an Agent Skill generating a Workflow, refined into an adjusted draft, published, and run as a Workflow execution.](./img/workflows-lifecycle.svg#gh-light-mode-only)
![Flowchart showing an Agent Skill generating a Workflow, refined into an adjusted draft, published, and run as a Workflow execution.](./img/workflows-lifecycle-dark.svg#gh-dark-mode-only)

There is no way to create a bare workflow: generating one from a skill is how a workflow is born.

## Statuses

![State machine of a workflow's detailed status: generating leads to draft or failed, failed can be rewritten back to draft, draft publishes to published, published and modified toggle on further edits and publishes, and either can be deactivated back to draft.](./img/workflows-status.svg#gh-light-mode-only)
![State machine of a workflow's detailed status: generating leads to draft or failed, failed can be rewritten back to draft, draft publishes to published, published and modified toggle on further edits and publishes, and either can be deactivated back to draft.](./img/workflows-status-dark.svg#gh-dark-mode-only)

| Status | What it means | Who can run it |
|---|---|---|
| `generating` | The background design run is still writing the task templates. | Nobody |
| `draft` | The design exists but has never been published, or was deactivated. | Developer and Super Admin, for pre-publish testing |
| `failed` | The design run ended without producing templates. The reason is shown on the detail page and in the design chat. | Nobody |
| `published` | The design is frozen and executable. | Anyone holding `requester` or above |
| `modified` | Published once, then edited. Runs still use the published version. | Same as `published` |

`modified` is a status only a **Developer**, **Reviewer**, or **Super Admin** ever sees. To everyone else the workflow reads as `published`, showing the name, description and task templates recorded at the last publish — the unpublished edits are not theirs to see, and the design they *can* see is the one their run would execute.

## The screens

| Screen | How to get there | What you do there |
|---|---|---|
| **Workflows** list | Admin sidebar → Workflows | Browse, filter by [tag](./tags.md), and **Run** a workflow |
| Workflow detail | Click a workflow's name | Edit its fields, **Discard changes**, **Open design session** (Developer); **Publish**, **Deactivate** (Reviewer) |
| **Task Templates** | The workflow detail page's Task Templates link | Add, edit and reorder the steps by hand, as a Table or a Graph |
| Design session | **Open design session** on the detail page | Refine the steps by talking to the design agent |

Each workflow record carries a **Name**, the [tags](./tags.md) it is classified by, the **Agent Skill** it follows, its status, a **Description**, and two prompt fields.

## Generating a workflow {#generating-a-workflow}

**Generate workflow** is reachable from two places, both opening the same dialog without leaving the page: the row action in the [Agent Skills](./agent-skills.md) list, and the Generate Workflow icon button in the header of a skill's detail page. Either is disabled until the skill has published a revision.

1. Fill in the **Workflow Name** (prefilled with the skill name) and the **Prompt** describing the work. Optionally pick [knowledge bases](./knowledge-bases.md) under **Knowledge Bases**: they are linked to the new workflow right away, so the design agent can already look things up in them. Because generating navigates away, the detail page offers to save unsaved edits first — declining leaves the page untouched and does not generate.
2. The workflow is registered right away as `generating`, and you land on its detail page, which refreshes itself while the work runs.
3. In the background, the prompt is sent as the first message of the workflow's **design session** — **Open design session** to watch the design being written. The design agent follows the skill, breaks the request into steps, and registers them as the workflow's task templates — a dependency graph, where each step declares which steps must finish before it, plus any [MCP tools](./workflows.md#mcp-tools-for-tasks) it needs.
4. When the run finishes, the design conversation is summarized into **Generated prompt**, a short **Description** for the people who will run the workflow is written alongside it, the status becomes `draft`, and a [notification](./notifications.md) deep-links you back to the workflow.

If the run fails — or finishes without registering a single template — the workflow lands on `failed` with the reason, and a notification says so. The design chat stays usable: writing the task templates from there, or from the Task Templates admin pages, recovers the workflow to `draft` and clears the failure.

The request you typed into the Generate Workflow dialog is not stored on the workflow. It lives on as the first message of the design conversation, and the generated summary carries the intent forward.

## Description and prompt {#description-and-prompt}

A workflow carries two kinds of text, and only one of them affects a run.

| Field | What it is | Written by | Who can edit it | Who can see it |
|---|---|---|---|---|
| **Description** | A plain explanation of what the workflow is for. No run ever reads it. | The AI when the workflow is generated, then a person | Any Developer | Everyone who can open the workflow |
| **Prompt** | An override of the generated prompt | A person, usually by hand-editing the AI's summary | Any Developer | Admin, Developer, Reviewer |
| **Generated prompt** | The AI's summary of the design conversation | The AI | Super Admin only | Admin, Developer, Reviewer |

The prompt in effect is handed to the execution agent as context for every run: **Prompt** wins when it is non-empty; otherwise **Generated prompt** is used. Since the override usually starts life as a copy of the summary, the Prompt field carries a **Show diff from the generated prompt** action, which opens a word-level diff between the two. It reads the values currently in the form, so unsaved edits are diffed too.

The Description is what the workflow list shows, and what the **Run Workflow** dialog shows under its confirmation, so whoever starts a run can check they picked the right one. The prompt fields are hidden from every other role — on the detail page, in the list's optional **Prompt** column, and on a run's detail page.

### Regenerating the prompt {#regenerating-the-prompt}

The AI summary goes stale as the task templates are adjusted, so **Generated prompt** carries a **Generate from the design conversation** action that re-summarizes the design conversation on demand and saves the result straight away. Nothing is summarized at publish time: whether and when to refresh it is your call.

The same action is offered from the design session's chat input, under its "+" menu, where it previews the change through the same diff dialog before saving — handy for regenerating without leaving the conversation. The menu is hidden while the task templates are still generating.

Both are Developer actions. Rewriting the summary of a `published` workflow moves it to `modified`, because a run whose Prompt is empty falls back to the summary and would otherwise drift from the published version.

## Adjusting the task templates {#adjusting-the-task-templates}

A draft's task templates can be refined in two ways, in any mix.

**By chat.** **Open design session** on the workflow detail page opens the design chat: the same chat as a run, with the template list down the left edge, driven by a design agent that edits the templates directly. The design agent never executes anything. The session is shared by every **Developer** in the tenant, plus Super Admins and the workflow's creator, so a team can refine a design together — with the same shared-chat behavior as a [workflow session](./workflow-executions.md#the-workflow-session-screen), including per-message sender avatars. Everyone with the chat open sees the design agent's reply as it is written, and a reply keeps being written if you close the chat. While a reply is on its way — the generation's included — the chat waits for it to finish before it takes the next message. A **Reviewer** can open the same chat to read its history before deciding whether to publish, but the message box is hidden — reviewing a design does not include steering it.

**By hand.** The **Task Templates** pages offer a **Table** and a **Graph** view, a create form, and a detail page per template with **Depends on** and **MCP Tools** pickers. The Graph stacks the templates in one vertical column in dependency order, each branching rightward into the MCP servers it binds tools from and then into the individual tools.

Templates mirror a run's tasks structurally — title, description, dependency edges, and tool bindings — but carry **no status**: the lifecycle belongs to a run, not to the design. Dependencies must point at templates of the same workflow, and an edge that would close a cycle is refused.

**Collecting data.** A template's **Data to collect** names the [data schema](./collected-data.md#having-a-task-collect-data) whose fields its task collects, from a person or from a tool's result. They are kept as a record you can look up across runs.

## Publishing

**Publish**, on the workflow detail page, is what makes a workflow executable. It is a **Reviewer** action — a Developer builds and edits a workflow but no longer publishes it, so the person promoting a design is not the same person who wrote it. It needs at least one template, and no generation in flight.

Publishing **freezes the design**: the workflow's name, its description, its effective prompt, and its full template list — dependency edges and tool bindings included — are captured as a new published version — **v1**, **v2**, and so on. Earlier versions are kept in the [version history](#version-history). No AI runs here; refreshing the summary is a [separate action](./workflows.md#regenerating-the-prompt). Re-adjust and re-publish as often as you like: runs already started are unaffected, because each run took its own copy of the tasks.

## Editing a published workflow

Editing a workflow after it has been published does not silently change what runs. Saving the detail form, regenerating the AI prompt, or adding, editing or deleting a task template — including a change the design agent makes in the chat — moves the workflow to `modified`.

| While `modified` | |
|---|---|
| What runs use | The **last published version** — its name, effective prompt, and templates — not the edits, unless a Developer asks for them (see [Trying the edits out](#trying-the-edits-out)) |
| Who can run it | The same people as while `published`; the Run button is not gated differently |
| Who sees the edits | Developer, Reviewer, and Super Admin only |
| **Publish** (Reviewer) | Promotes the edits into future runs, and into what everyone else sees |
| **Discard changes** (Developer) | Throws the edits away: the templates are rewritten from the published version, the name and description are restored, the published version's prompt is written back, and the workflow returns to `published` |

**Discard changes** is the undo icon in the detail page's status bar, next to Publish. Discarding a workflow that has no unpublished changes does nothing but report as much.

Everyone without the Developer or Reviewer role is served the published version instead, throughout: the workflow's name and description on the list and detail pages, its **Task Templates** screens, and even what a name search in the list matches. Its status reads `published`, and a task template added since the last publish is simply not there for them. So an unfinished redesign never confuses the people who only need to run the workflow — and what they see always matches what their run would do.

## Version history and rolling back {#version-history}

Every publish is kept. **Version history** — the clock icon in the workflow detail page's header — lists them newest first, with each version's number, name, description, and when and by whom it was published. Only an **Admin**, **Developer**, **Reviewer**, or **Super Admin** can browse it — a Requester or Approver does not see the clock icon at all.

To roll back to an earlier design (Developer):

1. Open **Version history** and click **Restore** on the version you want.
2. Confirm. The version's templates, name, description, and prompt replace the workflow's current design, and you are taken back to the workflow.
3. Check the result. Restoring does **not** publish: runs keep using the current published version until a Reviewer clicks **Publish**, which records the restored design as a new version.

| Status before | Status after restoring |
|---|---|
| `published` or `modified` | `modified` — or `published` if you restored the latest version, since nothing is then left unpublished |
| `draft` | `draft` |

Changed your mind before publishing? **Discard changes** puts the current published version back. A version that binds a tool on an MCP server deleted since cannot be restored; the restore is rejected with an error.

### Internal notes {#internal-notes}

**Internal notes** on the workflow detail page is a place to record why you rolled back, or anything else the team running the workflow should know.

| | |
|---|---|
| Who sees it | Admin, Developer, and Reviewer. Hidden from everyone else. |
| Who can edit it | The same three roles. Type in the field and click its save icon. |
| Effect on the workflow | None. Saving does not change the status, and runs never read the notes. |
| Versions | Not versioned. Publishing, restoring a version, and **Discard changes** all leave the notes as they are. |

## Deactivating a workflow

**Deactivate** — the power-off icon that appears next to Publish while a workflow is `published` or `modified`, and available to the same **Reviewer** role as Publish — returns it to `draft`. That revokes the `requester` role's execute access, the same gate a never-published workflow starts under, while a Developer or Super Admin can still run it for testing. Task templates, both description fields, and the published snapshot are left exactly as they were, so publishing again promotes it straight back.

## Running a workflow {#running-a-workflow}

Clicking **Run** in the workflows list creates a **workflow execution** — an independent record that captures a snapshot of the workflow at that moment.

![Flowchart showing the published Workflow and its chosen tool mocks copied by value onto a new Workflow execution snapshot, which opens a Workflow session.](./img/workflows-snapshot.svg#gh-light-mode-only)
![Flowchart showing the published Workflow and its chosen tool mocks copied by value onto a new Workflow execution snapshot, which opens a Workflow session.](./img/workflows-snapshot-dark.svg#gh-dark-mode-only)

For a **test run** the Run dialog additionally lists, under **Mock tools**, the [tool mocks](./tool-mocks.md) for a tool one of the workflow's tasks uses, plus every mock of a built-in tool; checking one stubs that tool for this run, so a pre-publish test can be repeated without the tool's side effects. A test run means a `draft` workflow, or the unpublished edits of a `modified` one (below). The dialog offers no mocks otherwise, and asking for one anyway is refused — a run that looked real and quietly did nothing would be worse than no run at all.

### Trying the edits out {#trying-the-edits-out}

While a workflow is `modified` it holds two designs, so the Run dialog asks a **Developer** which one to run:

| Choice | What it runs | How it is recorded |
|---|---|---|
| **Published version** | The design captured at the last publish — what everyone else gets | A real request |
| **Unpublished edits** | The design as it stands in the editor right now | A **test run**: it can stub tools, and it is left out of the [operations metrics](../operations/metrics.md) |

The published version is preselected, because that is what a real request means here. Choosing the edits is how you rehearse a redesign end to end before committing to it — and it is a Developer action, since nobody else can see those edits in the first place. The choice does not appear for a `draft` or `published` workflow: there is only one design to run.

Everything the run needs is copied onto the execution when it starts, so later edits never reach back into it:

| Copied onto the run | Taken from |
|---|---|
| Name and effective prompt | The last published version — or the editor's current state, for a `draft` workflow, or when a Developer chose the unpublished edits |
| Task templates, as `pending` tasks with their dependencies and tool bindings | The same design |
| The agent skill revision the run is pinned to | The skill's published revision |
| The chosen tool mocks, by value | The mocks as they read at that moment |

You are then taken to the **workflow session** — the chat the run happens in. It opens with a fixed kickoff message, and the agent begins immediately: the tasks were approved by publishing, so there is nothing to confirm first. From there the run behaves like any chat, including rendered interactive surfaces and the buttons inside them. The [Workflow Executions](./workflow-executions.md) guide covers that screen.

### How the agent works through the tasks

The execution agent lists the run's tasks, picks the next runnable one — a `pending` task whose dependencies have all completed — marks it `in_progress`, does the work as the skill directs, and marks it `completed`, `failed` or `skipped`. When every task has reached a terminal state, a [notification](./notifications.md) says the run is done.

You can watch the statuses update live in the read-only **Workflow Tasks** view of the run, as a Table or a Graph. The run's task list is fixed — it is the one frozen when the workflow was published — so the agent only moves each task through its statuses, never adds or removes one.

**Tasks that must wait for a time.** Write the requirement into the task's description in plain words — "run after 9:00 tomorrow", "not before the 1st of the month". When the agent reaches that task before the time has come, it leaves the task `pending`, says in the chat when the run will continue, and stops. Its session shows **Scheduled** until then, and at that time A2Flow resumes it on its own — nobody needs to have the chat open. A time written without a time zone is read in the deployment's local time zone. Branches worked in other sessions keep moving while one waits, and a message sent to the waiting session resumes it straight away.

## MCP tools for tasks {#mcp-tools-for-tasks}

Tasks can use tools from the servers registered under [MCP Servers](./mcp-servers.md). Tools are bound at design time and enforced at execution time.

![Flowchart showing a design-time tool binding copied at run onto the task, then checked at call time: if the tool is bound to an in-progress task the call goes through, otherwise it is refused with the tools that are allowed.](./img/workflows-tool-binding.svg#gh-light-mode-only)
![Flowchart showing a design-time tool binding copied at run onto the task, then checked at call time: if the tool is bound to an in-progress task the call goes through, otherwise it is refused with the tools that are allowed.](./img/workflows-tool-binding-dark.svg#gh-dark-mode-only)

While designing, the agent can list the tools that the servers you may see advertise (a server hidden from you by an [access-control tag](./tags.md) is left out) and give a step the ones it needs. Those bindings live on the template and are copied onto the run's tasks when it starts.

At execution time every call is checked before it reaches a server: the `(server, tool)` pair must be bound to a task that is currently in progress. Calls to unbound tools are refused with a message listing what is allowed, so an agent shared across workflows can never reach for a tool a task was not granted. A task that also has an [approval](./approvals.md) attached is gated by that too.

**Binding tools by hand.** The template forms carry an **MCP Tools** picker that works in two steps: choose a server through a paged dialog, then add one of its tools from a dropdown, each added tool becoming a removable chip. Only the chosen server is queried, so opening the form does not go out to every registered server; one that cannot be reached says so in place of its tool list, and an already-bound tool keeps its chip either way. Bound tools appear as chips in the **Tools** column of the Task Templates and Workflow Tasks lists.

**Tools that need no input approval.** Each tool's chip under **Selected Tools** carries a
small shield button beside its remove button. Click it and the values that tool is called
with are no longer part of what an [approval](./approvals.md) covering the step asks a
person to agree to — the approval itself still applies, and the step still waits for it.
The button's icon and tint change to show the tool's current state, and hovering it names
the state and what clicking it will do.

Click it only for a tool that **reads**: a listing, a lookup, a status check. Two reasons
this exists, and both are about read-only work:

| | |
|---|---|
| There is nothing to weigh | Nobody needs to agree to the arguments of a query that changes nothing |
| The values are not knowable yet | A step may look something up to decide what to do next, so it cannot say in advance what it will ask for |

Leave it in its default state for anything that writes, deletes, spends, or sends. The
default is "needs approval", so a tool added and left alone keeps its input bounded. A
tool switched to "needs no approval" is labelled **Any input** on the approval the run
later asks for, so the approver sees which tools were left unbounded rather than having
to infer it.

**Tools that ask the initiator.** Some tools stop mid-call to ask the person running the
workflow a question — the Azure MCP Server asks for consent before every operation on a
secret. Tell the design agent which task's tool does this, in the prompt when you
generate the workflow or in its design session, and it marks the tool as asking. A step
with such a tool waits for its initiator to resume it before it starts, so they are in
the chat to answer ([Confirmations from an MCP server](./workflow-executions.md#mcp-server-confirmations)).
A tool not marked this way is not allowed to ask. The admin form has no control for the
mark; it keeps whatever the design agent set. In a run's task timeline, the **Bound
tools** dialog labels such a tool **Asks the initiator mid-call**.

**Tools that forms may call.** A form can check a value or list the choices with a tool while a person fills it in ([Forms that check what you enter](./workflow-executions.md#forms-that-check-what-you-enter)). The arguments are whatever that person types, so open only tools that read. Tell the design agent, in the prompt when you generate the workflow or in its design session, what a form should look up; it marks the tool. A tool that asks the initiator questions cannot be marked. The admin form has no control for the mark; it keeps whatever the design agent set. The **Bound tools** dialog labels such a tool **Forms may call it while being filled in**.

**Task titles.** Both of those lists show every record instead of paginating, which lets the **Depends on** column work as a cross-reference: each dependency is named by its title, and hovering that chip highlights the row it points at. The design agent is held to terse imperative titles — 2 to 4 words, 50 characters — so they read cleanly as chips; a longer one is refused with a note telling it to move the detail into the description. The limit binds the agent, not people: a title edited through the admin form may run to 200 characters, and one that overflows its chip is clipped and revealed on hover.

## Knowledge bases {#knowledge-bases}

Choose knowledge bases under **Knowledge Bases** on the workflow's detail page and click **Save**, and the design agent and the execution agent look things up in them while they work — see [Knowledge Bases](./knowledge-bases.md#linking-a-knowledge-base-to-a-workflow). The choice is not part of the published design, so changing it never marks the workflow as modified.

## Deleting a workflow

Deleting a workflow also deletes its task templates, its published version, and its design session. Existing [workflow executions](./workflow-executions.md) survive: each holds its own snapshot, so a run's history stays readable after the workflow it came from is gone.
