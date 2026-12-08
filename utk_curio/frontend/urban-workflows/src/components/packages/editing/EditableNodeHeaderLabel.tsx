import React, { useCallback, useEffect, useState } from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faGear } from "@fortawesome/free-solid-svg-icons";
import { useHeaderIconDragClick } from "../../../utils/headerIconDragClick";
import styles from "./EditableNodeHeaderLabel.module.css";

/** In a header whose tools step aside, the title takes the room the row has
 *  left, up to its whole: while the tools show, it gives way before any of
 *  them is cut, and while they hide, it shows all it can. */
const TAKES_THE_ROOM_LEFT: React.CSSProperties = { flex: "1 1 0px", maxWidth: "max-content" };

export function EditableNodeHeaderLabel({
  displayLabel,
  editable,
  showConfig,
  executed,
  keywordHighlighted,
  onLabelCommit,
  onConfigure,
  lines,
  toolsAside = false,
}: {
  displayLabel: string;
  editable: boolean;
  showConfig: boolean;
  executed: boolean;
  keywordHighlighted: boolean;
  onLabelCommit: (label: string) => void;
  onConfigure: () => void;
  /** Wrap the title to at most this many lines, the last cut with an
   *  ellipsis (a minimized node's chip, which centers it beside the icon); one
   *  line when not given. */
  lines?: number;
  /** The header's tools step aside (`useHeaderFit`). The gear, one of them,
   *  leaves the row with them while hidden, and the executed mark gives way to
   *  them while they show (Node.css). This box hands its parts to the header's
   *  row, where the title takes the room left and the gear keeps its place. */
  toolsAside?: boolean;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(displayLabel);

  useEffect(() => {
    if (!editing) setDraft(displayLabel);
  }, [displayLabel, editing]);

  const commit = useCallback(() => {
    const next = draft.trim();
    if (next && next !== displayLabel) onLabelCommit(next);
    setEditing(false);
  }, [draft, displayLabel, onLabelCommit]);

  const onKeyDown = useCallback(
    (ev: React.KeyboardEvent<HTMLInputElement>) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        commit();
      } else if (ev.key === "Escape") {
        ev.preventDefault();
        setDraft(displayLabel);
        setEditing(false);
      }
    },
    [commit, displayLabel],
  );

  const startEdit = useCallback(() => {
    setDraft(displayLabel);
    setEditing(true);
  }, [displayLabel]);

  const labelEditClick = useHeaderIconDragClick(startEdit);
  const configClick = useHeaderIconDragClick(onConfigure);

  return (
    // The box the title sits in, which stays while the title is swapped for
    // its field and back: useHeaderFit watches it.
    <div
      className={styles.labelWrap}
      style={toolsAside ? { display: "contents" } : undefined}
      data-curio-node-title-box="true"
    >
      {executed ? (
        <span
          className={`${styles.execMark}${toolsAside ? " curio-node-gives-way" : ""}`}
          data-tooltip="Executed"
        >
          &#10003;
        </span>
      ) : null}
      {editing ? (
        <input
          className={`nodrag nowheel ${styles.labelInput} ${keywordHighlighted ? styles.labelInputHighlighted : ""}`}
          data-curio-pkg-palette-node-action="true"
          value={draft}
          aria-label="Node title"
          autoFocus
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={onKeyDown}
        />
      ) : editable ? (
        <button
          type="button"
          className={`${styles.labelText} ${styles.labelTextEditable} ${
            keywordHighlighted ? styles.labelTextHighlighted : ""
          }`}
          data-curio-pkg-palette-node-action="true"
          style={toolsAside ? TAKES_THE_ROOM_LEFT : undefined}
          data-curio-node-title="true"
          data-tooltip="Click to edit node title"
          aria-label={`Edit node title: ${displayLabel}`}
          {...labelEditClick}
        >
          {displayLabel}
        </button>
      ) : (
        <span
          className={`${styles.labelText} ${lines !== undefined ? styles.labelTextWrapped : ""} ${
            keywordHighlighted ? styles.labelTextHighlighted : ""
          }`}
          style={lines !== undefined ? { WebkitLineClamp: lines } : toolsAside ? TAKES_THE_ROOM_LEFT : undefined}
          data-curio-node-title="true"
          data-tooltip={displayLabel}
        >
          {displayLabel}
        </span>
      )}
      {showConfig ? (
        <button
          type="button"
          // The gear is one of the node's tools (Node.css).
          className={`${styles.configBtn} ${keywordHighlighted ? styles.configBtnHighlighted : ""} curio-node-tools${
            toolsAside ? " curio-node-tools-aside" : ""
          }`}
          data-curio-pkg-palette-node-action="true"
          data-tooltip="Node settings"
          aria-label={`Node settings for ${displayLabel}`}
          {...configClick}
        >
          <FontAwesomeIcon icon={faGear} aria-hidden />
        </button>
      ) : null}
    </div>
  );
}

