/**
 * Working out the coordinate reference system of data arriving from geopandas.
 *
 * What a table's `crs` names is read in one way, `systemCode`. Two consumers
 * want different answers from the rest of the evidence, so it is gathered here
 * once:
 *
 * - **Autark** wants a `coordinateFormat` for autk-db's `loadGeojson`, or to
 *   say why it cannot place the table (`systemOfLayer`).
 * - **the Vega-Lite node** only needs to know *projected or not*, to choose
 *   between `{type:'identity', reflectY:true}` and `{type:'mercator'}`.
 *
 * The order matters. The name `parseOutput` re-injects is the only reliable
 * signal, but JavaScript has no table of systems, so whether a code is in
 * degrees can only be resolved *positively*: 4326 is known geographic, and
 * anything else has to fall through to the coordinate-magnitude heuristic
 * rather than be guessed at. 4269 (NAD83) is geographic and 3857 is not, and
 * nothing in the number itself says which.
 *
 * Kept pure, with no `vega` / `vega-lite` import, so it is testable under jest
 * -- see the note in `vegaSpecSizing.ts`. The rule itself is in
 * `autkDataCompile.ts`, whose code for the sandbox runs it too.
 */

import { firstCoordinate, layerSystem, systemCode } from "../adapters/node/autkDataCompile";

export { firstCoordinate, systemCode };

export type GeoCrs = {
  /** The EPSG code when the payload declared one, else null. */
  epsg: number | null;
  /** True when coordinates are in a projected (planar) system, not lon/lat. */
  projected: boolean;
};

/** Parse an EPSG code out of a CRS name, e.g. `urn:ogc:def:crs:EPSG::3395`. */
export function epsgFromCrsName(crsName: string | undefined | null): number | null {
  const code = /^EPSG:(\d+)$/.exec(systemCode(crsName) ?? "");
  return code ? Number(code[1]) : null;
}

/**
 * Decide whether a set of geometries is in projected coordinates.
 *
 * `sampleGeometries` are GeoJSON geometry objects (or anything
 * `firstCoordinate` can walk). Taking geometries rather than a
 * FeatureCollection is what lets a plain DataFrame carrying shapely objects,
 * or a frame with no declared CRS at all, still pick a sensible projection.
 */
export function detectCrs(
  crsName: string | undefined | null,
  sampleGeometries: any[],
): GeoCrs {
  const epsg = epsgFromCrsName(crsName);
  // Nothing says otherwise: lon/lat. Note this is where a projected CRS with
  // small coordinates near its false origin is misread -- strictly better than
  // the previous behaviour, which rendered nothing at all.
  const features = (Array.isArray(sampleGeometries) ? sampleGeometries : []).map((geometry) => ({ geometry }));
  return { epsg, projected: epsg !== 4326 && detectCoordinateFormat({ features }) !== "EPSG:4326" };
}

/**
 * How autk-db places the FeatureCollection *fc* of the layer *layer*: its
 * `coordinateFormat`, the code its `crs` names, else what its numbers say, and
 * why Autark cannot place it, in words, or null when it can.
 *
 * `EPSG:3395` as the stand-in for "projected" is autk-local and means nothing
 * to the Vega path.
 */
export function systemOfLayer(fc: any, layer: string): { format: string; problem: string | null } {
  return layerSystem(fc, layer, systemCode, firstCoordinate);
}

/** The `coordinateFormat` of *fc*, whether or not Autark can place it. */
export function detectCoordinateFormat(fc: any): string {
  return systemOfLayer(fc, "").format;
}

/** The systems in metres Autark draws a map in: World Mercator, Web Mercator and the zones of UTM. */
const IN_METRES = /^EPSG:(3395|3857|32[67](0[1-9]|[1-5]\d|60))$/;

/**
 * What *format*, a `coordinateFormat`, measures in, for a table whose shapes
 * are *features*: `metres` for a system in metres Autark draws a map in,
 * `degrees` for longitude and latitude, which a code JavaScript does not know
 * is told by its numbers, and null for any other system, in metres or not.
 */
export function unitOf(format: string, features: any): "metres" | "degrees" | null {
  if (IN_METRES.test(format)) return "metres";
  return /^EPSG:(4326|4269)$/.test(format) || detectCoordinateFormat({ features }) === "EPSG:4326" ? "degrees" : null;
}

/** Whether *format* is a zone of UTM, whose unit is a metre on the ground. */
export const isUtmZone = (format: string): boolean => /^EPSG:32[67](0[1-9]|[1-5]\d|60)$/.test(format);

/** How long half the equator is in World and Web Mercator, in their metres. */
const HALF_THE_EQUATOR = 20037508.342789244;

/**
 * A place of World or Web Mercator (*format*) in degrees: its longitude, and
 * its latitude on a sphere, a fifth of a degree off at most and on its side of
 * the equator, which is all `utmZoneAt` asks. None for any other system.
 */
export function mercatorDegrees(format: string, [x, y]: readonly number[]): [number, number] | undefined {
  if (!/^EPSG:(3395|3857)$/.test(format)) return undefined;
  return [(x / HALF_THE_EQUATOR) * 180, (Math.atan(Math.sinh((y / HALF_THE_EQUATOR) * Math.PI)) * 180) / Math.PI];
}

/** The zone of UTM at a longitude and a latitude, as an EPSG code. */
export function utmZoneAt([lon, lat]: readonly number[]): string {
  const zone = Math.min(60, Math.max(1, Math.floor((lon + 180) / 6) + 1));
  return `EPSG:${lat < 0 ? 327 : 326}${String(zone).padStart(2, "0")}`;
}

/** The `coordinateFormat` the layer *layer* loads with. Throws why Autark cannot place it. */
export function coordinateFormatOf(fc: any, layer: string): string {
  const { format, problem } = systemOfLayer(fc, layer);
  if (problem !== null) throw new Error(problem);
  return format;
}
