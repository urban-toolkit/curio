/**
 * The Map Editor node's tools for a network of lines, such as sidewalks:
 * Split, which splits a line at a point; Snap ends to corners, which puts a
 * drawn line's ends on the corners near them; and Remove's At a point and In
 * a box, which pick every line that meets at a corner, or every line with a
 * corner in a box.
 *
 * The geometry is Luiza Melo's Tile Edit's (#1016): a corner is any point of
 * a line, ends and the points between them alike, two lines meet where they
 * hold the same point, to 1e-8, and a box takes every line with a corner
 * inside it, whole, its points outside the box too.
 *
 * Each function reads the layer's own coordinates. Where a tool measures, a
 * corner within reach or a box, it measures where *onScreen* puts them, the
 * plane itself when it is left out: the map's overlay passes the map's
 * projection, so the reach is in screen pixels (`MapEditOverlay`). What a
 * tool writes is always in the layer's coordinates: a snapped end is the
 * corner's own point, and both parts of a split go through one point on the
 * line. The cases, with the edits each tool writes, are in
 * `networkTools.cases.json`.
 */
import type { SelectionId } from "../references/selectionTags";
import type { EditValue, FeatureEdit, Geometry } from "./editFeatures";

export type XY = [number, number];

/** A line of the layer worked on: its id and its shape, as the log leaves them. */
export interface NetworkLine {
  id: SelectionId | null;
  geometry: Geometry | null;
}

/** Where a line is split: its piece, its segment, and how far along that segment, 0 to 1. */
export interface LinePlace {
  piece: number;
  segment: number;
  t: number;
}

/** How far, in screen pixels, a drawn end snaps to a corner, and a click reaches one. */
export const CORNER_REACH_PX = 10;

const same = (xy: XY): XY => xy;

/** A point as lines meet at it: to 1e-8. */
export function cornerKey(xy: readonly number[]): string {
  return `${Math.round(xy[0] * 1e8)},${Math.round(xy[1] * 1e8)}`;
}

/** The pieces of a line, each its points: a LineString's one, a MultiLineString's each, and none of another shape. */
export function piecesOf(geometry: Geometry | null | undefined): XY[][] {
  if (geometry?.type === "LineString") return [geometry.coordinates as XY[]];
  if (geometry?.type === "MultiLineString") return geometry.coordinates as XY[][];
  return [];
}

/** Every corner of *lines*, each point once, in the order the lines hold them. */
export function cornersOf(lines: readonly NetworkLine[]): XY[] {
  const seen = new Set<string>();
  const out: XY[] = [];
  for (const line of lines) {
    for (const piece of piecesOf(line.geometry)) {
      for (const point of piece) {
        const key = cornerKey(point);
        if (seen.has(key)) continue;
        seen.add(key);
        out.push(point);
      }
    }
  }
  return out;
}

/** The corner of *corners* nearest *p* and no farther than *reach*, or null. */
export function cornerNear(corners: readonly XY[], p: XY, reach: number, onScreen: (xy: XY) => XY = same): XY | null {
  const [px, py] = onScreen(p);
  let best: XY | null = null;
  let bestDistance = reach;
  for (const corner of corners) {
    const [x, y] = onScreen(corner);
    const distance = Math.hypot(x - px, y - py);
    if (distance <= bestDistance) {
      best = corner;
      bestDistance = distance;
    }
  }
  return best;
}

/**
 * *points*, a line being drawn, with each of its two ends on the corner it
 * is within *reach* of: the first point and the last. The points between stay
 * where they were placed, and so does an end near no corner. A point the snap
 * leaves on the point before it is dropped.
 */
export function snapEnds(points: readonly XY[], corners: readonly XY[], reach: number, onScreen: (xy: XY) => XY = same): XY[] {
  const out = [...points];
  if (out.length === 0) return out;
  const first = cornerNear(corners, out[0], reach, onScreen);
  if (first) out[0] = first;
  if (out.length > 1) {
    const last = cornerNear(corners, out[out.length - 1], reach, onScreen);
    if (last) out[out.length - 1] = last;
  }
  return out.filter((point, i) => i === 0 || cornerKey(point) !== cornerKey(out[i - 1]));
}

/** The place on *geometry*, a line, nearest *p*, with its distance from *p*; null for a shape with no segment. */
export function nearestPlace(geometry: Geometry | null | undefined, p: XY, onScreen: (xy: XY) => XY = same): (LinePlace & { distance: number }) | null {
  const [px, py] = onScreen(p);
  let best: (LinePlace & { distance: number }) | null = null;
  piecesOf(geometry).forEach((piece, k) => {
    const screen = piece.map((point) => onScreen(point));
    for (let i = 0; i + 1 < screen.length; i += 1) {
      const [ax, ay] = screen[i];
      const [bx, by] = screen[i + 1];
      const dx = bx - ax;
      const dy = by - ay;
      const length = dx * dx + dy * dy;
      const t = length === 0 ? 0 : Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / length));
      const distance = Math.hypot(ax + t * dx - px, ay + t * dy - py);
      if (!best || distance < best.distance) best = { piece: k, segment: i, t, distance };
    }
  });
  return best;
}

/** The point at *place* on *geometry*, in the line's own coordinates: on its segment, *t* of the way along. */
export function pointAt(geometry: Geometry | null | undefined, place: LinePlace): XY | null {
  const piece = piecesOf(geometry)[place.piece];
  const a = piece?.[place.segment];
  const b = piece?.[place.segment + 1];
  if (!a || !b) return null;
  return [a[0] + (b[0] - a[0]) * place.t, a[1] + (b[1] - a[1]) * place.t];
}

/**
 * *geometry*, a line of one piece, split at *place*: the line up to that
 * point and the rest from it, both through that one point. At a corner of the
 * line, each part keeps the corner once. Null at either end of the line,
 * where one part would have no length, and for a line of several pieces.
 */
export function splitLine(geometry: Geometry | null | undefined, place: LinePlace): { before: Geometry; after: Geometry } | null {
  const pieces = piecesOf(geometry);
  const at = pointAt(geometry, place);
  if (!geometry || pieces.length !== 1 || place.piece !== 0 || !at) return null;
  const points = pieces[0];
  const i = place.segment;
  const onStart = cornerKey(at) === cornerKey(points[i]);
  const onEnd = !onStart && cornerKey(at) === cornerKey(points[i + 1]);
  const before = onStart ? points.slice(0, i + 1) : onEnd ? points.slice(0, i + 2) : [...points.slice(0, i + 1), at];
  const after = onStart ? points.slice(i) : onEnd ? points.slice(i + 1) : [at, ...points.slice(i + 1)];
  if (before.length < 2 || after.length < 2) return null;
  const multi = geometry.type === "MultiLineString";
  const shape = (part: XY[]): Geometry => (multi ? { type: "MultiLineString", coordinates: [part] } : { type: "LineString", coordinates: part });
  return { before: shape(before), after: shape(after) };
}

/**
 * The two edits Split writes, both labelled "Split" and the line's id: the
 * line redrawn up to the point, and the rest added as a new line, *newId*,
 * with the line's *values*. Null where the line does not split there.
 */
export function splitEdits(
  line: { id: SelectionId; geometry: Geometry | null; values?: Record<string, EditValue> },
  place: LinePlace,
  newId: SelectionId,
): FeatureEdit[] | null {
  const parts = splitLine(line.geometry, place);
  if (!parts) return null;
  const label = `Split ${line.id}`;
  const values = line.values && Object.keys(line.values).length > 0 ? { values: line.values } : {};
  return [
    { op: "geometry", ids: [line.id], geometry: parts.before, label },
    { op: "add", id: newId, geometry: parts.after, ...values, label },
  ];
}

/** The ids of the lines that meet at *corner*: each with a point there, at an end or between its ends. */
export function linesAtCorner(lines: readonly NetworkLine[], corner: XY): SelectionId[] {
  const key = cornerKey(corner);
  return idsOf(lines, (point) => cornerKey(point) === key);
}

/**
 * The ids of the lines with a corner in the box from *a* to *b*, its sides
 * included: each whole, its points outside the box too.
 */
export function linesInBox(lines: readonly NetworkLine[], a: XY, b: XY, onScreen: (xy: XY) => XY = same): SelectionId[] {
  const [ax, ay] = onScreen(a);
  const [bx, by] = onScreen(b);
  const [left, right] = [Math.min(ax, bx), Math.max(ax, bx)];
  const [top, bottom] = [Math.min(ay, by), Math.max(ay, by)];
  return idsOf(lines, (point) => {
    const [x, y] = onScreen(point);
    return x >= left && x <= right && y >= top && y <= bottom;
  });
}

/** The ids of the lines one of whose points *holds*, each once, in the layer's order. */
function idsOf(lines: readonly NetworkLine[], holds: (point: XY) => boolean): SelectionId[] {
  const out: SelectionId[] = [];
  const seen = new Set<string>();
  for (const line of lines) {
    if (line.id === null || seen.has(String(line.id))) continue;
    if (piecesOf(line.geometry).some((piece) => piece.some(holds))) {
      seen.add(String(line.id));
      out.push(line.id);
    }
  }
  return out;
}
