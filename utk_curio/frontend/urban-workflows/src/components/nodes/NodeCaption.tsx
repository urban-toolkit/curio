import React, { useRef, type RefObject } from "react";
import { EdgeLabelRenderer, internalsSymbol, useStore, type ReactFlowState } from "reactflow";
import { useSized } from "../../providers/flow/canvasLevel";
import { CAPTION_OF_ATTR } from "../../utils/nodeDragRegion";
import { NodeIconTile } from "./NodeIconTile";
import { NodeNameField } from "./NodeNameField";
import type { NodeSummaryProps } from "./NodeSummary";
import { SUMMARY_ATTR } from "./useHeldWhole";
import styles from "./NodeCaption.module.css";

/** How tall the dot on a card's top edge stands over it (Node.css). */
const TOP_DOT = 20;

interface NodeCaptionProps
  extends Pick<
    NodeSummaryProps,
    "descriptor" | "name" | "typeLine" | "typeTooltip" | "mark" | "renaming" | "onRename" | "onRenamed"
  > {
  nodeId: string;
  /** The node's card, which a press on the name drags, and its width. */
  card: RefObject<HTMLElement | null>;
  width: number | undefined;
}

/**
 * The name of a node that shows a chart, a map or images, over its card while
 * the canvas is zoomed out: its output stays in sight with nothing over it.
 *
 * It is drawn in React Flow's layer under the nodes, so it covers no node's
 * output, its own or another's. It is still the node's child in React, by which
 * a click, a double-click and a right-click on it are the node's
 * (`isNodeDragRegion`); a drag listens on the node's own element, so the press
 * that may start one is made there too.
 */
export function NodeCaption(props: NodeCaptionProps) {
  // React Flow's layer can come after the node: what is sized mounts with it.
  return (
    <EdgeLabelRenderer>
      <Caption {...props} />
    </EdgeLabelRenderer>
  );
}

function Caption({
  nodeId, card, width, descriptor, name, typeLine, typeTooltip, mark, renaming, onRename, onRenamed,
}: NodeCaptionProps) {
  const box = useRef<HTMLDivElement>(null);
  useSized(box);
  const node = (state: ReactFlowState) => state.nodeInternals.get(nodeId);
  const x = useStore((state) => node(state)?.positionAbsolute?.x ?? 0);
  const y = useStore((state) => node(state)?.positionAbsolute?.y ?? 0);
  const dotOnTop = useStore((state) => {
    const dots = node(state)?.[internalsSymbol]?.handleBounds;
    return [...(dots?.source ?? []), ...(dots?.target ?? [])].some((dot) => dot.position === "top");
  });

  const inField = (event: React.SyntheticEvent) => (event.target as Element).closest(".nodrag") !== null;
  // A finger's moves come where its touch began, here.
  const touchTheNode = (event: React.TouchEvent) => {
    if (inField(event)) return;
    const { touches, targetTouches, changedTouches } = event.nativeEvent;
    card.current?.dispatchEvent(new TouchEvent(event.type, {
      bubbles: true, cancelable: true, view: window,
      touches: Array.from(touches), targetTouches: Array.from(targetTouches), changedTouches: Array.from(changedTouches),
    }));
  };
  // A dataset or a model over the name is over the node, whose card listens for it.
  const dragOverTheNode = (event: React.DragEvent) => {
    event.stopPropagation();
    const { clientX, clientY, dataTransfer } = event;
    const over = new DragEvent(event.type, { bubbles: true, cancelable: true, clientX, clientY, dataTransfer });
    card.current?.dispatchEvent(over);
    if (over.defaultPrevented) event.preventDefault();
  };
  const pressTheNode = (event: React.MouseEvent) => {
    if (event.button !== 0 || inField(event)) return;
    const { clientX, clientY, screenX, screenY, ctrlKey, metaKey, shiftKey, altKey } = event;
    card.current?.dispatchEvent(new MouseEvent("mousedown", {
      bubbles: true, cancelable: true, view: window,
      clientX, clientY, screenX, screenY, ctrlKey, metaKey, shiftKey, altKey,
    }));
  };

  return (
    <div
      ref={box}
      // Without `nopan` the canvas takes the press.
      className={`nopan ${styles.caption}`}
      {...{ [SUMMARY_ATTR]: "true", [CAPTION_OF_ATTR]: nodeId }}
      style={{ width, transform: `translate(${x}px, ${y - (dotOnTop ? TOP_DOT : 0)}px) translateY(-100%)` }}
      onMouseDown={pressTheNode}
      onTouchStart={touchTheNode}
      onTouchMove={touchTheNode}
      onTouchEnd={touchTheNode}
      onTouchCancel={touchTheNode}
      onDragOver={dragOverTheNode}
      onDragLeave={dragOverTheNode}
      onDrop={dragOverTheNode}
    >
      <div className={styles.line}>
        <NodeIconTile descriptor={descriptor} tooltip={typeTooltip} mark={mark} inSummary />
        <span className={styles.words}>
          {renaming ? (
            <NodeNameField name={name} className={styles.field} onRename={onRename} onClose={onRenamed} />
          ) : (
            <span className={styles.name} data-curio-summary-name="true" data-tooltip={name}>
              {name}
            </span>
          )}
          {typeLine && !renaming ? (
            <span className={styles.type} data-curio-summary-type="true" data-tooltip={typeTooltip}>
              {typeLine}
            </span>
          ) : null}
        </span>
      </div>
    </div>
  );
}
