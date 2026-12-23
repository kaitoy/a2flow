---
title: Collected Data
sidebar_position: 5
---

# Collected Data

A workflow can collect data in a fixed shape and keep it as records you can look up across runs: every EC2 instance that was requested, for example, with who approved it and what came of it.

1. A Developer or an Admin registers a **data schema**, the fields a record has.
2. In a workflow's design, the tasks that collect that data are given the schema.
3. When the workflow runs, those people fill in the forms in the run's chat. What they submit is checked against the schema and stored. Other values, such as an instance's ID or the time of the request, are [filled in for them](#values-nobody-types).
4. **Collected Data** lists the records, one row per run.

## Registering a data schema {#registering-a-data-schema}

Open **Data Schemas** in the admin sidebar, click **+ Add schema**, give it a name, and add its fields.

| For each field | |
|---|---|
| **Label** | What people see, as the name of a column and in forms |
| **Key** | The field's name inside the schema: lowercase letters, digits and underscores, starting with a letter. Values are kept under it, so changing it later leaves the values collected so far behind |
| **Filled in by** | **A person, in a form**; **A tool's result**; or **Time of submission** — see [Values nobody types](#values-nobody-types) |
| **Type** | **Text**, **Number**, **Yes / No**, **Date**, or **Choice** from the options you list. A tool's result can also be a **Date and time** |
| **Required** | Whether the form can be submitted, or the task completed, without it. A **Yes / No** box left unticked counts as No |

While a task template, the published version of a workflow or an unfinished run uses the schema, its fields can only be changed in ways that do not disturb them. Any other change is rejected with an error when you save.

| | |
|---|---|
| **Can be changed** | The schema's name and description; labels and the order of the fields; more options for a **Choice**; a **Required** field into an optional one; new fields that are not **Required**, and new **Time of submission** fields |
| **Cannot be changed** | A field's **Key**, **Type** and **Filled in by**; removing a field or an option; making a field **Required**; new **Required** fields, and new **Yes / No** fields that a person fills in |

A task that collects all fields collects a new one at once. A task with ticked fields does so once you tick it on the task template and publish the workflow again. For any other change, register another schema and give it to the tasks instead. Values already collected are not changed. A schema that a task template, the published version of a workflow, a run or a record uses cannot be deleted.

:::warning
Do not collect passwords, keys or other secrets this way. Values are stored and shown as they were entered. Use [Secrets](./secrets.md) for credentials.
:::

## Having a task collect data {#having-a-task-collect-data}

Tell the design agent what to collect and from whom, when you generate the workflow or in its [design session](./workflows.md#adjusting-the-task-templates); it knows the registered schemas. By hand, choose the schema under **Data to collect** on a task template and tick the fields that task collects. With none ticked, the task collects all of them.

Several tasks can share a schema. They then fill in **one record together**, each its own fields:

| Task | Who fills in its form | Fields |
|---|---|---|
| Request an instance | The person who started the run | Host name, Size |
| Comment on the request | An approver | Comment |
| Report the result | The person who did the work | Instance ID |

A comment entered this way is separate from [approving](./approvals.md): the decision itself is still made with the approval's own buttons. A workflow can also use several schemas; each run then keeps one record for each.

## Values nobody types {#values-nobody-types}

| Filled in by | What happens | Give the field to |
|---|---|---|
| **A tool's result** | Once the task has called its MCP tool, the value is copied from what the tool answered: the ID of the instance it launched, for example. The agent only points at the value and cannot change it. Only the last call made for that task counts, and it must have succeeded | A task that uses the tool |
| **Time of submission** | The time is recorded when the task's form is submitted, or, in a task without a form, when its tool's result is recorded. A task with neither gets the time it was completed | The task whose moment it is, such as the request or the approver's comment |

A task whose fields all come from a tool asks nobody anything. It cannot be completed while a **Required** value is missing. The tool has to answer with the value itself or with JSON that holds it; a value in the middle of a sentence cannot be copied.

## When the workflow runs {#when-the-workflow-runs}

The form appears in the run's chat like any other, addressed to the person who started the run or to [someone else](./workflow-executions.md#input-requests).

| | |
|---|---|
| **A value does not fit the schema** | The submission is refused with a message naming the field, and the form stays open to correct it |
| **The form is not submitted** | The task cannot be completed. It can still fail or be skipped |
| **The same task's form is submitted again** | The new values replace that task's earlier ones. Fields of other tasks stay as they are |

## Browsing the records {#browsing-the-records}

Open **Collected Data** in the admin sidebar and choose a **Data schema**. Each of its fields is a column, and a dash marks one nobody has filled in yet, so a run still in progress shows as far as it has got.

- Search a text column, or pick a value of a choice column, in the column's header menu.
- The row's actions open the record or the run's chat. The record says who entered each value, or which tool it came from, when, and in which task.

You see the records of the runs you see under [Workflow Executions](./workflow-executions.md): an Admin those of every run, anyone else those of the runs they started, approve or were asked for input by. Test runs of a draft are left out. Deleting a run deletes its records.
