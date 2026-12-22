/**
 * The Map Editor node's tools for a network of lines, such as sidewalks:
 * Split, which splits a line at a point; Snap ends to corners, which puts a
 * drawn line's ends on the corners near them; and Remove's At a point and In
 * a box, which pick every line that meets at a corner, or every line with a
 * corner in a box.
 *
 * The geometry is Luiza Melo's Tile Edit's (#1016): a corner is any point of
 * a line, ends and the points between them alike, two lines meet where they
 * hold the same point, its x and y equal once each is rounded to 1e-8, and a
 * box takes every line with a corner inside it, whole, its points outside the
 * box too.
 *
 * Each function reads the layer's own coordinates: x and y, then a height
 * where the layer has them. Where a tool measures, a corner within reach or a
 * box, it measures where *view* shows them, the plane itself when it is left
 * out: the map's overlay passes the map's projection, so the reach is in
 * screen pixels (`MapEditPointer`). A tool places on the screen only the
 * points near what it measures, and leaves the others out by their own
 * coordinates, so the pointer moves over a large network without a wait. What
 * a tool writes is always in the layer's coordinates: a snapped end is the
 * corner's own point, and both parts of a split go through one point on the
 * line. The cases, with the edits each tool writes and how their numbers
 * compare, are in `networkTools.cases.json`.
 */
import type { SelectionId } from "../references/selectionTags";
import type { EditValue, FeatureEdit, Geometry } from "./editFeatures";

/** A point's x and y. A point of a line holds its height after them, where the layer has heights. */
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

/** A point of a line being drawn: where it was placed, and the corner it snapped to there, which it goes on when it is an end of the line. */
export interface PlacedPoint {
  at: XY;
  corner: XY | null;
}

/** Where a tool measures: a point as the screen shows it, and the point at a place of the screen. The map's projection is one (`mapEditGeometry`). */
export interface ToolView {
  toScreen: (xy: XY) => XY;
  toData: (x: number, y: number) => XY;
}

/** How far, in screen pixels, a drawn end snaps to a corner, a click reaches one, and a split click is at the line's end. */
export const CORNER_REACH_PX = 10;

/** The layer's own plane, where a tool measures with no map. */
const PLANE: ToolView = { toScreen: (xy) => xy, toData: (x, y) => [x, y] };

/** A coordinate as corners compare it: rounded to 1e-8, a half up. */
const rounded = (v: number): number => Math.round(v * 1e8);

/** A point as lines meet at it: its x and y, each rounded to 1e-8. */
export function cornerKey(xy: readonly number[]): string {
  return `${rounded(xy[0])},${rounded(xy[1])}`;
}

/** Whether *a* and *b* are one corner, whatever their heights. */
function sameCorner(a: readonly number[], b: readonly number[]): boolean {
  return rounded(a[0]) === rounded(b[0]) && rounded(a[1]) === rounded(b[1]);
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

/** An extent in the layer's coordinates: its least x and y, then its greatest. */
type Extent = [number, number, number, number];

/** How far apart, in screen pixels, a side of a box is read (`extentShown`). */
const SIDE_STEP_PX = 100;

/**
 * The extent, in the layer's coordinates, of what *view* shows from *a* to
 * *b* on the screen and a pixel around: a point outside it is not there. The
 * map is seen from straight above while its layer is worked on, turned or
 * not, so what the sides of that box span holds all of it. Each side is read
 * along its length: straight on the map, it is a curve in the axes of a grid
 * such as a UTM zone's or a State Plane's, and one as wide as a city reaches
 * pixels past its two ends. Null when the view cannot say, and every point is
 * then placed on the screen.
 */
function extentShown(view: ToolView, [ax, ay]: XY, [bx, by]: XY): Extent | null {
  const [left, right] = [Math.min(ax, bx) - 1, Math.max(ax, bx) + 1];
  const [top, bottom] = [Math.min(ay, by) - 1, Math.max(ay, by) + 1];
  const corners: XY[] = [[left, top], [right, top], [right, bottom], [left, bottom]];
  const extent: Extent = [Infinity, Infinity, -Infinity, -Infinity];
  corners.forEach(([x, y], i) => {
    const [dx, dy] = [corners[(i + 1) % 4][0] - x, corners[(i + 1) % 4][1] - y];
    const steps = Math.max(1, Math.ceil(Math.max(Math.abs(dx), Math.abs(dy)) / SIDE_STEP_PX));
    for (let step = 0; step < steps; step += 1) {
      const [u, v] = view.toData(x + (dx * step) / steps, y + (dy * step) / steps);
      extent[0] = Math.min(extent[0], u);
      extent[1] = Math.min(extent[1], v);
      extent[2] = Math.max(extent[2], u);
      extent[3] = Math.max(extent[3], v);
    }
  });
  return extent.every((v) => Number.isFinite(v)) ? extent : null;
}

/** Whether *point* is in *extent*; true of every point with none. */
function within(extent: Extent | null, point: XY): boolean {
  return !extent || (point[0] >= extent[0] && point[0] <= extent[2] && point[1] >= extent[1] && point[1] <= extent[3]);
}

/** The corner of *corners* nearest *p* and no farther than *reach*, or null. */
export function cornerNear(corners: readonly XY[], p: XY, reach: number, view: ToolView = PLANE): XY | null {
  const [px, py] = view.toScreen(p);
  const around = extentShown(view, [px - reach, py - reach], [px + reach, py + reach]);
  let best: XY | null = null;
  let bestDistance = reach;
  for (const corner of corners) {
    if (!within(around, corner)) continue;
    const [x, y] = view.toScreen(corner);
    const distance = Math.hypot(x - px, y - py);
    if (distance <= bestDistance) {
      best = corner;
      bestDistance = distance;
    }
  }
  return best;
}

/** The x and y of *corner*: a line drawn holds no heights, so its end takes none from a corner that has one. */
const flat = (corner: XY): XY => ((corner as number[]).length > 2 ? [corner[0], corner[1]] : corner);

/**
 * The points of a line drawn through *placed*, with each of its two ends on
 * the corner it snapped to: the first point and the last. The points between
 * stay where they were placed, and so does an end that snapped to none. A
 * point the snap leaves on the point before it is dropped.
 */
export function snapEnds(placed: readonly PlacedPoint[]): XY[] {
  const last = placed.length - 1;
  const out = placed.map(({ at, corner }, i) => (corner && (i === 0 || i === last) ? flat(corner) : at));
  if (!placed[0]?.corner && !placed[last]?.corner) return out;
  return out.filter((point, i) => i === 0 || !sameCorner(point, out[i - 1]));
}

/** The place on *geometry*, a line, nearest *p*, with its distance from *p*; null for a shape with no segment. */
function nearestPlace(geometry: Geometry | null | undefined, p: XY, view: ToolView): (LinePlace & { distance: number }) | null {
  const [px, py] = view.toScreen(p);
  let best: (LinePlace & { distance: number }) | null = null;
  piecesOf(geometry).forEach((piece, k) => {
    const screen = piece.map((point) => view.toScreen(point));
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

/**
 * Where a click at *p* splits *geometry*, a line: the place on it nearest the
 * click, with its distance from the click. Within *reach* of an end of the
 * line, the click or that place, it is that end, where the line does not
 * split: the second click of a double-click, beside the split its first one
 * made, would cut off a line a pixel or two long. Null for a shape with no
 * segment.
 */
export function splitPlace(
  geometry: Geometry | null | undefined,
  p: XY,
  reach: number,
  view: ToolView = PLANE,
): (LinePlace & { distance: number }) | null {
  const place = nearestPlace(geometry, p, view);
  const at = place ? pointAt(geometry, place) : null;
  if (!place || !at) return null;
  const piece = piecesOf(geometry)[place.piece];
  const clicked = [view.toScreen(p), view.toScreen(at)];
  const distanceTo = (end: XY): number => {
    const [x, y] = view.toScreen(end);
    return Math.min(...clicked.map(([cx, cy]) => Math.hypot(x - cx, y - cy)));
  };
  const toFirst = distanceTo(piece[0]);
  const toLast = distanceTo(piece[piece.length - 1]);
  if (Math.min(toFirst, toLast) > reach) return place;
  return toFirst <= toLast ? { ...place, segment: 0, t: 0 } : { ...place, segment: piece.length - 2, t: 1 };
}

/**
 * The point at *place* on *geometry*, in the line's own coordinates: on its
 * segment, *t* of the way along, with every coordinate both ends of the
 * segment have, its height among them.
 */
export function pointAt(geometry: Geometry | null | undefined, place: LinePlace): XY | null {
  const piece = piecesOf(geometry)[place.piece];
  const a = piece?.[place.segment] as number[] | undefined;
  const b = piece?.[place.segment + 1] as number[] | undefined;
  if (!a || !b) return null;
  return a.slice(0, b.length).map((v, i) => v + (b[i] - v) * place.t) as XY;
}

/** Whether *points* make a line with a length: two of them at least are two corners. */
const hasLength = (points: readonly XY[]): boolean => points.some((point) => !sameCorner(point, points[0]));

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
  const onStart = sameCorner(at, points[i]);
  const onEnd = !onStart && sameCorner(at, points[i + 1]);
  const before = onStart ? points.slice(0, i + 1) : onEnd ? points.slice(0, i + 2) : [...points.slice(0, i + 1), at];
  const after = onStart ? points.slice(i) : onEnd ? points.slice(i + 1) : [at, ...points.slice(i + 1)];
  if (!hasLength(before) || !hasLength(after)) return null;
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
  const x = rounded(corner[0]);
  const y = rounded(corner[1]);
  return idsOf(lines, (point) => rounded(point[0]) === x && rounded(point[1]) === y);
}

/**
 * The ids of the lines with a corner in the box from *a* to *b*, its sides
 * included: each whole, its points outside the box too.
 */
export function linesInBox(lines: readonly NetworkLine[], a: XY, b: XY, view: ToolView = PLANE): SelectionId[] {
  const [ax, ay] = view.toScreen(a);
  const [bx, by] = view.toScreen(b);
  const [left, right] = [Math.min(ax, bx), Math.max(ax, bx)];
  const [top, bottom] = [Math.min(ay, by), Math.max(ay, by)];
  const around = extentShown(view, [left, top], [right, bottom]);
  return idsOf(lines, (point) => {
    if (!within(around, point)) return false;
    const [x, y] = view.toScreen(point);
    return x >= left && x <= right && y >= top && y <= bottom;
  });
}

/** The ids of the lines one of whose points *holds*, each once, in the layer's order. */
function idsOf(lines: readonly NetworkLine[], holds: (point: XY) => boolean): SelectionId[] {
  const out: SelectionId[] = [];
  const seen = new Set<string>();
  for (const line of lines) {
    if (line.id === null || !piecesOf(line.geometry).some((piece) => piece.some(holds))) continue;
    if (seen.has(String(line.id))) continue;
    seen.add(String(line.id));
    out.push(line.id);
  }
  return out;
}
