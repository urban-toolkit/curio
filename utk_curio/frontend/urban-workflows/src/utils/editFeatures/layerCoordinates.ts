/**
 * How a layer's coordinates become the map's and back, for the Map Editor
 * node's tools (#662): to find what is under the pointer, to draw on the map,
 * and to store a shape drawn there in the layer's own system. And how a shape
 * that an edit stores in another system gets into its layer's (`placedEdits`).
 *
 * A map draws its layers in one system, where autk-db takes each by PROJ:
 * World Mercator metres (EPSG:3395), unless the map's document sets another. A
 * layer in the map's own system stays as it is here, whatever the system. Any
 * other goes to World Mercator, one in longitude and latitude by the Mercator
 * formula and one in another system through proj4, by its code, and on a map in
 * another system on from there, by that system's own way. A system proj4 does
 * not know, such as a State Plane one, is asked of the server, which has PROJ's
 * whole list, once for the page, and the tools wait for it
 * (`useLayerPlacings`). It comes with places all over the area it is for, as
 * PROJ puts them in World Mercator: where proj4 puts one of them elsewhere, the
 * tools do not work on the layer, and the workbench says so, as it does of a
 * system with no code, which is asked of neither.
 *
 * Only a place the pointer names comes back from the map (`fromMap`). A corner
 * no tool moves keeps the numbers its layer holds: two lines meet where both
 * hold the same ones (`networkTools`), which a way to the map and back would
 * change.
 */
import { useEffect, useMemo, useRef, useSyncExternalStore } from "react";
import proj4 from "proj4";
import { coordinateSystemsApi, type CoordinateSystem } from "../../api/coordinateSystemsApi";
import { systemCode, systemOfLayer } from "../geoCrs";
import type { FeatureEdit, Geometry } from "./editFeatures";
import { crsName, isGeographic } from "./layerModel";
import { DEFAULT_MAP_SYSTEM, fromMercator, mapSystem, onMapSession, toMercator } from "./mapEditBus";

type XY = [number, number];

/** The features of a layer, and the system their coordinates are in. */
type Features = { features?: any[]; crs?: any } | undefined;

/** The way between a layer's coordinates and the map's. A place one of them has none for is not a number. */
export interface LayerCoordinates {
  /** A coordinate of the layer, its x and y, in the system the map draws in. */
  toMap: (xy: XY) => XY;
  /** A place on the map, in the layer's coordinates. */
  fromMap: (xy: XY) => XY;
}

/**
 * What the tools place a layer by: the way between its coordinates and the
 * map's, or why they cannot work on it, in the words the workbench shows.
 * Neither while the server is asked for its system, or for the map's.
 */
export interface LayerPlacing {
  coordinates: LayerCoordinates | null;
  problem: string | null;
}

/** What the page has of a system. */
interface System {
  /** The placing of a layer in it, on a map in World Mercator. */
  placing: LayerPlacing;
  /** Where that is a problem, the placing of any other layer on a map that draws in it. */
  ofMap?: LayerPlacing;
}

/** Longitude and latitude, on a map in World Mercator. */
export const DEGREES: LayerCoordinates = { toMap: toMercator, fromMap: fromMercator };
/** The map's own system, the numbers as they are. */
export const MAP_METRES: LayerCoordinates = { toMap: (xy) => xy, fromMap: (xy) => xy };

const IN_DEGREES: LayerPlacing = { coordinates: DEGREES, problem: null };
const AS_THEY_ARE: LayerPlacing = { coordinates: MAP_METRES, problem: null };
const WAITING: LayerPlacing = { coordinates: null, problem: null };

/** No tools on a layer, for *why* and what to do about it. */
const noTools = (why: string): LayerPlacing => ({ coordinates: null, problem: `The map's tools cannot work on this layer: ${why}` });
/** No tools on a layer in a system, for *why*, nor on another on a map that draws in it, for *whyOfMap*. */
const unplaced = (why: string, whyOfMap: string): System => ({ placing: noTools(why), ofMap: noTools(whyOfMap) });
/** No tools for the system *code* names, which has no way to the map. */
const noWay = (code: string): System => unplaced(
  `Curio cannot place its coordinate system, ${code}, on the map. Change it to EPSG:4326 upstream.`,
  `Curio cannot place the map's coordinate system, ${code}. Set coordinateFormat to EPSG:3395 in the map's document.`,
);

/**
 * EPSG:3395 in PROJ's words, as autk-core names it to proj4. It goes to proj4
 * as text and is never put in proj4's own list of systems, which the page has
 * one of: autk-core refuses to load once that list has another EPSG:3395.
 */
const WORLD_MERCATOR = "+proj=merc +lon_0=0 +k=1 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs";

/** *xy* taken by *step*, one way of a proj4 converter, which throws for a coordinate that is not a finite number. */
function taken(step: (xy: XY) => XY, [x, y]: XY): XY {
  if (!Number.isFinite(x) || !Number.isFinite(y)) return [NaN, NaN];
  const [ax, ay] = step([x, y]);
  return Number.isFinite(ax) && Number.isFinite(ay) ? [ax, ay] : [NaN, NaN];
}

/**
 * *toMap*, taking each corner to the map once. proj4 costs more than the
 * Mercator formula, and a tool places every corner of a network again as the
 * pointer moves: a corner is kept where it was taken, by the array its layer
 * holds it in, which no tool writes into.
 */
function keeping(toMap: (xy: XY) => XY): (xy: XY) => XY {
  const kept = new WeakMap<XY, XY>();
  return (xy) => {
    let at = kept.get(xy);
    if (!at) {
      at = toMap(xy);
      kept.set(xy, at);
    }
    return at;
  };
}

/** The way through proj4 for the coordinates of *system*, a code proj4 knows or a definition. */
function through(system: string | CoordinateSystem["definition"]): LayerCoordinates {
  const between = proj4(system, WORLD_MERCATOR);
  return { toMap: keeping((xy) => taken(between.forward, xy)), fromMap: (xy) => taken(between.inverse, xy) };
}

/**
 * How far the tools may be from what the map draws, in metres on the ground.
 * proj4 moves most datums as PROJ does, within millimetres, and some
 * otherwise, by metres or more: NAD27's, or Italy's in Sardinia alone.
 */
const OFF_AT_MOST = 0.1;

/** How far *at* is from *place* on the ground, in metres: the map's own grow with the latitude. */
const offGround = (at: XY, place: XY): number => Math.hypot(at[0] - place[0], at[1] - place[1]) / Math.cosh(place[1] / 6378137);

/**
 * The way for the system *code* names, by what the server says of it, checked
 * at the server's places, there and back. One that is right goes into proj4's
 * own list, which autk-core reads: a shade pass then takes it (`proj4Has`).
 */
function placedBy(code: string, { definition, places }: CoordinateSystem): System {
  let coordinates: LayerCoordinates | null = null;
  try {
    const way = through(definition);
    const right = places.every(([x, y, mapX, mapY]) => {
      const place: XY = [mapX, mapY];
      return [way.toMap([x, y]), way.toMap(way.fromMap(place))].every((at) => offGround(at, place) <= OFF_AT_MOST);
    });
    if (right && places.length > 0) coordinates = way;
  } catch {
    // proj4 has no projection of that kind.
  }
  if (coordinates) {
    proj4.defs(code, definition);
    return { placing: { coordinates, problem: null } };
  }
  const beside = `coordinate system, ${definition.name} (${code}), they could draw beside its features.`;
  return unplaced(`in its ${beside} Change it to EPSG:4326 upstream.`, `in the map's ${beside} Set coordinateFormat to EPSG:3395 in the map's document.`);
}

/** Each system a layer or a map named so far, by its code, built once for the page. */
const systems = new Map<string, System>([
  ["EPSG:4326", { placing: IN_DEGREES }],
  [DEFAULT_MAP_SYSTEM, { placing: AS_THEY_ARE }],
]);
/** The codes the server was asked for, each once, but for one whose request got no answer. */
const asked = new Set<string>();
const listeners = new Set<() => void>();
/** How often what the page has of a system changed. */
let changes = 0;

function keep(code: string, system: System): void {
  systems.set(code, system);
  changes += 1;
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Whether *code* is a system's code, and no other text, such as what a system with no code calls itself: proj4 and the server are given no other. */
const isCode = (code: string): boolean => systemCode(code) === code;

/** What the page has of the system *code* names: neither a way nor a problem before the server is asked for one proj4 does not know. */
function systemOf(code: string): System {
  const known = systems.get(code);
  if (known) return known;
  const made: System = !isCode(code) ? noWay(code) : { placing: proj4.defs(code) ? { coordinates: through(code), problem: null } : WAITING };
  systems.set(code, made);
  return made;
}

/** Asks the server for the system *code* names, unless the page has it or asked already. */
function learn(code: string): void {
  if (!isCode(code) || asked.has(code) || systemOf(code).placing.coordinates) return;
  asked.add(code);
  keep(code, { placing: WAITING });
  coordinateSystemsApi.read(code).then(
    (system) => keep(code, system ? placedBy(code, system) : noWay(code)),
    () => {
      asked.delete(code);
      const again = `coordinate system, ${code}. Open the layer again to ask once more.`;
      keep(code, unplaced(`the server gave no answer about its ${again}`, `the server gave no answer about the map's ${again}`));
    },
  );
}

/** Whether proj4 has the system *code* names in its list, once the server, asked for one it lacks, has answered. */
export function proj4Has(code: string): Promise<boolean> {
  return new Promise((resolve) => {
    const look = (): void => {
      const { coordinates, problem } = systemOf(code).placing;
      if (!coordinates && problem === null) return;
      end();
      resolve(coordinates !== null);
    };
    const end = subscribe(look);
    learn(code);
    look();
  });
}

/**
 * The placing of *fc*'s features, in the system *code* names, on a map in
 * World Mercator. A layer whose numbers are degrees, in a system the page
 * cannot place, goes by the formula, which is off by no more than that system
 * is from WGS 84.
 */
function placingIn(code: string, fc: Features): LayerPlacing {
  const { placing } = systemOf(code);
  return placing.problem !== null && isGeographic(fc) ? IN_DEGREES : placing;
}

/**
 * What the tools place *fc*'s features by on a map in World Mercator, from the
 * system its shapes are stored in (`crsName`): the same object for every layer
 * in one system.
 */
export const placingOf = (fc: Features): LayerPlacing => placingIn(crsName(fc), fc);

/** The placings on maps that draw in another system than World Mercator, by the layer's system and the map's, each built once. */
const onward = new Map<string, LayerPlacing>();

/**
 * The placing of *fc*'s features, in the system *code* names, on a map that
 * draws in the one *mapCode* names. In the map's own system their numbers are
 * the map's, whatever the page knows of it. On a map in any other than World
 * Mercator they go on from there by the way of the map's system.
 */
function placingOn(code: string, mapCode: string, fc: Features): LayerPlacing {
  if (code === mapCode) return AS_THEY_ARE;
  const layer = placingIn(code, fc);
  if (mapCode === DEFAULT_MAP_SYSTEM || !layer.coordinates) return layer;
  const { placing: map, ofMap } = systemOf(mapCode);
  if (!map.coordinates) return ofMap ?? map;
  const [there, on] = [layer.coordinates, map.coordinates];
  const both = `${layer === IN_DEGREES ? "EPSG:4326" : code} ${mapCode}`;
  const made = onward.get(both) ?? {
    coordinates: { toMap: keeping((xy) => on.fromMap(there.toMap(xy))), fromMap: (xy: XY) => there.fromMap(on.toMap(xy)) },
    problem: null,
  };
  onward.set(both, made);
  return made;
}

/**
 * What the tools place *fc*'s features by on each of the maps *mapIds*, in
 * their order, for a component: the same list while what is in it is the same.
 * It asks the server for a system the page does not have and renders again with
 * its answer, but asks nothing for a map whose own system the layer is in.
 * *opened* names the layer the tools are to work on, or is null where they work
 * on none, and nothing is asked. A request that got no answer is made again as
 * a layer is opened.
 */
export function useLayerPlacings(fc: Features, opened: string | null, mapIds: readonly string[]): LayerPlacing[] {
  const code = useMemo(() => crsName(fc), [fc]);
  const kept = useRef<LayerPlacing[]>([]);
  const placings = useSyncExternalStore(
    (listener) => {
      const ends = [subscribe(listener), ...mapIds.map((mapId) => onMapSession(mapId, listener))];
      return () => ends.forEach((end) => end());
    },
    () => {
      const now = mapIds.map((mapId) => placingOn(code, mapSystem(mapId), fc));
      if (now.length !== kept.current.length || now.some((placing, i) => placing !== kept.current[i])) kept.current = now;
      return kept.current;
    },
  );
  const mapCodes = mapIds.map(mapSystem);
  useEffect(() => {
    if (opened === null) return;
    for (const mapCode of mapCodes) if (mapCode !== code) [code, mapCode].forEach(learn);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [code, opened, mapCodes.join()]);
  return placings;
}

/** The system the shape of *edit* was drawn in: its own `crs`, else *crs*, the node's; null with no shape, or none a code names. */
const drawnIn = (edit: FeatureEdit, crs?: string): string | null => (edit.geometry ? systemCode(edit.crs ?? crs) : null);

/**
 * The system the map reads the layer *fc* in, by its `crs`, else by its
 * numbers, or for one with no features yet by the first shape *edits* give it.
 * Null with no shape to place, and for a layer Autark draws in no map.
 */
function systemWith(fc: Features, edits: readonly FeatureEdit[]): string | null {
  const first = edits.find((edit) => edit.geometry && edit.enabled !== false)?.geometry;
  if (!fc || !first) return null;
  const { format, problem } = systemOfLayer({ ...fc, features: fc.features?.length ? fc.features : [{ geometry: first }] }, "");
  return problem === null ? format : null;
}

/** *geometry* with each corner taken by *way*, what it holds after its x and y kept; null when one has no place there. */
function moved(geometry: Geometry, way: (xy: XY) => XY): Geometry | null {
  let placed = true;
  const walk = (value: any[]): any[] => {
    if (typeof value[0] !== "number") return value.map(walk);
    const at = way(value as XY);
    placed = placed && at.every(Number.isFinite);
    return [...at, ...value.slice(2)];
  };
  const coordinates = walk(geometry.coordinates);
  return placed ? { ...geometry, coordinates } : null;
}

/**
 * *edits* of the layer *fc*, each shape in the system the map reads the layer
 * in: one drawn in another is moved there, as a run moves it (`_placed` in
 * `feature_edits.py`). An edit whose shape has no way there, or no place, such
 * as one at a latitude past 90, is left out, since its shape would lie
 * elsewhere. The same list when no shape moves.
 */
export function placedEdits(edits: readonly FeatureEdit[], fc: Features, crs?: string): readonly FeatureEdit[] {
  const system = systemWith(fc, edits);
  const moves = (edit: FeatureEdit): boolean => ![null, system].includes(drawnIn(edit, crs));
  if (system === null || !edits.some(moves)) return edits;
  const into = placingIn(system, fc).coordinates;
  return edits.flatMap((edit) => {
    if (!moves(edit)) return [edit];
    const from = placingIn(drawnIn(edit, crs)!, { features: [{ geometry: edit.geometry }] }).coordinates;
    const nowhere = ([, y]: XY): boolean => from === DEGREES && Math.abs(y) > 90;
    const geometry = from && into ? moved(edit.geometry!, (xy) => (nowhere(xy) ? [NaN, NaN] : into.fromMap(from.toMap(xy)))) : null;
    return geometry ? [{ ...edit, geometry }] : [];
  });
}

/** The systems `placedEdits` has to have for *edits* of *fc*, and the page does not: `proj4Has` asks for them. */
export function systemsToLearn(edits: readonly FeatureEdit[], fc: Features, crs?: string): string[] {
  const system = systemWith(fc, edits);
  const others = edits.map((edit) => drawnIn(edit, crs)).filter((code): code is string => code !== null && code !== system);
  return system === null || others.length === 0 ? [] : [...new Set([system, ...others])].filter((code) => !systemOf(code).placing.coordinates);
}

/** `placedEdits` for a component: again once the server has said what it knows of a system they name. */
export function usePlacedEdits(edits: readonly FeatureEdit[], fc: Features, crs?: string): readonly FeatureEdit[] {
  const known = useSyncExternalStore(subscribe, () => changes);
  useEffect(() => systemsToLearn(edits, fc, crs).forEach(learn), [edits, fc, crs]);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  return useMemo(() => placedEdits(edits, fc, crs), [edits, fc, crs, known]);
}
