import React, { useState } from "react";
import { landsAsAChange, type AgentProposalPart } from "../../../services/agents";
import styles from "./AgentReviewCard.module.css";
import { BackendTrustBlock } from "./reviewCard/BackendTrustBlock";
import { EffectLine } from "./reviewCard/EffectLine";
import { JustificationBlock } from "./reviewCard/JustificationBlock";
import { PackageDraftDetails } from "./reviewCard/PackageDraftDetails";
import { ReviewActions } from "./reviewCard/ReviewActions";
import { SourceBlock } from "./reviewCard/SourceBlock";

// The names tests and callers reach through this module (memo dev/142, F4).
export { nodeKindExecutable } from "./reviewCard/reviewCardText";
export type { PlanNodeReviewState } from "./reviewCard/reviewCardText";

/**
 * The review card of an install (memo dev/41; the blueprint's planned
 * `AgentReviewCard`): a package, a package draft, a dataset, a Discovery
 * download or an agent changes the account, so it waits for the person who
 * asked. The agent proposes; the USER confirms here: Apply and Dismiss are
 * system review controls (the sanctioned exception family to "no agent action
 * buttons", same as the DEC-035 install dialog). The proposed content is model
 * output: it renders as inert plain text (REQ-SEC-002), never markup.
 * Non-pending proposals render inert with their outcome label. An agent's
 * change to the dataflow has no review: it lands, and its card is
 * `AgentChangeCard`; a pending review of one saved before agents changed the
 * dataflow directly says it can no longer be applied and keeps Dismiss alone.
 *
 * Since memo dev/142 (F4) the card COMPOSES one section per concern: source,
 * a draft's justification, package-draft details, the backend trust edge, the
 * effect line and the actions. It keeps only what spans them: the busy /
 * error state of an action. A refused Apply or Dismiss says why, as an alert;
 * in a chat, which keeps that reason for the card (`refusal`), though a read
 * of the chat draws the card anew, until the user acts on it again. Either
 * says it only while the card holds the status it was refused on: applied or
 * dismissed by someone else since, it has nothing to say.
 */
export const AgentReviewCard: React.FC<{
  part: AgentProposalPart;
  /** Tint class carrying the agent's category color for the accent dot. */
  tintClassName?: string;
  /** The card awaits settlement only. */
  onApply?: (proposalId: string) => Promise<unknown>;
  onDismiss?: (proposalId: string) => Promise<void>;
  /** An install on an invited editor's chat: it waits for the dataflow
   * owner's review, which the card says in place of Apply and Dismiss. */
  waitsForOwner?: boolean;
  /** What Apply does, said in place of the install kind's own line: an
   * invited editor's request for a dataset, a package or a model, which no
   * agent made, says what the owner's Apply of it does
   * (`EditorRequestsSection`). */
  effect?: string;
  /** Why the server refused the card's last Apply or Dismiss, as the chat
   * keeps it until the user acts on the card again: said in place of the
   * card's own record of it, which a card drawn anew no longer holds. */
  refusal?: string | null;
}> = ({ part, tintClassName, onApply, onDismiss, waitsForOwner = false, effect, refusal = null }) => {
  const [busy, setBusy] = useState(false);
  // Why the card's own last action was refused, with the status it was
  // refused on: once the card's status moves on, the reason goes.
  const [error, setError] = useState<{ why: string; on: string } | null>(null);
  const own = error && error.on === part.status ? error.why : null;
  const said = busy ? null : refusal ?? own;
  // A review of a change, saved before agents changed the dataflow directly:
  // its Apply is gone, never offered, and only its Dismiss is left.
  const madeBefore = landsAsAChange(part.tool);

  const act = async (fn?: (proposalId: string) => Promise<unknown>) => {
    if (!fn || busy) return;
    const on = part.status;
    setBusy(true);
    setError(null);
    try {
      await fn(part.proposalId);
    } catch (e) {
      setError({ why: e instanceof Error ? e.message : "The review action failed", on });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={styles.card} role="group" aria-label={`Review proposal: ${part.summary}`}>
      <div className={`${styles.header} ${tintClassName ?? ""}`}>
        <span className={styles.accentDot} aria-hidden="true" />
        {/* What waits for the person's review says so first. */}
        <span>{`Review: ${part.summary}`}</span>
      </div>
      {part.source ? <SourceBlock source={part.source} /> : null}
      <JustificationBlock part={part} />
      {part.tool === "package.draft.apply" && part.draft ? <PackageDraftDetails draft={part.draft} /> : null}
      {part.tool === "package.draft.apply" && part.backend ? <BackendTrustBlock backend={part.backend} /> : null}
      <div className={styles.preview} data-curio-code="true">{part.preview}</div>
      <EffectLine part={part} text={effect} />
      <ReviewActions
        part={part}
        busy={busy}
        onApply={onApply && !madeBefore ? () => void act(onApply) : undefined}
        onDismiss={onDismiss ? () => void act(onDismiss) : undefined}
        waitsForOwner={waitsForOwner}
        madeBefore={madeBefore}
      />
      {said ? (
        <div className={styles.error} role="alert">
          {said}
        </div>
      ) : null}
    </div>
  );
};
