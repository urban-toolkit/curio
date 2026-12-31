import React, { useRef } from "react";
import type { NodeDescriptor } from "../../registry/types";
import { useFar, useSized } from "../../providers/flow/canvasLevel";
import type { NodeMark, NodeStatusTone } from "../../utils/nodeRunStatus";
import { NodeIconTile } from "./NodeIconTile";
import { NodeNameField } from "./NodeNameField";
import { NodeRunControls, type NodeRunControlsProps } from "./NodeRunControls";
import { SUMMARY_ATTR } from "./useHeldWhole";
import styles from "./NodeSummary.module.css";

/** *children*, only while the canvas is zoomed out (`useFar`), or *always*. */
export function WhenFar({ always = false, children }: { always?: boolean; children: React.ReactNode }) {
  const far = useFar();
  return far || always ? <>{children}</> : null;
}

export interface NodeSummaryProps {
  descriptor: Pick<NodeDescriptor, "category" | "icon"> | undefined;
  name: string;
  /** What the node is (`nodeTypeLine`), and the rest of it on hover. */
  typeLine: string;
  typeTooltip: string;
  /** What it says of its last run, null of a node with nothing to run, and its
   *  icon's mark of it. */
  status: { text: string; tone: NodeStatusTone } | null;
  mark: NodeMark | null;
  /** Play; none for a node with nothing to run. */
  run?: Omit<NodeRunControlsProps, "part">;
  /** Its name is its field. */
  renaming: boolean;
  onRename: (name: string) => void;
  onRenamed: () => void;
}

/**
 * What a node shows while the canvas is zoomed out: its icon, its name over what
 * it is, how its last run went, and one large Play. Its text and its icon keep
 * one size on screen, so the more the canvas is zoomed out the less it has room
 * for (NodeSummary.module.css): Play, the state and the type go first, then the
 * name. It covers its card and is no control but for Play, so a press on it
 * selects or drags the node and a right-click opens the node's menu.
 */
export function NodeSummary({
  descriptor,
  name,
  typeLine,
  typeTooltip,
  status,
  mark,
  run,
  renaming,
  onRename,
  onRenamed,
}: NodeSummaryProps) {
  const box = useRef<HTMLDivElement>(null);
  useSized(box);
  return (
    <div ref={box} className={styles.summary} {...{ [SUMMARY_ATTR]: "true" }}>
      <div className={styles.inner}>
        <div className={styles.head}>
          <NodeIconTile descriptor={descriptor} tooltip={typeTooltip} mark={mark} inSummary />
          <span className={styles.words}>
            {renaming ? (
              <NodeNameField name={name} className={styles.field} onRename={onRename} onClose={onRenamed} />
            ) : (
              <span className={styles.name} data-curio-summary-name="true" data-tooltip={name}>
                {name}
              </span>
            )}
            {typeLine ? (
              <span className={styles.type} data-curio-summary-type="true" data-tooltip={typeTooltip}>
                {typeLine}
              </span>
            ) : null}
          </span>
        </div>
        {status ? (
          <span className={`${styles.fact} curio-node-status-${status.tone}`} data-curio-summary-status="true">
            {status.text}
          </span>
        ) : null}
        {run ? (
          <span className={styles.play}>
            <NodeRunControls {...run} part="play" />
          </span>
        ) : null}
      </div>
    </div>
  );
}
