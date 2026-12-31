import React, { useId, useMemo, useRef, useState } from "react";
import { internalsSymbol, useStore, type ReactFlowState, type Rect } from "reactflow";

import { colorForCategory } from "../../constants/nodeCategoryPalette";
import type { SharedKind } from "../../utils/scenarios/scenarioModel";
// A box's measures, which Duplicate scenario puts a collapsed copy's box by.
import { CARD_GAP, CARD_HEIGHT, SCENARIO_BOX_HEADER, cardsHeight } from "../../utils/scenarios/duplicateScenario";
import type { DrawnCursor, ViewTransform } from "../../providers/collab/cursors";
import { HEADERS_FROM, useFar } from "../../providers/flow/canvasLevel";
import type {
  MembershipDots,
  ScenarioBox,
  ScenarioCanvasView,
  ScenarioFrame,
  SharedGroup,
  StandInEnd,
} from "../../utils/scenarios/scenarioCanvasView";
import styles from "./ScenarioLayers.module.css";

/** A collapsed box, a scenario's or a shared group's: its width, and its cards. */
export const BOX_WIDTH = 260;
/** A shared group's box has its title over it, as its frame does, and how to open it in it. */
const GROUP_BOX_HEADER = 34;
/** Half a card's port, which sits on the box's edge. */
const PORT_RADIUS = 6;
/** Room a frame leaves around its scenario's nodes. */
const FRAME_PAD = 18;
/** How far below a shared node its scenario circles sit. */
const DOTS_GAP = 6;
/** How far above its frame a frame's header sits, how tall it is, and about how
 *  wide: its Collapse and its paddings, and each letter of its name. */
const FRAME_HEADER_OFFSET = 28;
const FRAME_HEADER_HEIGHT = 20;
const FRAME_HEADER_REST = 90;
const FRAME_HEADER_LETTER = 7;
/** Height of a shared node's row of circles, which the set's outline goes around. */
const DOTS_HEIGHT = 34;
/** How far in from its outline's left corner a set's title starts. */
const SET_TITLE_INSET = 16;
/** A set's title's height, its line height in the CSS; it sits centered on the outline's top edge. */
const SET_TITLE_HEIGHT = 24;
/** Room a scenario set's outline leaves around what it holds. */
const SET_PAD = 32;
/** Room above a scenario's top node that its frame and header take. */
export const FRAME_HEADER_ROOM = FRAME_PAD + FRAME_HEADER_OFFSET;

export interface BoxLayout {
  width: number;
  height: number;
  /** Each node's card, as its offset from the box's top. */
  rows: Map<string, number>;
}

/**
 * Where a box's cards go, one per node under its header. A stand-in edge ends
 * at its card's port, so the box and the edges read this one layout.
 */
function cardsLayout(rows: readonly string[], header: number): BoxLayout {
  const layout: BoxLayout = { width: BOX_WIDTH, height: cardsHeight(rows.length, header), rows: new Map() };
  rows.forEach((id, k) => layout.rows.set(id, header + k * (CARD_HEIGHT + CARD_GAP)));
  return layout;
}

/** A collapsed scenario's box: its own nodes. */
export function boxLayout(box: ScenarioBox): BoxLayout {
  return cardsLayout(box.rows, SCENARIO_BOX_HEADER);
}

/** A collapsed shared group's box: its nodes. */
export function groupBoxLayout(group: SharedGroup): BoxLayout {
  return cardsLayout(group.nodes, GROUP_BOX_HEADER);
}

const SHARED_TITLE: Record<SharedKind, string> = { context: "Shared context", outcomes: "Shared outcomes" };

type Geometry = { x: number; y: number; width: number; height: number; internal: any };

const transformOf = (s: ReactFlowState) => s.transform;
const internalsOf = (s: ReactFlowState) => s.nodeInternals;

function geometryOf(internals: ReactFlowState["nodeInternals"], id: string): Geometry | null {
  const internal: any = internals.get(id);
  if (!internal) return null;
  const at = internal.positionAbsolute ?? internal.position;
  return { x: at.x, y: at.y, width: internal.width ?? 0, height: internal.height ?? 0, internal };
}

/** Where a stand-in edge meets a node's handle, or the middle of the side a handle of that kind sits on. */
function handlePoint(geo: Geometry, kind: "source" | "target", handle?: string | null) {
  const bounds = geo.internal?.[internalsSymbol]?.handleBounds?.[kind] as
    | Array<{ id?: string | null; x: number; y: number; width: number; height: number }>
    | undefined;
  const found = bounds?.find((b) => (b.id ?? null) === (handle ?? null)) ?? bounds?.[0];
  // An edge into a node ends at its handle's outer edge, so its arrow shows
  // in front of the handle's circle; one out of a node starts at its middle.
  if (found) {
    const x = geo.x + found.x + (kind === "target" ? 0 : found.width / 2);
    return { x, y: geo.y + found.y + found.height / 2 };
  }
  return { x: kind === "source" ? geo.x + geo.width : geo.x, y: geo.y + geo.height / 2 };
}

type Internals = ReactFlowState["nodeInternals"];
type PlacedBox = { box: ScenarioBox; x: number; y: number; layout: BoxLayout };
type PlacedGroupBox = { group: SharedGroup; x: number; y: number; layout: BoxLayout };

/** Where each collapsed box sits, a scenario's or a shared group's, with its cards. */
function placedBoxes(view: ScenarioCanvasView<any, any>): { boxes: PlacedBox[]; groupBoxes: PlacedGroupBox[] } {
  return {
    boxes: view.boxes.map((box) => ({ box, x: box.x, y: box.y, layout: boxLayout(box) })),
    groupBoxes: (view.groups ?? [])
      .filter((g) => g.collapsed)
      .map((group) => ({ group, x: group.x, y: group.y, layout: groupBoxLayout(group) })),
  };
}

/**
 * Where the layers draw each scenario's frame, each expanded shared group's
 * frame and each set's outline, in canvas units, around the nodes as React
 * Flow measured them and the boxes where they sit: one geometry for the
 * drawing and for a fit of the whole canvas.
 */
function layersGeometry(
  view: ScenarioCanvasView<any, any>,
  internals: Internals,
  boxes: readonly PlacedBox[],
  groupBoxes: readonly PlacedGroupBox[],
) {
  const frames = view.frames
    .map(({ scenario, members }) => {
      const geos = members.map((id) => geometryOf(internals, id)).filter((g): g is Geometry => !!g && g.width > 0);
      if (geos.length === 0) return null;
      const left = Math.min(...geos.map((g) => g.x)) - FRAME_PAD;
      const top = Math.min(...geos.map((g) => g.y)) - FRAME_PAD;
      const right = Math.max(...geos.map((g) => g.x + g.width)) + FRAME_PAD;
      const bottom = Math.max(...geos.map((g) => g.y + g.height)) + FRAME_PAD;
      return { scenario, left, top, width: right - left, height: bottom - top };
    })
    .filter((f): f is NonNullable<typeof f> => !!f);

  // An expanded shared group's frame: around its nodes and their circles.
  const dotted = new Set((view.dots ?? []).map((row) => row.node));
  const groupFrames = (view.groups ?? [])
    .filter((g) => !g.collapsed)
    .map((group) => {
      const rects = group.nodes
        .map((id) => geometryOf(internals, id))
        .filter((g): g is Geometry => !!g && g.width > 0)
        .map((g) => ({ ...g, below: dotted.has(g.internal.id) ? DOTS_GAP + DOTS_HEIGHT : 0 }));
      if (rects.length === 0) return null;
      const left = Math.min(...rects.map((r) => r.x)) - FRAME_PAD;
      const top = Math.min(...rects.map((r) => r.y)) - FRAME_PAD;
      const right = Math.max(...rects.map((r) => r.x + r.width)) + FRAME_PAD;
      const bottom = Math.max(...rects.map((r) => r.y + r.height + r.below)) + FRAME_PAD;
      return { group, left, top, width: right - left, height: bottom - top };
    })
    .filter((f): f is NonNullable<typeof f> => !!f);

  // Each scenario set's outline: around its frames and boxes, with their
  // headers, and its shared groups.
  const setOutlines = (view.sets ?? [])
    .map((outline) => {
      const rects: { left: number; top: number; right: number; bottom: number }[] = [];
      for (const f of frames) {
        if (!outline.frames.includes(f.scenario.id)) continue;
        rects.push({ left: f.left, top: f.top - FRAME_HEADER_OFFSET, right: f.left + f.width, bottom: f.top + f.height });
      }
      for (const b of boxes) {
        if (!outline.boxes.includes(b.box.scenario.id)) continue;
        rects.push({ left: b.x, top: b.y, right: b.x + b.layout.width, bottom: b.y + b.layout.height });
      }
      for (const f of groupFrames) {
        if (!outline.groups.includes(f.group.key)) continue;
        rects.push({ left: f.left, top: f.top - FRAME_HEADER_OFFSET, right: f.left + f.width, bottom: f.top + f.height });
      }
      for (const b of groupBoxes) {
        if (!outline.groups.includes(b.group.key)) continue;
        rects.push({
          left: b.x,
          top: b.y - FRAME_HEADER_OFFSET,
          right: b.x + b.layout.width,
          bottom: b.y + b.layout.height,
        });
      }
      if (rects.length === 0) return null;
      const left = Math.min(...rects.map((r) => r.left)) - SET_PAD;
      const top = Math.min(...rects.map((r) => r.top)) - SET_PAD;
      const right = Math.max(...rects.map((r) => r.right)) + SET_PAD;
      const bottom = Math.max(...rects.map((r) => r.bottom)) + SET_PAD;
      return { set: outline.set, left, top, width: right - left, height: bottom - top };
    })
    .filter((o): o is NonNullable<typeof o> => !!o);

  return { frames, groupFrames, setOutlines };
}

/**
 * What the layers draw beside React Flow's nodes, in canvas units: each set's
 * outline with its title over its top edge, each frame and each shared box
 * with the header over it, and each scenario's box. No fit of nodes frames
 * them, so a fit of the whole canvas adds them (`setDrawnBeside`).
 */
export function scenarioLayersExtent(view: ScenarioCanvasView<any, any>, internals: Internals): Rect[] {
  const { boxes, groupBoxes } = placedBoxes(view);
  const { frames, groupFrames, setOutlines } = layersGeometry(view, internals, boxes, groupBoxes);
  const headed = (f: { left: number; top: number; width: number; height: number }) => ({
    x: f.left,
    y: f.top - FRAME_HEADER_OFFSET,
    width: f.width,
    height: f.height + FRAME_HEADER_OFFSET,
  });
  return [
    ...setOutlines.map((o) => ({
      x: o.left,
      y: o.top - SET_TITLE_HEIGHT / 2,
      width: o.width,
      height: o.height + SET_TITLE_HEIGHT / 2,
    })),
    ...frames.map(headed),
    ...groupFrames.map(headed),
    ...boxes.map((b) => ({ x: b.x, y: b.y, width: b.layout.width, height: b.layout.height })),
    ...groupBoxes.map((b) => ({
      x: b.x,
      y: b.y - FRAME_HEADER_OFFSET,
      width: b.layout.width,
      height: b.layout.height + FRAME_HEADER_OFFSET,
    })),
  ];
}

/** Where the layers draw each frame's header and each shared box's, over the
 *  nodes, in canvas units (scenarioHeaders.ts). */
export function scenarioHeaders(view: ScenarioCanvasView<any, any>, internals: Internals): Rect[] {
  const { boxes, groupBoxes } = placedBoxes(view);
  const { frames, groupFrames } = layersGeometry(view, internals, boxes, groupBoxes);
  const header = (name: string, left: number, top: number): Rect => ({
    x: left,
    y: top - FRAME_HEADER_OFFSET,
    width: FRAME_HEADER_REST + FRAME_HEADER_LETTER * name.length,
    height: FRAME_HEADER_HEIGHT,
  });
  return [
    ...frames.map((f) => header(f.scenario.name, f.left, f.top)),
    ...groupFrames.map((f) => header(SHARED_TITLE[f.group.kind], f.left, f.top)),
    ...groupBoxes.map((b) => header(SHARED_TITLE[b.group.kind], b.x, b.y)),
  ];
}

function curve(a: { x: number; y: number }, b: { x: number; y: number }) {
  const bend = Math.max(40, Math.abs(b.x - a.x) / 2);
  return `M ${a.x} ${a.y} C ${a.x + bend} ${a.y}, ${b.x - bend} ${b.y}, ${b.x} ${b.y}`;
}

export interface ScenarioLayersProps {
  view: ScenarioCanvasView<any, any>;
  labelOf: (id: string) => string;
  /** The kind of node *id* is, as its header names it: Python, Autark… */
  typeOf?: (id: string) => string;
  /** Its template's category, whose color its card's left edge wears, as
   *  the node's own card does. */
  categoryOf?: (id: string) => string | null | undefined;
  statusOf: (id: string) => { text: string; tone: "done" | "error" | "stale" | "none" };
  /** Absent on a read-only canvas and the dashboard: a box then does not expand. */
  onExpand?: (id: string) => void;
  /** Absent on a read-only canvas and the dashboard: a frame's header then has no Collapse. */
  onCollapse?: (id: string) => void;
  onMoveBox: (id: string, at: { x: number; y: number }) => void;
  /** False in a read-only view: boxes stay where they are. */
  editable: boolean;
  /** The name of the scenario set *id*, over its outline. */
  setNameOf?: (id: string | undefined) => string | undefined;
  /** Absent on a read-only canvas and the dashboard: a shared group then
   *  neither collapses nor expands. */
  onSharedCollapse?: (set: string, kind: SharedKind, collapsed: boolean) => void;
  onSharedMove?: (set: string, kind: SharedKind, at: { x: number; y: number }) => void;
}

/**
 * Draws what `scenarioCanvasView` adds to the canvas (#662) beside React Flow,
 * in its coordinates: frames and stand-in edges behind the nodes, boxes and the
 * frames' headers in front. None of it is in React Flow's store.
 */
export function ScenarioLayers({
  view,
  labelOf,
  typeOf,
  categoryOf,
  statusOf,
  onExpand,
  onCollapse,
  onMoveBox,
  editable,
  setNameOf,
  onSharedCollapse,
  onSharedMove,
}: ScenarioLayersProps) {
  const [tx, ty, zoom] = useStore(transformOf);
  const internals = useStore(internalsOf);
  const [drag, setDrag] = useState<{ id: string; dx: number; dy: number } | null>(null);
  const dragStart = useRef<{ id: string; clientX: number; clientY: number; moved: boolean } | null>(null);
  // A stand-in edge points the way the edge it stands in for runs, as React
  // Flow's closed arrow does on every edge.
  const arrowId = `scenario-arrow-${useId().replace(/:/g, "")}`;

  const boxes = useMemo(
    () =>
      view.boxes.map((box) => {
        const moved = drag && drag.id === box.scenario.id;
        return { box, x: box.x + (moved ? drag.dx : 0), y: box.y + (moved ? drag.dy : 0), layout: boxLayout(box) };
      }),
    [view.boxes, drag],
  );
  const groups = view.groups ?? [];
  const groupBoxes = useMemo(
    () =>
      (view.groups ?? [])
        .filter((g) => g.collapsed)
        .map((group) => {
          const moved = drag && drag.id === group.key;
          return {
            group,
            x: group.x + (moved ? drag.dx : 0),
            y: group.y + (moved ? drag.dy : 0),
            layout: groupBoxLayout(group),
          };
        }),
    [view.groups, drag],
  );
  const dotsOf = new Map<string, MembershipDots>((view.dots ?? []).map((row) => [row.node, row]));
  // The ports a stand-in edge ends at: only those cards show one.
  const ports = new Set(
    view.standIns.flatMap((edge) =>
      [edge.source, edge.target].map((end) => ("box" in end ? `${end.box}|${end.port}|${end.of}` : "")),
    ),
  );
  const hiddenInGroup = new Set(groupBoxes.flatMap((b) => b.group.nodes));

  const { frames, groupFrames, setOutlines } = layersGeometry(view, internals, boxes, groupBoxes);

  const endPoint = (end: StandInEnd, kind: "source" | "target") => {
    if ("node" in end) {
      const geo = geometryOf(internals, end.node);
      return geo && geo.width > 0 ? handlePoint(geo, kind, end.handle) : null;
    }
    const placed =
      boxes.find((b) => b.box.scenario.id === end.box) ?? groupBoxes.find((b) => b.group.key === end.box);
    if (!placed) return null;
    const row = placed.layout.rows.get(end.of);
    if (row === undefined) return null;
    // An edge into a box ends at its port's outer edge, so its arrow shows.
    return {
      x: placed.x + (end.port === "out" ? placed.layout.width : -PORT_RADIUS),
      y: placed.y + row + CARD_HEIGHT / 2,
    };
  };

  // Under each shared node, its set's circles, centered on its bottom edge.
  const dotRows = (view.dots ?? [])
    .filter((row) => !hiddenInGroup.has(row.node))
    .map((row) => {
      const geo = geometryOf(internals, row.node);
      if (!geo || geo.width <= 0) return null;
      return { row, left: geo.x + geo.width / 2, top: geo.y + geo.height + DOTS_GAP };
    })
    .filter((d): d is NonNullable<typeof d> => !!d);

  const paths = view.standIns
    .map((edge) => {
      const a = endPoint(edge.source, "source");
      const b = endPoint(edge.target, "target");
      return a && b ? { id: edge.id, d: curve(a, b) } : null;
    })
    .filter((p): p is { id: string; d: string } => !!p);

  const plane = { transform: `translate(${tx}px, ${ty}px) scale(${zoom})` };
  // Too small to read, a header is left out, and a name over a chart can stand there.
  const headed = !useFar() || zoom >= HEADERS_FROM;
  const headerAt = (left: number, top: number): React.CSSProperties => ({
    left,
    top: top - FRAME_HEADER_OFFSET,
    ...(headed ? {} : { visibility: "hidden" }),
  });

  const startDrag = (id: string) => (event: React.PointerEvent) => {
    if (!editable || event.button !== 0) return;
    event.currentTarget.setPointerCapture?.(event.pointerId);
    dragStart.current = { id, clientX: event.clientX, clientY: event.clientY, moved: false };
  };
  const moveDrag = (event: React.PointerEvent) => {
    const start = dragStart.current;
    if (!start) return;
    const dx = (event.clientX - start.clientX) / zoom;
    const dy = (event.clientY - start.clientY) / zoom;
    if (!start.moved && Math.hypot(dx, dy) < 3) return;
    start.moved = true;
    setDrag({ id: start.id, dx, dy });
  };
  // Where the pointer is let go, not where the last drawn move put the box.
  const endDrag =
    (id: string, at: { x: number; y: number }, onMove: (at: { x: number; y: number }) => void) =>
    (event: React.PointerEvent) => {
      const start = dragStart.current;
      dragStart.current = null;
      if (start?.moved && start.id === id) {
        onMove({ x: at.x + (event.clientX - start.clientX) / zoom, y: at.y + (event.clientY - start.clientY) / zoom });
      }
      setDrag(null);
    };

  /** A node's card in a collapsed box: its kind, its title, and what it shows
   *  on the right, its left edge in its category's color as the node's own
   *  card's is. */
  const card = (
    boxKey: string,
    id: string,
    top: number,
    side: React.ReactNode,
    portColor: string,
    rowAttr: Record<string, string>,
  ) => {
    const title = labelOf(id);
    const kind = typeOf?.(id);
    const portTop = top + CARD_HEIGHT / 2 - 5;
    return (
      <React.Fragment key={id}>
        <div
          className={styles.card}
          style={{ top, height: CARD_HEIGHT, borderLeftColor: colorForCategory(categoryOf?.(id)) }}
          {...rowAttr}
        >
          <div className={styles.cardTop}>
            {kind ? <span className={styles.cardKind}>{kind}</span> : <span />}
            {side}
          </div>
          <div className={styles.cardTitle}>{title}</div>
        </div>
        {ports.has(`${boxKey}|in|${id}`) && (
          <span className={styles.portIn} style={{ top: portTop, borderColor: portColor }} />
        )}
        {ports.has(`${boxKey}|out|${id}`) && (
          <span className={styles.portOut} style={{ top: portTop, borderColor: portColor }} />
        )}
      </React.Fragment>
    );
  };

  /** A node's latest output, as a word: Done, Stale, Error, Not run. */
  const statusPill = (id: string) => {
    const status = statusOf(id);
    return status.text ? (
      <span className={styles.status} data-tone={status.tone}>
        {status.text}
      </span>
    ) : null;
  };

  const circles = (id: string) => {
    const row = dotsOf.get(id);
    if (!row) return null;
    return (
      <span className={styles.cardDots} data-scenario-dots={id}>
        {row.dots.map((d) => (
          <span
            key={d.scenario}
            className={styles.cardDot}
            data-member={d.member ? "true" : "false"}
            data-scenario={d.scenario}
            style={d.member ? { background: d.color, borderColor: d.color } : { borderColor: d.color }}
          />
        ))}
      </span>
    );
  };

  if (
    view.boxes.length === 0 &&
    view.frames.length === 0 &&
    dotRows.length === 0 &&
    setOutlines.length === 0 &&
    groups.length === 0
  ) {
    return null;
  }

  return (
    <>
      <div className={styles.behind} aria-hidden="true">
        <div className={styles.plane} style={plane}>
          {setOutlines.map((o) => (
            <div
              key={o.set}
              className={styles.setOutline}
              data-scenario-set-outline={o.set}
              style={{ left: o.left, top: o.top, width: o.width, height: o.height }}
            />
          ))}
          {frames.map((f) => (
            <div
              key={f.scenario.id}
              className={styles.frame}
              data-scenario-frame={f.scenario.id}
              style={{
                left: f.left,
                top: f.top,
                width: f.width,
                height: f.height,
                borderColor: f.scenario.color,
                background: `${f.scenario.color}12`,
              }}
            />
          ))}
          {groupFrames.map((f) => (
            <div
              key={f.group.key}
              className={styles.groupFrame}
              data-shared-group={f.group.key}
              style={{ left: f.left, top: f.top, width: f.width, height: f.height }}
            />
          ))}
          <svg className={styles.edges}>
            <defs>
              <marker
                id={arrowId}
                viewBox="-10 -10 20 20"
                markerWidth="12.5"
                markerHeight="12.5"
                refX="0"
                refY="0"
                orient="auto-start-reverse"
                markerUnits="strokeWidth"
              >
                <polyline className={styles.standInArrow} points="-9,-5 0,0 -9,5 -9,-5" />
              </marker>
            </defs>
            {paths.map((p) => (
              <path
                key={p.id}
                d={p.d}
                className={styles.standIn}
                markerEnd={`url(#${arrowId})`}
                data-scenario-stand-in="true"
              />
            ))}
          </svg>
        </div>
      </div>
      <div className={styles.front}>
        <div className={styles.plane} style={plane}>
          {setOutlines.map((o) => (
            <div
              key={`title-${o.set}`}
              className={styles.setTitle}
              data-scenario-set-title={o.set}
              style={{ left: o.left + SET_TITLE_INSET, top: o.top }}
            >
              Scenario set: {setNameOf?.(o.set) ?? o.set}
            </div>
          ))}
          {dotRows.map(({ row, left, top }) => {
            const uses = row.dots.filter((d) => d.member).map((d) => d.name);
            return (
              <div
                key={`dots-${row.node}`}
                className={styles.dots}
                data-scenario-dots={row.node}
                data-tooltip={`Used by ${uses.join(", ")}`}
                style={{ left, top }}
              >
                {row.dots.map((d) => (
                  <span
                    key={d.scenario}
                    className={styles.dot}
                    data-member={d.member ? "true" : "false"}
                    data-scenario={d.scenario}
                    style={d.member ? { background: d.color, borderColor: d.color } : { borderColor: d.color }}
                  />
                ))}
              </div>
            );
          })}
          {frames.map((f) => (
            <div
              key={f.scenario.id}
              className={styles.frameHeader}
              data-scenario-header={f.scenario.id}
              style={headerAt(f.left, f.top)}
            >
              <span className={styles.chip} style={{ background: f.scenario.color }}>
                {f.scenario.name}
              </span>
              {onCollapse && (
                <button
                  type="button"
                  className={styles.headerButton}
                  data-testid={`scenario-collapse-${f.scenario.id}`}
                  onClick={() => onCollapse(f.scenario.id)}
                >
                  Collapse
                </button>
              )}
            </div>
          ))}
          {groupFrames.map((f) => (
            <div
              key={`head-${f.group.key}`}
              className={styles.frameHeader}
              data-shared-header={f.group.key}
              style={headerAt(f.left, f.top)}
            >
              <span className={styles.groupChip}>{SHARED_TITLE[f.group.kind]}</span>
              {onSharedCollapse && (
                <button
                  type="button"
                  className={styles.headerButton}
                  data-testid={`shared-collapse-${f.group.set}-${f.group.kind}`}
                  onClick={() => onSharedCollapse(f.group.set, f.group.kind, true)}
                >
                  Collapse
                </button>
              )}
            </div>
          ))}
          {groupBoxes.map(({ group, x, y, layout }) => (
            <React.Fragment key={group.key}>
              <div
                className={styles.frameHeader}
                data-shared-header={group.key}
                style={headerAt(x, y)}
              >
                <span className={styles.groupChip}>{SHARED_TITLE[group.kind]}</span>
              </div>
              <div
                className={styles.groupBox}
                data-shared-box={group.key}
                data-testid={`shared-box-${group.set}-${group.kind}`}
                style={{ left: x, top: y, width: layout.width, height: layout.height }}
                onDoubleClick={onSharedCollapse ? () => onSharedCollapse(group.set, group.kind, false) : undefined}
                onPointerDown={startDrag(group.key)}
                onPointerMove={moveDrag}
                onPointerUp={endDrag(group.key, group, (at) => onSharedMove?.(group.set, group.kind, at))}
              >
                {onSharedCollapse ? <div className={styles.groupHint}>Double-click to expand</div> : null}
                {[...layout.rows].map(([id, top]) =>
                  card(
                    group.key,
                    id,
                    top,
                    <span className={styles.cardSide}>
                      {statusPill(id)}
                      {circles(id)}
                    </span>,
                    "var(--curio-text-secondary)",
                    { "data-shared-row": id },
                  ),
                )}
              </div>
            </React.Fragment>
          ))}
          {boxes.map(({ box, x, y, layout }) => (
            <div
              key={box.scenario.id}
              className={styles.box}
              data-scenario-box={box.scenario.id}
              data-testid={`scenario-box-${box.scenario.id}`}
              style={{
                left: x,
                top: y,
                width: layout.width,
                height: layout.height,
                borderColor: box.scenario.color,
                background: `linear-gradient(${box.scenario.color}1f, ${box.scenario.color}1f), var(--curio-card-bg)`,
              }}
              onDoubleClick={onExpand ? () => onExpand(box.scenario.id) : undefined}
              onPointerDown={startDrag(box.scenario.id)}
              onPointerMove={moveDrag}
              onPointerUp={endDrag(box.scenario.id, box, (at) => onMoveBox(box.scenario.id, at))}
            >
              <div className={styles.boxHeader}>
                <span className={styles.boxDot} style={{ background: box.scenario.color }} />
                <span className={styles.boxName}>{box.scenario.name}</span>
              </div>
              {onExpand ? <div className={styles.boxHint}>Double-click to expand</div> : null}
              {[...layout.rows].map(([id, top]) =>
                card(box.scenario.id, id, top, statusPill(id), box.scenario.color, { "data-scenario-row": id }),
              )}
            </div>
          ))}
        </div>
      </div>
    </>
  );
}

/** Attributes that tell an element of the cursors' planes apart in the page. */
export type Markers = { [attribute: `data-${string}`]: string | number | undefined };

const NO_ORIGIN = { x: 0, y: 0 };

/**
 * The pan-and-zoom plane cursors are drawn on, in the layer *className*: the
 * view's translate and zoom, from *origin*, where the canvas's top-left is in
 * that layer. It follows every pan and zoom; *children* draws on it for the
 * view it has.
 */
export function CursorPlane({
  className,
  origin = NO_ORIGIN,
  markers,
  children,
}: {
  className: string;
  origin?: { x: number; y: number };
  markers?: Markers;
  children: (view: ViewTransform) => React.ReactNode;
}) {
  const [tx, ty, zoom] = useStore(transformOf);
  const plane = { transform: `translate(${origin.x + tx}px, ${origin.y + ty}px) scale(${zoom})` };
  return (
    <div className={className} aria-hidden="true" {...markers}>
      <div className={styles.plane} style={plane}>
        {children([tx, ty, zoom])}
      </div>
    </div>
  );
}

/** The arrow of a cursor on the canvas, its tip at the cursor's point. */
export function CursorArrow() {
  return (
    <svg className={styles.cursorArrow} width="18" height="23" viewBox="-2 -2 18 23">
      <path d="M0 0 L0 16 L4.4 12.2 L7.3 18.8 L10.1 17.6 L7.3 11.2 L13 11.2 Z" />
    </svg>
  );
}

/**
 * One cursor on a plane: the arrow, its tip at (*x*, *y*), and *name*, in
 * *color*. It is scaled back by the view's *zoom*, from the arrow's tip, so it
 * has one size at any zoom and its point stays where the plane puts it.
 */
export function CanvasCursor({
  x,
  y,
  name,
  color,
  zoom,
  idle = false,
  markers,
}: {
  x: number;
  y: number;
  name: string;
  color: string;
  zoom: number;
  idle?: boolean;
  markers: Markers;
}) {
  return (
    <div
      className={styles.cursor}
      {...markers}
      data-idle={idle ? "true" : undefined}
      style={{ left: x, top: y, transform: `scale(${1 / zoom})`, color }}
    >
      <CursorArrow />
      <span className={styles.cursorName} style={{ backgroundColor: color }}>
        {name}
      </span>
    </div>
  );
}

/**
 * Everyone else's pointer, on the same pan-and-zoom plane as the scenarios'
 * layers and over everything on the canvas: each at its point of the dataflow,
 * in its person's color with their name, and the same size at any zoom.
 * A cursor that moves glides to its next point; one that rests is faded.
 */
export function ParticipantCursors({ cursors }: { cursors: readonly DrawnCursor[] }) {
  if (cursors.length === 0) return null;
  return (
    <CursorPlane className={styles.cursors}>
      {([, , zoom]) =>
        cursors.map((cursor) => (
          <CanvasCursor
            key={cursor.clientId}
            x={cursor.x}
            y={cursor.y}
            name={cursor.name}
            color={cursor.color}
            zoom={zoom}
            idle={cursor.idle}
            markers={{ "data-canvas-cursor": cursor.clientId }}
          />
        ))
      }
    </CursorPlane>
  );
}

const NO_STATUS = () => ({ text: "", tone: "none" as const });
const NOTHING = () => {};

/**
 * The dashboard's: each scenario's column of tiles framed, under a header in
 * its color (#662). No box, nothing to collapse or move.
 */
export function DashboardScenarioLayers({ frames }: { frames: ScenarioFrame[] }) {
  const view = useMemo(
    () => ({ nodes: [], edges: [], boxes: [], frames, standIns: [], dots: [], sets: [] }),
    [frames],
  );
  return (
    <ScenarioLayers
      view={view}
      editable={false}
      labelOf={(id) => id}
      statusOf={NO_STATUS}
      onMoveBox={NOTHING}
    />
  );
}
