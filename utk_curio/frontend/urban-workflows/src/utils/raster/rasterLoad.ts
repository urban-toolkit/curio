/**
 * How an Autark node loads a raster: at its own size, never blended.
 *
 * autk-db's `loadGeoTiff` reads the whole image and, past `maxRasterCells`
 * (one million by default), shrinks it with bilinear resampling, which blends
 * class codes and nodata into values the raster never held. So Curio asks for
 * the raster's own size, up to what a map can hold, and refuses a larger one
 * with a sentence that says how to make it smaller where it is made: crop it
 * in the node that makes it, or give the `geotiff` source that loads it a
 * lower `maxRasterCells`. It also names map tiles, which draw an image of any
 * size, for a raster they draw. `nearest` is passed
 * as well, so a resample, if autk-db ever needs one, picks cell values rather
 * than mixing them.
 *
 * autk-db also reads a raster as EPSG:4326 unless told otherwise, so the CRS
 * goes with it, by its EPSG code.
 *
 * Pure, so it is testable under jest.
 */
import { autkMapTilesInput } from "../../contracts/autkGrammar";
import type { RasterGrid } from "./rasterWire";

/** The EPSG code of `EPSG:<code>`, or null. */
export function epsgCode(crs: string): number | null {
  const match = /^EPSG:(\d+)$/i.exec(String(crs).trim());
  return match ? Number(match[1]) : null;
}

/** The most cells an Autark map loads from one raster: 4096 by 4096, which
 *  holds SCOUT's whole flood grid (2592 by 2064). */
export const RASTER_MAX_CELLS = 4096 * 4096;
/** The longest side WebGPU guarantees a texture. */
export const RASTER_MAX_SIDE = 8192;

/** What the sandbox says about a raster artifact, beside its bytes. */
export type RasterMeta = {
  width: number;
  height: number;
  count: number;
  /** `EPSG:<code>`, or null when the CRS has no EPSG code or there is none. */
  crs: string | null;
  /** The CRS as WKT when it has no EPSG code. */
  crsWkt?: string | null;
  /** The affine transform `[a, b, c, d, e, f]`, as rasterio orders it. */
  transform: number[];
  nodata?: number | null;
};

/** What `loadGeoTiff` is given beside the bytes and the table name: the CRS of its cells (`sourceCrs`), and its size. */
export type GeotiffLoad = {
  sourceCrs: string;
  maxRasterCells: number;
  resampleMethod: "nearest";
};

export type RasterLoadPlan = { load: GeotiffLoad; grid: RasterGrid; cells: number };

/**
 * Who loads a raster: a node that makes one (a Python node, an Autark node
 * that hands one on), or a `geotiff` source of the document, which autk-db
 * shrinks to its `maxRasterCells` as it loads the file.
 */
export type RasterMaker = "node" | "geotiff";

/** How a raster too large to load is told to make it smaller, by who makes it. */
const MAKE_IT_SMALLER: Record<RasterMaker, string> = {
  node: "Crop it in the node that makes it, for example with a rasterio window read, and run that node again.",
  geotiff: "Give its geotiff source a lower maxRasterCells, which shrinks it as it loads, and run the node again.",
};

/** How many bands a raster has that map tiles draw as an image: one of grays, or red, green and blue, with or without an alpha. */
const IMAGE_BANDS = [1, 3, 4];

/**
 * Why a raster of this size is not loaded, or null when it fits. One of
 * *bands* bands that a node made and the document reads as an input, such as
 * `input_0`, can be drawn as map tiles, at its full size, when they make an
 * image: the sentence then names that form (contracts/autkGrammar
 * `autkMapTiles`). Without *bands* it names only the way to a smaller raster.
 */
export function oversizeSentence(
  name: string, width: number, height: number, madeBy: RasterMaker = "node", bands?: number,
): string | null {
  if (width * height <= RASTER_MAX_CELLS && width <= RASTER_MAX_SIDE && height <= RASTER_MAX_SIDE) return null;
  const source = { urlTemplate: name, attribution: "" };
  const asTiles = madeBy === "node" && bands !== undefined && IMAGE_BANDS.includes(bands)
    && autkMapTilesInput({ basemap: { source } }) === name;
  const remedy = asTiles
    ? `${MAKE_IT_SMALLER.node.slice(0, -1)}, or draw it as map tiles: `
      + `"basemap": {"source": {"urlTemplate": "${name}", "attribution": ""}}.`
    : MAKE_IT_SMALLER[madeBy];
  return `${name} is ${width} by ${height} cells, more than an Autark map loads at its own size `
    + `(${RASTER_MAX_CELLS} cells, ${RASTER_MAX_SIDE} on a side). ${remedy}`;
}

/** The parameters for a grid already known, at its own size. */
export function planForGrid(name: string, grid: RasterGrid, madeBy: RasterMaker = "node"): RasterLoadPlan | { refused: string } {
  const oversize = oversizeSentence(name, grid.width, grid.height, madeBy);
  if (oversize) return { refused: oversize };
  if (epsgCode(grid.crs) == null) {
    return { refused: `${name} is in ${grid.crs}, which has no EPSG code, so Autark cannot place it.` };
  }
  const cells = grid.width * grid.height;
  return {
    load: { sourceCrs: grid.crs.toUpperCase(), maxRasterCells: cells, resampleMethod: "nearest" },
    grid: { ...grid },
    cells,
  };
}

/** The parameters for a raster the sandbox describes, or why it is refused. */
export function planForMeta(name: string, meta: RasterMeta): RasterLoadPlan | { refused: string } {
  const oversize = oversizeSentence(name, meta.width, meta.height, "node", meta.count);
  if (oversize) return { refused: oversize };
  if (!meta.crs) {
    return {
      refused: meta.crsWkt
        ? `${name} is in a CRS with no EPSG code, so Autark cannot place it. `
          + "Reproject it to an EPSG CRS (rasterio.warp) in the node that makes it."
        : `${name} has no CRS, so Autark cannot place it. Set one in the node that makes it.`,
    };
  }
  const [a, b, c, d, e, f] = meta.transform ?? [];
  if (![a, b, c, d, e, f].every(Number.isFinite)) {
    return { refused: `${name} has no georeferencing, so Autark cannot place it.` };
  }
  if (b !== 0 || d !== 0) {
    return { refused: `${name} is rotated, and an Autark map draws only north-up rasters. Warp it to a north-up grid first.` };
  }
  return planForGrid(name, {
    crs: meta.crs,
    width: meta.width,
    height: meta.height,
    originX: c,
    originY: f,
    resX: a,
    resY: e,
  });
}
