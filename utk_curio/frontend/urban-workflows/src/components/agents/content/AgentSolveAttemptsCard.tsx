import React from "react";
import type {
  AgentSolveAttemptRow,
  AgentSolveAttemptsPart,
} from "../../../services/agents";
import solveStopReasons from "../../../contracts/solveStopReasons.json";
import { AgentCodeBlock } from "./AgentCodeBlock";
import styles from "./AgentSolveAttemptsCard.module.css";

/** What each reason a repair loop stops for reads as, by its `stoppedBy`. */
const STOPPED_BY_PHRASES: Readonly<Record<string, string>> = solveStopReasons.phrases;

/** dev/127: the bound that ended the loop, in the words the server's failure
 *  sentences use: both read contracts/solveStopReasons.json. "" for an unknown
 *  reason. */
export function stoppedByPhrase(stoppedBy?: string): string {
  const reason = stoppedBy ?? "";
  return Object.prototype.hasOwnProperty.call(STOPPED_BY_PHRASES, reason)
    ? STOPPED_BY_PHRASES[reason]
    : "";
}

/** One attempt's summary line: "Round 3 · execution-error · 4.1 s"; a round
 *  whose document its grammar validated says so. */
function attemptHeading(row: AgentSolveAttemptRow): string {
  const bits = [`Round ${row.round}`, row.documentValidated ? "validated against its grammar" : row.kind || row.verdict];
  if (typeof row.durationMs === "number" && row.durationMs > 0) {
    bits.push(`${(row.durationMs / 1000).toFixed(1)} s`);
  }
  return bits.join(" · ");
}

/**
 * dev/127: every attempt a repair loop made, in the chat transcript — the
 * owner's requirement, verbatim: *"it is important to clearly display all
 * attempts to fix in the chat transcript"*, with *"the code it attempted to
 * execute alongside the error message"*.
 *
 * One native `<details>` per attempt (keyboard-operable, announced, and
 * summarizable without expanding), the last one open because it is the state
 * the node is in. Every string arrives bounded and plain-text from the runtime
 * and renders as text (`REQ-SEC-002`); the code goes through dev/78's block so
 * it can be copied the same way every other code block can.
 */
export const AgentSolveAttemptsCard: React.FC<{
  part: AgentSolveAttemptsPart;
  tintClassName?: string;
  /** Open the node's own agent chat, where the child's replies live. */
  onOpenChat?: (attachmentId: string) => void;
  /** The name of that agent, as its manifest names it. Without one, the
   * button says "the node's agent". */
  agentName?: string | null;
}> = ({ part, tintClassName, onOpenChat, agentName }) => {
  const attempts = part.attempts ?? [];
  // A corrected chart's or map's loop ends on the round its grammar
  // validated: that is why it stopped, not that the sandbox runs no code.
  const phrase = attempts[attempts.length - 1]?.documentValidated
    ? "the last one validated against its grammar"
    : stoppedByPhrase(part.stoppedBy);
  const label = part.label || part.nodeId;
  const name = (agentName ?? "").trim();

  return (
    <div
      className={styles.card}
      role="group"
      aria-label={`Attempts to fix ${label}`}
    >
      <div className={`${styles.header} ${tintClassName ?? ""}`}>
        <span className={styles.accentDot} aria-hidden="true" />
        <span className={styles.title}>{label}</span>
        <span className={styles.kind}>
          {attempts.length} attempt{attempts.length === 1 ? "" : "s"}
          {phrase ? ` · ${phrase}` : ""}
        </span>
      </div>
      <ul className={styles.rows}>
        {attempts.map((row, index) => (
          <li key={`${row.round}-${index}`}>
            <details open={index === attempts.length - 1}>
              <summary className={styles.summary}>
                <span className={styles.round}>{attemptHeading(row)}</span>
                {row.error ? (
                  <span className={styles.errorHead}>{row.error.split("\n")[0]}</span>
                ) : null}
              </summary>
              {row.error ? (
                <p className={styles.error}>
                  {row.error}
                  {row.errorTruncated ? " …" : ""}
                </p>
              ) : null}
              {row.code ? (
                <>
                  <div className={styles.codeLabel}>
                    {row.codeIsProse
                      ? "What the builder said instead of writing code"
                      : row.documentValidated
                        ? "The document this round validated"
                        : row.verdict === "not-executable"
                          ? "What this attempt wrote, not run"
                          : "The code this attempt ran"}
                    {row.codeTruncated ? " (truncated)" : ""}
                  </div>
                  {row.codeIsProse ? (
                    <p className={styles.prose}>{row.code}</p>
                  ) : (
                    <AgentCodeBlock>
                      <code>{row.code}</code>
                    </AgentCodeBlock>
                  )}
                </>
              ) : null}
            </details>
          </li>
        ))}
      </ul>
      {part.elided ? (
        <div className={styles.note}>
          {part.elided} earlier attempt{part.elided === 1 ? "" : "s"} not shown.
        </div>
      ) : null}
      {part.attachmentId && onOpenChat ? (
        <div className={styles.actions}>
          <button
            type="button"
            className={styles.open}
            aria-label={`Open the ${name || "node's agent"} for ${label}`}
            data-tooltip="Opens this node's own agent, where the generated replies live and where you can ask for a different approach."
            onClick={() => onOpenChat(part.attachmentId as string)}
          >
            {name ? `Open ${name}` : "Open the node's agent"}
          </button>
        </div>
      ) : null}
    </div>
  );
};
