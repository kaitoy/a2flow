---
title: Admin UI
sidebar_position: 1
---

# Admin UI

The admin area is where every record in A2Flow is created, inspected and edited. It is a single shell — an app bar across the top, a section sidebar down the left — and every section inside it works the same way, so learning one list teaches you all eighteen.

## Welcome page {#welcome-page}

The welcome page is the landing screen: you arrive here after signing in, when you open the site root, and whenever you click the **A2Flow** logo in the app bar. It greets you with quick-action cards, one per admin section your roles allow.

![Flowchart of the admin UI navigation model: the welcome page leads to a section list, which opens a create form or a detail page by clicking a name, and a breadcrumb on the detail page returns to the list.](./img/admin-ui-navigation.svg#gh-light-mode-only)
![Flowchart of the admin UI navigation model: the welcome page leads to a section list, which opens a create form or a detail page by clicking a name, and a breadcrumb on the detail page returns to the list.](./img/admin-ui-navigation-dark.svg#gh-dark-mode-only)

The breadcrumb trail above every title mirrors that path — `Home › Workflows › my-workflow` — and every crumb but the last one links back up.

## The sections

The sidebar and the welcome page list the sections under four headings, **Workflows**, **Build**, **Access** and **Administration**, with **Dashboard** above them all. A heading whose sections are all hidden from you is hidden too. A Super Admin sees every section.

| Group | Section | What it holds | Shown in the sidebar to |
|---|---|---|---|
|  | **Dashboard** | Live figures for runs, approvals and failures — see [Dashboard](./dashboard.md) | Admin, Developer, Requester, Approver |
| Workflows | **Workflows** | Multi-step flows and their task templates | Developer, Reviewer, Requester, Admin |
| Workflows | **Workflow Executions** | Workflow runs and their history | Admin, Developer, Requester, Approver |
| Workflows | **Approvals** | Approval requests and their decisions | Admin, Developer, Requester, Approver |
| Workflows | **Collected Data** | [The data runs collected](./collected-data.md), listed across runs | Admin, Developer, Requester, Approver |
| Build | **Agent Skills** | Agent capabilities, cloned from Git repositories | Developer, Admin, Reviewer |
| Build | **MCP Servers** | Tool servers the agent can call | Developer, Admin |
| Build | **Tool Mocks** | Stand-ins that stub tools for draft workflow runs | Developer, Admin |
| Build | **Knowledge Bases** | Wikis the LLM writes from your documents, for workflows to read | Developer, Admin, Reviewer |
| Build | **Data Schemas** | The shape of the [data workflows collect](./collected-data.md) | Developer, Admin |
| Build | **Secrets** | Credentials for tools and repositories | Admin, Developer |
| Access | **Users** | Accounts and their roles | Admin, Developer, Reviewer |
| Access | **User Groups** | Named bundles that grant roles to several accounts at once | Admin, Developer, Reviewer |
| Access | **Personal Access Tokens** | Every [token](./personal-access-tokens.md) programs use to call the API, for review and revoking | Admin |
| Administration | **Tenants** | Tenant organizations | Super Admin |
| Administration | **Tags** | The labels records are classified by | Admin, Developer |
| Administration | **Audit Logs** | Tool calls, impersonation, granted authority, and sent mail | Admin |
| Administration | **Admin Settings** | How failed sign-ins lock your tenant's accounts, whether everyone must use two-factor authentication, whether members may issue their own Personal Access Tokens, and your tenant's own Vault — see [Failed sign-ins](./users-and-groups.md#failed-sign-ins), [Two-factor authentication](./users-and-groups.md#requiring-it), [Personal Access Tokens](./personal-access-tokens.md#letting-members-issue-their-own) and [The tenant's Vault](./users-and-groups.md#tenant-vault). Also where you load or clear the [demo data](../getting-started/demo-data.md) | Admin |
| Administration | **System Settings** | The mail server notifications are sent through, and the global Vault's address | Super Admin |

A section missing from your sidebar is one your roles cannot write to. Reads stay open, so a colleague can still send you a direct link to a record inside it — see [Roles and authorization](../concepts/authorization.md).

[Audit Logs](./audit-logs.md) is the exception: its reads are restricted too, and a direct link into it gets an access-denied screen without the Admin role. A record carrying an [access-control tag](./tags.md#access-control-tags) is the other: unless your groups carry that tag, the link says the record was not found.

## The list screen

Every section opens on a table, and every table offers the same controls:

| Control | What it does |
|---|---|
| **Column header menu** | Sorts and filters by that column. Both are applied across the whole dataset, not just the page on screen. |
| **Column edges** | Drag to resize. Widths last for the session and are not saved. |
| **Hover on a cell** | Reveals the full text of anything clipped to the column width. |
| **▥ Columns** | Opens the column picker (below). |
| **Refresh** | Re-reads the list. |
| **+ Add …** | Opens the create form. Hidden without the write role. |
| **Actions column** | Per-row actions — Delete, and whatever else the record type offers. Hidden without the write role. |

A column holding one of a fixed set of values — a task's status, an MCP server's transport, a tag's colour — sorts in the order those values are meant to be read, not alphabetically. Sorting tasks by status therefore runs `pending`, `in_progress`, `completed`, `failed`, `skipped`, the same lifecycle order the status dots follow everywhere else.

### Choosing columns

The **▥** button next to Refresh lists every column the table can show:

- **Show all** / **Hide all** toggles the lot; **Reset to default** returns to the shipped set.
- Some columns start hidden so the ones that matter get the width — an MCP server's transport, a secret's reference, an agent skill's ref and revision, a user's email and verification flag.
- The identifier column and the Actions column are always shown, so they are not listed.
- Your choices are remembered per table in the browser and survive a reload. Only your departures from the default are kept, so a column added to a table later still arrives at its intended default.
- Hiding a column that a sort or filter is using clears that sort or filter, so the rows on screen are never narrowed by a criterion nothing on the page can show.

The panel always fits the screen: it opens upwards when there is no room below, scrolls its list internally while keeping the bulk toggles in view, and splits into two columns once a table has more than eight toggleable ones — so even Agent Skills, at seventeen columns, stays reachable on a short laptop screen.

## The detail screen

Clicking a record's name in the identifier column opens its detail page. That page is the one screen for the record: its attributes, plus every action it supports — saving edits, deleting it, and whatever else the type offers, such as publishing a workflow or pulling a skill's repository. It is titled with the **record's own name** rather than with the operation.

Without the write role the same page renders read-only: fields show as recessed values instead of inputs, Save and Delete are gone, and Cancel becomes Back.

[Workflow executions](./workflow-executions.md) are the exception to all of this. A run is a history rather than a record to edit, so its row opens the run's chat or its read-only task list instead of an edit form.
