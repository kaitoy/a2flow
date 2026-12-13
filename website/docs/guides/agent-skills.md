---
title: Agent Skills
sidebar_position: 6
---

# Agent Skills

An Agent Skill is what an agent knows how to do, kept in a Git repository. A2Flow holds a catalog of them: each record names a repository, and A2Flow clones it and keeps the clone up to date.

Open **Agent Skills** in the admin sidebar to manage the catalog.

![State machine showing an Agent Skill registered, cloning in the background, becoming ready or failed, pulling to retry from either state, and a ready skill generating a new workflow.](./img/agent-skills-lifecycle.svg#gh-light-mode-only)
![State machine showing an Agent Skill registered, cloning in the background, becoming ready or failed, pulling to retry from either state, and a ready skill generating a new workflow.](./img/agent-skills-lifecycle-dark.svg#gh-dark-mode-only)

A skill is usable only once it has published a revision. Until then, generating or running a workflow against it is refused.

## What a skill record holds

| Field | Notes |
|---|---|
| **Name** | How the skill is named everywhere else. |
| **Repo URL** | The repository to clone. |
| **Repo Path** | Where inside the repository the skill lives, when it is not at the root. |
| **Ref** | Optional. A branch or tag name to pin every clone and pull to. Left empty, the repository's default branch is used. |
| **Description** | Free text. |
| **Auth Username** / **Auth Password** | For a private repository — see below. |
| **Tags** | The [tags](./tags.md) the skill is classified by. |

## Status and revision

The list and detail pages show two pieces of state, and they mean different things:

| Column | What it tells you |
|---|---|
| **Status** | How the *last* clone or pull went: `Cloning`, `ready`, or `failed` with the reason. |
| **Revision** | The revision currently published. A skill is runnable only once this is set. |

The two are deliberately independent: a pull that fails does **not** clear the published revision, so a skill that was working keeps working at the revision it had. Only the status and the error change.

## Pulling

**Pull** re-clones the repository at its configured **Ref**, or at the default branch when none is set. It is how a skill picks up upstream changes, and how a failed registration is retried after fixing the URL or the credentials. A moved branch tip or a re-pointed tag is picked up the next time the skill is pulled.

A repository that contains a **symbolic link** anywhere in its tree is refused: the clone or pull fails with a reason naming the link, and no revision is published from it. Replace the link with a copy of the file it points to.

Each published revision is kept as long as something still needs it, and a workflow execution stays pinned to the revision it started with, so pulling never changes what an in-flight run is following. The store's location and its retention are covered in the [configuration reference](../operations/configuration.md#agent-skill-store).

## Private repositories

Credentials are not typed into the skill form. Register them once as a [secret](./secrets.md), then point the skill at one entry of it:

1. Set **Auth Username**. It defaults to `x-access-token`, which suits a GitHub personal access token; set a real account name for hosts that need one.
2. Pick the **secret** in the first dropdown of **Auth Password**, then one **Entry Key** within it in the second. That entry's value is used as the password when the repository is cloned.

An **Auth Password** needs a **Repo URL** starting with `https://`. With `http://` the save is rejected, since the password would cross the network unencrypted.

Both secret types are offered. A Vault-backed secret has its entry keys read live from Vault, since they are not stored locally.

The reference is stored as a name and a key, and resolved at clone time — so deleting or renaming the secret later does not fail on the spot, it makes the next pull fail and records the reason on the skill. The detail page does not quietly drop a reference that no longer resolves: it stays selected, marked `(not found)`, with a warning. Clearing it is your call.

## The built-in A2Flow skill {#the-built-in-a2flow-skill}

Every tenant starts with one skill already registered: **A2Flow**, whose **Repo URL** shows as **Built-in**. It ships with A2Flow, so there is no repository to clone and it is `ready` from the start. It prescribes no procedure of its own. It tells the agent what A2Flow can do — approvals, input forms, files, waiting until a set time, [knowledge bases](./knowledge-bases.md), MCP tools, and the [built-in server](./mcp-servers.md#the-built-in-a2flow-server)'s `send_email` — and leaves the work itself to your prompt. Use it for a simple workflow you can describe in a few sentences, without writing and registering a skill first.

Nobody can edit, pull or delete it, but a Developer can still give it [tags](./tags.md).

1. Choose **Generate workflow** on the **A2Flow** row.
2. In **Prompt**, describe the work step by step: what to gather, who must approve, what to produce, and where it goes.
3. Check the generated task templates, adjust them in the design chat if needed, and publish.

| Write in the prompt | The workflow gets |
|---|---|
| "Get the ops team's approval before sending" | An approval task ahead of the steps it gates |
| "Ask me for the target date" | A form that asks the person running it |
| "Write the result as a CSV file" | A file in the run's chat |
| "Email the summary to ops@example.com" | A task that uses `send_email` |
| "Check our runbook first" | Lookups in the workflow's knowledge bases |
| "Not before 9:00 tomorrow" | A wait until that time |

The skill puts an approval in front of anything irreversible or sent outside the run, such as an email, unless your prompt says no approval is needed.

## Generating a workflow from a skill

Each row's Actions column carries **Generate workflow**, and a skill's detail page carries the same action as an icon button in its header. Both open the same dialog, and both are disabled until the skill has published a revision. See [Generating a workflow](./workflows.md#generating-a-workflow).

## Viewing SKILL.md

A skill's detail page header carries a **View SKILL.md** icon button. It opens a dialog rendering the skill's instructions file as written in its repository. Like Generate workflow, it is disabled until the skill has published a revision — the file only exists once cloning succeeds. Unlike the write actions above, it stays available to a viewer without the developer role.
