import { createComponentImplementation } from "@a2ui/react";
import { CardApi } from "@a2ui/web_core/catalogs/basic/v1";

/** A2UI Card implementation rendered as a glass-panel-strong container. */
export const customCard = createComponentImplementation(CardApi, ({ props, buildChild }) => (
  <div className="w-full rounded-2xl glass-panel-strong p-5">
    {props.child ? buildChild(props.child) : null}
  </div>
));
