import React, { useEffect, useRef } from "react";
import type { AgentPlanTypedNode } from "../../../../services/agents";
import styles from "../AgentReviewCard.module.css";
import { KEEP_HINT, UNDO_ANYWAY_HINT, planUndoQuestion } from "./planUndoText";

/**
 * The question a plan's card asks in its Undo's place when people typed into
 * the plan's nodes after it landed: who typed into which nodes, and that Undo
 * removes them with what was typed, each node's name in bold. Undo anyway
 * goes ahead; Keep, the default and in focus as the question opens, closes
 * it and changes nothing. While Undo anyway is at work, neither acts.
 */
export const PlanUndoQuestion: React.FC<{
  typed: readonly AgentPlanTypedNode[];
  /** The viewer's account, who reads as "you". */
  viewerAccount: string | null;
  busy: boolean;
  onUndoAnyway: () => void;
  onKeep: () => void;
}> = ({ typed, viewerAccount, busy, onUndoAnyway, onKeep }) => {
  const keep = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    keep.current?.focus();
  }, []);
  return (
    <div className={styles.planUndoAsk} role="group" aria-label="Undo this plan?">
      <div className={styles.planUndoAskText}>
        {planUndoQuestion(typed, viewerAccount).map((part, i) =>
          part.node ? <b key={i}>{part.text}</b> : <React.Fragment key={i}>{part.text}</React.Fragment>,
        )}
      </div>
      <div className={styles.planUndoAskActions}>
        <span className={styles.planNodeSpacer} />
        <button
          type="button"
          className={styles.planUndoAnyway}
          disabled={busy}
          data-tooltip={UNDO_ANYWAY_HINT}
          onClick={onUndoAnyway}
        >
          {busy ? "Undoing…" : "Undo anyway"}
        </button>
        <button
          ref={keep}
          type="button"
          className={styles.planUndoKeep}
          disabled={busy}
          data-tooltip={KEEP_HINT}
          onClick={onKeep}
        >
          Keep
        </button>
      </div>
    </div>
  );
};
