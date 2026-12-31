import React, { useRef } from "react";
import { internalsSymbol, useStore, type ReactFlowState } from "reactflow";
import { useSized } from "../../providers/flow/canvasLevel";
import { NodeIconTile, NodeMarkSign } from "./NodeIconTile";
import { NodeNameField } from "./NodeNameField";
import type { NodeSummaryProps } from "./NodeSummary";
import { SUMMARY_ATTR } from "./useHeldWhole";
import styles from "./NodeCaption.module.css";

/** What the name takes over its card with its icon, and the least a line of it
 *  alone takes, in px on screen. */
const WITH_ICON_PX = 29;
const LINE_PX = 10;

/** The strip at the card's top its hidden header leaves empty, and how far the
 *  dot on its top edge stands over it, in the canvas's px (Node.css). */
const STRIP = 42;
const TOP_DOT = 20;

/** The room over a card with nothing above it. */
const OPEN = 100_000;

/** How much of the canvas is free right over the card of node *id*, in its px. */
function roomOver(state: ReactFlowState, id: string): number {
  const own = state.nodeInternals.get(id);
  if (!own?.positionAbsolute) return OPEN;
  const { x: left, y: top } = own.positionAbsolute;
  const right = left + (own.width ?? 0);
  let room = OPEN;
  state.nodeInternals.forEach((other) => {
    const at = other.positionAbsolute;
    if (other.id === id || other.hidden || !at || at.y >= top) return;
    if (at.x >= right || at.x + (other.width ?? 0) <= left) return;
    room = Math.min(room, Math.max(0, top - at.y - (other.height ?? 0)));
  });
  return room;
}

/** How far a dot stands over the card of node *id*. */
function dotOver(state: ReactFlowState, id: string): number {
  const dots = state.nodeInternals.get(id)?.[internalsSymbol]?.handleBounds;
  return [...(dots?.source ?? []), ...(dots?.target ?? [])].some((dot) => dot.position === "top") ? TOP_DOT : 0;
}

/** Where the name of node *id* has room as the canvas stands: over its card, on
 *  a line at its top edge, or nowhere. */
function placeOf(state: ReactFlowState, id: string): "over" | "line" | null {
  const zoom = state.transform[2];
  const room = roomOver(state, id);
  if ((room - dotOver(state, id)) * zoom >= WITH_ICON_PX) return "over";
  return (room + STRIP) * zoom >= LINE_PX ? "line" : null;
}

/**
 * The name of a node that shows a chart, a map or images, while the canvas is
 * zoomed out: its output stays in sight with nothing over it.
 *
 * It takes only room that is free, so it covers no output, its own or
 * another's: over its card, with its icon and its type; or, where another node
 * stands too close above, on a line that reaches from the gap between them into
 * the strip its hidden header leaves empty. It is part of the card, so a press
 * on it selects or drags the node, and what is dropped on it is the node's.
 */
export function NodeCaption({
  nodeId, descriptor, name, typeLine, typeTooltip, mark, renaming, onRename, onRenamed,
}: { nodeId: string } & Pick<
  NodeSummaryProps,
  "descriptor" | "name" | "typeLine" | "typeTooltip" | "mark" | "renaming" | "onRename" | "onRenamed"
>) {
  const box = useRef<HTMLDivElement>(null);
  useSized(box);
  // Each is one word or number: a step of a zoom that changes none renders nothing.
  const free = useStore((state) => placeOf(state, nodeId));
  const room = useStore((state) => roomOver(state, nodeId));
  const dot = useStore((state) => dotOver(state, nodeId));
  const place = free ?? (renaming ? "line" : null);

  return (
    <div
      ref={box}
      className={place ? styles[place] : undefined}
      hidden={place === null}
      {...{ [SUMMARY_ATTR]: "true", "data-curio-caption-of": nodeId }}
      style={{ "--curio-caption-room": `${room}px`, "--curio-caption-dot": `${dot}px` } as React.CSSProperties}
    >
      {place === "over" ? (
        <NodeIconTile descriptor={descriptor} tooltip={typeTooltip} mark={mark} inSummary />
      ) : mark ? (
        <NodeMarkSign mark={mark} alone />
      ) : null}
      <span className={styles.words}>
        {renaming ? (
          <NodeNameField name={name} className={styles.field} onRename={onRename} onClose={onRenamed} />
        ) : (
          <span className={styles.name} data-curio-summary-name="true" data-tooltip={name}>
            {name}
          </span>
        )}
        {typeLine && place === "over" && !renaming ? (
          <span className={styles.type} data-curio-summary-type="true" data-tooltip={typeTooltip}>
            {typeLine}
          </span>
        ) : null}
      </span>
    </div>
  );
}
