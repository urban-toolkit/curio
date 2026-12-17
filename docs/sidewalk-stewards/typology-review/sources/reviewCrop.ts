/** The review evidence packet uses 512 px crops on the standard XYZ grid. */
export const cropPixels = 512;
export const tilePixels = 256;
const radius = 6378137;
const halfWorld = Math.PI * radius;
const eccentricity = 0.0818191908426215;
const z19Tiles = 2 ** 19;
const metresPerPixel = 2 * halfWorld / (z19Tiles * tilePixels);

export interface ReviewCrop {
  left: number;
  top: number;
  pixelWidth: number;
  pixelHeight: number;
}

/** The source TIFF uses EPSG:3857. Native Autark draws in EPSG:3395. */
function worldMercatorY(webY: number) {
  const sinLatitude = Math.tanh(webY / radius);
  return webY + radius * eccentricity / 2 *
    Math.log((1 - eccentricity * sinLatitude) / (1 + eccentricity * sinLatitude));
}

export function cropOf(tileId?: string): ReviewCrop | undefined {
  const match = tileId?.match(/^(?:19\/(\d+)\/(\d+)|(\d+)_(\d+))$/);
  if (!match) return;
  const x = Number(match[1] ?? match[3]), y = Number(match[2] ?? match[4]);
  if (x < 1 || y < 1 || x >= z19Tiles - 1 || y >= z19Tiles - 1) return;
  // Half a central tile of adjoining context surrounds the sampled tile.
  const left = (x * tilePixels - tilePixels / 2) * metresPerPixel - halfWorld;
  const sourceTop = halfWorld - (y * tilePixels - tilePixels / 2) * metresPerPixel;
  const top = worldMercatorY(sourceTop);
  const bottom = worldMercatorY(sourceTop - cropPixels * metresPerPixel);
  return {left, top, pixelWidth: metresPerPixel, pixelHeight: (top - bottom) / cropPixels};
}
