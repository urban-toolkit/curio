/**
 * The drawing tools a Map Editor node lends the Autark maps it feeds and is
 * linked to (#662).
 *
 * The Map Editor node is the panel: its layers, the action, the forms and
 * the edit log. A map is where features are drawn and reshaped. They meet
 * here, by the map's node id and the Map Editor node's:
 *
 * - the Map Editor node publishes a session (`publishMapSession`) while an
 *   action is under way: the layer being worked on, as the map names it, and
 *   its features as the log leaves them, the mode of the action, the shape
 *   being drawn, and what a shape drawn or reshaped on the map becomes;
 * - the Autark node registers each map it draws (`registerEditMap`), whose
 *   camera and origin the work on it (`MapEditPointer`) reads, and where
 *   it draws a feature, which its layer skips while the drawing tools, layers
 *   of the map itself (`mapEditLayers`), draw it reshaped or moved;
 * - the work on a map says back what it has come to (`reportMapEdit`): how
 *   many points the shape being drawn has, how to end it, and why the last
 *   gesture was refused. The node's forms show it (`workbenchParts`). It is
 *   apart from the session, which holds the layer's features: published again
 *   at every point, it would draw the tools and read the features again.
 *
 * Picks are not here: a pick on the map is the map's selection, which the
 * interaction edge carries to the Map Editor node, as a selection crosses
 * between two views, and what the node picks, or a rule matches, comes back
 * the same way (`providers/flow/useInteractions`). The edits reach the map on
 * the data edge (`mapEditsPreview`).
 */
import { useSyncExternalStore } from "react";
import type { SelectionId } from "../references/selectionTags";
import type { ReshapeGesture } from "./areaCheck";
import type { Geometry } from "./editFeatures";
import type { LayerCoordinates } from "./layerCoordinates";
import type { EditedFeature, GeometryKind } from "./layerModel";
import type { LinePlace } from "./networkTools";

/**
 * What a click on the map does: pick, draw, reshape or move the picked
 * feature, and on a layer of lines split the picked line (split), pick every
 * line that meets at a corner (corner) or every line with a corner in a box
 * (box) (`networkTools`).
 */
export type MapEditMode = "select" | "draw" | "reshape" | "move" | "split" | "corner" | "box";

export interface MapEditActive {
  /** The table the map draws the layer under. */
  table: string;
  label: string;
  kind: GeometryKind;
  /** What one feature is called: "road". */
  noun: string;
  mode: MapEditMode;
  /** Picks by a rule: what the node selects is what the rule matches, outlined as about to change. */
  rule?: boolean;
  /** The layer's features as the log leaves them. */
  features: EditedFeature[];
  /** The shape drawn but not yet added. */
  draft?: Geometry | null;
  /** Drawing a line: its two ends snap to the corners of the layer's lines near them (Snap ends to corners). */
  snap?: boolean;
  /** How the layer's coordinates become the map's and back (`layerCoordinates`). */
  coordinates: LayerCoordinates;
  /** The column a feature's id is read from, which a pick names it by. */
  key?: string;
}

/**
 * One row of the picked feature, as the session's features hold it, and the
 * shape the map's tools gave it. A feature of several rows, as an OSM
 * building of several parts is, changes part by part (`featureParts`).
 */
export interface ReshapedPart {
  row: EditedFeature;
  geometry: Geometry;
}

export interface MapEditSession {
  interactionId: string;
  /** Show only this layer: the table the map keeps drawing, hiding its others. */
  solo?: string | null;
  active: MapEditActive | null;
  /**
   * A shape drawn on the map, with the row the click that picked the feature
   * landed on, if any: the part a new part of it joins. Returns why it is
   * refused, the words the node then shows, when it makes an area autk-db
   * would refuse (`areaCheck`); then nothing is added. Null otherwise.
   */
  onDrawn: (geometry: Geometry, pickedRow?: EditedFeature | null) => string | null;
  /**
   * New shapes for rows of the picked feature, made in one gesture (*how*):
   * one change. Returns why they are refused, the words the node then shows,
   * when the gesture makes one autk-db would refuse, which it was not before
   * (`areaCheck`); then nothing is written. Null otherwise.
   */
  onReshape: (parts: ReshapedPart[], how?: ReshapeGesture) => string | null;
  /**
   * The picked line split at *place*, on its row *row*: one change. Returns
   * why it is refused, the words the node then shows, where it does not split
   * (at an end of the line); null otherwise.
   */
  onSplit?: (row: EditedFeature, place: LinePlace) => string | null;
}

/** What the work on a map has come to, for the Map Editor node whose session the map shows. */
export interface MapEditReport {
  /** That node: of two that edit one map, the one that published last. */
  interactionId: string;
  /** How many points the shape being drawn has. */
  points: number;
  /** Ends the shape being drawn, as a double-click on the map does. */
  finish: () => void;
  /** Why the last gesture was refused, until a press on the map, Backspace or Esc while drawing, or a change of mode. */
  refusal: string | null;
}

/** Each map's sessions, by the Map Editor node that published each, the latest last. */
const sessions = new Map<string, Map<string, MapEditSession>>();
const maps = new Map<string, any>();
// What each map registered held when it was registered: where it draws its
// layers from, and its layers (`editMapOrigin`, `editMapLayer`).
const drawn = new WeakMap<object, { origin: [number, number] | null; layers: any[] }>();
/** The system each map draws in whose document sets one, by its code in capitals, as `EPSG:3857`. */
const systems = new Map<string, string>();
/** The system a map draws in whose document sets none: autk-db's own, World Mercator. */
export const DEFAULT_MAP_SYSTEM = "EPSG:3395";
const layerIds = new Map<string, (table: string) => string>();
const featurePositions = new Map<string, (table: string, key: string, id: SelectionId) => Promise<number[]>>();
const listeners = new Map<string, Set<() => void>>();
/** What each map worked on says, the map worked on last at the end. */
const reports = new Map<string, MapEditReport>();
const reportListeners = new Set<() => void>();

function notify(mapId: string) {
  for (const listener of listeners.get(mapId) ?? []) listener();
}

function notifyReports() {
  for (const listener of reportListeners) listener();
}

/**
 * Publish, or with null take back, the session the Map Editor node
 * *nodeId* edits *mapId* with. A node takes back its own session only: a map
 * two nodes feed keeps the other's.
 */
export function publishMapSession(mapId: string, nodeId: string, session: MapEditSession | null): void {
  const mine = sessions.get(mapId) ?? new Map<string, MapEditSession>();
  if (session === null) {
    if (!mine.has(nodeId)) return;
    mine.delete(nodeId);
  } else {
    // The latest published is the one the map shows.
    mine.delete(nodeId);
    mine.set(nodeId, session);
  }
  if (mine.size > 0) sessions.set(mapId, mine);
  else sessions.delete(mapId);
  notify(mapId);
}

/** The session *mapId* is edited with now: the latest a Map Editor node published. */
export function mapSession(mapId: string): MapEditSession | undefined {
  const mine = sessions.get(mapId);
  return mine ? [...mine.values()].at(-1) : undefined;
}

/**
 * Say, or with null take back, what the work on *mapId* has come to. A new
 * refusal makes its map the one worked on last: Enter ends the shape drawn on
 * every map the node edits, and the one refused may not be the last pressed.
 */
export function reportMapEdit(mapId: string, report: MapEditReport | null): void {
  const before = reports.get(mapId);
  if (report) {
    if (report.refusal && report.refusal !== before?.refusal) reports.delete(mapId);
    reports.set(mapId, report);
  } else if (!reports.delete(mapId)) return;
  notifyReports();
}

/** A press on *mapId* makes it the map worked on last. */
export function mapPressed(mapId: string): void {
  const report = reports.get(mapId);
  if (!report) return;
  reports.delete(mapId);
  reports.set(mapId, report);
  notifyReports();
}

/**
 * The autk map *mapId* drew last, for the work on it: with the id it gives
 * the layer that draws a table (*layerIdOf*), and where in that layer it
 * draws the rows of a feature, by its id column (*positionsOf*, once the map
 * has read back the rows it drew), and the system it draws in when its
 * document sets one (*system*, a workspace's `coordinateFormat`).
 */
export function registerEditMap(
  mapId: string,
  map: any,
  layerIdOf?: (table: string) => string,
  positionsOf?: (table: string, key: string, id: SelectionId) => Promise<number[]>,
  system?: string,
): void {
  if (map) maps.set(mapId, map);
  else maps.delete(mapId);
  if (map && system) systems.set(mapId, system.trim().toUpperCase());
  else systems.delete(mapId);
  if (map && typeof map === "object") {
    const origin = originNow(map);
    // A map registered again once a draw replaced it keeps what it held.
    if (origin || !drawn.has(map)) drawn.set(map, { origin, layers: layersNow(map) });
  }
  if (map && layerIdOf) layerIds.set(mapId, layerIdOf);
  else layerIds.delete(mapId);
  if (map && positionsOf) featurePositions.set(mapId, positionsOf);
  else featurePositions.delete(mapId);
  notify(mapId);
}

export function editMap(mapId: string): any {
  return maps.get(mapId);
}

/** The maps a redraw is to replace, each on the page as it is until then. */
const leaving = new WeakSet<object>();

/** Say that a redraw is to replace *map*: what is drawn on it, the tools too, goes with it. */
export function leaveEditMap(map: any): void {
  if (map && typeof map === "object") leaving.add(map);
}

/** Whether a redraw is to replace *map* (`leaveEditMap`). */
export function isLeavingEditMap(map: any): boolean {
  return !!map && typeof map === "object" && leaving.has(map);
}

/** The origin *map*'s layer manager holds now, or null when it holds none. */
function originNow(map: any): [number, number] | null {
  try {
    const manager = map?.layerManager;
    if (!manager || manager.hasOrigin === false) return null;
    const origin = manager.origin;
    return origin ? [Number(origin[0]), Number(origin[1])] : null;
  } catch {
    return null;
  }
}

/** The layers *map*'s layer manager holds now. */
function layersNow(map: any): any[] {
  try {
    const layers = map?.layerManager?.layers;
    return Array.isArray(layers) ? [...layers] : [];
  } catch {
    return [];
  }
}

/**
 * What *map* held when it was registered, once its layer manager let it go.
 * autk-map 5's destroy clears the layer manager, its origin and its layers,
 * as the next draw starts, and the node works on the map that draw
 * replaces until the draw registers its own, so a click meanwhile still
 * lands. A map that still draws has an origin.
 */
function heldWhenCleared(map: any): { origin: [number, number] | null; layers: any[] } | undefined {
  if (!map || typeof map !== "object" || originNow(map)) return undefined;
  return drawn.get(map);
}

/** Where *map* draws its layers from: its layer manager's origin, or the one it had before it was destroyed. */
export function editMapOrigin(map: any): [number, number] | null {
  return originNow(map) ?? heldWhenCleared(map)?.origin ?? null;
}

/** *map*'s layer whose id is *id*, as its layer manager finds it, or as it was before the map was destroyed. */
export function editMapLayer(map: any, id: string): any {
  let layer: any;
  try {
    layer = map?.layerManager?.searchByLayerId?.(id);
  } catch {
    layer = undefined;
  }
  return layer ?? heldWhenCleared(map)?.layers.find((one) => one?.layerInfo?.id === id) ?? null;
}

/** The id *mapId*'s map gives the layer that draws *table* (a titled layer goes by its title). */
export function editMapLayerId(mapId: string, table: string): string {
  return layerIds.get(mapId)?.(table) ?? table;
}

/**
 * Where *mapId*'s map draws the rows of *table* whose column *key* holds *id*:
 * their positions in the layer that draws it, none when the map does not say.
 */
export function editMapPositions(mapId: string, table: string, key: string, id: SelectionId): Promise<number[]> {
  return featurePositions.get(mapId)?.(table, key, id) ?? Promise.resolve([]);
}

function subscribe(mapId: string, listener: () => void): () => void {
  const set = listeners.get(mapId) ?? new Set();
  set.add(listener);
  listeners.set(mapId, set);
  return () => set.delete(listener);
}

/** The session and map of *mapId*, read in a component; it renders again when either changes. */
export function useMapEdit(mapId: string): { session: MapEditSession | undefined; map: any } {
  const session = useSyncExternalStore(
    (listener) => subscribe(mapId, listener),
    () => mapSession(mapId),
    () => undefined,
  );
  const map = useSyncExternalStore(
    (listener) => subscribe(mapId, listener),
    () => maps.get(mapId),
    () => undefined,
  );
  return { session, map };
}

/** The code of the system *mapId*'s map draws in: the one its document sets, else autk-db's own. */
export const mapSystem = (mapId: string): string => systems.get(mapId) ?? DEFAULT_MAP_SYSTEM;

/** Subscribe to *mapId*'s session, and to the map it draws, outside React. */
export function onMapSession(mapId: string, listener: () => void): () => void {
  return subscribe(mapId, listener);
}

function subscribeReports(listener: () => void): () => void {
  reportListeners.add(listener);
  return () => reportListeners.delete(listener);
}

/** What the maps the Map Editor node *nodeId* edits say, the map worked on last at the end. */
const reportsTo = (nodeId: string): MapEditReport[] => [...reports.values()].filter((report) => report.interactionId === nodeId);

/** The shape being drawn for the Map Editor node *nodeId*: of the maps with a point placed, the one worked on last. */
export function useShapeDrawn(nodeId: string): MapEditReport | undefined {
  return useSyncExternalStore(subscribeReports, () => reportsTo(nodeId).filter((report) => report.points > 0).at(-1));
}

/** Why the last gesture of the Map Editor node *nodeId* was refused, on the map worked on last; null when it was not. */
export function useMapRefusal(nodeId: string): string | null {
  return useSyncExternalStore(subscribeReports, () => reportsTo(nodeId).at(-1)?.refusal ?? null);
}

// World Mercator (EPSG:3395), the projection autk-db draws every layer in: what
// a longitude-latitude coordinate is on the map, and back, unless the map's
// document sets another system (`mapSystem`).
const A = 6378137;
const E = 0.0818191908426215;

export function toMercator([lon, lat]: [number, number]): [number, number] {
  const phi = (Math.max(-89.9, Math.min(89.9, lat)) * Math.PI) / 180;
  const sin = Math.sin(phi);
  const y = A * Math.log(Math.tan(Math.PI / 4 + phi / 2) * Math.pow((1 - E * sin) / (1 + E * sin), E / 2));
  return [(A * lon * Math.PI) / 180, y];
}

export function fromMercator([x, y]: [number, number]): [number, number] {
  const t = Math.exp(-y / A);
  let phi = Math.PI / 2 - 2 * Math.atan(t);
  for (let i = 0; i < 8; i += 1) {
    const sin = Math.sin(phi);
    phi = Math.PI / 2 - 2 * Math.atan(t * Math.pow((1 - E * sin) / (1 + E * sin), E / 2));
  }
  return [((x / A) * 180) / Math.PI, (phi * 180) / Math.PI];
}
