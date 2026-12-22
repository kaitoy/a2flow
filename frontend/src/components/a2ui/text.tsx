import { createComponentImplementation, useMarkdownRenderer } from "@a2ui/react";
import { TextApi } from "@a2ui/web_core/catalogs/basic/v1";
import { useEffect, useState } from "react";

/**
 * A2UI Text implementation that renders markdown and applies typography variant classes.
 * Headings are written as Markdown (`## Title`) in the text and styled by `.markdown-body`:
 * A2UI 1.0 has no heading variants.
 */
export const customText = createComponentImplementation(TextApi, ({ props }) => {
  const renderer = useMarkdownRenderer();
  const [html, setHtml] = useState<string | null>(null);
  const text = typeof props.text === "string" ? props.text : "";

  useEffect(() => {
    if (!renderer) {
      setHtml(null);
      return;
    }
    let active = true;
    renderer(text).then((result) => {
      if (active) setHtml(result);
    });
    return () => {
      active = false;
    };
  }, [renderer, text]);

  if (props.variant === "caption") {
    return (
      <span className="text-label" {...(html ? { dangerouslySetInnerHTML: { __html: html } } : {})}>
        {html ? undefined : text}
      </span>
    );
  }
  return (
    <div
      className="markdown-body text-[14px] leading-[22px] font-normal text-on-surface"
      {...(html ? { dangerouslySetInnerHTML: { __html: html } } : {})}
    >
      {html ? undefined : text}
    </div>
  );
});
