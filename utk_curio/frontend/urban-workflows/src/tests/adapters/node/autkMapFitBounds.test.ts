/**
 * An Autark node frames each flat map with autk-map's own `fitBounds`
 * (adapters/node/autkMapView), and the tests of what Curio does with a map
 * hand their stand-in maps the `fitBounds` of _support/autkMapFit. These tests
 * hold that stand-in to the autk-map Curio installs: on the same renderer,
 * origin, bounds and height, both give the camera the same up, look-at, eye
 * and far plane, size it to the renderer's pixels and ask the map for a frame,
 * and neither moves a map with no origin yet. On autk-map's own camera, the
 * view it was given is the view it reads back, and the far plane of a country
 * framed whole lies past its ground.
 */
import * as path from "path";
import { fittedCamera, withFitBounds } from "../../_support/autkMapFit";

// autk-map 5 requires autk-core's package, whose CommonJS entry loads its ES
// build: it gets autk-core's own CommonJS build, as the other tests of
// Autark's builds do.
jest.mock("@urban-toolkit/autk-core", () => require("../../_support/autkComputeStandIns").autkCoreBuild(), { virtual: true });

// The autk-map build the app bundles, as CommonJS. A map is made without
// WebGPU, which only its `init()` asks for.
const { AutkMap } = require(path.resolve(
  __dirname, "../../../../node_modules/@urban-toolkit/autk-map/dist/autk-map.umd.cjs",
));

/** Device pixels to a CSS pixel on these maps' renderers. */
const RATIO = 2;

/**
 * An autk-map map on a canvas in the page, its renderer *width* by *height*
 * CSS pixels, its layers drawn relative to *origin* when one is given, its
 * camera's `resetCamera` and `resize` and the map's `requestRender` watched.
 */
function autkMap(width: number, height: number, origin?: number[]) {
  const canvas = document.createElement("canvas");
  document.body.appendChild(canvas);
  const map = new AutkMap(canvas);
  map.renderer.resize(width, height, RATIO);
  if (origin) {
    map.layerManager.initializeOrigin({
      type: "FeatureCollection", features: [], bbox: [origin[0], origin[1], origin[0], origin[1]],
    });
  }
  jest.spyOn(map.camera, "resetCamera");
  jest.spyOn(map.camera, "resize");
  // jsdom has nothing to draw with: count the frames asked for instead.
  jest.spyOn(map, "requestRender").mockImplementation(() => undefined);
  return map;
}

/** The stand-in of *map*: its renderer's pixels, its camera's field of view and its origin, with the stand-in's `fitBounds`. */
function standInOf(map: any) {
  const hasOrigin = map.layerManager.hasOrigin;
  return withFitBounds({
    camera: { getFovyRadians: () => map.camera.getFovyRadians(), resetCamera: jest.fn(), resize: jest.fn() },
    renderer: { pixelWidth: map.renderer.pixelWidth, pixelHeight: map.renderer.pixelHeight },
    layerManager: { hasOrigin, origin: hasOrigin ? [...map.layerManager.origin] : undefined },
    requestRender: jest.fn(),
  });
}

/** *actual* holds *expected*'s numbers, each to a millionth of its size: autk-core keeps a camera's points in 32-bit floats. */
function expectNear(actual: ArrayLike<number>, expected: number[]): void {
  expect(Array.from(actual)).toHaveLength(expected.length);
  Array.from(actual).forEach((value, i) => {
    expect(Math.abs(value - expected[i])).toBeLessThanOrEqual(1e-6 * Math.max(1, Math.abs(expected[i])));
  });
}

beforeEach(() => {
  document.body.innerHTML = "";
});

afterEach(() => {
  jest.restoreAllMocks();
});

describe("autk-map's fitBounds and the stand-in's", () => {
  const ORIGIN = [-9754000, 5143000];
  /** Bounds in the world's coordinates: *bounds* relative to ORIGIN. */
  const inWorld = (bounds: number[]) => [bounds[0] + ORIGIN[0], bounds[1] + ORIGIN[1], bounds[2] + ORIGIN[0], bounds[3] + ORIGIN[1]];

  /** What each test frames: the renderer's CSS width and height, the bounds relative to ORIGIN and the height that lifts the camera. */
  const FRAMINGS: ReadonlyArray<[string, number, number, number[], number]> = [
    ["a few blocks on a wide canvas", 480, 300, [-560, -360, 640, 340], 0],
    ["a tall extent on a wide canvas", 480, 300, [0, 0, 100, 2000], 0],
    ["buildings, whose tallest lifts the camera", 480, 300, [-560, -360, 640, 340], 234],
    ["a few blocks on a canvas twice as tall as wide", 300, 600, [-600, -350, 600, 350], 0],
    ["a country", 480, 300, [0, 0, 4.5e6, 3e6], 0],
  ];

  test.each(FRAMINGS)("frame %s alike: the same camera, sized to the renderer's pixels, and a frame asked for", (_, width, height, bounds, top) => {
    const map = autkMap(width, height, ORIGIN);
    const standIn = standInOf(map);
    map.fitBounds(inWorld(bounds), { height: top });
    standIn.fitBounds(inWorld(bounds), { height: top });

    expect(map.camera.resetCamera).toHaveBeenCalledTimes(1);
    expect(standIn.camera.resetCamera).toHaveBeenCalledTimes(1);
    const given = map.camera.resetCamera.mock.calls[0];
    const standing = standIn.camera.resetCamera.mock.calls[0];
    expect(given).toHaveLength(4);
    given.slice(0, 3).forEach((point: number[], i: number) => expectNear(point, standing[i]));
    expectNear([given[3]], [standing[3]]);
    expect(map.camera.resize).toHaveBeenLastCalledWith(width * RATIO, height * RATIO);
    expect(standIn.camera.resize).toHaveBeenLastCalledWith(width * RATIO, height * RATIO);
    expect(map.requestRender).toHaveBeenCalled();
    expect(standIn.requestRender).toHaveBeenCalled();
  });

  test("the view autk-map's camera was given is the view it reads back, which Curio keeps as the framed one", () => {
    const map = autkMap(480, 300, ORIGIN);
    map.fitBounds(inWorld([-560, -360, 640, 340]), { height: 0 });
    const fitted = fittedCamera([-560, -360, 640, 340], 0, 480 / 300, map.camera.getFovyRadians());
    expectNear(map.camera.getEye(), fitted.eye);
    expectNear(map.camera.getLookAt(), fitted.lookAt);
    expectNear(map.camera.getUp(), fitted.up);
  });

  test("a country framed whole lies within the camera's far plane", () => {
    const map = autkMap(480, 300, ORIGIN);
    map.fitBounds(inWorld([0, 0, 4.5e6, 3e6]), { height: 0 });
    const [, , eye] = map.camera.resetCamera.mock.calls[0];
    // The whole width is in view, 8% to spare...
    const across = 2 * Math.tan(map.camera.getFovyRadians() / 2) * (480 / 300) * eye[2];
    expect(across).toBeGreaterThanOrEqual(4.5e6);
    // ...and the ground straight below is nearer than the far plane.
    expect(map.camera.getFar()).toBeGreaterThan(eye[2]);
  });

  test("a map with no origin yet is left as it is", () => {
    const map = autkMap(480, 300);
    const standIn = standInOf(map);
    map.fitBounds([0, 0, 100, 100], { height: 0 });
    standIn.fitBounds([0, 0, 100, 100], { height: 0 });
    expect(map.camera.resetCamera).not.toHaveBeenCalled();
    expect(standIn.camera.resetCamera).not.toHaveBeenCalled();
  });
});
