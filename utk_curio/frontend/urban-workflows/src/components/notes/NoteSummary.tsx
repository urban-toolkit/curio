import React, { useContext, useRef } from "react";
import { useStore, type ReactFlowState, type Rect } from "reactflow";
import { HEADERS_FROM, useSized } from "../../providers/flow/canvasLevel";
import { noteColors } from "../../utils/noteColors";
import caption from "../nodes/NodeCaption.module.css";
import { NodeNameField } from "../nodes/NodeNameField";
import { besideStyle, namedOver, roomBeside, sameRoom, type Beside } from "../nodes/roomBeside";
import { SUMMARY_ATTR } from "../nodes/useHeldWhole";
import { ScenarioHeadersContext } from "../scenarios/scenarioHeaders";
import { NoteMarkdown } from "./NoteMarkdown";
import styles from "./NoteSummary.module.css";

/** A line of a note, and what its card keeps free over and under its lines, in px
 *  on screen. */
const LINE_PX = 14.3;
const EDGES_PX = 7.7;

/** The most lines its heading takes, and how many its card has room for at least
 *  where its text shows too. */
const HEADING_LINES = 4;
const TEXT_FROM = 3;

/** How many whole lines the card of note *id* has room for as the canvas stands,
 *  and how much of the canvas beside it is free. */
function roomOf(state: ReactFlowState, id: string, headers: readonly Rect[]): Beside & { lines: number } {
  const zoom = state.transform[2];
  const own = state.nodeInternals.get(id);
  const top = own?.positionAbsolute?.y ?? 0;
  const tall = own?.height ?? 0;
  return {
    lines: Math.max(1, Math.floor((tall * zoom - EDGES_PX) / LINE_PX)),
    ...roomBeside(state, id, zoom >= HEADERS_FROM ? headers : [], top, top + tall, namedOver),
  };
}

/**
 * A note while the canvas is zoomed out: its heading and its first lines, each
 * whole, as many as its card has room for, on its color and at one size on
 * screen. A card too small for its text shows its heading alone, which goes on
 * over the free canvas to its right, as a chart's name does (NodeCaption). It is
 * no control: a press on it selects or drags the note.
 */
export function NoteSummary({
  nodeId, data, name, renaming, onRename, onRenamed,
}: {
  nodeId: string;
  data: { title?: unknown; code?: unknown; appearance?: { backgroundColor?: unknown } };
  name: string;
  renaming: boolean;
  onRename: (name: string) => void;
  onRenamed: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  useSized(box);
  const headersOf = useContext(ScenarioHeadersContext);
  const { lines, ...beside } = useStore((state) => roomOf(state, nodeId, headersOf(state.nodeInternals)), sameRoom);
  const small = lines < TEXT_FROM;
  const colors = noteColors(data.appearance?.backgroundColor);
  const text = typeof data.code === "string" ? data.code.trim() : "";
  return (
    <div
      ref={box}
      className={small ? `${styles.summary} ${styles.small} ${caption.beside}` : styles.summary}
      style={{
        backgroundColor: colors.background,
        color: colors.foreground,
        "--curio-note-lines": lines,
        ...(small ? besideStyle(beside) : {}),
      } as React.CSSProperties}
      {...{ [SUMMARY_ATTR]: "true", ...(small ? { "data-curio-caption-of": nodeId } : {}) }}
    >
      <div className={styles.lines}>
        {renaming ? (
          <NodeNameField name={name} className={styles.field} onRename={onRename} onClose={onRenamed} />
        ) : (
          <span
            className={lines === 1 ? styles.line : styles.heading}
            style={{ WebkitLineClamp: Math.min(lines, HEADING_LINES) }}
            data-curio-summary-name="true"
            data-tooltip={name}
          >
            {name}
          </span>
        )}
        {text ? (
          <div className={styles.text}>
            <NoteMarkdown text={text} />
          </div>
        ) : null}
      </div>
    </div>
  );
}
