"use client";

import { Component, type ErrorInfo, type ReactNode } from "react";

/**
 * Error boundary for UI built from untrusted input — an agent's A2UI payload,
 * a third-party MCP server's elicitation schema. Such input can be shaped so a
 * component throws while rendering (an object where a string label belongs, a
 * non-array where a list belongs); without a boundary that throw reaches the
 * route's `error.tsx` and replaces the whole conversation, history included.
 *
 * A caught throw renders nothing and is logged under `label`, matching how
 * `A2uiRenderer` already treats a payload `MessageProcessor` rejects.
 */
export class RenderGuard extends Component<
  { label: string; children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };

  /** Switch to the empty fallback once a descendant throws while rendering. */
  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  /** Log the caught error so a bad payload stays diagnosable. */
  componentDidCatch(err: Error, info: ErrorInfo): void {
    console.error(this.props.label, { err, componentStack: info.componentStack });
  }

  /** Render the children, or nothing once one of them has thrown. */
  render(): ReactNode {
    return this.state.failed ? null : this.props.children;
  }
}
