import React, { useContext, useRef } from "react";
import { internalsSymbol, useStore, type Node, type ReactFlowState, type Rect } from "reactflow";
import { HEADERS_FROM, useSized } from "../../providers/flow/canvasLevel";
import { ScenarioHeadersContext } from "../scenarios/scenarioHeaders";
import { NodeIconTile, NodeMarkSign } from "./NodeIconTile";
import { NodeNameField } from "./NodeNameField";
import type { NodeSummaryProps } from "./NodeSummary";
import { OPEN, WITH_ICON_PX, besideStyle, eachOther, roomBeside, sameRoom, type Beside } from "./roomBeside";
import { SUMMARY_ATTR } from "./useHeldWhole";
import styles from "./NodeCaption.module.css";

/** The least and the most a line of the name alone takes, and the least width it
 *  takes beside its icon, in px on screen. */
const LINE_PX = 10;
const LINE_MOST_PX = 16.5;
const NAMED_PX = 45;

/** The strip at the card's top its hidden header leaves empty, and how far the
 *  dot on its top edge stands over it, in the canvas's px (Node.css). */
const STRIP = 42;
const TOP_DOT = 20;

/** Between a name and a scenario's header under it, in the canvas's px. */
const CLEAR = 4;

interface Place extends Beside {
  /** Over its card, on a line at its top edge, or nowhere. */
  at: "over" | "line" | null;
  /** Whether there is room for its words, or for its icon alone. */
  named: boolean;
  /** In the canvas's px: how much of it is free right over the card, and how far
   *  over the card the name stands, clear of the dot on its top edge and of a
   *  scenario's header there. */
  over: number;
  lift: number;
}

function hasTopDot(node: Node | undefined): boolean {
  const dots = node?.[internalsSymbol]?.handleBounds;
  return [...(dots?.source ?? []), ...(dots?.target ?? [])].some((dot) => dot.position === "top");
}

/** Where the name of node *id* has room as the canvas stands, with the scenarios' *headers* on it. */
function placeOf(state: ReactFlowState, id: string, headers: readonly Rect[]): Place {
  const zoom = state.transform[2];
  const own = state.nodeInternals.get(id);
  const { x: left, y: top } = own?.positionAbsolute ?? { x: 0, y: 0 };
  const card = own?.width ?? 0;
  const drawn = zoom >= HEADERS_FROM ? headers : [];
  let lift = hasTopDot(own) ? TOP_DOT : 0;
  for (const { x, y, width, height } of drawn) {
    const inTheWay = x < left + card && x + width > left && y < top && y + height > top - lift - WITH_ICON_PX / zoom;
    if (inTheWay) lift = Math.max(lift, top - y + CLEAR);
  }

  let over = OPEN;
  eachOther(state, id, (_node, at, right, bottom) => {
    if (at.y < top && at.x < left + card && right > left) over = Math.min(over, Math.max(0, top - bottom));
  });
  const place = (over - lift) * zoom >= WITH_ICON_PX ? "over" : (over + STRIP) * zoom >= LINE_PX ? "line" : null;

  // The band of the canvas it takes.
  const to = place === "over" ? top - lift : top + STRIP;
  const from = to - (place === "over" ? WITH_ICON_PX / zoom : Math.min(LINE_MOST_PX / zoom, over + STRIP));
  const beside = roomBeside(state, id, drawn, from, to);
  return { at: place, named: place !== "over" || beside.wide * zoom >= NAMED_PX, over, lift, ...beside };
}

/**
 * The name of a node that shows a chart, a map or images, while the canvas is
 * zoomed out: its output stays in sight with nothing over it.
 *
 * It takes only room that is free, so it covers no output, its own or
 * another's: over its card, with its icon and its type; or, where another node
 * stands too close above, on a line that reaches from the gap between them into
 * the strip its hidden header leaves empty. Nor does it lie under a scenario's
 * header, which is drawn over the nodes. A name longer than its card is wide
 * goes on over the canvas to its right, up to the next node. It is part of the
 * card, so a press on it selects or drags the node, and what is dropped on it is
 * the node's.
 */
export function NodeCaption({
  nodeId, descriptor, name, typeLine, typeTooltip, mark, renaming, onRename, onRenamed,
}: { nodeId: string } & Pick<
  NodeSummaryProps,
  "descriptor" | "name" | "typeLine" | "typeTooltip" | "mark" | "renaming" | "onRename" | "onRenamed"
>) {
  const box = useRef<HTMLDivElement>(null);
  useSized(box);
  // A step of a zoom that changes none of it renders nothing.
  const headersOf = useContext(ScenarioHeadersContext);
  const { at, named, over, lift, ...beside } = useStore(
    (state) => placeOf(state, nodeId, headersOf(state.nodeInternals)), sameRoom,
  );
  const place = at ?? (renaming ? "line" : null);

  return (
    <div
      ref={box}
      className={place ? `${styles.beside} ${styles[place]}` : undefined}
      hidden={place === null}
      {...{ [SUMMARY_ATTR]: "true", "data-curio-caption-of": nodeId }}
      style={{
        ...besideStyle(beside),
        "--curio-caption-over": `${over}px`,
        "--curio-caption-lift": `${lift}px`,
      } as React.CSSProperties}
    >
      {place === "over" ? (
        <NodeIconTile descriptor={descriptor} tooltip={typeTooltip} mark={mark} inSummary />
      ) : mark ? (
        <NodeMarkSign mark={mark} alone />
      ) : null}
      {named || renaming ? (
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
      ) : null}
    </div>
  );
}
