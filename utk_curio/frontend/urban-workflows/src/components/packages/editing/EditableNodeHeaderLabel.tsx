import React, { useCallback, useEffect, useState } from "react";
import styles from "./EditableNodeHeaderLabel.module.css";

/**
 * A node's name over the line that says what it is (`nodeTypeLine`), in its
 * header and on the chip of a minimized one. A press on either selects or drags
 * the node as the rest of the header does: Rename, the header's pencil or the
 * node's menu, turns the name into its field (*editing*).
 */
export function EditableNodeHeaderLabel({
  displayLabel,
  typeLine,
  typeTooltip,
  editing,
  onEditingChange,
  onLabelCommit,
  keywordHighlighted = false,
  lines,
}: {
  displayLabel: string;
  typeLine: string;
  typeTooltip?: string;
  /** The name is its field. */
  editing: boolean;
  /** The field closed: its name was kept, or left as it was. */
  onEditingChange: (editing: boolean) => void;
  onLabelCommit: (label: string) => void;
  keywordHighlighted?: boolean;
  /** Wrap the name to at most this many lines, the last cut with an
   *  ellipsis (a minimized node's chip); one line when not given. */
  lines?: number;
}) {
  const [draft, setDraft] = useState(displayLabel);

  useEffect(() => {
    if (!editing) setDraft(displayLabel);
  }, [displayLabel, editing]);

  const commit = useCallback(() => {
    const next = draft.trim();
    if (next && next !== displayLabel) onLabelCommit(next);
    onEditingChange(false);
  }, [draft, displayLabel, onLabelCommit, onEditingChange]);

  const onKeyDown = useCallback(
    (ev: React.KeyboardEvent<HTMLInputElement>) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        commit();
      } else if (ev.key === "Escape") {
        ev.preventDefault();
        onEditingChange(false);
      }
    },
    [commit, onEditingChange],
  );

  return (
    // The box the name sits in, which stays while the name is swapped for its
    // field and back: useHeaderFit watches it.
    <div
      className={`${styles.labelWrap} ${keywordHighlighted ? styles.labelWrapHighlighted : ""}`}
      data-curio-node-title-box="true"
    >
      {editing ? (
        <input
          className={`nodrag nowheel ${styles.labelInput}`}
          value={draft}
          aria-label="Node title"
          autoFocus
          onFocus={(e) => e.target.select()}
          // A press in the field is no press on the node, which opens a chip.
          onClick={(e) => e.stopPropagation()}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={onKeyDown}
        />
      ) : (
        <>
          <span
            className={`${styles.labelText} ${lines !== undefined ? styles.labelTextWrapped : ""}`}
            style={lines !== undefined ? { WebkitLineClamp: lines } : undefined}
            data-curio-node-title="true"
            data-tooltip={displayLabel}
          >
            {displayLabel}
          </span>
          {typeLine ? (
            <span className={styles.typeLine} data-curio-node-type="true" data-tooltip={typeTooltip}>
              {typeLine}
            </span>
          ) : null}
        </>
      )}
    </div>
  );
}
