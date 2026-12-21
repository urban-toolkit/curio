import React from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faCheck, faCircleStop, faTriangleExclamation } from "@fortawesome/free-solid-svg-icons";
import { formatDuration, formatTokenCount, type RunStatusDisplay } from "../../../services/agents";
import { useRunTicker } from "./useRunTicker";
import styles from "./AgentRunStatusLine.module.css";

/**
 * Compact execution status for ONE agent reply (memo dev/80; per-message per
 * the dev/80 amendment) — rendered beneath the reply bubble.
 *
 * running: pulsing dot + rotating label + elapsed ("Cooking… · 0:12"), or
 *          what runs now and its own time ("Running Grid for the check… · 0:50")
 * done:    "✓ Finished in 12s · 1.4k tokens" — this reply's own duration and
 *          Actual tokens. With Show run details the chat says them on the
 *          reply's run details line (`doneRunWords`), and this line only for
 *          a finished reply whose record holds neither
 * error:   "Failed after 8s" (the error turn itself keeps the message)
 * stopped: "Stopped by Ana after 8s": someone stopped the turn, and what it
 *          said until then stays
 *
 * The container is a polite live region announcing phase transitions only:
 * the visible spans are aria-hidden (the per-second elapsed and the label
 * rotation must not spam screen readers); a visually-hidden span carries the
 * phase text.
 */
export const AgentRunStatusLine: React.FC<{
  display: RunStatusDisplay;
  /** Category tint class — colors the live dot via currentColor. */
  tintClassName?: string;
  /** Fixed label for the running variant (dev/83, e.g. "Solving") — replaces
   * the rotating PROCESSING_LABELS. Absent → rotation (chat replies). */
  runningLabel?: string;
  /** Suffix appended after the elapsed readout (dev/83, e.g. "3/7 nodes").
   * Rendered inside the aria-hidden ticking span — never announced. */
  runningDetail?: string;
  /** Visually-hidden live-region text for the running variant (dev/83).
   * Defaults to the dev/80 chat wording. */
  srLabel?: string;
}> = ({ display, tintClassName, runningLabel, runningDetail, srLabel }) => {
  const { elapsedLabel, processingLabel } = useRunTicker(
    display.kind === "running" ? display.startedAt : null,
  );

  if (display.kind === "running") {
    return (
      <span className={styles.line} role="status" aria-live="polite">
        <span className={styles.srOnly}>{srLabel ?? "Agent is working"}</span>
        <span className={`${styles.dot} ${tintClassName ?? ""}`} aria-hidden="true" />
        <span className={styles.text} aria-hidden="true">
          {runningLabel ?? display.label ?? processingLabel}… · {elapsedLabel}
          {runningDetail ? ` · ${runningDetail}` : ""}
        </span>
      </span>
    );
  }

  if (display.kind === "stopped") {
    const who = display.by ? `Stopped by ${display.by}` : "Stopped";
    const text = display.durationMs != null ? `${who} after ${formatDuration(display.durationMs)}` : who;
    return (
      <span className={styles.line} role="status" aria-live="polite">
        <span className={styles.srOnly}>Run stopped</span>
        <FontAwesomeIcon icon={faCircleStop} className={styles.icon} aria-hidden="true" />
        <span className={styles.text} aria-hidden="true">
          {text}
        </span>
      </span>
    );
  }

  if (display.kind === "error") {
    const text =
      display.durationMs != null
        ? `Failed after ${formatDuration(display.durationMs)}`
        : "Failed";
    return (
      <span className={`${styles.line} ${styles.error}`} role="status" aria-live="polite">
        <span className={styles.srOnly}>Run failed</span>
        <FontAwesomeIcon icon={faTriangleExclamation} className={styles.icon} aria-hidden="true" />
        <span className={styles.text} aria-hidden="true">
          {text}
        </span>
      </span>
    );
  }

  const tokens = display.usage
    ? (display.usage.inputTokens ?? 0) + (display.usage.outputTokens ?? 0)
    : 0;
  const finished =
    display.durationMs != null ? `Finished in ${formatDuration(display.durationMs)}` : "Finished";
  const text = tokens > 0 ? `${finished} · ${formatTokenCount(tokens)} tokens` : finished;
  // This reply's own in/out breakdown on hover (the cumulative counter by
  // the composer carries the session total), and what answered it.
  const breakdown = [
    display.usage
      ? `${display.usage.inputTokens.toLocaleString()} in / ${display.usage.outputTokens.toLocaleString()} out, as the provider reported`
      : null,
    display.answeredBy ? `answered by ${display.answeredBy}` : null,
  ].filter(Boolean).join("\n") || undefined;
  return (
    <span className={`${styles.line} ${styles.done}`} role="status" aria-live="polite">
      <span className={styles.srOnly}>Run finished</span>
      <FontAwesomeIcon icon={faCheck} className={styles.icon} aria-hidden="true" />
      <span className={styles.text} aria-hidden="true" data-tooltip={breakdown}>
        {text}
      </span>
    </span>
  );
};
