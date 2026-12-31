import React, { useRef } from "react";
import { useSized } from "../../providers/flow/canvasLevel";
import { noteColors } from "../../utils/noteColors";
import { NodeNameField } from "../nodes/NodeNameField";
import { SUMMARY_ATTR } from "../nodes/useHeldWhole";
import { NoteMarkdown } from "./NoteMarkdown";
import styles from "./NoteSummary.module.css";

/**
 * A note while the canvas is zoomed out: its heading and as many of its first
 * lines as its card has room for, on its color, at one size on screen. It is no
 * control: a press on it selects or drags the note.
 */
export function NoteSummary({
  data, name, renaming, onRename, onRenamed,
}: {
  data: { title?: unknown; code?: unknown; appearance?: { backgroundColor?: unknown } };
  name: string;
  renaming: boolean;
  onRename: (name: string) => void;
  onRenamed: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  useSized(box);
  const colors = noteColors(data.appearance?.backgroundColor);
  const text = typeof data.code === "string" ? data.code.trim() : "";
  return (
    <div
      ref={box}
      className={styles.summary}
      style={{ backgroundColor: colors.background, color: colors.foreground }}
      {...{ [SUMMARY_ATTR]: "true" }}
    >
      {renaming ? (
        <NodeNameField name={name} className={styles.field} onRename={onRename} onClose={onRenamed} />
      ) : (
        <span className={styles.heading} data-curio-summary-name="true" data-tooltip={name}>
          {name}
        </span>
      )}
      {text ? (
        <div className={styles.text}>
          <NoteMarkdown text={text} />
        </div>
      ) : null}
    </div>
  );
}
