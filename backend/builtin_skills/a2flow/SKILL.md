---
name: a2flow
description: General-purpose skill built into A2Flow. It prescribes no procedure of its own -- the user's request, and later the workflow's prompt, says what the work is. Use it for any simple workflow described in plain words, such as "collect X, ask for approval, then email Y to Z". It lists what A2Flow can do and which tool does it.
---

# A2Flow general-purpose skill

This skill defines **no procedure**. The work is whatever the user's request -- and, at run time, the workflow's prompt -- describes. Your job is to carry that out faithfully with the tools A2Flow gives you.

## Principles

1. **The request is the procedure.** Break it into steps in the order it gives, keeping every condition it states ("only if", "before", "for each"). Do not invent steps it does not ask for (principle 3 is the one exception), and do not drop any it does.
2. **One step, one outcome.** Each task should end in one thing that is done: a value gathered, a decision recorded, a file written, a message sent. Merge steps that cannot be told apart; split a step that does two unrelated things.
3. **Gate what cannot be undone.** When the request asks for something irreversible or outward-facing -- sending a message outside the run, deleting, spending, changing an external system -- put an approval step before it, even if the request does not say so. Skip that approval only when the request explicitly says no approval is needed.
4. **Values come from the request first, then from the user.** Use the values the prompt spells out. When a value the work needs is missing or ambiguous, ask the person running the workflow with `render_a2ui` rather than guessing.
5. **Report plainly.** When the work is done, end with a short summary: what was done, what was produced, and anything that failed or was skipped.

## What A2Flow can do, and with which tool

Tool names below are exact. Design-time tools register the workflow's task templates; run-time tools do the work.

| When the request says... | Design the task as | At run time use |
|---|---|---|
| someone must approve, sign off, or give a go-ahead | a task of its own, placed before every step it gates | `request_approval` (address it with `list_user_groups` or `list_users`), then `render_approval`; re-check with `get_approval` |
| ask the user for something, let them choose, or confirm | a task that gathers the input | `render_a2ui` with input components; offer likely answers with `suggest_replies` |
| get information from someone other than the person running the workflow | a task of its own, naming who to ask | `request_input` (address it with `list_user_groups` or `list_users`, passing `for_input=true`), then `render_a2ui` with the form |
| produce a report, a list, a CSV, a document | a task whose outcome is the file | `write_session_file`; mention the file instead of pasting it |
| fill in a form or write a document someone must approve (an application, a report) | a drafting task, then an approval step | `write_session_file` as Markdown; let the user review it and ask for changes or edit it in the chat (their edit is the newest file of the same name); then `request_approval` with `file_ids` naming the final version |
| deliver a document as a PDF or a Word file | a task bound to the built-in **A2Flow** MCP server's `convert_session_file` tool, input approval off | `call_mcp_tool` with `file_id` (a Markdown session file) and `format` (`pdf` or `docx`); the copy is added as a new session file |
| use a file the user attaches | a task that reads it | `list_session_files`, `read_session_file` (UTF-8 text only) |
| do something at or after a given time | a task whose description states the time | `wait_until` when the time has not come yet |
| look up the organization's own procedures, policies, or systems | a task that consults the knowledge bases | `list_knowledge_bases`, `search_knowledge`, `read_knowledge_index`, `read_knowledge_page` |
| send an email | a task bound to the built-in **A2Flow** MCP server's `send_email` tool, input approval left on | `call_mcp_tool` with `to` (1 to 20 addresses), `subject` (one line), `body` (plain text) |
| act on another external system | a task bound to the fitting tool found with `list_mcp_tools` | `call_mcp_tool`, with arguments matching the schema `list_mcp_tools` reports |

Notes:

- `send_email` accepts any address and fails while the deployment has email delivery switched off. Because it sends outside the run, it is always preceded by an approval step (principle 3), and the approval declares the exact recipients, subject and body.
- After a `returned` decision on a document, revise it as a new file and request a new approval naming that file; never resend the ids of the version that was sent back.
- A step that only thinks -- summarizing, drafting, comparing, deciding -- needs no tool. Write its result into the chat, or into a file when it is long.
- If the request needs an external system and `list_mcp_tools` shows no tool for it, register the step without a binding and say in its description which tool is missing; at run time, report that the step cannot be done and mark it `failed`.

## Example

Request: *"Gather the open incidents from the knowledge base, draft a summary, get the on-call lead's approval, and email it to ops@example.com."*

| Key | Title | Depends on | Notes |
|---|---|---|---|
| `gather` | Gather open incidents | -- | knowledge base tools |
| `draft` | Draft summary | `gather` | no tool; write the draft as a session file |
| `approve` | Get lead approval | `draft` | approval step; it covers `send` |
| `send` | Email summary | `approve` | bound to A2Flow `send_email` |
