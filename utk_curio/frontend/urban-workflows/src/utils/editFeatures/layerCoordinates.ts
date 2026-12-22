/**
 * How a layer's coordinates become the map's and back, for the Map Editor
 * node's tools (#662): to find what is under the pointer, to draw on the map,
 * and to store a shape drawn there in the layer's own system.
 *
 * The map draws every layer in World Mercator metres (EPSG:3395), where
 * autk-db takes it by PROJ. Here a layer in longitude and latitude goes by the
 * Mercator formula, one in those metres stays as it is, and one in any other
 * EPSG system goes through proj4. A system proj4 does not know, such as a
 * State Plane one, is asked of the server, which has PROJ's whole list, once
 * for the page, and the tools wait for it (`useLayerPlacing`). It comes with
 * places all over the area it is for, as PROJ puts them on the map: where
 * proj4 puts one of them elsewhere, the tools do not work on the layer, and
 * the workbench says so.
 *
 * Only a place the pointer names comes back from the map (`fromMap`). A corner
 * no tool moves keeps the numbers its layer holds: two lines meet where both
 * hold the same ones (`networkTools`), which a way to the map and back would
 * change.
 */
import { useEffect, useMemo, useSyncExternalStore } from "react";
import proj4 from "proj4";
import { coordinateSystemsApi, type CoordinateSystem } from "../../api/coordinateSystemsApi";
import { crsName, isGeographic } from "./layerModel";
import { fromMercator, toMercator } from "./mapEditBus";

type XY = [number, number];

/** The features of a layer, and the system their coordinates are in. */
type Features = { features?: any[]; crs?: any } | undefined;

/** The way between a layer's coordinates and the map's. A place one of them has none for is not a number. */
export interface LayerCoordinates {
  /** A coordinate of the layer, its x and y, in the map's World Mercator metres. */
  toMap: (xy: XY) => XY;
  /** A place on the map, in the layer's coordinates. */
  fromMap: (xy: XY) => XY;
}

/**
 * What the tools place a layer by: the way between its coordinates and the
 * map's, or why they cannot work on it, in the words the workbench shows.
 * Neither while the server is asked for its system.
 */
export interface LayerPlacing {
  coordinates: LayerCoordinates | null;
  problem: string | null;
}

/** Longitude and latitude. */
export const DEGREES: LayerCoordinates = { toMap: toMercator, fromMap: fromMercator };
/** The map's own metres, the numbers as they are. */
export const MAP_METRES: LayerCoordinates = { toMap: (xy) => xy, fromMap: (xy) => xy };

const IN_DEGREES: LayerPlacing = { coordinates: DEGREES, problem: null };
const WAITING: LayerPlacing = { coordinates: null, problem: null };

/** No tools on a layer, for *why* and what to do about it. */
const noTools = (why: string): LayerPlacing => ({ coordinates: null, problem: `The map's tools cannot work on this layer: ${why}` });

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
 * The way through proj4 for the coordinates of *system*, a code proj4 knows or
 * a definition. proj4 costs more than the Mercator formula, and a tool places
 * every corner of a network again as the pointer moves: a corner is taken to
 * the map once and kept, by the array its layer holds it in, which no tool
 * writes into.
 */
function through(system: string | CoordinateSystem["definition"]): LayerCoordinates {
  const between = proj4(system, WORLD_MERCATOR);
  const kept = new WeakMap<XY, XY>();
  return {
    toMap: (xy) => {
      let at = kept.get(xy);
      if (!at) {
        at = taken(between.forward, xy);
        kept.set(xy, at);
      }
      return at;
    },
    fromMap: (xy) => taken(between.inverse, xy),
  };
}

/**
 * How far the tools may be from what the map draws, in metres on the ground.
 * proj4 moves most datums as PROJ does, within millimetres, and some
 * otherwise, by metres or more: NAD27's, or Italy's in Sardinia alone.
 */
const OFF_AT_MOST = 0.1;

/** How far *at* is from *place* on the ground, in metres: the map's own grow with the latitude. */
const offGround = (at: XY, place: XY): number => Math.hypot(at[0] - place[0], at[1] - place[1]) / Math.cosh(place[1] / 6378137);

/** The way for the system *code* names, by what the server says of it, checked at the server's places, there and back. */
function placedBy(code: string, { definition, places }: CoordinateSystem): LayerPlacing {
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
  if (coordinates) return { coordinates, problem: null };
  return noTools(`in its coordinate system, ${definition.name} (${code}), they could draw beside its features. Change it to EPSG:4326 upstream.`);
}

/** Each EPSG system a layer named so far, by its code, built once for the page. */
const systems = new Map<string, LayerPlacing>([
  ["EPSG:4326", IN_DEGREES],
  ["EPSG:3395", { coordinates: MAP_METRES, problem: null }],
]);
/** The codes the server was asked for, each once, but for one whose request got no answer. */
const asked = new Set<string>();
const listeners = new Set<() => void>();

function keep(code: string, placing: LayerPlacing): void {
  systems.set(code, placing);
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function systemOf(code: string): LayerPlacing {
  const known = systems.get(code);
  if (known) return known;
  if (!proj4.defs(code)) return WAITING;
  const made: LayerPlacing = { coordinates: through(code), problem: null };
  systems.set(code, made);
  return made;
}

/** Asks the server for the system *code* names, unless the page has it or asked already. */
function learn(code: string): void {
  if (asked.has(code) || systemOf(code).coordinates) return;
  asked.add(code);
  keep(code, WAITING);
  coordinateSystemsApi.read(code).then(
    (system) => keep(code, system ? placedBy(code, system) : noTools(`Curio cannot place its coordinate system, ${code}, on the map. Change it to EPSG:4326 upstream.`)),
    () => {
      asked.delete(code);
      keep(code, noTools(`the server gave no answer about its coordinate system, ${code}. Open the layer again to ask once more.`));
    },
  );
}

/**
 * The placing of *fc*'s features in the system *code* names. A layer whose
 * numbers are degrees, in a system the page cannot place, goes by the formula,
 * which is off by no more than that system is from WGS 84.
 */
function placingIn(code: string, fc: Features): LayerPlacing {
  const placing = systemOf(code);
  return placing.problem !== null && isGeographic(fc) ? IN_DEGREES : placing;
}

/**
 * What the tools place *fc*'s features by, from the system its shapes are
 * stored in (`crsName`): the same object for every layer in one system.
 */
export const placingOf = (fc: Features): LayerPlacing => placingIn(crsName(fc), fc);

/**
 * `placingOf` *fc*, for a component, which asks the server for a system the
 * page does not have and renders again with its answer. *opened* names the
 * layer the tools are to work on, or is null where they work on none, and
 * nothing is asked. A request that got no answer is made again as a layer is
 * opened.
 */
export function useLayerPlacing(fc: Features, opened: string | null): LayerPlacing {
  const code = useMemo(() => crsName(fc), [fc]);
  const placing = useSyncExternalStore(subscribe, () => placingIn(code, fc));
  useEffect(() => {
    if (opened !== null) learn(code);
  }, [code, opened]);
  return placing;
}
