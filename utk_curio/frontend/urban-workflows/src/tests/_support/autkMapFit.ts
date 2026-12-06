/**
 * autk-map 5.0.0's `fitBounds(bounds, { height })`, which an Autark node
 * frames each flat map with (adapters/node/autkMapView), for the stand-in maps
 * of the tests of what Curio does with them. It does what `AutkMap.fitBounds`
 * and its flat render path's `fitBounds` and `frame` do, on the map's own
 * layer manager, renderer and camera: autkMapFitBounds.test.ts holds it to
 * the autk-map Curio installs.
 */

/** The share of the view `fitBounds` leaves to spare round what it frames: 8%. */
const MARGIN = 1.08;

/** The far plane `fitBounds` gives a camera at the least. */
const LEAST_FAR = 5e5;

/** What `fitBounds` gives a camera's `resetCamera`: its up, look-at, eye and far plane. */
export type FittedCamera = { up: number[]; lookAt: number[]; eye: number[]; far: number };

/** autk-map's `fitBounds`: *bounds* ([minX, minY, maxX, maxY]) in the world's coordinates, lifted by `height`. */
export type FitBounds = (bounds?: number[], options?: { height?: number }) => void;

/**
 * Where `fitBounds` puts a camera whose vertical field of view is *fovy*, on a
 * view *aspect* times wider than tall, for *bounds* ([minX, minY, maxX, maxY])
 * relative to the map's origin, lifted by *height*: straight down on their
 * middle, from as high as fits their limiting side with 8% to spare, plus
 * *height*, its far plane 1.1 times that high and never under 500,000.
 */
export function fittedCamera(bounds: number[], height: number, aspect: number, fovy: number): FittedCamera {
  const width = Math.max(bounds[2] - bounds[0], 1);
  const tall = Math.max(bounds[3] - bounds[1], 1);
  const x = (bounds[0] + bounds[2]) * 0.5;
  const y = (bounds[1] + bounds[3]) * 0.5;
  const tangent = Math.tan(fovy * 0.5);
  const eyeZ = height + Math.max(tall / (2 * tangent), width / (2 * tangent * Math.max(aspect, 1e-6))) * MARGIN;
  return { up: [0, 1, 0], lookAt: [x, y, 0], eye: [x, y, eyeZ], far: Math.max(LEAST_FAR, eyeZ * 1.1) };
}

/**
 * Give the stand-in *map* autk-map 5.0.0's `fitBounds`: a map in terrain mode
 * or with no origin yet is left as it is; else the bounds, in the world's
 * coordinates, less the map's origin, are framed (`fittedCamera`) at the aspect
 * of the renderer's pixels, the camera is sized to those pixels and the map is
 * asked for a frame. Returns *map*.
 */
export function withFitBounds<T extends Record<string, any>>(map: T): T & { fitBounds: FitBounds } {
  const fit: FitBounds = (bounds, options = {}) => {
    const manager = map.layerManager;
    if (map._terrainRenderPath || !manager?.hasOrigin) return;
    const given = bounds ?? manager.bounds;
    if (!given) return;
    const [x, y] = manager.origin;
    const height = typeof options.height === "number" && Number.isFinite(options.height) ? Math.max(0, options.height) : 0;
    const { pixelWidth, pixelHeight } = map.renderer;
    const { up, lookAt, eye, far } = fittedCamera(
      [given[0] - x, given[1] - y, given[2] - x, given[3] - y], height,
      pixelWidth / Math.max(pixelHeight, 1), map.camera.getFovyRadians(),
    );
    map.camera.resetCamera(up, lookAt, eye, far);
    map.camera.resize(pixelWidth, pixelHeight);
    map.requestRender?.();
  };
  return Object.assign(map, { fitBounds: fit });
}

/**
 * Size the stand-in *map*'s renderer to its canvas, at *ratio* device pixels
 * to a CSS pixel, on each window resize, as autk-map's own resize listener
 * does: it is added as the map starts, before Curio's own. Returns *map*.
 */
export function resizedWithTheWindow<T extends Record<string, any>>(map: T, ratio = 2): T {
  window.addEventListener("resize", () => {
    map.renderer.pixelWidth = Math.max(1, Math.floor(map.canvas.offsetWidth)) * ratio;
    map.renderer.pixelHeight = Math.max(1, Math.floor(map.canvas.offsetHeight)) * ratio;
  });
  return map;
}
