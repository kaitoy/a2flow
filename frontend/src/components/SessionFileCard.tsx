"use client";

import { Download, Eye, FileText, Pencil } from "lucide-react";
import { useCallback, useEffect, useId, useState } from "react";
import { MarkdownContentDialog } from "@/components/admin/markdown-content-dialog";
import { useAsyncAction } from "@/hooks/useAsyncAction";
import { useT } from "@/i18n/provider";
import {
  getSessionFileText,
  listSessionFiles,
  sessionFileDownloadUrl,
  uploadSessionFile,
} from "@/lib/api";
import {
  formatFileSize,
  isMarkdownFileName,
  latestEditOf,
  type SessionFileActivityContent,
  toSessionFileContent,
} from "@/lib/sessionFileTool";
import { Button } from "./ui/button";
import { Dialog } from "./ui/dialog";
import { Textarea } from "./ui/textarea";

/** Shared look of the card's pill-shaped actions (download, view, edit). */
const ACTION_CLASS =
  "inline-flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1.5 text-xs text-on-surface-variant transition-colors duration-[var(--motion-duration-fast)] ease-[var(--motion-ease-standard)] hover:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/50";

/**
 * Card for one session file, with a link that downloads it.
 *
 * Rendered in the chat from a `write_session_file` tool result, both live and
 * when a reloaded session replays it — which is why the content carries the run
 * id alongside the file id: the card builds its own link and needs nothing from
 * the chat around it. {@link ApprovalControls} also lists the documents an
 * approval is about with it.
 *
 * A Markdown file can also be read in place (**View**) and, when `canEdit`,
 * edited (**Edit**). Saving never changes the file: the text is uploaded as a
 * new session file — the server stores it under a numbered name beside the
 * original — so a version an approval names stays exactly as it was decided
 * on. The card then points at the saved version, so a second edit continues
 * from it — also after a reload, when the card looks the newest saved version
 * up ({@link latestEditOf}). A `pinned` card skips that and always shows the
 * file it was given: the version an approval names.
 *
 * The download is a plain anchor rather than a fetch: the endpoint is
 * cookie-authenticated and already answers with `Content-Disposition:
 * attachment`, so the browser saves the file with no JavaScript in the path.
 */
export function SessionFileCard({
  content,
  canEdit = false,
  pinned = false,
}: {
  content: SessionFileActivityContent;
  /** Whether the viewer may save an edited version (the run's driver). */
  canEdit?: boolean;
  /** Show exactly this file, never a later edit of it. */
  pinned?: boolean;
}) {
  const t = useT();
  const panelId = useId();
  // The version the card shows: the agent's file, or the latest saved edit.
  const [current, setCurrent] = useState(content);
  const { workflowExecutionId: runId, fileId: originalId, name: originalName } = content;

  useEffect(() => {
    if (pinned || !isMarkdownFileName(originalName)) return;
    let active = true;
    // A Markdown name always has an extension to cut off.
    const stem = originalName.slice(0, originalName.lastIndexOf("."));
    listSessionFiles(
      runId,
      { filters: [{ field: "name", op: "like", value: stem }], limit: 1000 },
      { silent: true }
    )
      .then((files) => {
        const latest = latestEditOf(originalId, originalName, files);
        if (active && latest) setCurrent(toSessionFileContent(runId, latest));
      })
      .catch(() => {
        // Non-fatal: the card keeps showing the file it was given.
      });
    return () => {
      active = false;
    };
  }, [pinned, runId, originalId, originalName]);
  const [viewing, setViewing] = useState(false);
  const [draft, setDraft] = useState<string | null>(null);
  const [saveFailed, setSaveFailed] = useState(false);
  const save = useAsyncAction({ showDone: false });
  const { workflowExecutionId, fileId, name } = current;
  const saved = fileId !== content.fileId;
  const isMarkdown = isMarkdownFileName(name);
  const href = sessionFileDownloadUrl(workflowExecutionId, fileId);
  const loadText = useCallback(
    () => getSessionFileText(workflowExecutionId, fileId),
    [workflowExecutionId, fileId]
  );

  const startEditing = async () => {
    setSaveFailed(false);
    try {
      setDraft(await loadText());
    } catch {
      // Failure toast is shown globally by api.ts.
    }
  };

  const saveDraft = async () => {
    if (draft === null) return;
    setSaveFailed(false);
    try {
      await save.run(async () => {
        const file = new File([draft], content.name, { type: "text/markdown" });
        const stored = await uploadSessionFile(workflowExecutionId, file);
        setCurrent(toSessionFileContent(workflowExecutionId, stored));
      });
      setDraft(null);
    } catch {
      setSaveFailed(true);
    }
  };

  return (
    <div className="glass-panel rounded-2xl p-4 animate-message-in">
      <div className="flex items-center gap-3">
        <FileText
          size={20}
          strokeWidth={1.8}
          aria-hidden
          className="shrink-0 text-on-surface-variant"
        />
        <div className="min-w-0 flex-1">
          <p className="truncate font-mono text-sm font-medium text-on-surface">{name}</p>
          <p className="mt-0.5 text-xs text-on-surface-variant">
            {saved ? t("app.savedAsName", { name }) : formatFileSize(current.sizeBytes)}
          </p>
        </div>
        {isMarkdown && (
          <button
            type="button"
            className={ACTION_CLASS}
            aria-label={t("app.viewName", { name })}
            onClick={() => setViewing(true)}
          >
            <Eye size={14} strokeWidth={2} aria-hidden />
            {t("app.view")}
          </button>
        )}
        {isMarkdown && canEdit && (
          <button
            type="button"
            className={ACTION_CLASS}
            aria-label={t("app.editName", { name })}
            onClick={startEditing}
          >
            <Pencil size={14} strokeWidth={2} aria-hidden />
            {t("app.edit")}
          </button>
        )}
        <a
          href={href}
          download={name}
          aria-label={t("app.downloadName", { name })}
          className={ACTION_CLASS}
        >
          <Download size={14} strokeWidth={2} aria-hidden />
          {t("app.download")}
        </a>
      </div>
      {isMarkdown && (
        <MarkdownContentDialog
          open={viewing}
          title={name}
          panelId={`${panelId}-view`}
          load={loadText}
          onClose={() => setViewing(false)}
        />
      )}
      {canEdit && (
        <Dialog
          open={draft !== null}
          onClose={() => setDraft(null)}
          panelId={`${panelId}-edit`}
          title={t("app.editName", { name })}
          size="lg"
          footer={
            <>
              <Button variant="ghost" disabled={save.inFlight} onClick={() => setDraft(null)}>
                {t("common.cancel")}
              </Button>
              <Button
                variant="primary"
                disabled={save.inFlight}
                status={save.status}
                pendingLabel={t("common.saving")}
                onClick={saveDraft}
              >
                {t("common.save")}
              </Button>
            </>
          }
        >
          <Textarea
            className="min-h-[24rem] font-mono text-sm"
            value={draft ?? ""}
            disabled={save.inFlight}
            onChange={(e) => setDraft(e.target.value)}
            aria-label={t("app.editName", { name })}
          />
          {saveFailed && (
            <p className="mt-2 text-sm text-error">{t("app.failedToSaveTheFilePleaseTry")}</p>
          )}
        </Dialog>
      )}
    </div>
  );
}
