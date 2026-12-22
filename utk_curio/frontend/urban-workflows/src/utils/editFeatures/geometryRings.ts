/**
 * A shape's corners as rings of points (#662): what the Map Editor node's
 * map overlay (`MapEditPointer`) picks, reshapes and moves, how to make the
 * shape again from them, and the handles a drag takes them by.
 */
import type { Geometry } from "./editFeatures";

export type XY = [number, number];

/** What a pointer does on the map: pick, draw a shape, reshape one, or move one. */
export type EditMode = "select" | "draw" | "reshape" | "move";

/** A shape's corners as rings of points, and how to make the shape again from them. */
export interface Rings {
  rings: XY[][];
  /** Whether a ring is an area's: closed, at least 3 corners. */
  closed: boolean[];
  rebuild: (rings: XY[][]) => Geometry;
}

/** *geometry*'s corners, rings of an area without their closing corner. */
export function toRings(geometry: Geometry): Rings {
  const c = geometry.coordinates as any;
  const open = (ring: XY[]) => (ring.length > 1 && ring[0][0] === ring[ring.length - 1][0] && ring[0][1] === ring[ring.length - 1][1] ? ring.slice(0, -1) : ring);
  const close = (ring: XY[]) => [...ring, ring[0]];
  switch (geometry.type) {
    case "Point":
      return { rings: [[c as XY]], closed: [false], rebuild: (r) => ({ type: "Point", coordinates: r[0][0] }) };
    case "MultiPoint":
      return { rings: (c as XY[]).map((p) => [p]), closed: c.map(() => false), rebuild: (r) => ({ type: "MultiPoint", coordinates: r.map((ring) => ring[0]) }) };
    case "LineString":
      return { rings: [c as XY[]], closed: [false], rebuild: (r) => ({ type: "LineString", coordinates: r[0] }) };
    case "MultiLineString":
      return { rings: c as XY[][], closed: c.map(() => false), rebuild: (r) => ({ type: "MultiLineString", coordinates: r }) };
    case "Polygon":
      return { rings: (c as XY[][]).map(open), closed: c.map(() => true), rebuild: (r) => ({ type: "Polygon", coordinates: r.map(close) }) };
    case "MultiPolygon": {
      const shape = (c as XY[][][]).map((poly) => poly.length);
      const flat = (c as XY[][][]).flat().map(open);
      return {
        rings: flat,
        closed: flat.map(() => true),
        rebuild: (r) => {
          const out: XY[][][] = [];
          let at = 0;
          for (const n of shape) {
            out.push(r.slice(at, at + n).map(close));
            at += n;
          }
          return { type: "MultiPolygon", coordinates: out };
        },
      };
    }
    default:
      return { rings: [], closed: [], rebuild: () => geometry };
  }
}

/** The place halfway between two corners, on the map. */
const halfway = (a: XY, b: XY): XY => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];

/**
 * The corner *corner* moved to *at*: its x and y there, and what it holds
 * after them, its height, as it was. A run stops at a shape some of whose
 * corners have a height and others none.
 */
export const movedCorner = (corner: XY, at: XY): XY => [at[0], at[1], ...(corner as number[]).slice(2)] as unknown as XY;

/**
 * A corner added at *at* between the corners *a* and *b*, halfway unless a
 * drag put it elsewhere: with the height halfway between theirs, where both
 * have one, as the point a line is split at has (`networkTools`, `pointAt`).
 */
export function addedCorner(a: XY, b: XY, at: XY = halfway(a, b)): XY {
  const [from, to] = [a as number[], b as number[]];
  return [at[0], at[1], ...from.slice(2, to.length).map((v, i) => (v + to[i + 2]) / 2)] as unknown as XY;
}

/** A handle of a shape: a corner to drag, or a midpoint between two corners, which adds one. */
export interface Handle {
  ring: number;
  /** The corner's index in its ring; a midpoint's is the corner's before it. */
  index: number;
  at: XY;
}

/** The handles of a shape's *rings*: each corner, and each midpoint, none after an open ring's last corner. */
export function handlesOf({ rings, closed }: Pick<Rings, "rings" | "closed">): { corners: Handle[]; midpoints: Handle[] } {
  const corners: Handle[] = [];
  const midpoints: Handle[] = [];
  rings.forEach((ring, r) => {
    ring.forEach((at, index) => corners.push({ ring: r, index, at }));
    const count = ring.length < 2 ? 0 : closed[r] ? ring.length : ring.length - 1;
    for (let index = 0; index < count; index += 1) {
      midpoints.push({ ring: r, index, at: halfway(ring[index], ring[(index + 1) % ring.length]) });
    }
  });
  return { corners, midpoints };
}
