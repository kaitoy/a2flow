"use client";

import { useEffect, useState } from "react";
import { useAsyncAction } from "@/hooks/useAsyncAction";
import { useT } from "@/i18n/provider";
import {
  type ApprovalDetail,
  type ApprovalStatus,
  type ApprovedCall,
  getApproval,
  getUserNames,
  isApprovalAlreadyResolvedError,
  listSessionFiles,
  resolveApproval,
} from "@/lib/api";
import { isApproverOf } from "@/lib/approval";
import { getApprovalCached } from "@/lib/approvalCache";
import { type SessionFileActivityContent, toSessionFileContent } from "@/lib/sessionFileTool";
import { useAppSelector } from "@/store/hooks";
import { ApprovedCallList } from "./ApprovedCallList";
import { SessionFileCard } from "./SessionFileCard";
import { Button } from "./ui/button";
import { Textarea } from "./ui/textarea";

/** A resolved (non-pending) approval decision. */
type Decision = Extract<ApprovalStatus, "approved" | "rejected" | "returned">;

/** How each decision is labelled and coloured once recorded. */
const DECISION_DISPLAY: Record<Decision, { label: string; className: string }> = {
  approved: { label: "app.approved", className: "text-accent" },
  rejected: { label: "app.rejected", className: "text-error" },
  returned: { label: "app.returnedForRework", className: "text-alert" },
};

/**
 * In-chat approve/reject/return controls for a pending approval request.
 *
 * "Return" is a third decision alongside approve and reject: it sends the work
 * back to be revised and re-submitted rather than settling the request, so the
 * comment matters more there than anywhere else.
 *
 * Rendered from a `render_approval` frontend tool call. Only the approval's
 * designated approver sees the decision controls; everyone else (including a
 * super admin who isn't the addressee) gets a read-only "waiting" view,
 * mirroring the backend rule that only the approver may resolve the request —
 * with no exception. An approval addressed to a user *group* treats every
 * member holding the `approver` role as its approver, and the first decision
 * from any of them settles it, so several viewers may see the controls at once
 * and one of them can lose the race (handled below as a 409).
 *
 * The calls the approval authorizes are listed above the controls, so the
 * decision is made on the actual MCP calls and their argument bounds rather
 * than on a description of them — the backend then refuses any call that
 * deviates from what is shown here.
 *
 * The documents the request is about (`fileIds`) — an application form, a
 * report — are listed under the description, each viewable and downloadable.
 * They are never editable here: a session file is never overwritten, so what
 * the approver reads is exactly the version that was submitted.
 *
 * On click it writes the decision directly to the backend
 * (`PATCH /approvals/{id}`) and then notifies the chat via {@link onResolved} so
 * the agent run can resume with the outcome. On mount it fetches the approval to
 * reflect a decision already made (for example after reloading the session), to
 * learn who the request is addressed to, and — once decided — who decided it.
 *
 * This is a usability layer only: `ApprovalService.resolve` re-checks every
 * rule server-side and is the enforcement point.
 */
export function ApprovalControls({
  approvalId,
  title,
  description,
  toolCallId,
  onResolved,
}: {
  approvalId: string;
  title?: string;
  description?: string;
  toolCallId: string;
  onResolved?: (toolCallId: string, decision: Decision) => void;
}) {
  const t = useT();
  const user = useAppSelector((s) => s.auth.user);
  const [status, setStatus] = useState<ApprovalStatus>("pending");
  const [approver, setApprover] = useState<string | null>(null);
  const [approverGroupId, setApproverGroupId] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const [resolvedComment, setResolvedComment] = useState<string | null>(null);
  const [decidedBy, setDecidedBy] = useState<string | null>(null);
  // What the approval authorizes, shown while pending and kept afterwards as
  // the record of what was decided on. Empty for an approval predating
  // argument constraints.
  const [approvedCalls, setApprovedCalls] = useState<ApprovedCall[]>([]);
  const [deciderName, setDeciderName] = useState<string | null>(null);
  // The documents the decision is about, in the order the request named them.
  const [files, setFiles] = useState<SessionFileActivityContent[]>([]);
  const action = useAsyncAction({ showDone: false });
  // Which decision is in flight, so only the clicked button shows the pending
  // label while both stay disabled.
  const [pendingDecision, setPendingDecision] = useState<Decision | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    getApprovalCached(approvalId)
      .then((approval: ApprovalDetail) => {
        if (!active) return;
        setApprovedCalls(approval.approvedCalls ?? []);
        setApprover(approval.approver ?? null);
        setApproverGroupId(approval.approverGroupId ?? null);
        if (approval.status) setStatus(approval.status);
        if (approval.status && approval.status !== "pending") {
          setResolvedComment(approval.response ?? null);
          setDecidedBy(approval.decidedBy ?? null);
        }
        const fileIds = approval.fileIds ?? [];
        if (fileIds.length === 0) return;
        const runId = approval.workflowExecutionId;
        // Only the named files, so a session holding more than a page of
        // files still finds every one of them.
        return listSessionFiles(runId, {
          filters: [{ field: "id", op: "in", value: fileIds.join(",") }],
          limit: fileIds.length,
        }).then((stored) => {
          if (!active) return;
          const byId = new Map(stored.map((f) => [f.id, f]));
          setFiles(
            fileIds.flatMap((id) => {
              const f = byId.get(id);
              return f ? [toSessionFileContent(runId, f)] : [];
            })
          );
        });
      })
      .catch(() => {
        // Non-fatal: keep the pending controls, without the documents, if a
        // lookup fails.
      });
    return () => {
      active = false;
    };
  }, [approvalId]);

  useEffect(() => {
    // Only worth a lookup for a group-addressed request: for a user-addressed
    // one the decider is necessarily the approver already shown.
    if (decidedBy == null || approverGroupId == null) {
      setDeciderName(null);
      return;
    }
    let active = true;
    getUserNames([decidedBy])
      .then((names) => {
        if (active) setDeciderName(names.get(decidedBy) ?? null);
      })
      .catch(() => {
        // Non-fatal: fall back to omitting the name.
      });
    return () => {
      active = false;
    };
  }, [decidedBy, approverGroupId]);

  /** Whether the current viewer may decide this approval. */
  const isApprover = isApproverOf({ approver, approverGroupId }, user);

  /** Decision controls, shown only to the approver while still pending. */
  const pendingControls = isApprover ? (
    <>
      <Textarea
        className="mt-3"
        rows={2}
        placeholder={t("app.commentOptional")}
        value={comment}
        disabled={action.inFlight}
        onChange={(e) => setComment(e.target.value)}
        aria-label={t("common.comment")}
      />
      <div className="mt-3 flex gap-2">
        <Button
          variant="primary"
          disabled={action.inFlight}
          status={pendingDecision === "approved" ? action.status : "idle"}
          pendingLabel={t("app.approving")}
          data-testid="approval-approve"
          onClick={() => resolve("approved")}
        >
          {t("app.approve")}
        </Button>
        <Button
          variant="secondary"
          disabled={action.inFlight}
          status={pendingDecision === "rejected" ? action.status : "idle"}
          pendingLabel={t("app.rejecting")}
          data-testid="approval-reject"
          onClick={() => resolve("rejected")}
        >
          {t("app.reject")}
        </Button>
        <Button
          variant="secondary"
          disabled={action.inFlight}
          status={pendingDecision === "returned" ? action.status : "idle"}
          pendingLabel={t("app.returning")}
          data-testid="approval-return"
          onClick={() => resolve("returned")}
        >
          {t("app.return")}
        </Button>
      </div>
    </>
  ) : (
    <p className="mt-3 text-sm text-on-surface-variant" data-testid="approval-waiting">
      {approverGroupId != null
        ? t("app.waitingForADecisionFromTheApprover")
        : t("app.waitingForTheApproversDecision")}
    </p>
  );

  const resolve = async (decision: Decision) => {
    if (action.inFlight || status !== "pending") return;
    setError(null);
    setPendingDecision(decision);
    try {
      const trimmed = comment.trim();
      await action.run(async () => {
        await resolveApproval(approvalId, decision, trimmed || undefined);
      });
      setStatus(decision);
      setResolvedComment(trimmed || null);
      onResolved?.(toolCallId, decision);
    } catch (err) {
      if (isApprovalAlreadyResolvedError(err)) {
        // Another member of the approver group got there first. Re-read the
        // approval so the bubble shows their decision instead of stale
        // controls, and do not resume the run -- their decision already did.
        setError(t("app.anotherApproverAlreadyDecidedThisRequest"));
        try {
          const latest = await getApproval(approvalId);
          if (latest.status) setStatus(latest.status);
          setResolvedComment(latest.response ?? null);
          setDecidedBy(latest.decidedBy ?? null);
        } catch {
          // Non-fatal: the message above already explains what happened.
        }
        return;
      }
      console.error("failed to resolve approval", err);
      setError(t("app.failedToRecordYourDecisionPleaseTry"));
    }
  };

  return (
    <div className="glass-panel rounded-2xl p-4">
      <h3 className="text-sm font-semibold tracking-tight text-on-surface">
        {title ?? t("app.approvalRequested")}
      </h3>
      {description && <p className="mt-1 text-sm text-on-surface-variant">{description}</p>}

      {files.length > 0 && (
        <section className="mt-3" aria-label={t("app.documentsToDecideOn")}>
          <h4 className="text-xs font-medium text-on-surface-variant">
            {t("app.documentsToDecideOn")}
          </h4>
          <ul className="mt-2 flex flex-col gap-2">
            {files.map((file) => (
              <li key={file.fileId}>
                <SessionFileCard content={file} pinned />
              </li>
            ))}
          </ul>
        </section>
      )}

      <ApprovedCallList calls={approvedCalls} />

      {status === "pending" ? (
        pendingControls
      ) : (
        <>
          <p
            className={[
              "mt-3 text-sm font-medium",
              DECISION_DISPLAY[status as Decision]?.className ?? "text-on-surface-variant",
            ].join(" ")}
          >
            {t.maybe(DECISION_DISPLAY[status as Decision]?.label ?? status)}
          </p>
          {deciderName && (
            <p className="mt-1 text-sm text-on-surface-variant">
              {t("app.byDecidername", { deciderName })}
            </p>
          )}
          {resolvedComment && (
            <p className="mt-1 text-sm text-on-surface-variant">{resolvedComment}</p>
          )}
        </>
      )}

      {error && <p className="mt-2 text-sm text-error">{error}</p>}
    </div>
  );
}
