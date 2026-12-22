/**
 * The map the next draw replaces, as a Map Editor node's overlay reads it
 * until that draw registers its own map (utils/editFeatures/mapEditBus,
 * `registerEditMap`). autk-map 5's destroy, as the next draw starts, clears
 * the map's layer manager: its layers go, and reading its origin throws. The
 * overlay still finds a feature under a click on that map, while its canvas
 * is on the page and once the draw took it off: it projects with the origin
 * the map had when it was registered, and reaches a point as far as its layer
 * drew it then.
 *
 * The map stands in for autk-map 5's: its layer manager's origin throws once
 * cleared, and its destroy clears it.
 */
import { MAP_METRES } from "../../utils/editFeatures/layerCoordinates";
import { editMapLayer, editMapOrigin, registerEditMap } from "../../utils/editFeatures/mapEditBus";
import { drawnSize, projectionOf } from "../../utils/editFeatures/mapEditGeometry";

/** How many pixels wide and tall the map's canvas is laid out. */
const SIZE = 400;

/**
 * A map of autk-map 5 on a canvas of the page, looking straight down, a unit
 * to a pixel, its origin at (1000, 2000), with a layer of points drawn 30
 * units wide. jsdom lays nothing out: the canvas measures SIZE pixels square
 * while it is on the page, and nothing once it left it, as a browser
 * measures one.
 */
function drawnMap() {
  let origin: number[] | undefined = [1000, 2000];
  let layers: any[] = [{ layerInfo: { id: "stops", typeLayer: "points" }, layerRenderInfo: { pointSize: 30 } }];
  const canvas = document.createElement("canvas");
  const side = () => (canvas.isConnected ? SIZE : 0);
  Object.defineProperty(canvas, "offsetWidth", { get: side });
  Object.defineProperty(canvas, "offsetHeight", { get: side });
  document.body.appendChild(canvas);
  const eye = [SIZE / 2, SIZE / 2, 10000];
  return {
    canvas,
    camera: {
      getEye: () => [...eye],
      // Clip space, column by column: the canvas across, from -1 to 1, both ways.
      getViewProjectionMatrix: () => [2 / SIZE, 0, 0, 0, 0, 2 / SIZE, 0, 0, 0, 0, 1, 0, -1, -1, 0, 1],
      getWorldRayDirection: (x: number, y: number) => [x * SIZE - eye[0], y * SIZE - eye[1], -eye[2]],
    },
    renderer: { cssWidth: SIZE, cssHeight: SIZE },
    layerManager: {
      get layers() {
        return layers;
      },
      get hasOrigin() {
        return origin !== undefined;
      },
      get origin() {
        if (!origin) throw new Error("Layer origin has not been initialized");
        return origin;
      },
      searchByLayerId: (id: string) => layers.find((layer) => layer.layerInfo.id === id),
    },
    // autk-map 5's destroy: the layer manager's clear, a new empty list of
    // layers and no origin. The camera and the renderer's size stay.
    destroy: () => {
      layers = [];
      origin = undefined;
    },
  };
}

/** Where *map* shows (1200, 2100), 200 units east and 100 north of its origin. */
function shown(map: ReturnType<typeof drawnMap>): [number, number] | null {
  const p = projectionOf(map, MAP_METRES);
  return p ? p.toScreen([1200, 2100]) : null;
}

afterEach(() => {
  registerEditMap("replaced-map", null);
  document.body.innerHTML = "";
});

test("a map destroyed for the next draw shows a feature where it showed it, by the origin it had when it was registered", () => {
  const map = drawnMap();
  registerEditMap("replaced-map", map);
  map.destroy();
  expect(() => map.layerManager.origin).toThrow("Layer origin has not been initialized");

  // Its canvas still on the page: the canvas's middle, a quarter up from its bottom.
  expect(editMapOrigin(map)).toEqual([1000, 2000]);
  const [sx, sy] = shown(map) ?? [NaN, NaN];
  expect(sx).toBeCloseTo(200, 6);
  expect(sy).toBeCloseTo(300, 6);

  // The next draw takes its canvas off the page: the renderer's size measures it.
  map.canvas.remove();
  const p = projectionOf(map, MAP_METRES);
  expect(p).not.toBeNull();
  const [rx, ry] = p!.toScreen([1200, 2100]);
  expect(rx).toBeCloseTo(200, 6);
  expect(ry).toBeCloseTo(300, 6);
  const [x, y] = p!.toData(200, 300);
  expect(x).toBeCloseTo(1200, 6);
  expect(y).toBeCloseTo(2100, 6);
});

test("a click on a map destroyed for the next draw reaches a point as far as its layer drew it", () => {
  const map = drawnMap();
  registerEditMap("replaced-map", map);
  map.destroy();
  map.canvas.remove();
  expect(map.layerManager.searchByLayerId("stops")).toBeUndefined();

  expect(editMapLayer(map, "stops")?.layerInfo).toEqual({ id: "stops", typeLayer: "points" });
  expect(drawnSize(map, "stops").pointRadius).toBe(30);
});

test("a map that still draws reads its layer manager alone, and a map never registered has no origin once destroyed", () => {
  const map = drawnMap();
  registerEditMap("replaced-map", map);
  // A layer it no longer has is gone, though it had it when it was registered.
  map.layerManager.layers.splice(0, 1);
  expect(editMapLayer(map, "stops")).toBeNull();
  expect(drawnSize(map, "stops").pointRadius).toBe(64);

  const never = drawnMap();
  never.destroy();
  expect(editMapOrigin(never)).toBeNull();
  expect(projectionOf(never, MAP_METRES)).toBeNull();
});
