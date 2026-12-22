/**
 * How a layer's coordinates become the map's and back, for the Map Editor
 * node's tools (#662): to find what is under the pointer, to draw on the map,
 * and to store a shape drawn there in the layer's own system.
 *
 * The map draws every layer in World Mercator metres (EPSG:3395), where
 * autk-db takes it by PROJ. Here a layer in longitude and latitude goes by the
 * Mercator formula, one in those metres stays as it is, and one in any other
 * EPSG system goes through proj4.
 *
 * Only a place the pointer names comes back from the map (`fromMap`). A corner
 * no tool moves keeps the numbers its layer holds: two lines meet where both
 * hold the same ones (`networkTools`), which a way to the map and back would
 * change.
 */
import proj4 from "proj4";
import { crsName, isGeographic } from "./layerModel";
import { fromMercator, toMercator } from "./mapEditBus";

type XY = [number, number];

/** The way between a layer's coordinates and the map's. A place one of them has none for is not a number. */
export interface LayerCoordinates {
  /** A coordinate of the layer, its x and y, in the map's World Mercator metres. */
  toMap: (xy: XY) => XY;
  /** A place on the map, in the layer's coordinates. */
  fromMap: (xy: XY) => XY;
}

/** What the tools place a layer by: the way between its coordinates and the map's, or why they cannot work on it, in the words the workbench shows. */
export interface LayerPlacing {
  coordinates: LayerCoordinates | null;
  problem: string | null;
}

/** Longitude and latitude. */
export const DEGREES: LayerCoordinates = { toMap: toMercator, fromMap: fromMercator };
/** The map's own metres, the numbers as they are. */
export const MAP_METRES: LayerCoordinates = { toMap: (xy) => xy, fromMap: (xy) => xy };

const IN_DEGREES: LayerPlacing = { coordinates: DEGREES, problem: null };
const IN_MAP_METRES: LayerPlacing = { coordinates: MAP_METRES, problem: null };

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
 * The way through proj4 for the coordinates of *system*, a code proj4 knows.
 * proj4 costs more than the Mercator formula, and a tool places every corner
 * of a network again as the pointer moves: a corner is taken to the map once
 * and kept, by the array its layer holds it in, which no tool writes into.
 */
function through(system: string): LayerCoordinates {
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

/** Each EPSG system a layer named so far, by its code, built once for the page. */
const systems = new Map<string, LayerPlacing>();

function systemOf(code: string): LayerPlacing {
  const known = systems.get(code);
  if (known) return known;
  const made: LayerPlacing = proj4.defs(code)
    ? { coordinates: through(code), problem: null }
    : { coordinates: null, problem: `The map's tools cannot work on this layer: Curio cannot place its coordinate system, ${code}, on the map. Change it to EPSG:4326 upstream.` };
  systems.set(code, made);
  return made;
}

/**
 * What the tools place *fc*'s features by, from the system its shapes are
 * stored in (`crsName`): the same object for every layer in one system. A
 * layer whose numbers are degrees, in a system the page cannot place, goes by
 * the formula, which is off by no more than that system is from WGS 84.
 */
export function placingOf(fc: { features?: any[]; crs?: any } | undefined): LayerPlacing {
  const code = crsName(fc);
  if (code === "EPSG:4326") return IN_DEGREES;
  if (code === "EPSG:3395") return IN_MAP_METRES;
  const placing = systemOf(code);
  return placing.problem !== null && isGeographic(fc) ? IN_DEGREES : placing;
}
