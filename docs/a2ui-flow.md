# A2UI flow

This document describes how A2UI surfaces are generated and rendered in A2Flow, from build time through to the user interaction feedback loop.

## Overview

A2UI rendering is handled entirely on the frontend by [`@ag-ui/a2ui-middleware`](https://www.npmjs.com/package/@ag-ui/a2ui-middleware). The backend agent has no A2UI-specific logic; it simply calls a tool (`render_a2ui`) that the middleware injects into every request.

---

## 1. Build time — catalog generation

Before `pnpm dev` or `pnpm build` starts, a prebuild script writes the A2UI Basic Catalog schema:

```
pnpm dev / pnpm build
  └─ scripts/generate-a2ui-catalog.mjs (predev / prebuild hook)
       └─ basicCatalog.toJson()  (installed @a2ui/web_core)
            + the tool functions (src/lib/formCatalog.ts)
            → src/generated/basic_catalog.json  (gitignored)
```

It is generated from the renderer rather than downloaded from a2ui.org because the renderer rejects any component property its own schemas do not declare: the published document can be ahead of the installed renderer, and an agent following it would send surfaces that fail to render.

The script does not write the Basic Catalog as it is, but `formCatalogDocument()` from
`src/lib/formCatalog.ts`, which adds the functions of §8. It keeps the Basic Catalog's id.

The schema is used by `A2UIMiddleware` as context for the backend agent.

---

## 2. Request time — tool injection by middleware

When the user submits a message, `createChatAgent()` (`src/lib/api.ts`) attaches `A2UIMiddleware` to the `HttpAgent`. Before the request reaches the backend, the middleware modifies `RunAgentInput`:

```
useChat.sendMessage()
  └─ HttpAgent.runAgent()
       └─ A2UIMiddleware
            ├─ RunAgentInput.tools  ← render_a2ui tool definition appended
            └─ RunAgentInput.context ← basic_catalog.json content appended
                  ↓
            POST /agent  →  FastAPI backend
```

### Turns the server starts

Every turn of a workflow session — its kickoff, its resumption after an approval is decided, and whatever a person sends — is run by the backend's session runner (`backend/services/session_runner.py`), with no browser and so no middleware in between. The browser only posts input and watches the session's stream, through an agent that carries the same middleware so streamed `render_a2ui` calls still become surfaces (`createSessionStreamAgent` in `src/lib/api.ts`). The runner attaches the same tools and context itself, from `backend/infrastructure/client_contract.json`: `render_approval`, `render_a2ui`, and the two A2UI context entries, exactly as a browser sends them. That file is generated, not written — `frontend/src/lib/clientContract.test.ts` captures the request body a real `createChatAgent()` run sends and fails whenever the committed file differs, so a middleware upgrade, a catalog revision, or an edit to the approval tool cannot silently leave server-started turns offering the model something else. Regenerate it with `UPDATE_CLIENT_CONTRACT=1` (see [CONTRIBUTING.md](../CONTRIBUTING.md#testing)).

---

## 3. Backend — LLM calls render_a2ui

The backend `ADKAgent` (`ag-ui-adk`) replaces the agent's `AGUIToolset` placeholder with a `ClientProxyToolset` built from `RunAgentInput.tools`. This makes `render_a2ui` callable by the LLM as if it were a native backend tool.

> **Why the backend strips `injectA2UITool`**
>
> `A2UIMiddleware` also sets `forwardedProps.injectA2UITool: true` on every request. From `ag-ui-adk` 0.7.0 on, that flag is the opt-in for the library's own **server-side** A2UI generation: it drops the frontend-injected `render_a2ui` tool and injects a `generate_a2ui` sub-agent that produces the surface with an extra LLM call. A2Flow renders A2UI on the frontend and its agent instruction (`A2UIInstructionProvider`) tells the LLM to call `render_a2ui`, so `with_user_id` (`backend/infrastructure/agent.py`) removes the flag from `forwarded_props` before the input reaches `ADKAgent`. Without a runtime flag and without an `a2ui` config on `ADKAgent`, the library leaves the client's tools alone. Adopting the server-side path would mean rewriting the instruction around `generate_a2ui` and re-validating both surface restoration on reload (§7) and sender attribution.

When the LLM decides to render rich UI, it calls `render_a2ui` with structured arguments:

```json
{
  "surfaceId": "result",
  "catalogId": "https://a2ui.org/specification/v1_0/catalogs/basic/catalog.json",
  "components": [
    { "id": "root", "component": "Card", "child": "col" },
    { "id": "col",  "component": "Column", "children": ["title", "btn"] },
    { "id": "title","component": "Text",   "text": "## Hello!" },
    { "id": "btn",  "component": "Button", "child": "btn-txt",
      "action": { "event": { "name": "confirm" } } },
    { "id": "btn-txt", "component": "Text", "text": "OK" }
  ],
  "data": {}
}
```

No execution happens on the backend. The bridge streams `TOOL_CALL_START`, `TOOL_CALL_ARGS`, and `TOOL_CALL_END` events back to the frontend via SSE.

---

## 4. Frontend — middleware converts events to ACTIVITY_SNAPSHOT

`A2UIMiddleware` intercepts the `TOOL_CALL_*` events and, from the streamed `render_a2ui` arguments, constructs A2UI 1.0 operation objects:

```
TOOL_CALL_* events (SSE)
  └─ A2UIMiddleware
       └─ builds A2UI 1.0 operations:
            [
              { "version": "1.0", "createSurface":    { "surfaceId": "result", "catalogId": "..." } },
              { "version": "1.0", "updateComponents":  { "surfaceId": "result", "components": [...] } },
              { "version": "1.0", "updateDataModel":   { "surfaceId": "result", "value": {...} } }
            ]
       └─ emits ACTIVITY_SNAPSHOT event:
            {
              "type":         "ACTIVITY_SNAPSHOT",
              "activityType": "a2ui-surface",
              "messageId":    "a2ui-surface-<toolCallId>",
              "content":      { "a2ui_operations": [ ... ] },
              "replace":      true
            }
```

Intermediate snapshots may be emitted while the tool args are still streaming. Each snapshot with the same `messageId` replaces the previous one.

The middleware also emits **lifecycle snapshots** under the same `activityType` while a surface
is being generated — e.g. `content: { "status": "building" }` (or `retrying` / `failed`) with no
`a2ui_operations` key. `ActivityMessageBubble` renders nothing for these; only snapshots that
carry `a2ui_operations` reach `A2uiRenderer`. If the LLM omits `catalogId` in the tool args
(or passes the alias `"basic"`), the middleware substitutes the `defaultCatalogId` configured
by `createA2UIMiddleware()` (`A2UI_CATALOG_ID` from
`src/lib/a2uiCatalogId.ts`), which must match the id `tailwindCatalog` is registered under.

The catalog document also decides the **protocol version**. Its `protocolVersion` is `"1.0"`, so
the middleware offers the model the 1.0 usage guide and labels the operations 1.0; without that
field it would fall back to v0.9. The two versions write a data binding differently
(`{"@path": "/name"}` in 1.0, `{"path": "/name"}` in v0.9), so a surface written for one does not
work under the other. `A2UI_PROTOCOL_VERSION`, next to the catalog id, is the version the app
stamps on operations it builds itself (§6). A stored `render_a2ui` call does not record its
version, so forms with bindings from sessions recorded before the move to 1.0 are not restored.

1.0 also requires every component `id` to be an identifier (letters, digits, underscores): the
renderer rejects the whole surface over an id like `server-name`. The middleware's usage guide
does not say so, which is why `A2UIInstructionProvider` (`backend/infrastructure/agent.py`) does.

---

## 5. Frontend — Redux and rendering

`onActivitySnapshotEvent` in `useChat.ts` dispatches to Redux:

```
onActivitySnapshotEvent
  └─ event.activityType === "a2ui-surface"
       └─ dispatch(addA2uiMessage({
            id:      event.messageId,
            payload: event.content["a2ui_operations"]
          }))
            └─ chatSlice: upsert by id
                  (same messageId → overwrite, new → append)
```

`MessageBubble` renders messages that have `a2uiPayload` via `A2uiRenderer`:

```
A2uiRenderer
  └─ MessageProcessor (@a2ui/web_core)  +  tailwindCatalog
       └─ processMessages(operations)
            └─ SurfaceModel created for each surface
  └─ <A2uiSurface surface={...} />
       └─ Tailwind-styled Text / Card / Button / Row / Column /
          TextField / ChoicePicker  (src/components/a2uiCatalog.tsx)
```

`ChoicePicker` picks its own presentation, because A2UI has no dropdown component and
its `displayStyle` enum is only `checkbox` | `chips` — an agent cannot ask for one. A
single-choice picker (`mutuallyExclusive`) that is not explicitly `chips` renders as the
shared design-system `Select` dropdown (`src/components/ui/select.tsx`) once it offers five
options or more, and as radio buttons below that; multi-select stays checkboxes. The
threshold is read off the *unfiltered* option count, so typing in the `filterable` box
cannot flip the control back to radios mid-interaction, and a selected option filtered out
of the list is re-added so the trigger keeps its label.

---

## 6. Session restore — ActivityMessage synthesis

When a user revisits a session URL (`/sessions/{id}`), `useChat` fetches the message history via
`GET /sessions/{id}/messages`. The backend converts stored ADK events using
`adk_events_to_messages()`, which only produces `UserMessage`, `AssistantMessage`, and
`ToolMessage`. It has no knowledge of `A2UIActivityType`; `ActivityMessage` objects are normally
created by `A2UIMiddleware` during live streaming and are never persisted.

To restore A2UI surfaces on reload, the `resumeSession` reducer in `chatSlice.ts` runs a
post-processing step via the `synthesizeA2UIActivityMessages` generator before storing the
messages:

```
GET /sessions/{id}/messages
  └─ adk_events_to_messages()  →  [...UserMessage, AssistantMessage(tool_calls=[render_a2ui]), ToolMessage, ...]
       └─ dispatch(resumeSession({ messages }))
            └─ chatSlice.resumeSession reducer
                 └─ synthesizeA2UIActivityMessages(messages)  ← generator
                      for each AssistantMessage with a render_a2ui toolCall:
                        yield AssistantMessage            (pass-through)
                        yield ActivityMessage {
                          id:           "a2ui-surface-{surfaceId}-{toolCallId}",
                          role:         "activity",
                          activityType: "a2ui-surface",
                          content:      { a2ui_operations: [
                            { version: "1.0", createSurface:   { surfaceId, catalogId: resolved } },  // "basic"/missing → A2UI_CATALOG_ID
                            { version: "1.0", updateComponents: { surfaceId, components } },
                            { version: "1.0", updateDataModel:  { surfaceId, value: data } }  // if data present
                          ]}
                        }
                 └─ state.messages = [...generator result]
```

The synthesized `ActivityMessage` ID (`a2ui-surface-{surfaceId}-{toolCallId}`) is unique per
render call so the `addActivityMessage` upsert logic in the reducer matches correctly if the
same surface is re-synthesized. (Live streaming uses `a2ui-surface-{toolCallId}`; the two paths
never coexist for the same surface because a resume rebuilds the whole message list.)

The `render_a2ui` args carry only the surface's *initial* data model (the `data` argument), so a
surface rebuilt from them alone would redisplay the agent's defaults, not what the user entered.
The values the user submitted are recovered separately, from the render call's tool result — see
§7.

---

## 7. User action — feedback loop

When the user interacts with a rendered surface (e.g. clicks a `Button`), `useChat` sends the action as the **tool result for the preceding `render_a2ui` call**, carrying the surface's entire data model:

```
Button click
  └─ SurfaceModel.dispatchAction()
       └─ surface.onAction emits A2UIUserAction:
            {
              name:              "confirm",
              surfaceId:         "result",
              sourceComponentId: "btn",
              context:           { userName: "Alice" },
              timestamp:         "2026-04-25T..."
            }
            └─ A2uiRenderer reads surface.dataModel.get("/") — the full data
               model — and calls onAction(action, values) → sendA2uiAction()
                 └─ agent.addMessage({                       // the carrier
                      role:      "assistant",
                      toolCalls: [{ id: <render_a2ui tool call ID>,
                                    type: "function",
                                    function: { name: "render_a2ui",
                                                arguments: "{}" } }]
                    })
                 └─ agent.addMessage({
                      role:       "tool",
                      toolCallId: <render_a2ui tool call ID>,
                      content:    '{"status":"action","name":"confirm",
                                    "surfaceId":"result","sourceComponentId":"btn",
                                    "context":{"userName":"Alice"},
                                    "values":{"userName":"Alice","plan":["pro"]}}'
                    })
                 └─ HttpAgent.runAgent({ forwardedProps: { userId } })
                      └─ POST /agent
                           └─ backend matches tool result against pending
                              render_a2ui call → LLM reads `values`
                              and responds
```

The `render_a2ui` tool call ID used above is captured by `onToolCallEndEvent` during the previous turn and stored in `pendingRenderCalls` in `chatSlice`.

That is the general chat's path, where the browser drives the run. In a workflow session or a design session the browser posts only `{ toolCallId, content }` to the session's input endpoint — `POST /workflow-executions/{id}/sessions/{sid}/input` (`useExecutionSessionChat`) or `POST /workflows/{id}/input` (`useDesignSessionChat`) — and the session runner builds the same carrier and tool message server-side (`build_messages` in `backend/services/session_inputs.py`) — acknowledging every other open `render_a2ui` call with `{"status":"rendered"}` exactly as `buildRenderAckMessages` does.

### Why the browser stops the middleware's second run

When a turn ends on a `render_a2ui` call, `A2UIMiddleware` answers that call itself with
`{"status":"rendered"}` and runs the agent again. Left alone, the call would be settled before the
user saw the form: the ID leaves `pending_tool_calls`, and what they submit is discarded. So
`createFormWaitMiddleware` (`src/lib/api.ts`), added behind `A2UIMiddleware` on every agent, ends
that second run without sending a request. When the middleware could *not* build a surface, it
answers with `a2ui_render_failed` instead. In the general chat that run does go through, so the agent
can write the form again. An agent that only watches a session's stream never makes one: the server
reports the failure there (see below).

Two details of the general chat's report:

- **Only failures are sent.** A turn can render several forms. The results of those that rendered are
  removed from the request, whatever their order, so they stay open for the user. `ag-ui-adk` stores
  the failures and resumes the model once the turn's remaining calls are answered. `useChat` then
  drops the failed calls from `pendingRenderCalls`, so the next send does not answer them again.
- **The renderer has the last word.** The middleware's validator checks neither component id syntax
  nor most property values, so it reports a form with the id `server-name`, or a `Text` with
  `variant: "h2"`, as rendered. `getFormRejection` (`src/lib/a2uiRejection.ts`) runs each such form
  through the real `MessageProcessor` and turns a rejection into `a2ui_render_failed`.

`A2uiRenderer` shows an error banner in place of a payload the processor rejects, in every chat. The
banner goes once the agent has drawn another form after hearing about the failure: `supersededFormIds`
(`src/lib/a2uiAction.ts`) looks for a form after the broken call's tool result, which the live stream
keeps in the message list (`addFormResult`) just as the persisted history has it.

### Broken forms in the turns the server runs

In a workflow or design session no browser drives the run, so the server judges the forms itself.
After each agent run, `run_turn_events` (`backend/services/session_turn.py`) passes every open
`render_a2ui` call to `form_rejection` (`backend/infrastructure/a2ui_validation.py`), answers the
broken ones with `a2ui_render_failed`, and runs the agent again within the same turn, at most
`MAX_FORM_REWRITES` times. The viewers' stream still reads as one run: the `RUN_FINISHED` and
`RUN_STARTED` in between are left out, and each broken form gets a `TOOL_CALL_RESULT`, which takes it
off what the session waits on. A form that is still broken after the last rewrite stays open behind
its banner.

`form_rejection` uses `a2ui-core`, the Python A2UI implementation `ag-ui-adk` depends on. It is not
the browser's code, so `backend/tests/a2ui_forms.json` lists forms with the verdict both must reach:
`test_a2ui_validation.py` runs them through the server's check and `a2uiForms.test.ts` through the
browser's middleware and renderer. Add a form there when the two are found to disagree.

### Whose form it is

In a workflow session a form is the run's initiator's to submit, and everyone else sees it inert
(`surfaceLockedNote` in `ActivityMessageBubble`). The one exception is a form the agent addressed
to someone by calling `request_input` just before `render_a2ui`. Nothing in the `render_a2ui` call
says so: rendering ends the turn, so `services/session_settle.py` pairs the open call with the
session's pending `InputRequest` and records its id there as `toolCallId`. The session page reads
`GET /workflow-executions/{id}/input-requests` with the session list, and hands the form to whoever
the request names -- from the moment the request is pending, since `toolCallId` is only written a
moment after the turn's stream ends, and to nobody before the requests are first read. They may also
decline it, which sends `{toolCallId, content: <reason>,
declined: true}`; the backend turns that into the tool result `{"status": "declined", "reason"}`,
and the resolved surface shows the reason.

### Why the tool result is JSON, and why it carries the whole data model

Both properties are load-bearing. The codec lives in `src/lib/a2uiAction.ts`.

**JSON, not prose.** `ADKAgent._convert_tool_results` tries `json.loads` on every incoming tool
result and, when that fails, wraps the string:
`{"success": true, "result": "<the string>", "status": "completed"}`. That wrapper is what gets
persisted, and `adk_events_to_messages` hands it back on resume. A prose tool result therefore
came back in a different shape than it went out, so the parser §6's restore depends on never
matched it, and every reloaded surface fell back to the agent's defaults. A JSON **object**
round-trips through ADK byte-for-byte. (This is also why `RENDER_ACK_CONTENT` —
`{"status":"rendered"}` — always worked: it was already valid JSON.) `status: "action"` is
deliberately distinct from `"rendered"` so `record_new_senders`
(`backend/services/workflow_execution.py`) keeps telling a real action apart from a no-op ack.

**The whole data model, not just `context`.** `SurfaceModel.dispatchAction` populates `context`
from the acted-on component's `action.event.context` — i.e. only the bindings *the agent chose to
declare*. Nothing requires the agent to declare any, and nothing makes its context keys agree with
the paths the input components bind to. `surface.dataModel.get("/")` is the only complete,
path-faithful record of what the user typed and selected, so that is what `values` carries — both
so the agent can read the input at all, and so `mergeRecoveredValuesIntoPayload` can drop it
straight back into the surface's `updateDataModel` op on resume.

`parseActionContent` still accepts the legacy prose format (bare, and inside ADK's wrapper), so
sessions recorded before this change recover whatever their `context` held.

Input the user typed but never submitted is **not** persisted: nothing triggers an agent run until
the surface is acted on, and AG-UI state only travels with a run.

### Why the tool result is preceded by a carrier message

`ADKAgent._extract_tool_results` resolves a tool result's **function name** by scanning
`RunAgentInput.messages` for the assistant message that issued the call, and falls back to the
literal string `"unknown"` when it finds none. Every send builds a fresh `HttpAgent`
(`createChatAgent`), whose message
list starts empty — so a request that carried only the tool results made ADK persist
`FunctionResponse(name="unknown")`, and Gemini rejected the whole request with
`400 INVALID_ARGUMENT`, because no function by that name had been declared. The failure is
permanent for the session: the bad response stays in the ADK history and poisons every later
model call in it.

`buildToolCallCarrierMessage` (`src/lib/a2uiAction.ts`) fixes this by re-declaring the answered
calls as an assistant message placed **before** the tool results — before, because `ag-ui-adk`
decides a request is a tool-result submission by looking at the *last* unseen message. Its
`arguments` are always `"{}"`: only `function.name` is read from the carrier, and real arguments
would hand `@ag-ui/a2ui-middleware` a second, argument-bearing `render_a2ui` call to rebuild a
surface from. `buildRenderAckMessages` emits the carrier itself; for a workflow session, the session runner's
`build_messages` (`backend/services/session_inputs.py`) emits the same carrier, under the
`render_approval` name for an approval decision.

---

### Why `forwardedProps.a2uiAction` was not used

`A2UIMiddleware.processUserAction` converts a user action into a synthetic **`log_a2ui_event`** assistant message + tool result pair injected into `input.messages`. This was the original design, but it fails with `ag-ui-adk` for the following reason:

`ADKAgent` only processes incoming tool result messages when their `tool_call_id` appears in the session-state list `pending_tool_calls`. That list is populated exclusively when the **LLM itself** issues a tool call during a run. Because `log_a2ui_event` is a synthetic tool call created by the middleware — never by the LLM — its ID is never registered in `pending_tool_calls`. The agent therefore logs:

```
Skipping tool result batch for thread <id> - no matching pending tool calls
```

and silently discards the user action.

Sending the action as the tool result for `render_a2ui` (the real, LLM-issued call) sidesteps this entirely: the ID is already in `pending_tool_calls`, the match succeeds, and the LLM receives the action context as part of normal tool-call resolution.

---

## 8. A form that calls tools

While a person fills in a form, the form can call an MCP tool of the task in progress and use the
answer at once. No agent run is involved. A2UI 1.0 has a message pair for this,
`callAgentFunction` and `agentFunctionResponse`; A2Flow answers it over HTTP:

```
TextField "/host" changes
  └─ @checks: checkWithTool({ serverId, toolName, arguments: { name: {"@path": "/host"} }, ... })
       └─ MessageProcessor resolves the bindings → outboundListener(callAgentFunction)
            └─ A2uiRenderer → answerFormCall (src/lib/formCalls.ts)
                 └─ POST /workflow-executions/{id}/sessions/{sid}/form-calls
                      └─ McpGateway.call_tool → { available, valid | options }
            └─ processMessages(agentFunctionResponse) → the check settles
```

| Function | Used as | Evaluates to |
|---|---|---|
| `checkWithTool` | The condition of a check | A validation result |
| `optionsFromTool` | `optionsFrom` of a `ChoicePicker`, a property only A2Flow's catalog has | `{ options }`, null when the tool gave no answer |

What the renderer leaves to the app:

- **A check in progress counts as passed**, so `FormCallingContext` disables every button while a call
  is under way.
- **It calls on every change of the data model**, so a text input writes to it once the user pauses for
  400 ms or leaves the field (`useDeferredText`). The stock `Slider` does not wait.
- **A failed call would make the check fail.** A tool that gives no answer yields a result of severity
  `warning` instead, which is shown but does not block submitting. The agent handles a wrong value as
  it would without the check.
- **A form is drawn moments before its turn settles**, when the backend still answers `409`;
  `createFormToolCaller` retries.
- **Only an interactive form calls.** One that is answered, or someone else's, holds its calls back.
  The general chat and the design session provide no caller, since no task is in progress there; a
  call then counts as unanswered.

The backend's `form_rejection` checks every form against the offered catalog, closed to properties it
does not define as the browser's is. A function or property added to `formCatalog.ts` therefore needs
nothing more there than a regenerated `client_contract.json`.

---

## 9. A form that collects a task's data

A task may bind a data schema (`dataSchemaId`) and the fields of it that it collects
(`dataFieldKeys`). What a person submits on the task's form is then stored in the run's
`DataRecord` for that schema. The form holds the fields whose `filledBy` is `form`. Two conventions tie a form to its task, both in the agent's
instruction: its `surfaceId` is `record_<task id>`, and each input binds to `/record/<key>`.

```
agent: render_a2ui({ surfaceId: "record_<task id>", ... })
  └─ run_turn_events → check_collection_form (services/session_runner.py)
       └─ collection_form_error: the task is in progress and this session's, exactly its
          form fields are bound, a choice offers exactly the schema's options,
          a boolean is a CheckBox
            └─ an error is answered like a broken form (§7): the agent draws it again
  └─ settle_turn records the task id on the session's waiting call (WaitingCall.task_id)
person submits → POST …/input
  └─ DataCollector.store (services/data_record.py): only for a task in progress in
       │  this session; otherwise the answer just goes to the agent
       ├─ collected_values: convert text to the fields' types, read an untouched
       │    CheckBox as false, validate with jsonschema
       │    └─ a misfit → 422 INVALID_DATA_RECORD; the session still waits on the form
       └─ SqlDataRecordRepository.merge + data_submitted_at,
          committed together with the queued answer
```

- **The browser is not asked which task a form is for.** `WaitingCall.task_id` was read from the
  call the agent made, so a submission cannot name another task or another surface.
- **A record is merged, not replaced.** Several tasks may fill in one record, also from parallel
  branches, so the row is created if absent and then locked, and only the task's own fields change.
- **`completed` needs the data.** `update_workflow_task` and `PATCH /workflow-tasks/{id}` refuse it
  while a form is still to be submitted (`dataSubmittedAt` is null), except in a test run that mocks
  `request_input`, and while a required `tool` field has no value.
- **A refused submission reopens the form.** `useServerSessionChat` clears the open calls when it
  sends an answer, and restores them if the backend refuses it.

The other fields need no form. A `submission_time` is set by the server as the task's data is stored,
or as the task is completed when nothing else set it.
For a `tool` field the agent calls `record_tool_result` with a JSON Pointer per field, and
`tool_values` (`infrastructure/data_collection.py`) copies the value from the response to the
last `call_mcp_tool` of that tool in the ADK session's events, which must have succeeded and come
after the task's `startedAt`. The agent never passes the value,
so it cannot alter one. The pointer goes on through text that holds JSON, since many servers answer
with JSON as text.
