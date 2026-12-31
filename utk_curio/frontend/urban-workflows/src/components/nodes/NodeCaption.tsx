import React, { useContext, useRef } from "react";
import { internalsSymbol, useStore, type Node, type ReactFlowState, type Rect } from "reactflow";
import { HEADERS_FROM, useSized } from "../../providers/flow/canvasLevel";
import { ScenarioHeadersContext } from "../scenarios/scenarioHeaders";
import { NodeIconTile, NodeMarkSign } from "./NodeIconTile";
import { NodeNameField } from "./NodeNameField";
import type { NodeSummaryProps } from "./NodeSummary";
import { SUMMARY_ATTR } from "./useHeldWhole";
import styles from "./NodeCaption.module.css";

/** What the name takes over its card with its icon, the least and the most a line
 *  of it alone takes, and the least width it takes beside its icon, in px on screen. */
const WITH_ICON_PX = 29;
const LINE_PX = 10;
const LINE_MOST_PX = 16.5;
const NAMED_PX = 45;

/** The strip at the card's top its hidden header leaves empty, and how far the
 *  dot on its top edge stands over it, in the canvas's px (Node.css). */
const STRIP = 42;
const TOP_DOT = 20;

/** Between a name and what stands to its right, between it and a scenario's
 *  header under it, and the most it can stand over its card, in the canvas's px. */
const BESIDE = 16;
const CLEAR = 4;
const LIFT_MOST = 50;

/** The room where nothing stands. */
const OPEN = 100_000;

interface Place {
  /** Over its card, on a line at its top edge, or nowhere. */
  at: "over" | "line" | null;
  /** Whether there is room for its words, or for its icon alone. */
  named: boolean;
  /** In the canvas's px: how much of it is free right over the card, and from the
   *  card's left edge to the right of the name; how wide the card is; how far from
   *  that edge the right-most node ends; and how far over the card the name stands,
   *  clear of the dot on its top edge and of a scenario's header there. */
  over: number;
  wide: number;
  card: number;
  edge: number;
  lift: number;
}

const samePlace = (a: Place, b: Place) => (Object.keys(a) as (keyof Place)[]).every((key) => a[key] === b[key]);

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
  const eachOther = (seen: (at: { x: number; y: number }, right: number, bottom: number) => void) =>
    state.nodeInternals.forEach(({ id: other, hidden, positionAbsolute: at, width, height }) => {
      if (other !== id && !hidden && at) seen(at, at.x + (width ?? 0), at.y + (height ?? 0));
    });

  let over = OPEN;
  let edge = card;
  eachOther((at, right, bottom) => {
    edge = Math.max(edge, right - left);
    if (at.y < top && at.x < left + card && right > left) over = Math.min(over, Math.max(0, top - bottom));
  });
  const place = (over - lift) * zoom >= WITH_ICON_PX ? "over" : (over + STRIP) * zoom >= LINE_PX ? "line" : null;

  // The band of the canvas it takes, which ends before the next node to its right
  // and the name that can stand over that one, and before the next header.
  const to = place === "over" ? top - lift : top + STRIP;
  const from = to - (place === "over" ? WITH_ICON_PX / zoom : Math.min(LINE_MOST_PX / zoom, over + STRIP));
  let wide = OPEN;
  const endsBefore = (x: number, y: number, bottom: number) => {
    if (x >= left + card && bottom > from && y < to) wide = Math.min(wide, Math.max(card, x - left - BESIDE));
  };
  eachOther((at, _right, bottom) => endsBefore(at.x, at.y - LIFT_MOST - WITH_ICON_PX / zoom, bottom));
  drawn.forEach(({ x, y, height }) => endsBefore(x, y, y + height));
  return { at: place, named: place !== "over" || wide * zoom >= NAMED_PX, over, wide, card, edge, lift };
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
  const { at, named, over, wide, card, edge, lift } = useStore(
    (state) => placeOf(state, nodeId, headersOf(state.nodeInternals)), samePlace,
  );
  const place = at ?? (renaming ? "line" : null);

  return (
    <div
      ref={box}
      className={place ? styles[place] : undefined}
      hidden={place === null}
      {...{ [SUMMARY_ATTR]: "true", "data-curio-caption-of": nodeId }}
      style={{
        "--curio-caption-over": `${over}px`,
        "--curio-caption-wide": `${wide}px`,
        "--curio-caption-card": `${card}px`,
        "--curio-caption-edge": `${edge}px`,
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
