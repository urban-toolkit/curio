/**
 * An Autark map opens framed on the layers it draws (#773), not 10,000 world
 * units above its origin whatever they hold. The node frames it with
 * autk-map's own `fitBounds`, which the stand-in maps here take from
 * _support/autkMapFit (held to autk-map by autkMapFitBounds.test.ts), at the
 * size its canvas is laid out at: a map whose renderer still draws at another
 * size is sized to its canvas first. A map in terrain mode keeps the fit its
 * run gave it, unless the run's end sized it or a window resize sized it
 * after that fit while the run loaded: then autk-map fits it again.
 */
import * as path from "path";
import {
  drawnExtent, drawsImageryIn, frameMaps, keepMapViews, mapViews, showsTilesIn, sizedOffCanvas, sizeMapsToCanvas,
} from "../../../adapters/node/autkMapView";
import { autkCoreBuild } from "../../_support/autkComputeStandIns";
import { grammarThatRan } from "../../_support/autkGrammarMaps";
import { fittedCamera, rendererAt, resizedWithTheWindow, unseen, withFitBounds } from "../../_support/autkMapFit";

// autk-map 5 requires autk-core's package, whose CommonJS entry loads its ES
// build: it gets autk-core's own CommonJS build, as the other tests of
// Autark's builds do.
jest.mock("@urban-toolkit/autk-core", () => require("../../_support/autkComputeStandIns").autkCoreBuild(), { virtual: true });

/**
 * autk-map's own resize, the one a window resize runs (`ResizeEvents`), which
 * Curio sizes a map to its canvas with: the class of a map of the autk-map
 * build the app bundles, made without WebGPU, which only its `init()` asks for.
 */
const OwnResizeEvents = (() => {
  const { AutkMap } = require(path.resolve(
    __dirname, "../../../../node_modules/@urban-toolkit/autk-map/dist/autk-map.umd.cjs",
  ));
  const canvas = document.createElement("canvas");
  document.body.appendChild(canvas);
  return new AutkMap(canvas)._resizeEvents.constructor;
})();

const FOVY = (45 * Math.PI) / 180;
/** Where the stand-in maps draw their layers from, in the world's coordinates. */
const ORIGIN = [1000, 2000];

// A document of one map with one layer.
const ONE_MAP = { map: { layerRefs: [{ dataRef: "input_0" }] } };

type View = { eye: number[]; lookAt: number[]; up: number[] };

// autk-map's camera as frameMaps uses it: the view `resetCamera` sets, which its getters read.
function fakeCamera() {
  const camera: any = {
    view: { eye: [0, 0, 10000], lookAt: [0, 0, 0], up: [0, 1, 0] } as View,
    getEye: () => [...camera.view.eye],
    getLookAt: () => [...camera.view.lookAt],
    getUp: () => [...camera.view.up],
    getFovyRadians: () => FOVY,
    resize: jest.fn(),
  };
  camera.resetCamera = jest.fn((up: number[], lookAt: number[], eye: number[]) => {
    camera.view = { eye: [...eye], lookAt: [...lookAt], up: [...up] };
  });
  return camera;
}

// An AutkMap with its layers drawn from ORIGIN, its camera, its fitBounds, its
// controls and a canvas laid out at width by height, which its renderer
// follows on a window resize, as autk-map's does, and autk-map's own resize
// (`_resizeEvents`). Its renderer draws at the canvas's size, at 2 device
// pixels to a CSS pixel, unless a test gives one.
function fakeMap(layers: any[], width = 480, height = 300, renderer: any = { pixelWidth: width * 2, pixelHeight: height * 2 }) {
  const canvas = document.createElement("canvas");
  Object.defineProperty(canvas, "offsetWidth", { get: () => width, configurable: true });
  Object.defineProperty(canvas, "offsetHeight", { get: () => height, configurable: true });
  const ownReset = jest.fn();
  const map: any = resizedWithTheWindow(withFitBounds({
    canvas,
    camera: fakeCamera(),
    renderer,
    ui: { handleResize: jest.fn() },
    layerManager: { layers, hasOrigin: true, origin: ORIGIN },
    resetCamera: ownReset,
    requestRender: jest.fn(),
  }));
  map._resizeEvents = new OwnResizeEvents(map);
  return { map, ownReset, canvas };
}

// A flat layer's mesh, x, y per vertex, around (cx, cy), w by h.
function flatLayer(cx: number, cy: number, w: number, h: number) {
  return {
    position: new Float32Array([cx - w / 2, cy - h / 2, cx + w / 2, cy - h / 2, cx + w / 2, cy + h / 2, cx - w / 2, cy + h / 2]),
    _dimension: 2,
  };
}

// A buildings layer's mesh, x, y and a height per vertex, around (cx, cy), w by h, its tallest roof top high.
function buildingsLayer(cx: number, cy: number, w: number, h: number, top: number) {
  return {
    position: new Float32Array([
      cx - w / 2, cy - h / 2, 0, cx + w / 2, cy - h / 2, top, cx + w / 2, cy + h / 2, top / 2, cx - w / 2, cy + h / 2, 0,
    ]),
    _dimension: 3,
  };
}

describe("drawnExtent", () => {
  test("joins every layer's vertices: flat meshes, a raster's quad, points and buildings with their heights", () => {
    const buildings = { position: new Float32Array([-300, -200, 0, 300, 200, 234, 0, 0, 120]), _dimension: 3 };
    const raster = { position: new Float32Array([-400, -100, 400, -100, 400, 100, -400, 100]) };
    const points = { pointInstances: new Float32Array([10, 500, -20, -450]) };
    expect(drawnExtent([buildings, raster, points])).toEqual({ minX: -400, minY: -450, maxX: 400, maxY: 500, top: 234 });
  });

  test("a layer that drew nothing adds nothing, and no geometry is no extent", () => {
    expect(drawnExtent([{ position: new Float32Array(0), _dimension: 2 }, { layerInfo: {} }])).toBeNull();
    expect(drawnExtent([])).toBeNull();
  });
});

describe("the framing", () => {
  /** What framing a map that drew *layers* gave its camera: up, look-at, eye and far plane. */
  function framedOn(layers: any[]) {
    const { map } = fakeMap(layers);
    frameMaps(grammarThatRan(ONE_MAP, map));
    expect(map.camera.resetCamera).toHaveBeenCalledTimes(1);
    const [up, lookAt, eye, far] = map.camera.resetCamera.mock.calls[0];
    return { up, lookAt, eye, far };
  }

  test("looks straight down on the middle of the layers, the extent's limiting side over the view with 8% to spare", () => {
    const { up, lookAt, eye } = framedOn([flatLayer(700, 300, 1200, 700)]);
    expect(up).toEqual([0, 1, 0]);
    expect(lookAt).toEqual([700, 300, 0]);
    expect(eye[0]).toBe(700);
    expect(eye[1]).toBe(300);
    // 1,200 wide on a view 1.6 times wider than tall needs more height than
    // 700 tall: the width is the side that fits.
    const visibleWidth = 2 * Math.tan(FOVY / 2) * 1.6 * eye[2];
    expect(visibleWidth).toBeCloseTo(1200 * 1.08, 6);
  });

  test("a tall extent fits by its height", () => {
    const { eye } = framedOn([flatLayer(50, 1000, 100, 2000)]);
    expect(2 * Math.tan(FOVY / 2) * eye[2]).toBeCloseTo(2000 * 1.08, 6);
  });

  test("buildings lift the camera by the tallest, so the roofs fit as the ground would", () => {
    const flat = framedOn([flatLayer(600, 350, 1200, 700)]);
    const tall = framedOn([buildingsLayer(600, 350, 1200, 700, 234)]);
    expect(tall.lookAt).toEqual(flat.lookAt);
    expect(tall.eye[2] - flat.eye[2]).toBeCloseTo(234, 6);
  });

  test("a country-sized extent is framed whole, each corner of its ground in view through the camera's matrix", () => {
    const { up, lookAt, eye, far } = framedOn([flatLayer(2.25e6, 1.5e6, 4.5e6, 3e6)]);
    expect(2 * Math.tan(FOVY / 2) * 1.6 * eye[2]).toBeGreaterThanOrEqual(4.5e6);
    expect(far).toBeGreaterThan(eye[2]);
    // autk-core's camera, given that view on the renderer's 960 by 600 pixels,
    // shows each corner of the country's ground in view. autk-core keeps a
    // perspective camera's far plane at least four times its eye's height, so
    // the ground below the eye always lies within it.
    const { Camera } = autkCoreBuild();
    const camera = new Camera();
    camera.resetCamera(up, lookAt, eye, far);
    camera.resize(960, 600);
    expect(unseen(camera.getViewProjectionMatrix(), [[0, 0, 0], [4.5e6, 0, 0], [4.5e6, 3e6, 0], [0, 3e6, 0]])).toEqual([]);
  });
});

describe("frameMaps", () => {
  test("each map's camera frames the layers it drew, once per map however many dataRefs it draws", () => {
    // The Loop's few blocks, about 1,200 by 700 around (40, -10) from the origin.
    const { map } = fakeMap([flatLayer(40, -10, 1200, 700), flatLayer(40, -10, 600, 300)]);
    frameMaps(grammarThatRan({ map: { layerRefs: [{ dataRef: "input_0" }, { dataRef: "input_1" }] } }, map));

    expect(map.camera.resetCamera).toHaveBeenCalledTimes(1);
    const [up, lookAt, eye] = map.camera.resetCamera.mock.calls[0];
    expect(up).toEqual([0, 1, 0]);
    expect(lookAt).toEqual([40, -10, 0]);
    expect(eye).toEqual(fittedCamera([-560, -360, 640, 340], 0, 1.6, FOVY).eye);
    // autk-map's own default is 10,000 units up: this is about 7 times closer.
    expect(eye[2]).toBeLessThan(10000 / 6);
    expect(map.camera.resize).toHaveBeenCalledWith(960, 600);
  });

  test("the map's R key frames it the same way", () => {
    const { map, ownReset } = fakeMap([flatLayer(0, 0, 1200, 700)]);
    frameMaps(grammarThatRan(ONE_MAP, map));
    map.camera.resetCamera.mockClear();
    map.resetCamera();
    expect(map.camera.resetCamera).toHaveBeenCalledTimes(1);
    expect(ownReset).not.toHaveBeenCalled();
  });

  test("a map that drew one point, or nothing, keeps autk-map's own view", () => {
    const one = fakeMap([{ pointInstances: new Float32Array([5, 5]) }]);
    const none = fakeMap([]);
    frameMaps(grammarThatRan({
      map: [{ layerRefs: [{ dataRef: "input_0" }] }, { layerRefs: [{ dataRef: "input_1" }] }],
    }, one.map, none.map));
    expect(one.map.camera.resetCamera).not.toHaveBeenCalled();
    expect(none.map.camera.resetCamera).not.toHaveBeenCalled();
    expect(one.ownReset).toHaveBeenCalledTimes(1);
    expect(none.ownReset).toHaveBeenCalledTimes(1);
  });

  test("a map in terrain mode keeps the view autk-map fits it at, and its R key fits it again", () => {
    const { map, ownReset } = fakeMap([flatLayer(0, 0, 1200, 700)]);
    map._terrainRenderPath = {};
    frameMaps(grammarThatRan(ONE_MAP, map));
    expect(map.camera.resetCamera).not.toHaveBeenCalled();
    expect(ownReset).not.toHaveBeenCalled();
    // R: autk-map's own fit, the terrain's, never Curio's framing on the layers.
    map.resetCamera();
    expect(ownReset).toHaveBeenCalledTimes(1);
    expect(map.camera.resetCamera).not.toHaveBeenCalled();
  });

  test("a map in terrain mode is fit again as its run ends when the run sized it to its canvas, or a window resize sized it after its fit while the run loaded", () => {
    // Each drew at 480 by 300 as its run fit it to its terrain; the first is
    // shown at 300 by 300, the others at 480 by 300.
    const sized = fakeMap([], 300, 300, rendererAt(480, 300));
    const kept = fakeMap([], 480, 300, rendererAt(480, 300));
    const resized = fakeMap([], 480, 300, rendererAt(480, 300));
    const runs = [sized, kept, resized].map(({ map }) => {
      map._terrainRenderPath = {};
      return grammarThatRan(ONE_MAP, map);
    });
    sizeMapsToCanvas(runs[0]);
    sizeMapsToCanvas(runs[1]);
    sizeMapsToCanvas(runs[2], true);
    runs.forEach((grammar) => frameMaps(grammar));

    // autk-map's own fit, the terrain's, once the map draws at its canvas's size...
    expect(sized.ownReset).toHaveBeenCalledTimes(1);
    expect(sized.ownReset.mock.invocationCallOrder[0]).toBeGreaterThan(sized.map.renderer.resize.mock.invocationCallOrder[0]);
    expect(resized.ownReset).toHaveBeenCalledTimes(1);
    // ...and a map its run fit at the size it is shown at keeps that fit.
    expect(kept.ownReset).not.toHaveBeenCalled();
    for (const { map } of [sized, kept, resized]) expect(map.camera.resetCamera).not.toHaveBeenCalled();
  });

  test("a map drawn while hidden is framed when it is first shown, at the size it is shown at", () => {
    let shown = { width: 0, height: 0 };
    const { map, canvas } = fakeMap([flatLayer(0, 0, 1200, 700)]);
    Object.defineProperty(canvas, "offsetWidth", { get: () => shown.width });
    Object.defineProperty(canvas, "offsetHeight", { get: () => shown.height });
    frameMaps(grammarThatRan(ONE_MAP, map));
    expect(map.camera.resetCamera).not.toHaveBeenCalled();

    window.dispatchEvent(new Event("resize"));
    expect(map.camera.resetCamera).not.toHaveBeenCalled();

    shown = { width: 300, height: 600 };
    window.dispatchEvent(new Event("resize"));
    expect(map.camera.resetCamera).toHaveBeenCalledTimes(1);
    const eye = map.camera.resetCamera.mock.calls[0][2];
    // autk-map sized its renderer to the canvas on that resize, before the node framed it.
    expect(eye).toEqual(fittedCamera([-600, -350, 600, 350], 0, 0.5, FOVY).eye);

    // Once only: a later resize keeps whatever view the map has by then.
    window.dispatchEvent(new Event("resize"));
    expect(map.camera.resetCamera).toHaveBeenCalledTimes(1);
  });

  test("a map that still draws at its node's size before its last resize is sized to its canvas, then framed at that size", () => {
    // Made at 480 by 300, and framed with its canvas laid out at 300 by 300:
    // the window resize that would size it waits for its node to settle.
    const renderer = rendererAt(480, 300);
    const { map } = fakeMap([flatLayer(0, 0, 1200, 700)], 300, 300, renderer);
    const ownResize = jest.spyOn(map._resizeEvents, "resize");
    expect(sizedOffCanvas(map)).toBe(true);
    frameMaps(grammarThatRan(ONE_MAP, map));

    // With autk-map's own resize, once: its camera and its renderer to the
    // canvas, at the window's device pixel ratio, then its controls.
    expect(ownResize).toHaveBeenCalledTimes(1);
    expect(map.camera.resize.mock.calls[0]).toEqual([300, 300]);
    expect(renderer.resize.mock.calls).toEqual([[300, 300, window.devicePixelRatio || 1]]);
    expect(map.ui.handleResize).toHaveBeenCalledTimes(1);
    expect(sizedOffCanvas(map)).toBe(false);
    // Framed for the 300 by 300 it is shown at, not the 480 by 300 it drew at.
    expect(map.camera.resetCamera).toHaveBeenCalledTimes(1);
    const eye = map.camera.resetCamera.mock.calls[0][2];
    expect(eye).toEqual(fittedCamera([-600, -350, 600, 350], 0, 1, FOVY).eye);
    expect(eye).not.toEqual(fittedCamera([-600, -350, 600, 350], 0, 480 / 300, FOVY).eye);
    expect(map.camera.resize).toHaveBeenLastCalledWith(renderer.pixelWidth, renderer.pixelHeight);
    expect([renderer.cssWidth, renderer.cssHeight]).toEqual([300, 300]);
  });

  test("a map that draws at its canvas's size is framed with no resize", () => {
    const renderer = rendererAt(480, 300);
    const { map } = fakeMap([flatLayer(0, 0, 1200, 700)], 480, 300, renderer);
    expect(sizedOffCanvas(map)).toBe(false);
    frameMaps(grammarThatRan(ONE_MAP, map));

    expect(renderer.resize).not.toHaveBeenCalled();
    expect(map.ui.handleResize).not.toHaveBeenCalled();
    expect(map.camera.resetCamera.mock.calls[0][2]).toEqual(fittedCamera([-600, -350, 600, 350], 0, 480 / 300, FOVY).eye);
  });

  test("sizedOffCanvas: a map destroyed, or whose canvas is not laid out, is not one that draws at another size", () => {
    const destroyed = fakeMap([], 300, 300, rendererAt(480, 300)).map;
    destroyed._isDestroyed = true;
    expect(sizedOffCanvas(destroyed)).toBe(false);
    expect(sizedOffCanvas(fakeMap([], 0, 0, rendererAt(480, 300)).map)).toBe(false);
    expect(sizedOffCanvas(fakeMap([], 300, 300, rendererAt(480, 300)).map)).toBe(true);
    expect(sizedOffCanvas(fakeMap([], 480, 600, rendererAt(480, 300)).map)).toBe(true);
    expect(sizedOffCanvas(undefined)).toBe(false);
  });

  test("a map framed is asked for a frame, since it draws on demand: at once, on the R key and when first shown", () => {
    const { map } = fakeMap([flatLayer(0, 0, 1200, 700)]);
    frameMaps(grammarThatRan(ONE_MAP, map));
    expect(map.requestRender).toHaveBeenCalledTimes(1);
    map.resetCamera();
    expect(map.requestRender).toHaveBeenCalledTimes(2);

    let shown = { width: 0, height: 0 };
    const hidden = fakeMap([flatLayer(0, 0, 1200, 700)]);
    Object.defineProperty(hidden.canvas, "offsetWidth", { get: () => shown.width });
    Object.defineProperty(hidden.canvas, "offsetHeight", { get: () => shown.height });
    frameMaps(grammarThatRan(ONE_MAP, hidden.map));
    expect(hidden.map.requestRender).not.toHaveBeenCalled();
    shown = { width: 300, height: 600 };
    window.dispatchEvent(new Event("resize"));
    expect(hidden.map.requestRender).toHaveBeenCalledTimes(1);
  });

  test("a grammar with no maps, or a map without autk-map's camera, is left alone", () => {
    expect(() => frameMaps({})).not.toThrow();
    expect(() => frameMaps(grammarThatRan(ONE_MAP, {}))).not.toThrow();
  });

  test("each of two maps that draw one table is framed on what it drew", () => {
    const first = fakeMap([flatLayer(40, -10, 1200, 700)]);
    const second = fakeMap([flatLayer(40, -10, 1200, 700)]);
    frameMaps(grammarThatRan({
      map: [{ layerRefs: [{ dataRef: "input_0" }] }, { layerRefs: [{ dataRef: "input_0" }] }],
    }, first.map, second.map));
    expect(first.map.camera.resetCamera).toHaveBeenCalledTimes(1);
    expect(second.map.camera.resetCamera).toHaveBeenCalledTimes(1);
    expect(first.map.camera.resetCamera.mock.calls[0][1]).toEqual([40, -10, 0]);
  });

  test("a map that draws an input as map tiles is framed on its layers and the image together, on the image alone with no layer, and by its R key", () => {
    const both = fakeMap([flatLayer(0, 0, 1200, 700)]);
    const alone = fakeMap([]);
    // In the world's coordinates, east and north of ORIGIN, round which the layer lies.
    for (const { map } of [both, alone]) drawsImageryIn(map, [1600, 2100, 3000, 3000]);
    frameMaps(grammarThatRan({ map: [ONE_MAP.map, { layerRefs: [] }] }, both.map, alone.map));
    const framed = ({ map }: typeof both) => map.camera.resetCamera.mock.calls[0].slice(0, 3);
    const viewOn = (extent: number[]) => {
      const { up, lookAt, eye } = fittedCamera(extent, 0, 1.6, FOVY);
      return [up, lookAt, eye];
    };
    expect(framed(both)).toEqual(viewOn([-600, -350, 2000, 1000]));
    expect(framed(alone)).toEqual(viewOn([600, 100, 2000, 1000]));
    alone.map.camera.resetCamera.mockClear();
    alone.map.resetCamera();
    expect(framed(alone)).toEqual(viewOn([600, 100, 2000, 1000]));
  });

  test("a map over an image that a tile service holds is framed on its layers alone, on the image when they draw nothing, and by its R key", () => {
    // The image reaches far past the layer, as a country's does past a block.
    const image = [-499000, -298000, 501000, 302000];
    const under = fakeMap([flatLayer(0, 0, 1200, 700)]);
    const alone = fakeMap([]);
    // A layer whose table had no row drew nothing.
    const empty = fakeMap([{ position: new Float32Array(0), _dimension: 2 }]);
    for (const { map } of [under, alone, empty]) drawsImageryIn(map, image, true);
    frameMaps(grammarThatRan({ map: [ONE_MAP.map, { layerRefs: [] }, ONE_MAP.map] }, under.map, alone.map, empty.map));
    /** Each view *map* was framed at. */
    const framed = ({ map }: typeof under) => map.camera.resetCamera.mock.calls.map((call: number[][]) => call.slice(0, 3));
    const viewOn = (extent: number[]) => {
      const { up, lookAt, eye } = fittedCamera(extent, 0, 1.6, FOVY);
      return [up, lookAt, eye];
    };
    const onLayer = viewOn([-600, -350, 600, 350]);
    const onImage = viewOn([-500000, -300000, 500000, 300000]);
    expect([under, alone, empty].map(framed)).toEqual([[onLayer], [onImage], [onImage]]);
    under.map.resetCamera();
    alone.map.resetCamera();
    expect([under, alone].map(framed)).toEqual([[onLayer, onLayer], [onImage, onImage]]);
  });

  test("a map with tiles selected on it again is framed on them and its layers together, over an image a tile service holds without it, and by its R key", () => {
    const tiles = [1700, 2600, 1800, 2700];
    const under = fakeMap([flatLayer(0, 0, 1200, 700)]);
    const alone = fakeMap([]);
    // A tile service named by the document itself says no extent.
    const streets = fakeMap([]);
    const own = fakeMap([]);
    for (const { map } of [under, alone, streets, own]) showsTilesIn(map, tiles);
    for (const { map } of [under, alone]) drawsImageryIn(map, [-499000, -298000, 501000, 302000], true);
    // An image of this Curio's own is shown whole.
    drawsImageryIn(own.map, [1600, 2100, 3000, 3000]);
    frameMaps(grammarThatRan({ map: [ONE_MAP.map, { layerRefs: [] }, { layerRefs: [] }, { layerRefs: [] }] }, under.map, alone.map, streets.map, own.map));
    const eyes = ({ map }: typeof under) => map.camera.resetCamera.mock.calls.map((call: number[][]) => call[2]);
    const eyeOn = (extent: number[]) => fittedCamera(extent, 0, 1.6, FOVY).eye;
    const onTiles = eyeOn([700, 600, 800, 700]);
    expect([under, alone, streets, own].map(eyes)).toEqual([
      [eyeOn([-600, -350, 800, 700])], [onTiles], [onTiles], [eyeOn([600, 100, 2000, 1000])],
    ]);
    alone.map.resetCamera();
    expect(eyes(alone)).toEqual([onTiles, onTiles]);
  });

  test("an image, or tiles, with no place in the map's CRS are left out of the framing", () => {
    const { map } = fakeMap([flatLayer(0, 0, 1200, 700)]);
    drawsImageryIn(map, [1600, 2100, Infinity, 3000]);
    showsTilesIn(map, [1600, NaN, 1700, 2200]);
    frameMaps(grammarThatRan(ONE_MAP, map));
    expect(map.camera.resetCamera.mock.calls[0][2]).toEqual(fittedCamera([-600, -350, 600, 350], 0, 1.6, FOVY).eye);
  });
});

// A map drawn again after an edit (the Map Editor node's) keeps its view.
describe("mapViews and keepMapViews", () => {
  /** A map whose camera stands at *view*, its layers drawn relative to *origin*. */
  function viewedMap(view: View, origin: number[] | null) {
    const made = fakeMap([flatLayer(0, 0, 1200, 700)]);
    made.map.camera.view = { eye: [...view.eye], lookAt: [...view.lookAt], up: [...view.up] };
    made.map.layerManager = {
      layers: made.map.layerManager.layers,
      hasOrigin: origin !== null,
      get origin() {
        if (origin === null) throw new Error("Layer origin has not been initialized");
        return origin;
      },
    };
    return made;
  }
  const ZOOMED = { eye: [120, -40, 300], lookAt: [120, -40, 0], up: [0, 1, 0] };

  test("a map's view is its camera's eye, look-at and up, with the origin its layers are drawn from", () => {
    const { map } = viewedMap(ZOOMED, [1000, 2000]);
    const terrain = viewedMap(ZOOMED, [0, 0]);
    terrain.map._terrainRenderPath = {};
    const unready = viewedMap(ZOOMED, null);
    expect(mapViews(grammarThatRan({
      map: [
        { layerRefs: [{ dataRef: "input_0" }] },
        { layerRefs: [{ dataRef: "input_0" }] },
        { layerRefs: [{ dataRef: "input_0" }] },
      ],
    }, map, terrain.map, unready.map))).toEqual([
      { ...ZOOMED, origin: [1000, 2000] },
      { ...ZOOMED, origin: [0, 0] },
      { ...ZOOMED, origin: null },
    ]);
    expect(mapViews({})).toEqual([]);
  });

  test("a redraw puts the camera back where the last map's was, not framed on the layers", () => {
    const before = viewedMap(ZOOMED, [1000, 2000]);
    const views = mapViews(grammarThatRan(ONE_MAP, before.map));
    const after = viewedMap({ eye: [0, 0, 10000], lookAt: [0, 0, 0], up: [0, 1, 0] }, [1000, 2000]);

    keepMapViews(grammarThatRan(ONE_MAP, after.map), views);

    expect(after.map.camera.resetCamera).toHaveBeenCalledTimes(1);
    expect(after.map.camera.resetCamera).toHaveBeenCalledWith([0, 1, 0], [120, -40, 0], [120, -40, 300]);
    expect(after.map.camera.resize).toHaveBeenCalledWith(960, 600);
    expect(after.map.requestRender).toHaveBeenCalledTimes(1);
  });

  test("when a removal moves the map's origin, the camera moves with it and the same ground stays in view", () => {
    const before = viewedMap(ZOOMED, [1000, 2000]);
    const views = mapViews(grammarThatRan(ONE_MAP, before.map));
    // A building at the first layer's edge is gone: its middle moved 10 east and 5 south.
    const after = viewedMap(ZOOMED, [1010, 1995]);

    keepMapViews(grammarThatRan(ONE_MAP, after.map), views);

    // The ground at (1120, 1960) is at (110, -35) from the new origin.
    expect(after.map.camera.resetCamera).toHaveBeenCalledWith([0, 1, 0], [110, -35, 0], [110, -35, 300]);
  });

  test("a map drawn while hidden and drawn again before it was shown is framed, not put at autk-map's own camera", () => {
    let shown = { width: 0, height: 0 };
    const hidden = viewedMap({ eye: [0, 0, 10000], lookAt: [0, 0, 0], up: [0, 1, 0] }, [0, 0]);
    Object.defineProperty(hidden.canvas, "offsetWidth", { get: () => shown.width });
    Object.defineProperty(hidden.canvas, "offsetHeight", { get: () => shown.height });
    frameMaps(grammarThatRan(ONE_MAP, hidden.map));
    expect(hidden.map.camera.resetCamera).not.toHaveBeenCalled();

    const views = mapViews(grammarThatRan(ONE_MAP, hidden.map));
    expect(views).toEqual([null]);
    const next = viewedMap(ZOOMED, [0, 0]);
    keepMapViews(grammarThatRan(ONE_MAP, next.map), views);
    expect(next.map.camera.resetCamera).toHaveBeenCalledTimes(1);
    expect(next.map.camera.resetCamera.mock.calls[0][1]).toEqual([0, 0, 0]);

    // Framed once shown, its view is kept, though it is hidden again.
    shown = { width: 300, height: 600 };
    window.dispatchEvent(new Event("resize"));
    expect(hidden.map.camera.resetCamera).toHaveBeenCalledTimes(1);
    shown = { width: 0, height: 0 };
    expect(mapViews(grammarThatRan(ONE_MAP, hidden.map))[0]).not.toBeNull();
  });

  test("a map with no view to keep is framed on its layers, and the R key frames a kept map", () => {
    const first = viewedMap(ZOOMED, [0, 0]);
    const second = viewedMap(ZOOMED, [0, 0]);
    keepMapViews(grammarThatRan({
      map: [{ layerRefs: [{ dataRef: "input_0" }] }, { layerRefs: [{ dataRef: "input_0" }] }],
    }, first.map, second.map), [{ ...ZOOMED, origin: [0, 0] }]);
    expect(first.map.camera.resetCamera.mock.calls[0][1]).toEqual([120, -40, 0]);
    expect(second.map.camera.resetCamera.mock.calls[0][1]).toEqual([0, 0, 0]);

    first.map.camera.resetCamera.mockClear();
    first.map.resetCamera();
    expect(first.map.camera.resetCamera).toHaveBeenCalledTimes(1);
    expect(first.map.camera.resetCamera.mock.calls[0][1]).toEqual([0, 0, 0]);
    expect(first.ownReset).not.toHaveBeenCalled();
  });

  describe("by each map's key, with the document each grammar drew", () => {
    // Loaded in each test with the panes of the document it reads keys from, which the module's first version took none of.
    const byKey = () =>
      require("../../../adapters/node/autkMapView") as {
        mapViews: (grammar: unknown, panes?: unknown) => Array<any>;
        keepMapViews: (grammar: unknown, views: ReadonlyArray<any>, panes?: unknown) => void;
      };
    const { panesOf } = require("../../_support/autkArrangeViews");
    const LAYERS = [{ dataRef: "input_0" }];
    const FAR_OFF = { eye: [-50, 70, 900], lookAt: [-50, 70, 0], up: [0, 1, 0] };
    const AT_REST = { eye: [0, 0, 10000], lookAt: [0, 0, 0], up: [0, 1, 0] };

    test("each map keeps its own view, found by its id, though the document lists the maps in another order", () => {
      const before = { map: [{ id: "streets", layerRefs: LAYERS }, { id: "parks", layerRefs: LAYERS }] };
      const views = byKey().mapViews(
        grammarThatRan(before, viewedMap(ZOOMED, [0, 0]).map, viewedMap(FAR_OFF, [0, 0]).map), panesOf(before),
      );
      expect(views.map((view) => view?.key)).toEqual(["streets", "parks"]);

      const after = { map: [{ id: "parks", layerRefs: LAYERS }, { id: "streets", layerRefs: LAYERS }] };
      const parks = viewedMap(AT_REST, [0, 0]);
      const streets = viewedMap(AT_REST, [0, 0]);
      byKey().keepMapViews(grammarThatRan(after, parks.map, streets.map), views, panesOf(after));

      expect(parks.map.camera.resetCamera).toHaveBeenCalledWith([0, 1, 0], [-50, 70, 0], [-50, 70, 900]);
      expect(streets.map.camera.resetCamera).toHaveBeenCalledWith([0, 1, 0], [120, -40, 0], [120, -40, 300]);
    });

    test("a map with no id is known by its index, and a map whose key no view has is framed on its layers", () => {
      const before = { map: [{ layerRefs: LAYERS }] };
      const views = byKey().mapViews(grammarThatRan(before, viewedMap(ZOOMED, [0, 0]).map), panesOf(before));
      expect(views.map((view) => view?.key)).toEqual([0]);

      // A map with an id goes first: the map with none is now the second, and both are framed.
      const after = { map: [{ id: "new", layerRefs: LAYERS }, { layerRefs: LAYERS }] };
      const added = viewedMap(AT_REST, [0, 0]);
      const moved = viewedMap(AT_REST, [0, 0]);
      byKey().keepMapViews(grammarThatRan(after, added.map, moved.map), views, panesOf(after));
      expect(added.map.camera.resetCamera.mock.calls[0][1]).toEqual([0, 0, 0]);
      expect(moved.map.camera.resetCamera.mock.calls[0][1]).toEqual([0, 0, 0]);

      // Where it stays first, it keeps its view.
      const again = viewedMap(AT_REST, [0, 0]);
      byKey().keepMapViews(grammarThatRan(before, again.map), views, panesOf(before));
      expect(again.map.camera.resetCamera).toHaveBeenCalledWith([0, 1, 0], [120, -40, 0], [120, -40, 300]);
    });
  });
});
