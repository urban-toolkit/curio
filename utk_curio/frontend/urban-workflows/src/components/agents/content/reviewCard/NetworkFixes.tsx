import React, { useState } from "react";
import type { AgentNetworkFixes, AgentUndoResult } from "../../../../services/agents";
import styles from "../AgentReviewCard.module.css";
import { editsLine, leftLine } from "./networkText";

/** What a person undoes: one fix, by its number, or all that are left. */
type Asked = number | "all";

/**
 * The fixes one call made in a network of lines, under their card's title:
 * where they are in the node, a row for each with its own Undo, what the
 * agent left as it is, and the Undo of all that are left while there are two
 * or more. A fix that was not undone says why under its row: its own Undo was
 * refused, or an Undo of all took the others out and left it. The chat keeps
 * that reason (`refusalOfFix`, and `refusal` for the card's own), so a row
 * says it though a read of the chat draws the card anew; the rows keep their
 * own record too, for a card in no chat. Either goes as the fix is asked for
 * again, and has nothing to say once it is undone.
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
  refusal?: string | null;
  refusalOfFix?: (n: number) => string | null;
}> = ({ changeId, network, undone, onUndo, refusal = null, refusalOfFix }) => {
  const [undoing, setUndoing] = useState<Asked | null>(null);
  const [own, setOwn] = useState<Partial<Record<Asked, string>>>({});
  const left = network.fixes.filter((fix) => fix.status !== "undone").length;
  const kept = leftLine(network.left);

  const undo = async (asked: Asked) => {
    if (!onUndo || undoing !== null) return;
    setUndoing(asked);
    // An Undo of all asks for each of them again.
    setOwn((said) => (asked === "all" ? {} : { ...said, all: undefined, [asked]: undefined }));
    try {
      const answer = await (asked === "all" ? onUndo(changeId) : onUndo(changeId, false, asked));
      const stayed = (answer as Partial<AgentUndoResult> | null | undefined)?.kept ?? [];
      setOwn((said) => ({ ...said, ...Object.fromEntries(stayed.map(({ n, message }) => [n, message])) }));
    } catch (e) {
      setOwn((said) => ({ ...said, [asked]: e instanceof Error ? e.message : "Undo failed; nothing was undone." }));
    } finally {
      setUndoing(null);
    }
  };

  /** Why what was *asked* is still there, but while it is asked for again. */
  const why = (asked: Asked): string | null => {
    if (undoing === asked || undoing === "all") return null;
    return (asked === "all" ? refusal : refusalOfFix?.(asked)) ?? own[asked] ?? null;
  };
  const said = undone ? null : why("all");

  return (
    <>
      {undone ? null : <div className={styles.networkLine}>{editsLine(network)}</div>}
      <ul className={styles.networkFixes}>
        {network.fixes.map(({ n, title, status }) => {
          const reason = status === "undone" ? null : why(n);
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
              {reason ? (
                <div className={`${styles.error} ${styles.networkFixWhy}`} role="alert">
                  {reason}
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
      {said ? (
        <div className={styles.error} role="alert">
          {said}
        </div>
      ) : null}
    </>
  );
};
