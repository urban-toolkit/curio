import React, { useState } from "react";
import type { AgentNetworkFixes } from "../../../../services/agents";
import styles from "../AgentReviewCard.module.css";
import { editsLine, leftLine } from "./networkText";

/**
 * The fixes one call made in a network of lines, under their card's title:
 * where they are in the node, a row for each with its own Undo, what the
 * agent left as it is, and the Undo of all that are left while there are two
 * or more. A fix that was not undone says why under its row, as the chat
 * keeps it (`refusalOfFix`): its own Undo was refused, or an Undo of all took
 * the others out and left it.
 *
 * A row is known by its fix's number, never by its place: a call's fix that
 * had nothing to do is not among them.
 */
export const NetworkFixes: React.FC<{
  changeId: string;
  network: AgentNetworkFixes;
  /** The change is undone: every fix of it is. */
  undone: boolean;
  /** Undo the change, or one fix of it; omitted, no row offers it. */
  onUndo?: (changeId: string, anyway?: boolean, fix?: number) => Promise<unknown>;
  refusalOfFix?: (n: number) => string | null;
}> = ({ changeId, network, undone, onUndo, refusalOfFix }) => {
  // Whose Undo runs: a fix's, by its number, or that of all.
  const [undoing, setUndoing] = useState<number | "all" | null>(null);
  const left = network.fixes.filter((fix) => fix.status !== "undone").length;
  const kept = leftLine(network.left);

  const undo = async (asked: number | "all") => {
    if (!onUndo || undoing !== null) return;
    setUndoing(asked);
    try {
      await (asked === "all" ? onUndo(changeId) : onUndo(changeId, false, asked));
    } catch {
      // The chat keeps why, and the card says it.
    } finally {
      setUndoing(null);
    }
  };

  return (
    <>
      {undone ? null : <div className={styles.networkLine}>{editsLine(network)}</div>}
      <ul className={styles.networkFixes}>
        {network.fixes.map(({ n, title, status }) => {
          const why = status === "undone" ? null : refusalOfFix?.(n);
          return (
            <li key={n} className={styles.networkFix}>
              <div className={styles.networkFixRow}>
                <span className={styles.networkFixTitle}>{title}</span>
                {status === "undone" ? (
                  <span className={styles.networkFixUndone}>Undone</span>
                ) : onUndo ? (
                  <button
                    type="button"
                    className={styles.networkFixUndo}
                    disabled={undoing !== null}
                    aria-label={`${undoing === n ? "Undoing" : "Undo"}: ${title}`}
                    onClick={() => void undo(n)}
                  >
                    {undoing === n ? "Undoing…" : "Undo"}
                  </button>
                ) : null}
              </div>
              {why ? (
                <div className={`${styles.error} ${styles.networkFixWhy}`} role="alert">
                  {why}
                </div>
              ) : null}
            </li>
          );
        })}
      </ul>
      {kept ? <div className={styles.networkLine}>{kept}</div> : null}
      {undone ? (
        <div className={styles.changeFoot}>
          <div className={styles.outcome}>Undone</div>
        </div>
      ) : onUndo && left > 1 ? (
        <div className={styles.changeFoot}>
          <button type="button" className={styles.dismiss} disabled={undoing !== null} onClick={() => void undo("all")}>
            {undoing === "all" ? "Undoing…" : `Undo all ${left}`}
          </button>
        </div>
      ) : null}
    </>
  );
};
