/**
 * autk-map 5.0.0's `fitBounds(bounds, { height })`, which an Autark node
 * frames each flat map with (adapters/node/autkMapView), for the stand-in maps
 * of the tests of what Curio does with them. It does what `AutkMap.fitBounds`
 * and its flat render path's `fitBounds` and `frame` do, on the map's own
 * layer manager, renderer and camera: autkMapFitBounds.test.ts holds it to
 * the autk-map Curio installs, and holds the stand-in renderer of
 * `rendererAt` to autk-map's renderer.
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

/** The sizes autk-map 5.0.0's renderer draws at, and its `resize`. */
export type StandInRenderer = {
  cssWidth: number;
  cssHeight: number;
  pixelWidth: number;
  pixelHeight: number;
  resize: jest.Mock;
};

/**
 * A stand-in of autk-map 5.0.0's renderer that draws at *width* by *height*
 * CSS pixels, at *ratio* device pixels to a CSS pixel. Its
 * `resize(cssWidth, cssHeight, devicePixelRatio)` sizes it as autk-map's
 * renderer sizes itself: whole CSS pixels, at least 1 each way, and the device
 * pixels those make at the ratio, at least 1 each way; a ratio that is not a
 * positive number counts as 1, and none given is the window's.
 */
export function rendererAt(width: number, height: number, ratio = 2): StandInRenderer {
  const renderer: StandInRenderer = { cssWidth: 1, cssHeight: 1, pixelWidth: 1, pixelHeight: 1, resize: jest.fn() };
  renderer.resize.mockImplementation((cssWidth: number, cssHeight: number, devicePixelRatio: number = window.devicePixelRatio || 1) => {
    const scale = Number.isFinite(devicePixelRatio) && devicePixelRatio > 0 ? devicePixelRatio : 1;
    renderer.cssWidth = Math.max(1, Math.floor(cssWidth));
    renderer.cssHeight = Math.max(1, Math.floor(cssHeight));
    renderer.pixelWidth = Math.max(1, Math.floor(renderer.cssWidth * scale));
    renderer.pixelHeight = Math.max(1, Math.floor(renderer.cssHeight * scale));
  });
  renderer.resize(width, height, ratio);
  renderer.resize.mockClear();
  return renderer;
}

/** Where a point lands through a view-projection matrix (`projected`). */
export type Projected = { x: number; y: number; depth: number; w: number };

/**
 * Where *point* ([x, y, z]) lands through *viewProjection*, a column-major 4
 * by 4 matrix as autk-core's camera gives it (`getViewProjectionMatrix`): `x`
 * and `y` across and up the view, each from -1 to 1 for a point in view; its
 * `depth`, from 1 at the near plane to 0 at the far plane, as autk-core's
 * camera reverses it; and `w`, positive for a point in front of the eye.
 */
export function projected(viewProjection: ArrayLike<number>, point: number[]): Projected {
  const [x, y, z] = point;
  const clip = [0, 1, 2, 3].map((row) =>
    viewProjection[row] * x + viewProjection[4 + row] * y + viewProjection[8 + row] * z + viewProjection[12 + row]);
  return { x: clip[0] / clip[3], y: clip[1] / clip[3], depth: clip[2] / clip[3], w: clip[3] };
}

/**
 * The points of *points* ([x, y, z] each) that *viewProjection* does not show:
 * behind the eye, outside the view, or nearer than its near plane or farther
 * than its far plane; each with where it lands (`projected`).
 */
export function unseen(viewProjection: ArrayLike<number>, points: number[][]): Array<{ point: number[] } & Projected> {
  return points
    .map((point) => ({ point, ...projected(viewProjection, point) }))
    .filter(({ x, y, depth, w }) => !(w > 0 && Math.abs(x) <= 1 && Math.abs(y) <= 1 && depth >= 0 && depth <= 1));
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
