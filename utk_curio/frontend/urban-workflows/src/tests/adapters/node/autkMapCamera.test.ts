/**
 * A map's `camera` turns the view an Autark node frames the map at
 * (adapters/node/autkMapView). Each map is framed on the layers it drew, then
 * turned by the `camera` of its own `map` entry through autk-grammar's own
 * `applyCamera`: the eye goes round the point the map looks at, as far from it
 * as the framing put it (or as `zoom` says), `pitch` degrees from straight
 * down, facing `bearing` degrees clockwise from north, which is then up the
 * screen. The R key frames and turns the map again. A draw that keeps the view
 * (a Map Editor's edit) puts back the view the map had, moved or not, and never
 * turns it a second time, unless the entry's camera changed.
 *
 * `applyCamera` is the grammar's build (_support/autkApplyCamera), and each
 * map frames with autk-map's `fitBounds` (_support/autkMapFit). Each view
 * expected here is worked out from the framing and the angles.
 */
jest.mock("@urban-toolkit/autk-db", () => ({}), { virtual: true });
jest.mock("@urban-toolkit/autk-map", () => ({}), { virtual: true });
jest.mock("@urban-toolkit/autk-plot", () => ({}), { virtual: true });
// The one export the grammar's build reads of autk-core as it loads.
jest.mock("@urban-toolkit/autk-core", () => require("../../_support/autkApplyCamera").autkCoreAtLoad(), { virtual: true });
jest.mock("@urban-toolkit/autk-compute", () => ({}), { virtual: true });

import {
  attachSpecCameras, frameMaps, keepMapViews, mapViews, showFramedViews,
} from "../../../adapters/node/autkMapView";
import { grammarThatRan } from "../../_support/autkGrammarMaps";
import { grammarApplyCamera, grammarResolveCameraCenter, grammarResolveCameraStand } from "../../_support/autkApplyCamera";
import { fittedCamera, withFitBounds } from "../../_support/autkMapFit";

const applyCamera = grammarApplyCamera();

const FOVY = (45 * Math.PI) / 180;
const FAR = 5e5;
const WIDTH = 480;
const HEIGHT = 300;
const DEGREE = Math.PI / 180;

type View = { eye: number[]; lookAt: number[]; up: number[] };

/** autk-map's camera: the view `resetCamera` sets, through its own lens of 45 degrees, which its getters read, and the state it saves. */
function standingCamera() {
  const camera: any = {
    view: { eye: [0, 0, 10000], lookAt: [0, 0, 0], up: [0, 1, 0] } as View,
    fovy: FOVY,
    getEye: () => [...camera.view.eye],
    getLookAt: () => [...camera.view.lookAt],
    getUp: () => [...camera.view.up],
    getFovyRadians: () => camera.fovy,
    getFar: () => FAR,
    resize: jest.fn(),
    saveState: () => ({ view: camera.view, fovyRadians: camera.fovy }),
    restoreState: (state: any) => { Object.assign(camera, { view: state.view, fovy: state.fovyRadians }); },
  };
  camera.resetCamera = jest.fn((up: number[], lookAt: number[], eye: number[]) => {
    camera.view = { eye: [...eye], lookAt: [...lookAt], up: [...up] };
    camera.fovy = FOVY;
  });
  return camera;
}

/**
 * An AutkMap with *layers*, its canvas laid out at 480 by 300 CSS pixels, its
 * layers drawn from *origin* in EPSG:3395, Curio's default workspace, and its
 * `fitBounds`. autk-map's own reset (`ownReset`, its R key) puts the camera
 * 10,000 units straight above the origin.
 */
function cameraMap(layers: any[], origin: number[] = [1000, 2000]) {
  const canvas = document.createElement("canvas");
  Object.defineProperty(canvas, "offsetWidth", { get: () => WIDTH, configurable: true });
  Object.defineProperty(canvas, "offsetHeight", { get: () => HEIGHT, configurable: true });
  Object.defineProperty(canvas, "clientHeight", { get: () => HEIGHT, configurable: true });
  const camera = standingCamera();
  const map: any = withFitBounds({
    canvas,
    camera,
    workspaceCrs: "EPSG:3395",
    renderer: { pixelWidth: WIDTH * 2, pixelHeight: HEIGHT * 2 },
    layerManager: { layers, hasOrigin: true, origin },
    requestRender: jest.fn(),
  });
  const ownReset = jest.fn(() => {
    camera.resetCamera([0, 1, 0], [0, 0, 0], [0, 0, 10000]);
    camera.resize(map.renderer.pixelWidth, map.renderer.pixelHeight);
  });
  map.resetCamera = ownReset;
  return { map, ownReset, canvas };
}

/** A flat layer's mesh, x, y per vertex, around (cx, cy), w by h. */
function flatLayer(cx: number, cy: number, w: number, h: number) {
  return {
    position: new Float32Array([cx - w / 2, cy - h / 2, cx + w / 2, cy - h / 2, cx + w / 2, cy + h / 2, cx - w / 2, cy + h / 2]),
    _dimension: 2,
  };
}

/** The Loop's few blocks: about 1,200 by 700 around (40, -10) from the origin. */
const BLOCKS = () => [flatLayer(40, -10, 1200, 700)];

/** Where the node frames BLOCKS with fitBounds: straight down on (40, -10), as high as fits them. */
const FRAMED = fittedCamera([-560, -360, 640, 340], 0, WIDTH / HEIGHT, FOVY);
const HIGH = FRAMED.eye[2];

/**
 * How far a `zoom` puts the eye from the point it looks at, as a web map's
 * tiles of 256 CSS pixels show the world at that zoom: the world's width in
 * EPSG:3395, 2 pi times the earth's radius of 6,378,137 m, over 256 times
 * 2^zoom pixels, times the pixels of the canvas's height (300) the view's
 * field of view spans: about 612 units at zoom 16.5 and 306 at 17.5.
 */
const zoomDistance = (zoom: number) =>
  (2 * Math.PI * 6378137) / (256 * 2 ** zoom) * HEIGHT / (2 * Math.tan(FOVY / 2));

/**
 * The view turned round *lookAt* on the ground: the eye *distance* away from
 * it, *pitch* degrees from straight down, facing *bearing* degrees clockwise
 * from north, with that heading up the screen: its up direction across its
 * line of sight, toward the far side of the view, as autk-map's own tilt
 * leaves it.
 */
function turned(lookAt: number[], distance: number, pitch: number, bearing: number): View {
  const p = pitch * DEGREE;
  const b = bearing * DEGREE;
  return {
    eye: [
      lookAt[0] - distance * Math.sin(p) * Math.sin(b),
      lookAt[1] - distance * Math.sin(p) * Math.cos(b),
      distance * Math.cos(p),
    ],
    lookAt: [lookAt[0], lookAt[1], 0],
    up: [Math.cos(p) * Math.sin(b), Math.cos(p) * Math.cos(b), Math.sin(p)],
  };
}

/** *view* holds *expected*'s eye, look-at and up, each number to 6 decimals. */
function expectView(view: View, expected: View): void {
  for (const key of ["eye", "lookAt", "up"] as const) {
    expect(view[key]).toHaveLength(3);
    view[key].forEach((value, i) => expect(value).toBeCloseTo(expected[key][i], 6));
  }
}

/** A map entry drawing `input_0`, with *camera* when one is given. */
const mapEntry = (camera?: Record<string, unknown>) => ({
  ...(camera ? { camera } : {}),
  layerRefs: [{ dataRef: "input_0" }],
});
const oneMap = (camera?: Record<string, unknown>) => ({ map: mapEntry(camera) });

/** The grammar that ran *spec* and drew *maps*, each map given its entry's camera, as the node gives it. */
function drawn(spec: any, ...maps: any[]) {
  const grammar = grammarThatRan(spec, ...maps);
  attachSpecCameras(grammar, spec, applyCamera);
  return grammar;
}

describe("a map's camera", () => {
  test("turns the framed view: round the middle of the layers, as far as the framing put the eye, pitch from straight down, facing bearing", () => {
    const { map } = cameraMap(BLOCKS());
    frameMaps(drawn(oneMap({ pitch: 50, bearing: 30 }), map));

    // Framed first, straight down on the middle of the layers, then turned there.
    const calls = map.camera.resetCamera.mock.calls;
    expect(calls).toHaveLength(2);
    expect(calls[0]).toEqual([[0, 1, 0], FRAMED.lookAt, FRAMED.eye, FRAMED.far]);
    expectView(map.camera.view, turned(FRAMED.lookAt, HIGH, 50, 30));
    // The matrices are built for the turned view, and the map draws it.
    const lastReset = Math.max(...map.camera.resetCamera.mock.invocationCallOrder);
    const lastResize = Math.max(...map.camera.resize.mock.invocationCallOrder);
    expect(lastResize).toBeGreaterThan(lastReset);
    expect(map.camera.resize).toHaveBeenLastCalledWith(960, 600);
    expect(map.requestRender).toHaveBeenCalled();
  });

  test("with a zoom, the eye is as far from the middle as a web map's tiles show that zoom on the canvas's height: about 612 units at zoom 16.5, 306 at 17.5", () => {
    expect(zoomDistance(16.5)).toBeCloseTo(611.6539, 3);
    expect(zoomDistance(17.5)).toBeCloseTo(305.8270, 3);

    const above = cameraMap(BLOCKS());
    frameMaps(drawn(oneMap({ zoom: 16.5 }), above.map));
    expectView(above.map.camera.view, turned(FRAMED.lookAt, zoomDistance(16.5), 0, 0));

    const tilted = cameraMap(BLOCKS());
    frameMaps(drawn(oneMap({ zoom: 17.5, pitch: 40, bearing: 300 }), tilted.map));
    expectView(tilted.map.camera.view, turned(FRAMED.lookAt, zoomDistance(17.5), 40, 300));
  });

  test("a map a zoom turned hands on, with its view, the scale of that zoom: its canvas's height, the camera's field of view and the workspace's CRS", () => {
    const zoomed = cameraMap(BLOCKS());
    const grammar = drawn(oneMap({ zoom: 16.5, pitch: 40 }), zoomed.map);
    frameMaps(grammar);
    const [view] = mapViews(grammar);
    expect(view?.zoomScale).toEqual({ height: HEIGHT, fovy: FOVY, crs: "EPSG:3395" });
    // The eye stands as far from where it looks as that scale gives the zoom.
    const { eye, lookAt } = zoomed.map.camera.view;
    expect(Math.hypot(eye[0] - lookAt[0], eye[1] - lookAt[1], eye[2] - lookAt[2])).toBeCloseTo(zoomDistance(16.5), 6);

    // A draw that puts the view back keeps the scale it was turned at.
    const again = cameraMap(BLOCKS());
    const next = drawn(oneMap({ zoom: 16.5, pitch: 40 }), again.map);
    keepMapViews(next, [view]);
    expect(mapViews(next)[0]?.zoomScale).toEqual(view?.zoomScale);

    // A camera with no zoom has no scale to hand on.
    const plain = cameraMap(BLOCKS());
    const tilted = drawn(oneMap({ pitch: 40 }), plain.map);
    frameMaps(tilted);
    expect(mapViews(tilted)[0]).not.toHaveProperty("zoomScale");
  });

  test("repro: a camera that fits the map's bounds keeps the node's framing, with the buildings to their tops, and turns it", () => {
    // A tower 90 units tall in the middle of the blocks: the node frames it to its top.
    const tower = {
      position: new Float32Array([0, 0, 0, 20, 0, 0, 20, 20, 90, 0, 20, 90]),
      _dimension: 3,
    };
    const { map } = cameraMap([...BLOCKS(), tower]);
    // autk-map's plain fitBounds() frames the ground of the layer that set the origin: the blocks, in the world's coordinates.
    map.layerManager.bounds = [440, 1640, 1640, 2340];
    const plainFit = map.fitBounds;
    map.fitBounds = jest.fn((...args: any[]) => plainFit(...args));
    frameMaps(drawn(oneMap({ fitBounds: true, pitch: 50, bearing: 30 }), map));

    // Framed once, on every layer with the tower's top (its `height`), never again with autk-map's plain fit.
    expect(map.fitBounds).toHaveBeenCalledTimes(1);
    expect(map.fitBounds.mock.calls[0][1]).toEqual({ height: 90 });
    const framedTall = fittedCamera([-560, -360, 640, 340], 90, WIDTH / HEIGHT, FOVY);
    expect(framedTall.eye[2]).toBeGreaterThan(HIGH);
    expect(map.camera.resetCamera.mock.calls[0]).toEqual([[0, 1, 0], framedTall.lookAt, framedTall.eye, framedTall.far]);
    // Turned round the framed view's middle, as far from it as the framing put the eye above it.
    expectView(map.camera.view, turned(framedTall.lookAt, framedTall.eye[2] - framedTall.lookAt[2], 50, 30));

    // Its R key frames and turns it the same way.
    map.camera.resetCamera([0, 1, 0], [300, 200, 0], [300, 200, 90]);
    const opened = turned(framedTall.lookAt, framedTall.eye[2] - framedTall.lookAt[2], 50, 30);
    map.resetCamera();
    expectView(map.camera.view, opened);
    expect(map.fitBounds).toHaveBeenCalledTimes(2);
    expect(map.fitBounds.mock.calls[1][1]).toEqual({ height: 90 });
  });

  test("no camera, or one that asks for nothing, leaves the framed view straight down", () => {
    for (const camera of [undefined, {}, { pitch: 0, bearing: 0 }]) {
      const { map } = cameraMap(BLOCKS());
      frameMaps(drawn(oneMap(camera), map));
      expect(map.camera.resetCamera).toHaveBeenCalledTimes(1);
      expectView(map.camera.view, { eye: FRAMED.eye, lookAt: FRAMED.lookAt, up: [0, 1, 0] });
    }
  });

  test("the R key frames the map and turns it again, from wherever it was moved, and a second press changes nothing", () => {
    const { map, ownReset } = cameraMap(BLOCKS());
    frameMaps(drawn(oneMap({ pitch: 50, bearing: 30 }), map));
    const opened = map.camera.view;

    // The person pans and zooms.
    map.camera.resetCamera([0, 1, 0], [300, 200, 0], [300, 200, 90]);
    map.resetCamera();
    expectView(map.camera.view, opened);
    const once = map.camera.view;
    map.resetCamera();
    expect(map.camera.view).toEqual(once);
    expect(ownReset).not.toHaveBeenCalled();
  });

  test("each map of a document turns by the camera of its own entry", () => {
    const north = cameraMap(BLOCKS());
    const plain = cameraMap(BLOCKS());
    const east = cameraMap(BLOCKS());
    frameMaps(drawn(
      { map: [mapEntry({ pitch: 30 }), mapEntry(), mapEntry({ bearing: 90 })] },
      north.map, plain.map, east.map,
    ));
    expectView(north.map.camera.view, turned(FRAMED.lookAt, HIGH, 30, 0));
    expectView(plain.map.camera.view, turned(FRAMED.lookAt, HIGH, 0, 0));
    expectView(east.map.camera.view, turned(FRAMED.lookAt, HIGH, 0, 90));
  });

  test("a map drawn while hidden is framed and turned when it is first shown", () => {
    let shown = { width: 0, height: 0 };
    const { map, canvas } = cameraMap(BLOCKS());
    Object.defineProperty(canvas, "offsetWidth", { get: () => shown.width });
    Object.defineProperty(canvas, "offsetHeight", { get: () => shown.height });
    frameMaps(drawn(oneMap({ pitch: 45, bearing: 180 }), map));
    expect(map.camera.resetCamera).not.toHaveBeenCalled();

    shown = { width: WIDTH, height: HEIGHT };
    window.dispatchEvent(new Event("resize"));
    expectView(map.camera.view, turned(FRAMED.lookAt, HIGH, 45, 180));
  });

  test("a map with nothing to frame keeps autk-map's own view, turned by its camera as the grammar turns it", () => {
    const { map, ownReset } = cameraMap([{ pointInstances: new Float32Array([5, 5]) }]);
    frameMaps(drawn(oneMap({ pitch: 60, bearing: 45 }), map));
    expect(ownReset).toHaveBeenCalledTimes(1);
    // autk-map's own view looks at the origin from 10,000 units up.
    expectView(map.camera.view, turned([0, 0, 0], 10000, 60, 45));
    expect(map.requestRender).toHaveBeenCalled();
  });

  test("a map in terrain mode keeps the view its terrain fits; its R key fits the terrain again and turns it by its camera", () => {
    const { map, ownReset } = cameraMap(BLOCKS());
    map._terrainRenderPath = {};
    frameMaps(drawn(oneMap({ pitch: 50, bearing: 30 }), map));
    // The grammar's run fitted the camera to the terrain and turned it: Curio
    // does not frame the map on its layers.
    expect(map.camera.resetCamera).not.toHaveBeenCalled();
    // The R key: autk-map's own fit, the terrain's, then the turn.
    map.resetCamera();
    expect(ownReset).toHaveBeenCalledTimes(1);
    expectView(map.camera.view, turned([0, 0, 0], 10000, 50, 30));
  });
});

/** A tour's steps, as a document writes them. */
const TOUR = [{ type: "zoom", amount: 1, seconds: 2 }, { type: "bearing", amount: 90, seconds: 3 }];

/** Every argument autk-grammar 5.4.0's player takes: `attachSpecCameras` with the player as its fourth. */
const attachWithTours = attachSpecCameras as (...args: any[]) => void;

/**
 * autk-grammar's `playCameraMotion`, standing in: each tour it plays, the map
 * and the steps, and the view the tour starts from.
 */
function tourPlayer() {
  const played: Array<{ map: any; motion: any[]; from: View }> = [];
  const play = jest.fn((map: any, motion: any[]) => {
    played.push({ map, motion, from: { ...map.camera.view } });
    return { done: Promise.resolve(), stop: jest.fn() };
  });
  return { play, played };
}

/** The grammar that ran *spec* and drew *maps*, each map given its entry's camera and the tour player *play*. */
function drawnWithTours(spec: any, play: unknown, ...maps: any[]) {
  const grammar = grammarThatRan(spec, ...maps);
  attachWithTours(grammar, spec, applyCamera, play);
  return grammar;
}

describe("a camera tour", () => {
  const MOVED: View = { eye: [250, 120, 160], lookAt: [300, 200, 0], up: [0, 1, 0] };

  test("plays once the map is framed and turned, from the turned view", () => {
    const { play, played } = tourPlayer();
    const { map } = cameraMap(BLOCKS());
    frameMaps(drawnWithTours(oneMap({ pitch: 50, bearing: 30, motion: TOUR }), play, map));
    expect(play).toHaveBeenCalledTimes(1);
    expect(played[0].map).toBe(map);
    expect(played[0].motion).toEqual(TOUR);
    expectView(played[0].from, turned(FRAMED.lookAt, HIGH, 50, 30));
    // After the camera's last turn: the run's tour, started before the
    // framing, would set the camera at every frame.
    expect(play.mock.invocationCallOrder[0]).toBeGreaterThan(Math.max(...map.camera.resetCamera.mock.invocationCallOrder));
  });

  test("plays again from the framed and turned view when the R key frames the map", () => {
    const { play, played } = tourPlayer();
    const { map } = cameraMap(BLOCKS());
    frameMaps(drawnWithTours(oneMap({ pitch: 50, bearing: 30, motion: TOUR }), play, map));
    map.camera.resetCamera(MOVED.up, MOVED.lookAt, MOVED.eye);
    map.resetCamera();
    expect(play).toHaveBeenCalledTimes(2);
    expectView(played[1].from, turned(FRAMED.lookAt, HIGH, 50, 30));
  });

  test("a map drawn while hidden plays its tour when it is first shown", () => {
    let shown = { width: 0, height: 0 };
    const { play } = tourPlayer();
    const { map, canvas } = cameraMap(BLOCKS());
    Object.defineProperty(canvas, "offsetWidth", { get: () => shown.width });
    Object.defineProperty(canvas, "offsetHeight", { get: () => shown.height });
    frameMaps(drawnWithTours(oneMap({ motion: TOUR }), play, map));
    expect(play).not.toHaveBeenCalled();

    shown = { width: WIDTH, height: HEIGHT };
    window.dispatchEvent(new Event("resize"));
    expect(play).toHaveBeenCalledTimes(1);
  });

  test("a camera without a motion plays no tour", () => {
    const { play } = tourPlayer();
    const { map } = cameraMap(BLOCKS());
    frameMaps(drawnWithTours(oneMap({ pitch: 50 }), play, map));
    map.resetCamera();
    expect(play).not.toHaveBeenCalled();
  });

  test("a map in terrain mode plays its tour again when its R key fits the terrain and turns it", () => {
    const { play, played } = tourPlayer();
    const { map } = cameraMap(BLOCKS());
    map._terrainRenderPath = {};
    frameMaps(drawnWithTours(oneMap({ pitch: 40, motion: TOUR }), play, map));
    // The run's own tour plays from the terrain's view, which Curio leaves.
    expect(play).not.toHaveBeenCalled();
    map.resetCamera();
    expect(play).toHaveBeenCalledTimes(1);
    expectView(played[0].from, turned([0, 0, 0], 10000, 40, 0));
  });

  test("a draw that puts the view back stops the run's tour and plays none", () => {
    const { play } = tourPlayer();
    const spec = oneMap({ pitch: 50, motion: TOUR });
    const before = cameraMap(BLOCKS());
    const first = drawnWithTours(spec, play, before.map);
    frameMaps(first);
    before.map.camera.resetCamera(MOVED.up, MOVED.lookAt, MOVED.eye);
    const views = mapViews(first);
    play.mockClear();

    const after = cameraMap(BLOCKS());
    const second = drawnWithTours(spec, play, after.map);
    // The tour the run started on its new map, from its own view.
    const runTour = { done: Promise.resolve(), stop: jest.fn() };
    (second as any).tours = [runTour];
    keepMapViews(second, views);
    expect(after.map.camera.view).toEqual(MOVED);
    expect(runTour.stop).toHaveBeenCalled();
    expect(play).not.toHaveBeenCalled();
  });

  test("a tour the document changed is another camera: the redraw frames and turns the map, and plays the new tour", () => {
    const { play, played } = tourPlayer();
    const before = cameraMap(BLOCKS());
    const first = drawnWithTours(oneMap({ pitch: 50, motion: TOUR }), play, before.map);
    frameMaps(first);
    before.map.camera.resetCamera(MOVED.up, MOVED.lookAt, MOVED.eye);
    const views = mapViews(first);

    const other = [{ type: "pitch", amount: 10, seconds: 1, pan: 50 }];
    const after = cameraMap(BLOCKS());
    keepMapViews(drawnWithTours(oneMap({ pitch: 50, motion: other }), play, after.map), views);
    expectView(after.map.camera.view, turned(FRAMED.lookAt, HIGH, 50, 0));
    expect(played[played.length - 1].map).toBe(after.map);
    expect(played[played.length - 1].motion).toEqual(other);
  });

  test("the same tour written with its fields in another order is the same camera: the view is put back", () => {
    const { play } = tourPlayer();
    const before = cameraMap(BLOCKS());
    const first = drawnWithTours(oneMap({ pitch: 50, motion: TOUR }), play, before.map);
    frameMaps(first);
    before.map.camera.resetCamera(MOVED.up, MOVED.lookAt, MOVED.eye);
    const views = mapViews(first);

    const reordered = TOUR.map(({ type, amount, seconds }) => ({ seconds, amount, type }));
    const after = cameraMap(BLOCKS());
    keepMapViews(drawnWithTours(oneMap({ motion: reordered, pitch: 50 }), play, after.map), views);
    expect(after.map.camera.view).toEqual(MOVED);
  });

  test("the framing check shows a map's framed view and plays no tour", () => {
    const { play } = tourPlayer();
    const { map } = cameraMap(BLOCKS());
    const grammar = drawnWithTours(oneMap({ pitch: 50, motion: TOUR }), play, map);
    frameMaps(grammar);
    play.mockClear();
    const turnBack = showFramedViews(grammar);
    expectView(map.camera.view, { eye: FRAMED.eye, lookAt: FRAMED.lookAt, up: [0, 1, 0] });
    turnBack();
    expect(play).not.toHaveBeenCalled();
  });
});

describe("a camera's center", () => {
  const MOVED: View = { eye: [250, 120, 160], lookAt: [300, 200, 0], up: [0, 1, 0] };
  /** autk-db, standing in: its transform puts any center at (*x*, *y*) of World Mercator. */
  const transformingTo = (x: number, y: number) => ({
    getWorkspaceConfiguration: () => ({ crs: "EPSG:3395" }),
    rawQuery: async () => [{ i: 0, x, y }],
  });
  const centered = (center: number[]) => oneMap({ center, pitch: 30 });

  test("is where the framed map looks, and a redraw whose center moved frames and turns the map round the new one", async () => {
    const resolveCameraCenter = grammarResolveCameraCenter();
    const before = cameraMap(BLOCKS());
    // The map's origin is (1000, 2000): the center is (300, 250) in its world.
    await resolveCameraCenter(transformingTo(1300, 2250), before.map, [-87.62, 41.88]);
    const first = drawn(centered([-87.62, 41.88]), before.map);
    frameMaps(first);
    expectView(before.map.camera.view, turned([300, 250, 0], HIGH, 30, 0));
    before.map.camera.resetCamera(MOVED.up, MOVED.lookAt, MOVED.eye);
    const views = mapViews(first);

    // The same center: the view the person moved to is put back.
    const same = cameraMap(BLOCKS());
    await resolveCameraCenter(transformingTo(1300, 2250), same.map, [-87.62, 41.88]);
    keepMapViews(drawn(centered([-87.62, 41.88]), same.map), views);
    expect(same.map.camera.view).toEqual(MOVED);

    // Another center is another camera: framed and turned round it.
    const moved = cameraMap(BLOCKS());
    await resolveCameraCenter(transformingTo(900, 1800), moved.map, [-87.63, 41.87]);
    keepMapViews(drawn(centered([-87.63, 41.87]), moved.map), views);
    expectView(moved.map.camera.view, turned([-100, -200, 0], HIGH, 30, 0));
  });
});

// A camera that stands at a row of a table: the grammar's run finds the place
// among the rows and keeps it with the map, as `standing` does here.
describe("a camera's standAt", () => {
  const MOVED: View = { eye: [250, 120, 160], lookAt: [300, 200, 0], up: [0, 1, 0] };
  const UTM = "EPSG:32618";
  /** autk-db, standing in: its workspace is in the system of the places, which it moves none of. */
  const db = { getWorkspaceConfiguration: () => ({ crs: UTM }) };
  const place = (view_id: string, x: number, y: number, z: number, bearing: number, pitch: number) =>
    ({ type: "Feature", geometry: { type: "Point", coordinates: [x, y, z] }, properties: { view_id, bearing, pitch } });
  // The map's origin is (1000, 2000).
  const PLACES = { type: "FeatureCollection", features: [place("a", 1010, 2020, 2, 90, 0), place("b", 1300, 1900, 40, 0, -30)] };
  const stand = (more: object = {}) => ({ dataRef: "found", key: "view_id", direction: { bearing: "bearing", pitch: "pitch" }, fov: 60, ...more });

  /** A map of the zone, drawn by a run of a document whose camera stands as *at* says, not framed yet. */
  async function standing(at: object) {
    const { map } = cameraMap(BLOCKS());
    map.workspaceCrs = UTM;
    await grammarResolveCameraStand()(db, map, at, PLACES);
    return { map, grammar: drawn(oneMap({ standAt: at }), map) };
  }
  /** The way *view* looks, as a unit vector, and where its eye is. */
  const looks = ({ eye, lookAt }: View) => {
    const ahead = lookAt.map((value, axis) => value - eye[axis]);
    return { eye, ahead: ahead.map((value) => value / Math.hypot(...ahead)) };
  };
  const expectLooks = (view: View, eye: number[], ahead: number[]) => {
    const seen = looks(view);
    seen.eye.forEach((value, i) => expect(value).toBeCloseTo(eye[i], 6));
    seen.ahead.forEach((value, i) => expect(value).toBeCloseTo(ahead[i], 6));
  };
  const LENS = 60 * DEGREE;

  test("stands at the first row's place, looking its way through its lens, and R stands there again", async () => {
    const { map, grammar } = await standing(stand());
    frameMaps(grammar);
    expectLooks(map.camera.view, [10, 20, 2], [1, 0, 0]);
    expect(map.camera.fovy).toBeCloseTo(LENS, 9);

    map.camera.resetCamera(MOVED.up, MOVED.lookAt, MOVED.eye);
    expect(map.camera.fovy).toBe(FOVY);
    map.resetCamera();
    expectLooks(map.camera.view, [10, 20, 2], [1, 0, 0]);
    expect(map.camera.fovy).toBeCloseTo(LENS, 9);
  });

  test("a redraw keeps the view the person moved to, with its lens, and a new pick stands at the new place", async () => {
    const before = await standing(stand());
    frameMaps(before.grammar);
    before.map.camera.restoreState({ view: MOVED, fovyRadians: LENS });
    const views = mapViews(before.grammar);
    expect(views[0]).toMatchObject({ fovy: LENS, crs: UTM });

    const same = await standing(stand());
    keepMapViews(same.grammar, views);
    expect(same.map.camera.view).toEqual(MOVED);
    expect(same.map.camera.fovy).toBeCloseTo(LENS, 9);

    const picked = await standing(stand({ picked: ["b"] }));
    keepMapViews(picked.grammar, views);
    expectLooks(picked.map.camera.view, [300, -100, 40], [0, Math.cos(30 * DEGREE), -0.5]);

    // So does another lens, and a view of another system is none of this map.
    const wider = await standing(stand({ fov: 90 }));
    keepMapViews(wider.grammar, views);
    expect(wider.map.camera.fovy).toBeCloseTo(90 * DEGREE, 9);
    const elsewhere = await standing(stand());
    elsewhere.map.workspaceCrs = "EPSG:32619";
    keepMapViews(elsewhere.grammar, views);
    expectLooks(elsewhere.map.camera.view, [10, 20, 2], [1, 0, 0]);
  });

  test("the framing check shows the map's framed view, then stands where it stood", async () => {
    const { map, grammar } = await standing(stand());
    frameMaps(grammar);
    const turnBack = showFramedViews(grammar);
    expectView(map.camera.view, { eye: FRAMED.eye, lookAt: FRAMED.lookAt, up: [0, 1, 0] });
    turnBack();
    expectLooks(map.camera.view, [10, 20, 2], [1, 0, 0]);
    expect(map.camera.fovy).toBeCloseTo(LENS, 9);
  });

  test("looks along a row's vector", async () => {
    const { map } = cameraMap(BLOCKS());
    const at = { dataRef: "facades", direction: { vector: "normal" } };
    const facades = { type: "FeatureCollection", features: [{ type: "Feature", geometry: { type: "Point", coordinates: [1010, 2020, 8] }, properties: { normal: [0, -3, 4] } }] };
    await grammarResolveCameraStand()(db, map, at, facades);
    frameMaps(drawn(oneMap({ standAt: at }), map));
    expectLooks(map.camera.view, [10, 20, 8], [0, -0.6, 0.8]);
  });

  test("a map with no such camera hands on no lens, and none of autk-db's own system", () => {
    const { map } = cameraMap(BLOCKS());
    const grammar = drawn(oneMap({ pitch: 50 }), map);
    frameMaps(grammar);
    const [view] = mapViews(grammar);
    for (const key of ["stand", "fovy", "crs"]) expect(view).not.toHaveProperty(key);
  });
});

// The grammar's run drives a route from views of its own; a draw that puts a
// view back stops the drive, as it stops a tour.
describe("a camera's route", () => {
  const MOVED: View = { eye: [250, 120, 160], lookAt: [300, 200, 0], up: [0, 1, 0] };
  const ROUTE = {
    path: [[-87.638, 41.878], [-87.63, 41.88]], bbox: [-87.64, 41.876, -87.62, 41.884],
    driveSeconds: 20, turnSeconds: 5, riseSeconds: 9, eyeHeight: 14, lookAhead: 50,
  };

  /** A map drawn with ROUTE, moved to MOVED, then drawn again with *route*: the new map, and the drive its run started. */
  function drawnAgain(route: Record<string, unknown>) {
    const before = cameraMap(BLOCKS());
    const first = drawn(oneMap({ route: ROUTE }), before.map);
    frameMaps(first);
    before.map.camera.resetCamera(MOVED.up, MOVED.lookAt, MOVED.eye);
    const views = mapViews(first);

    const after = cameraMap(BLOCKS());
    const second = drawn(oneMap({ route }), after.map);
    const drive = { done: Promise.resolve(), stop: jest.fn() };
    (second as any).tours = [drive];
    keepMapViews(second, views);
    return { map: after.map, drive };
  }

  test.each(Object.entries({
    path: [[-87.638, 41.878], [-87.622, 41.882]], bbox: [-87.66, 41.87, -87.6, 41.89],
    driveSeconds: 30, turnSeconds: 6, riseSeconds: 10, eyeHeight: 20, lookAhead: 60,
  }))("whose %s the document changed is another camera: the redraw frames the map, and the run's drive plays on", (field, value) => {
    const { map, drive } = drawnAgain({ ...ROUTE, [field]: value });
    expectView(map.camera.view, turned(FRAMED.lookAt, HIGH, 0, 0));
    expect(drive.stop).not.toHaveBeenCalled();
  });

  test("written with its fields in another order is the same camera: the view is put back, and the run's drive stops", () => {
    const { map, drive } = drawnAgain(Object.fromEntries(Object.entries(ROUTE).reverse()));
    expect(map.camera.view).toEqual(MOVED);
    expect(drive.stop).toHaveBeenCalled();
  });
});

// A map drawn again after an edit (one a Map Editor node feeds) keeps its view.
describe("a draw that keeps the view", () => {
  const TILTED = oneMap({ pitch: 50, bearing: 30 });
  const MOVED: View = { eye: [250, 120, 160], lookAt: [300, 200, 0], up: [0, 1, 0] };

  test("puts back the view the person moved the map to, and does not turn it again", () => {
    const before = cameraMap(BLOCKS());
    const first = drawn(TILTED, before.map);
    frameMaps(first);
    before.map.camera.resetCamera(MOVED.up, MOVED.lookAt, MOVED.eye);
    const views = mapViews(first);

    // The same camera, written in another order.
    const after = cameraMap(BLOCKS());
    keepMapViews(drawn(oneMap({ bearing: 30, pitch: 50 }), after.map), views);
    expect(after.map.camera.resetCamera).toHaveBeenCalledTimes(1);
    expect(after.map.camera.view).toEqual(MOVED);
  });

  test("keeps the camera of a map nobody moved, draw after draw, the eye never closer", () => {
    const opened = cameraMap(BLOCKS());
    let grammar = drawn(TILTED, opened.map);
    frameMaps(grammar);
    const view = opened.map.camera.view;
    expectView(view, turned(FRAMED.lookAt, HIGH, 50, 30));
    for (let draw = 0; draw < 3; draw += 1) {
      const next = cameraMap(BLOCKS());
      const views = mapViews(grammar);
      grammar = drawn(TILTED, next.map);
      keepMapViews(grammar, views);
      expectView(next.map.camera.view, view);
    }
  });

  test("frames a map whose camera the document changed, and turns it by the new camera", () => {
    const before = cameraMap(BLOCKS());
    const first = drawn(TILTED, before.map);
    frameMaps(first);
    before.map.camera.resetCamera(MOVED.up, MOVED.lookAt, MOVED.eye);
    const views = mapViews(first);

    const after = cameraMap(BLOCKS());
    keepMapViews(drawn(oneMap({ pitch: 20, bearing: 270 }), after.map), views);
    expectView(after.map.camera.view, turned(FRAMED.lookAt, HIGH, 20, 270));
  });

  test("frames a map whose camera the document took out straight down on its layers", () => {
    const before = cameraMap(BLOCKS());
    const first = drawn(TILTED, before.map);
    frameMaps(first);
    const views = mapViews(first);

    const after = cameraMap(BLOCKS());
    keepMapViews(drawn(oneMap(), after.map), views);
    expectView(after.map.camera.view, turned(FRAMED.lookAt, HIGH, 0, 0));
  });

  test("keeps the view of a map in terrain mode, as it keeps a flat map's", () => {
    const before = cameraMap(BLOCKS());
    before.map._terrainRenderPath = {};
    const first = drawn(TILTED, before.map);
    frameMaps(first);
    before.map.camera.resetCamera(MOVED.up, MOVED.lookAt, MOVED.eye);
    const views = mapViews(first);

    const after = cameraMap(BLOCKS());
    after.map._terrainRenderPath = {};
    keepMapViews(drawn(TILTED, after.map), views);
    expect(after.map.camera.view).toEqual(MOVED);
  });

  test("the R key on a map put back frames and turns it by its camera", () => {
    const before = cameraMap(BLOCKS());
    const first = drawn(TILTED, before.map);
    frameMaps(first);
    before.map.camera.resetCamera(MOVED.up, MOVED.lookAt, MOVED.eye);
    const views = mapViews(first);

    const after = cameraMap(BLOCKS());
    keepMapViews(drawn(TILTED, after.map), views);
    expect(after.map.camera.view).toEqual(MOVED);
    after.map.resetCamera();
    expectView(after.map.camera.view, turned(FRAMED.lookAt, HIGH, 50, 30));
    expect(after.ownReset).not.toHaveBeenCalled();
  });
});
