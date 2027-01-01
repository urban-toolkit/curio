import type { CSSProperties } from "react";
import type { Node, ReactFlowState, Rect } from "reactflow";
import { NODE_CATEGORY_KEY } from "../../constants/nodeCategoryPalette";
import { tryGetNodeDescriptor } from "../../registry/nodeRegistry";

/** What a name takes over its card with its icon, in px on screen. */
export const WITH_ICON_PX = 29;

/** The most a name can stand over its card, and what it leaves free before what
 *  stands to its right, in the canvas's px. */
const LIFT_MOST = 50;
const BESIDE = 16;

/** The room where nothing stands. */
export const OPEN = 100_000;

/** How far the name of a zoomed-out node can go past its card, in the canvas's
 *  px from the card's left edge. */
export interface Beside {
  /** To where the canvas is free. */
  wide: number;
  /** To the card's right edge. */
  card: number;
  /** To where the right-most node ends. */
  edge: number;
}

/** Calls *seen* with every other node that shows, and its right and bottom edges. */
export function eachOther(
  state: ReactFlowState,
  id: string,
  seen: (node: Node, at: { x: number; y: number }, right: number, bottom: number) => void,
): void {
  state.nodeInternals.forEach((node) => {
    const { hidden, positionAbsolute: at, width, height } = node;
    if (node.id !== id && !hidden && at) seen(node, at, at.x + (width ?? 0), at.y + (height ?? 0));
  });
}

/** Whether a name can stand over *node*: it draws a chart, a map or images. */
export function namedOver({ data }: Node): boolean {
  const category = tryGetNodeDescriptor(data?.nodeType)?.category;
  return !!category && NODE_CATEGORY_KEY[category] === "vis";
}

/** The canvas that is free beside the card of node *id*, between the heights
 *  *from* and *to*: up to the next node, or to the room for a name over that one
 *  where *kept* keeps it, and before the next of the scenarios' *headers*. A name
 *  right over another node's card would read as that node's. */
export function roomBeside(
  state: ReactFlowState,
  id: string,
  headers: readonly Rect[],
  from: number,
  to: number,
  kept: (node: Node) => boolean = () => true,
): Beside {
  const own = state.nodeInternals.get(id);
  const left = own?.positionAbsolute?.x ?? 0;
  const card = own?.width ?? 0;
  const nameOver = LIFT_MOST + WITH_ICON_PX / state.transform[2];
  let wide = OPEN;
  let edge = card;
  const endsBefore = (x: number, y: number, bottom: number) => {
    if (x >= left + card && bottom > from && y < to) wide = Math.min(wide, Math.max(card, x - left - BESIDE));
  };
  eachOther(state, id, (node, at, right, bottom) => {
    edge = Math.max(edge, right - left);
    endsBefore(at.x, kept(node) ? at.y - nameOver : at.y, bottom);
  });
  headers.forEach(({ x, y, height }) => endsBefore(x, y, y + height));
  return { wide, card, edge };
}

/** The three as the styles read them (`.beside` in NodeCaption.module.css). */
export const besideStyle = ({ wide, card, edge }: Beside) => ({
  "--curio-caption-wide": `${wide}px`,
  "--curio-caption-card": `${card}px`,
  "--curio-caption-edge": `${edge}px`,
}) as CSSProperties;

/** Whether two of these are one, for a selector of React Flow's store. */
export const sameRoom = <T extends object>(a: T, b: T): boolean =>
  (Object.keys(a) as (keyof T)[]).every((key) => a[key] === b[key]);
