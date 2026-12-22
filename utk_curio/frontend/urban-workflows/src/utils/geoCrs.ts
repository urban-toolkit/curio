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

/** The `coordinateFormat` the layer *layer* loads with. Throws why Autark cannot place it. */
export function coordinateFormatOf(fc: any, layer: string): string {
  const { format, problem } = systemOfLayer(fc, layer);
  if (problem !== null) throw new Error(problem);
  return format;
}
