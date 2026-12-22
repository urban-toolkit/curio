/**
 * How a Map Editor node's tools see the Autark map it edits on (#662,
 * `components/editFeatures/MapEditPointer`): a data coordinate on the screen
 * and back, through the map's camera and its origin; the view from straight
 * above that every action is worked in, and the tilt put back after it; the
 * buildings drawn flat meanwhile; and which feature a click reaches, as the
 * map draws its points and lines, and which handle a press takes.
 */
import type { Geometry } from "./editFeatures";
import type { LayerCoordinates } from "./layerCoordinates";
import { kindOf, type EditedFeature } from "./layerModel";
import { editMapLayer, editMapOrigin } from "./mapEditBus";
import { toRings, type Handle } from "./geometryRings";

export type XY = [number, number];

export interface Projection {
  width: number;
  height: number;
  toScreen: (xy: XY) => XY;
  toData: (sx: number, sy: number) => XY;
  /** How many screen pixels *length* map units are at *xy* now. */
  pixels: (xy: XY, length: number) => number;
}

/**
 * How the map shows a data coordinate now, and back: by the layer's way to the
 * map's metres (*coordinates*), the map's origin and its camera.
 *
 * Each draw of a map is a new map on a canvas of its own, and the map an edit
 * draws again keeps its view. While the next one draws, the map it replaces
 * has left the page with its canvas, which measures nothing, but keeps its
 * camera, its renderer keeps the canvas's size as it was laid out, and the
 * origin its layer manager forgot when it was destroyed is the one it had
 * when it was registered (`editMapOrigin`): it shows each feature where it
 * showed it, where the next one shows it again, so a click on the map then
 * still finds the feature under it.
 */
export function projectionOf(map: any, coordinates: LayerCoordinates): Projection | null {
  const camera = map?.camera;
  const canvas: HTMLCanvasElement | undefined = map?.canvas;
  if (!camera || !canvas || typeof camera.getViewProjectionMatrix !== "function") return null;
  const replaced = canvas.isConnected === false;
  const width = replaced ? Number(map.renderer?.cssWidth) : canvas.offsetWidth;
  const height = replaced ? Number(map.renderer?.cssHeight) : canvas.offsetHeight;
  if (!(width > 0 && height > 0)) return null;
  const origin = editMapOrigin(map);
  if (!origin) return null;
  let m: ArrayLike<number>;
  let eye: number[];
  // Read while `MapEditPointer` renders, where a throw would take the node down.
  try {
    m = camera.getViewProjectionMatrix() as ArrayLike<number>;
    eye = camera.getEye() as number[];
  } catch {
    return null;
  }
  const onScreen = ([mx, my]: XY): XY => {
    const x = mx - origin[0];
    const y = my - origin[1];
    const cx = m[0] * x + m[4] * y + m[12];
    const cy = m[1] * x + m[5] * y + m[13];
    const cw = m[3] * x + m[7] * y + m[15];
    return [((cx / cw + 1) / 2) * width, ((1 - cy / cw) / 2) * height];
  };
  return {
    width,
    height,
    toScreen: (xy) => onScreen(coordinates.toMap(xy)),
    pixels: (xy, length) => {
      const [mx, my] = coordinates.toMap(xy);
      const [ax, ay] = onScreen([mx, my]);
      const [bx, by] = onScreen([mx + length, my]);
      return Math.hypot(bx - ax, by - ay);
    },
    toData: (sx, sy) => {
      const dir = camera.getWorldRayDirection(sx / width, 1 - sy / height) as number[];
      const t = dir[2] !== 0 ? -eye[2] / dir[2] : 0;
      return coordinates.fromMap([eye[0] + t * dir[0] + origin[0], eye[1] + t * dir[1] + origin[1]]);
    },
  };
}

export interface CameraView {
  up: number[];
  lookAt: number[];
  eye: number[];
}

/** What *map*'s camera shows, or null when it has no camera or cannot say. */
export function cameraView(map: any): CameraView | null {
  const camera = map?.camera;
  if (!camera?.getEye) return null;
  try {
    return { up: [...camera.getUp()], lookAt: [...camera.getLookAt()], eye: [...camera.getEye()] };
  } catch {
    return null;
  }
}

/**
 * Show *view* on *map*; false when its camera cannot take it. The camera is
 * moved from `MapEditPointer`'s effects and animation frames, where a throw
 * would stop the tools or the node: autk-map 5 throws where autk-map 4 logged,
 * so a map that cannot move keeps the view it has.
 */
export function showView(map: any, view: CameraView): boolean {
  const camera = map?.camera;
  if (!camera?.resetCamera) return false;
  try {
    camera.resetCamera(view.up, view.lookAt, view.eye);
    if (map.renderer) camera.resize(map.renderer.pixelWidth, map.renderer.pixelHeight);
    map.requestRender?.();
    return true;
  } catch (error) {
    console.warn("[map edits] the map could not be shown from above for the drawing tools, or tilted back:", error);
    return false;
  }
}

/**
 * *view* seen from straight above, as far away and facing the same way: the
 * drawing tools are on the ground, and a raised building's roof only covers
 * its footprint when the map is not tilted.
 */
export function fromAbove(view: CameraView): CameraView {
  const [ex, ey, ez] = view.eye;
  const [lx, ly, lz] = view.lookAt;
  const distance = Math.hypot(ex - lx, ey - ly, ez - lz);
  let hx = lx - ex, hy = ly - ey;
  let length = Math.hypot(hx, hy);
  if (length < 1e-9) {
    [hx, hy] = view.up;
    length = Math.hypot(hx, hy);
  }
  const up = length < 1e-9 ? [0, 1, 0] : [hx / length, hy / length, 0];
  return { up, lookAt: [lx, ly, lz], eye: [lx, ly, lz + distance] };
}

/** *before*'s tilt and heading again, around where *now* looks and as far away. */
export function tiltedAgain(now: CameraView, before: CameraView): CameraView {
  const offset = before.eye.map((v, i) => v - before.lookAt[i]);
  const was = Math.hypot(...offset);
  const is = Math.hypot(...now.eye.map((v, i) => v - now.lookAt[i]));
  const scale = was > 0 ? is / was : 1;
  return { up: before.up, lookAt: now.lookAt, eye: now.lookAt.map((v, i) => v + offset[i] * scale) };
}

export function isFromAbove(view: CameraView): boolean {
  const [ex, ey] = view.eye;
  const [lx, ly] = view.lookAt;
  return Math.hypot(ex - lx, ey - ly) < 1e-6 * Math.max(1, Math.abs(view.eye[2] - view.lookAt[2]));
}

/** The heights a flattened buildings layer had, by the vertex array they were taken from. */
const SAVED_HEIGHTS = new WeakMap<Float32Array, Float32Array>();

/**
 * Draws every buildings layer of *map* flat, on the ground (*flat*), or at its
 * heights again. Only the map's own vertices change, never the data; a layer
 * the map loads again comes with its heights and is flattened anew.
 */
export function setBuildingsFlat(map: any, flat: boolean): void {
  let layers: any[] = [];
  try {
    layers = map?.layerManager?.layers ?? [];
  } catch {
    return;
  }
  let changed = false;
  for (const layer of layers) {
    if (layer?.layerInfo?.typeLayer !== "buildings") continue;
    const position: Float32Array | undefined = layer.position;
    if (!(position instanceof Float32Array)) continue;
    const saved = SAVED_HEIGHTS.get(position);
    if (flat && !saved) {
      const heights = new Float32Array(position.length / 3);
      for (let i = 0; i < heights.length; i += 1) {
        heights[i] = position[i * 3 + 2];
        position[i * 3 + 2] = 0;
      }
      SAVED_HEIGHTS.set(position, heights);
    } else if (!flat && saved) {
      for (let i = 0; i < saved.length; i += 1) position[i * 3 + 2] = saved[i];
      SAVED_HEIGHTS.delete(position);
    } else continue;
    layer._normalsAreDirty = true;
    try {
      layer.makeLayerDataDirty?.();
    } catch (error) {
      console.warn("[map edits] the buildings could not be drawn flat, or raised again:", error);
    }
    changed = true;
  }
  if (!changed) return;
  try {
    map.requestRender?.();
  } catch (error) {
    console.warn("[map edits] the map could not draw its buildings flat, or raised again:", error);
  }
}

/** A key for what the camera shows, so the tools are placed again only when it moved. */
export function cameraKey(map: any): string {
  try {
    const m = map.camera.getViewProjectionMatrix() as ArrayLike<number>;
    return `${map.canvas.offsetWidth}x${map.canvas.offsetHeight}:${Array.from(m).map((v) => v.toFixed(6)).join(",")}`;
  } catch {
    return "";
  }
}

function inRing([x, y]: XY, ring: XY[]): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i], [xj, yj] = ring[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

function segmentDistance([px, py]: XY, [ax, ay]: XY, [bx, by]: XY): number {
  const dx = bx - ax, dy = by - ay;
  const t = dx === 0 && dy === 0 ? 0 : Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)));
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

/** The fewest screen pixels a click may be off a point or a line and still pick it. */
const MIN_REACH = 10;

/** How big the map draws a layer's marks, in map units: a point's radius, half a line's width. */
export interface DrawnSize {
  pointRadius: number;
  lineHalfWidth: number;
}

/** Autark's sizes for the layer *table*: its pointSize and polylinesWidth, or its defaults (64, 12). */
export function drawnSize(map: any, table: string | undefined): DrawnSize {
  // A map destroyed for the next draw has its layers as they were when it was registered.
  const info: any = table ? editMapLayer(map, table)?.layerRenderInfo : undefined;
  const positive = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v) && v > 0;
  // A width for each line: read one by one, as a call takes only so many arguments.
  const byRoad = (info?.polylinesWidthByComponent ?? []) as ArrayLike<number>;
  let widest = 0;
  for (let i = 0; i < byRoad.length; i += 1) if (positive(byRoad[i]) && byRoad[i] > widest) widest = byRoad[i];
  return {
    pointRadius: positive(info?.pointSize) ? info.pointSize : 64,
    lineHalfWidth: (positive(widest) ? widest : positive(info?.polylinesWidth) ? info.polylinesWidth : 12) / 2,
  };
}

/**
 * The feature of *features* at screen point *s*: a click anywhere on a point
 * or a line as the map draws it picks it, and of several the one whose
 * middle or line is nearest; an area is picked inside, the top-most first.
 */
export function hitAt(features: readonly EditedFeature[], s: XY, p: Projection, size: DrawnSize): EditedFeature | null {
  let best: EditedFeature | null = null;
  let bestDistance = Infinity;
  const consider = (f: EditedFeature, distance: number) => {
    if (distance < bestDistance) {
      best = f;
      bestDistance = distance;
    }
  };
  for (let i = features.length - 1; i >= 0; i -= 1) {
    const f = features[i];
    if (!f.geometry || f.id === null) continue;
    const kind = kindOf(f.geometry);
    const { rings, closed } = toRings(f.geometry);
    if (kind === "points") {
      for (const ring of rings) {
        const [x, y] = p.toScreen(ring[0]);
        const distance = Math.hypot(x - s[0], y - s[1]);
        if (distance <= Math.max(MIN_REACH, p.pixels(ring[0], size.pointRadius))) consider(f, distance);
      }
      continue;
    }
    const screen = rings.map((ring) => ring.map(p.toScreen));
    if (kind === "areas" && screen.some((ring, r) => closed[r] && inRing(s, ring))) {
      consider(f, 0);
      continue;
    }
    for (const [r, ring] of screen.entries()) {
      const segments = closed[r] ? ring.length : ring.length - 1;
      for (let k = 0; k < segments; k += 1) {
        const distance = segmentDistance(s, ring[k], ring[(k + 1) % ring.length]);
        const reach = kind === "lines" ? Math.max(MIN_REACH, p.pixels(rings[r][k], size.lineHalfWidth)) : MIN_REACH;
        if (distance <= reach) consider(f, distance);
      }
    }
  }
  return best;
}

/**
 * The handle a press at screen point *s* takes: the nearest corner within
 * reach, else the nearest midpoint, where the map shows them.
 */
export function handleAt<H extends Handle>(
  handles: { corners: readonly H[]; midpoints: readonly H[] },
  s: XY,
  p: Projection,
): (H & { kind: "corner" | "mid" }) | null {
  const nearest = (list: readonly H[]): H | null => {
    let best: H | null = null;
    let bestDistance = MIN_REACH;
    for (const handle of list) {
      const [x, y] = p.toScreen(handle.at);
      const distance = Math.hypot(x - s[0], y - s[1]);
      if (distance <= bestDistance) {
        best = handle;
        bestDistance = distance;
      }
    }
    return best;
  };
  const corner = nearest(handles.corners);
  if (corner) return { ...corner, kind: "corner" };
  const mid = nearest(handles.midpoints);
  return mid ? { ...mid, kind: "mid" } : null;
}

export function shifted(geometry: Geometry, dx: number, dy: number): Geometry {
  const moved = JSON.parse(JSON.stringify(geometry)) as Geometry;
  const shift = (value: any) => {
    if (typeof value[0] === "number") {
      value[0] += dx;
      value[1] += dy;
    } else value.forEach(shift);
  };
  shift(moved.coordinates);
  return moved;
}
