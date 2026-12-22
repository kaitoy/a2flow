"use client";

import { A2uiSurface, MarkdownContext, type ReactCatalogComponent } from "@a2ui/react";
import type { SurfaceModel } from "@a2ui/web_core";
import { MessageProcessor } from "@a2ui/web_core";
import type { A2UIUserAction } from "@ag-ui/a2ui-middleware";
import { useEffect, useRef, useState } from "react";
import { ErrorBanner } from "@/components/ui/error-banner";
import { useT } from "@/i18n/provider";
import { A2UI_PROTOCOL_VERSION } from "@/lib/a2uiCatalogId";
import { answerFormCall, type FormToolCaller } from "@/lib/formCalls";
import { renderMarkdown } from "@/lib/markdown";
import { FormCallingContext } from "./a2ui/formCallingContext";
import { expandedNodeCount, MAX_SURFACE_NODES } from "./a2ui/nodeBudget";
import { SurfaceResolvedContext } from "./a2ui/surfaceResolvedContext";
import { tailwindCatalog } from "./a2uiCatalog";
import { RenderGuard } from "./RenderGuard";

/**
 * Process a raw A2UI payload and render the resulting surfaces using the tailwind catalog.
 * Surfaces are re-processed from scratch whenever the payload reference changes.
 * Nullish payloads (e.g. middleware lifecycle snapshots without operations) render nothing.
 *
 * A payload `MessageProcessor` rejects (invalid A2UI from the agent) is logged and
 * replaced by an error banner, rather than throwing and taking the surrounding message
 * history down with it — the payload is LLM output, so it can be malformed at any time.
 * A payload that processes but then throws while rendering (a label bound to an
 * object in the data model) is logged and renders nothing: each surface sits in its
 * own {@link RenderGuard}, so only that surface disappears.
 *
 * A surface that would expand past {@link MAX_SURFACE_NODES} nodes is not
 * rendered: it is logged, and an error banner takes its place in the chat so the
 * viewer knows something was left out. Components that share children multiply when
 * rendered, so a tiny payload can otherwise build millions of nodes and freeze
 * the tab synchronously, where no error boundary can catch it.
 *
 * The payload is deep-cloned before processing: it comes out of the Redux
 * store, which freezes state objects, while `MessageProcessor` adopts the
 * payload's data model by reference and mutates it when the user edits input
 * components (TextField, ChoicePicker). Without the clone every edit throws
 * "Cannot assign to read only property" and the surface never captures input.
 *
 * `resolved` marks a surface whose `render_a2ui` call already has an answer (e.g.
 * after a page reload, or immediately after the user acts on it): interactive
 * catalog components read it via {@link SurfaceResolvedContext} and render inert,
 * so an already-answered surface can never be resubmitted.
 *
 * `superseded` marks a surface the agent has since drawn again: the error banner of a
 * rejected payload asks the viewer to have that done, so it is no longer shown.
 *
 * `onAction` receives the surface's entire data model alongside the action. The
 * action's own `context` carries only the bindings the agent declared on the
 * acted-on component, so it is neither a complete nor a path-faithful record of
 * what the user entered; the data model is both, and is what the agent reads and
 * what a resumed session is redisplayed from.
 *
 * `onToolCall` lets the form call a tool while it is filled in (see `lib/formCalls.ts`).
 * Buttons are disabled until the calls under way are answered. A form that is not the
 * viewer's to submit has neither `onAction` nor `onToolCall`; its calls are held back, and
 * made should it become theirs.
 *
 * Text components render Markdown via `@a2ui/markdown-it`'s `renderMarkdown`
 * (supplied through {@link MarkdownContext}), which sanitizes with DOMPurify —
 * A2UI payloads originate from the agent and must be treated as untrusted HTML.
 */
export function A2uiRenderer({
  payload,
  onAction,
  onToolCall,
  resolved = false,
  superseded = false,
}: {
  payload: unknown;
  onAction?: (action: A2UIUserAction, values: Record<string, unknown>) => void;
  onToolCall?: FormToolCaller;
  resolved?: boolean;
  superseded?: boolean;
}) {
  const t = useT();
  // In payload order; `surface` is null for one over the node budget, which
  // renders as a banner in its place.
  const [slots, setSlots] = useState<
    { id: string; surface: SurfaceModel<ReactCatalogComponent> | null }[]
  >([]);
  const [rejected, setRejected] = useState(false);
  const onActionRef = useRef(onAction);
  onActionRef.current = onAction;
  const onToolCallRef = useRef(onToolCall);
  onToolCallRef.current = onToolCall;
  const heldCalls = useRef<(() => void)[]>([]);
  const [callsUnderWay, setCallsUnderWay] = useState(0);

  useEffect(() => {
    if (payload == null) return;
    let disposed = false;
    const processor = new MessageProcessor<ReactCatalogComponent>([tailwindCatalog], undefined, {
      // A held call waits for as long as it takes; the backend bounds the others.
      defaultTimeoutMs: 0,
      outboundListener: (message) => {
        if (!("callAgentFunction" in message)) return;
        const { functionCallId, callFunction } = message.callAgentFunction;
        const call = async () => {
          setCallsUnderWay((count) => count + 1);
          const value = await answerFormCall(callFunction, onToolCallRef.current);
          if (disposed) return;
          processor.processMessages([
            { version: A2UI_PROTOCOL_VERSION, agentFunctionResponse: { functionCallId, value } },
          ] as Parameters<typeof processor.processMessages>[0]);
          setCallsUnderWay((count) => count - 1);
        };
        if (onActionRef.current) void call();
        else heldCalls.current.push(call);
      },
    });
    const actionSubs: { unsubscribe: () => void }[] = [];
    const created: SurfaceModel<ReactCatalogComponent>[] = [];

    const sub = processor.onSurfaceCreated((surface) => {
      const actionSub = surface.onAction.subscribe((action: A2UIUserAction) => {
        // `get("/")` returns the data model root — every value the input
        // components wrote, under the same paths they bind to.
        const root: unknown = surface.dataModel.get("/");
        const values =
          root !== null && typeof root === "object" && !Array.isArray(root)
            ? (root as Record<string, unknown>)
            : {};
        onActionRef.current?.(
          {
            name: action.name,
            surfaceId: surface.id,
            sourceComponentId: action.sourceComponentId,
            context: action.context,
            timestamp: new Date().toISOString(),
          },
          values
        );
      });
      actionSubs.push(actionSub);
      created.push(surface);
    });

    // The payload is an LLM's tool-call arguments, so it can be invalid A2UI (an
    // unknown component, a component missing its type). MessageProcessor throws
    // on those, and an uncaught throw here takes down the whole session view —
    // the surrounding history included. Commit the surfaces only once the whole
    // payload processed, so a throw drops the unrenderable surface rather than
    // leaving behind the half-built one `createSurface` had already created.
    try {
      processor.processMessages(
        structuredClone(payload) as Parameters<typeof processor.processMessages>[0]
      );
      setSlots(
        created.map((surface) => {
          const nodes = expandedNodeCount(surface);
          if (nodes <= MAX_SURFACE_NODES) return { id: surface.id, surface };
          console.error("A2UI surface exceeds the node budget", { surfaceId: surface.id, nodes });
          return { id: surface.id, surface: null };
        })
      );
    } catch (err) {
      console.error("failed to process A2UI payload", { err });
      setRejected(true);
    }
    sub.unsubscribe();

    return () => {
      disposed = true;
      heldCalls.current = [];
      setCallsUnderWay(0);
      setSlots([]);
      setRejected(false);
      actionSubs.forEach((s) => {
        s.unsubscribe();
      });
    };
  }, [payload]);

  const interactive = onAction !== undefined;
  useEffect(() => {
    if (!interactive) return;
    for (const call of heldCalls.current.splice(0)) call();
  }, [interactive]);

  if (rejected) return superseded ? null : <ErrorBanner error={t("a2ui.surfaceInvalid")} />;
  if (slots.length === 0) return null;

  return (
    <MarkdownContext.Provider value={renderMarkdown}>
      <SurfaceResolvedContext.Provider value={resolved}>
        <FormCallingContext.Provider value={callsUnderWay > 0}>
          <div className="mt-1 space-y-2">
            {slots.map(({ id, surface }) =>
              surface ? (
                <RenderGuard key={id} label="failed to render A2UI surface">
                  <A2uiSurface surface={surface} />
                </RenderGuard>
              ) : (
                <ErrorBanner key={id} error={t("a2ui.surfaceTooLarge")} />
              )
            )}
            {callsUnderWay > 0 && (
              <p role="status" className="text-xs text-on-surface-variant">
                {t("a2ui.checking")}
              </p>
            )}
          </div>
        </FormCallingContext.Provider>
      </SurfaceResolvedContext.Provider>
    </MarkdownContext.Provider>
  );
}
