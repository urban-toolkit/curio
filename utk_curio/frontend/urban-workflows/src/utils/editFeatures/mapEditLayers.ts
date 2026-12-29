/**
 * The drawing tools of a Map Editor node, drawn by the Autark map it edits on
 * (#662): the shape being drawn and its corners, a shape waiting to be added,
 * a feature being reshaped or moved, with its corners and midpoints, and the
 * lines At a point or In a box would pick, with the corner or the box. They
 * are layers of the map itself, loaded through autk-map's own
 * `loadCollection` and drawn in its highlight at a fixed size on the screen,
 * so nothing is drawn over the map (`MapEditPointer`, which loads them, renders
 * nothing). Each draw of a map is a new map, which gets them again.
 *
 * autk-map draws its buildings after every flat layer, over them, and the
 * tools are flat: a feature being reshaped or moved is skipped in its own
 * layer meanwhile and drawn by the tools, so it does not cover its handles.
 */
import type { Geometry } from "./editFeatures";
import { toRings } from "./geometryRings";
import { MAP_METRES, type LayerCoordinates } from "./layerCoordinates";
import { kindOf } from "./layerModel";
import { projectionOf, type XY } from "./mapEditGeometry";

/** What the tools show, in the coordinates of the layer worked on. */
export interface MapEditTools {
  /**
   * The lines a pick would take now: those that meet at the corner under the
   * pointer, or those with a corner in the box being dragged. The same list
   * while they are the same lines: a list is read once.
   */
  lit?: readonly Geometry[];
  /** Whole shapes: one waiting to be added, a feature being reshaped or moved, the line to split, the box being dragged. */
  shapes: Geometry[];
  /** The shape being drawn: its corners so far, then the pointer. */
  path: XY[];
  /** The corners of the shape being drawn, or the ones a drag moves. */
  corners: XY[];
  /** The midpoints a click or a drag adds a corner at. */
  midpoints: XY[];
  /** The feature the tools draw instead of its layer: that layer's id, and where in it the map draws the feature. */
  hidden: { layer: string; positions: number[] } | null;
}

// The tool layers, bottom to top, by the names autk-map's layer menu lists
// them under while they are drawn. The lines a pick would take are the lowest,
// under the box, which changes with every move: they change only when a line
// enters it or leaves it, and a layer is loaded again only when it, or one
// below it, changed.
const LINES = "Map Editor: lines";
const AREA = "Map Editor: area";
const SHAPE = "Map Editor: shape";
const MIDPOINTS = "Map Editor: midpoints";
const CORNERS = "Map Editor: corners";
const TOOL_LAYERS = [LINES, AREA, SHAPE, MIDPOINTS, CORNERS];

/** Whether the map layer *id* is one of the tools, never kept, hidden or picked on as the document's layers are. */
export function isMapEditToolLayer(id: unknown): boolean {
  return typeof id === "string" && TOOL_LAYERS.includes(id);
}

/** The screen pixels of a corner's radius, a midpoint's and a line's width. */
const CORNER_PX = 6;
const MIDPOINT_PX = 4;
const LINE_PX = 3;
/** How opaque an area is under its outline. */
const AREA_OPACITY = 0.35;

/** Each tool layer's type, and how it is drawn at *units* map units to a screen pixel. */
const STYLE: Record<string, { type: "polygons" | "polylines" | "points"; info: (units: number) => Record<string, unknown> }> = {
  [LINES]: { type: "polylines", info: (units) => ({ opacity: 1, polylinesWidth: LINE_PX * units }) },
  [AREA]: { type: "polygons", info: () => ({ opacity: AREA_OPACITY, showBorders: false }) },
  [SHAPE]: { type: "polylines", info: (units) => ({ opacity: 1, polylinesWidth: LINE_PX * units }) },
  [MIDPOINTS]: { type: "points", info: (units) => ({ opacity: 1, pointSize: MIDPOINT_PX * units }) },
  [CORNERS]: { type: "points", info: (units) => ({ opacity: 1, pointSize: CORNER_PX * units }) },
};

/** A coordinate of the layer worked on, in the map's units: its x and y alone. */
function onMap(xy: XY, coordinates: LayerCoordinates): XY {
  const [x, y] = coordinates.toMap(xy);
  return [x, y];
}

const toolFeature = (geometry: object) => ({ type: "Feature", geometry, properties: {} });

const toolLine = (points: readonly XY[], coordinates: LayerCoordinates) =>
  toolFeature({ type: "LineString", coordinates: points.map((xy) => onMap(xy, coordinates)) });

/** Whether *points* are a line: autk-map draws nothing of one place, such as a shape's first corner with the pointer still on it. */
const isLine = (points: readonly XY[]): boolean => points.some(([x, y]) => x !== points[0][0] || y !== points[0][1]);

/** A line for each ring of *shape*, an area's closed; none for a ring that is one place. */
function outlines(shape: Geometry, coordinates: LayerCoordinates): object[] {
  const { rings, closed } = toRings(shape);
  return rings.flatMap((ring, r) => (isLine(ring) ? [toolLine(closed[r] ? [...ring, ring[0]] : ring, coordinates)] : []));
}

/** What a tool layer draws: its features, and their text, by which a change of them is told; no text with nothing to draw. */
interface Drawn {
  features: object[];
  text: string;
}

const drawn = (features: object[]): Drawn => ({ features, text: features.length > 0 ? JSON.stringify(features) : "" });

/** What draws each list of lines lit, made once for the list and the way its coordinates go to the map: a box dragged on keeps its list while no line enters it or leaves it. */
const litDrawn = new WeakMap<readonly Geometry[], { coordinates: LayerCoordinates; made: Drawn }>();

function linesLit(lit: readonly Geometry[], coordinates: LayerCoordinates): Drawn {
  const kept = litDrawn.get(lit);
  if (kept?.coordinates === coordinates) return kept.made;
  const made = drawn(lit.flatMap((shape) => outlines(shape, coordinates)));
  litDrawn.set(lit, { coordinates, made });
  return made;
}

/**
 * What each tool layer draws for *tools*, in the map's units. A line has two
 * places at least and an area three corners in each ring: autk-map draws
 * nothing of less, and refuses a layer it draws nothing of.
 */
function toolLayers(tools: MapEditTools, coordinates: LayerCoordinates): Record<string, Drawn> {
  const everywhere = (value: any): any => (typeof value[0] === "number" ? onMap(value as XY, coordinates) : value.map(everywhere));
  const point = (xy: XY) => toolFeature({ type: "Point", coordinates: onMap(xy, coordinates) });
  const [areas, shapes, corners]: object[][] = [[], [], []];
  for (const shape of tools.shapes) {
    const kind = kindOf(shape);
    const { rings } = toRings(shape);
    // A point is its one corner.
    if (kind === "points") {
      corners.push(...rings.map((ring) => point(ring[0])));
      continue;
    }
    if (kind === "areas" && rings.every((ring) => ring.length >= 3)) {
      areas.push(toolFeature({ type: shape.type, coordinates: everywhere(shape.coordinates) }));
    }
    shapes.push(...outlines(shape, coordinates));
  }
  if (isLine(tools.path)) shapes.push(toolLine(tools.path, coordinates));
  corners.push(...tools.corners.map(point));
  return {
    [LINES]: tools.lit ? linesLit(tools.lit, coordinates) : drawn([]),
    [AREA]: drawn(areas),
    [SHAPE]: drawn(shapes),
    [MIDPOINTS]: drawn(tools.midpoints.map(point)),
    [CORNERS]: drawn(corners),
  };
}

/** How many map units one screen pixel is now, in the middle of *map*'s view; null before it has a camera and a size. */
function unitsPerPixel(map: any): number | null {
  const p = projectionOf(map, MAP_METRES);
  if (!p) return null;
  const pixels = p.pixels(p.toData(p.width / 2, p.height / 2), 1);
  return Number.isFinite(pixels) && pixels > 0 ? 1 / pixels : null;
}

/** Whether *map* holds the layer *id* now. */
function holds(map: any, id: string): boolean {
  const layers = map?.layerManager?.layers;
  return Array.isArray(layers) && layers.some((layer: any) => layer?.layerInfo?.id === id);
}

/**
 * What a map shows of the tools: its tool layers, each with the text of what
 * it was loaded from, their size, and the feature skipped, with the features
 * its layer hid of its own before (a document's `skippedComps`).
 */
interface Shown {
  loaded: Record<string, string>;
  units: string;
  hidden: { layer: string; key: string; own: number[] } | null;
}

const shownOn = new WeakMap<object, Shown>();

/** The layer *id* of *map*, as autk-map finds it. */
function layerOf(map: any, id: string): any {
  return map?.layerManager?.searchByLayerId?.(id) ?? null;
}

/**
 * The features *layer* hides, by their positions: a vector layer's
 * `skippedIds`, and the set a layer of points keeps to itself.
 */
function skippedBy(layer: any): number[] {
  const ids = layer?.skippedIds ?? layer?._skippedIds;
  return ids && typeof ids[Symbol.iterator] === "function" ? [...(ids as Iterable<number>)] : [];
}

/**
 * Make the layer *id* of *map* hide exactly *positions*: autk-map's
 * `setSkipped` replaces the features a layer hides, a layer of points' among
 * them, and passes over a layer that hides none.
 */
function hideExactly(map: any, id: string, positions: number[]): void {
  if (typeof map?.setSkipped !== "function") return;
  map.setSkipped(id, [...new Set(positions)]);
}

/**
 * Show *tools* on *map*, or none (null): each tool layer added, loaded again
 * when what it draws, or a layer under it, changed, or removed, drawn in the
 * map's highlight at its size on the screen now; and the feature the tools
 * draw skipped in its own layer, beside the features the layer hid of its
 * own, which it hides alone again once the tools draw none. *coordinates* is
 * how the layer worked on becomes the map's (`layerCoordinates`).
 */
export function showMapEditTools(map: any, tools: MapEditTools | null, coordinates: LayerCoordinates): void {
  if (!map || typeof map.loadCollection !== "function") return;
  const was: Shown = shownOn.get(map) ?? { loaded: {}, units: "", hidden: null };
  const now: Shown = { ...was, loaded: { ...was.loaded } };
  try {
    const layers = tools ? toolLayers(tools, coordinates) : null;
    const lowest = TOOL_LAYERS.findIndex((id) => (layers?.[id].text ?? "") !== (was.loaded[id] ?? ""));
    if (lowest >= 0) {
      // The lowest layer that changed and all above it loaded again, bottom to
      // top: autk-map draws the layer loaded last over the others.
      const again = TOOL_LAYERS.slice(lowest);
      for (const id of again) {
        if (holds(map, id)) map.removeLayer(id);
        delete now.loaded[id];
      }
      for (const id of again) {
        const layer = layers?.[id];
        if (!layer?.text) continue;
        map.loadCollection(id, { collection: { type: "FeatureCollection", features: layer.features }, type: STYLE[id].type });
        now.loaded[id] = layer.text;
      }
      now.units = "";
    }
    // Sizes are in map units: a layer loaded takes its type's own, and a zoom changes what a pixel is.
    const units = unitsPerPixel(map);
    const ids = TOOL_LAYERS.filter((id) => now.loaded[id]);
    if (units !== null && ids.length > 0 && units.toPrecision(4) !== now.units) {
      const color = map.style?.getHighlightColor?.();
      for (const id of ids) map.updateRenderInfo(id, { ...(color ? { color } : {}), ...STYLE[id].info(units) });
      now.units = units.toPrecision(4);
    }
    // The feature drawn by the tools, skipped in its layer beside the features
    // the layer hid of its own, taken before the tools first hid one there.
    const hidden = tools?.hidden && tools.hidden.positions.length > 0 ? tools.hidden : null;
    const positions = hidden ? [...new Set(hidden.positions)] : [];
    const hiddenKey = hidden ? `${hidden.layer}:${positions.join(",")}` : null;
    if (hiddenKey !== (was.hidden?.key ?? null)) {
      const kept = was.hidden && hidden && was.hidden.layer === hidden.layer ? was.hidden.own : null;
      if (was.hidden && !kept) hideExactly(map, was.hidden.layer, was.hidden.own);
      if (hidden && hiddenKey) {
        const own = kept ?? skippedBy(layerOf(map, hidden.layer));
        hideExactly(map, hidden.layer, [...own, ...positions]);
        now.hidden = { layer: hidden.layer, key: hiddenKey, own };
      } else {
        now.hidden = null;
      }
    }
  } catch (error) {
    console.warn("[map edits] showing the drawing tools on the map failed:", error);
  }
  if (Object.keys(now.loaded).length === 0 && !now.hidden) shownOn.delete(map);
  else shownOn.set(map, now);
}
