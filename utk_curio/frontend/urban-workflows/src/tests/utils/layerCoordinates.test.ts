/**
 * How the Map Editor node's tools place a layer on the map, by the coordinate
 * system its shapes are stored in (utils/editFeatures/layerCoordinates,
 * `placingOf`), and the projection they work through
 * (utils/editFeatures/mapEditGeometry, `projectionOf`): a line written in any
 * system is where the map draws it, and a place on the screen is stored where
 * it was clicked. The map draws every layer in World Mercator (EPSG:3395).
 *
 * The line's coordinates in each system are pyproj's, PROJ's own numbers, as
 * a layer of that system holds them.
 *
 * A system proj4 does not know is asked of the server, once for the page
 * (`useLayerPlacing`), and the tools wait for its answer, which they work by
 * only where it puts its own places on the map as PROJ does. What the server
 * answers for EPSG:3435 is `layerCoordinates.cases.json`'s, which pytest
 * compares with the route's (tests/test_coordinate_systems.py).
 */
import { renderHook, waitFor } from "@testing-library/react";
import type { CoordinateSystem } from "../../api/coordinateSystemsApi";
import cases from "../../utils/editFeatures/layerCoordinates.cases.json";
import { DEGREES, placingOf, useLayerPlacing, type LayerPlacing } from "../../utils/editFeatures/layerCoordinates";
import { fromMercator, toMercator } from "../../utils/editFeatures/mapEditBus";
import { projectionOf } from "../../utils/editFeatures/mapEditGeometry";

type XY = [number, number];

/** A crosswalk in Chicago and the sidewalk after it: the same four corners in each system, x before y. */
const LINE: Record<string, XY[]> = {
  "EPSG:4326": [[-87.6298, 41.8781], [-87.6286, 41.8781], [-87.6286, 41.879], [-87.627, 41.8794]],
  "EPSG:3395": [[-9754904.7143, 5114205.7292], [-9754771.1309, 5114205.7292], [-9754771.1309, 5114339.7875], [-9754593.0197, 5114399.3695]],
  "EPSG:3857": [[-9754904.7143, 5142736.8692], [-9754771.1309, 5142736.8692], [-9754771.1309, 5142871.4283], [-9754593.0197, 5142931.233]],
  "EPSG:32616": [[447741.9167, 4636433.684], [447841.488, 4636432.954], [447842.2198, 4636532.8785], [447975.3041, 4636576.3183]],
  // Illinois East, in feet, which proj4 does not know.
  "EPSG:3435": [[1175844.3966, 1898954.8763], [1176171.1964, 1898957.5574], [1176168.5034, 1899285.5166], [1176603.0308, 1899434.8583]],
};

/** A layer of one line, its system named as geopandas names it. */
const lineIn = (code: string, coordinates: XY[]) => ({
  type: "FeatureCollection",
  crs: { type: "name", properties: { name: code.replace("EPSG:", "urn:ogc:def:crs:EPSG::") } },
  features: [{ type: "Feature", properties: { id: 1 }, geometry: { type: "LineString", coordinates } }],
});

/** A layer of the crosswalk and the sidewalk, in the system *code*. */
const layerIn = (code: string) => lineIn(code, LINE[code]);

/** How many pixels wide and tall the map's canvas is laid out. */
const SIZE = 800;
/** How many of the map's metres a pixel shows: a street, close enough to draw on. */
const UNITS = 0.5;
/** The map's origin, at the bottom left corner of its canvas, in World Mercator metres. */
const ORIGIN: XY = [-9754950, 5114100];

/** A map of a street, seen from straight above. */
function streetMap() {
  const canvas = document.createElement("canvas");
  Object.defineProperty(canvas, "offsetWidth", { value: SIZE });
  Object.defineProperty(canvas, "offsetHeight", { value: SIZE });
  document.body.appendChild(canvas);
  const span = SIZE * UNITS;
  const eye = [span / 2, span / 2, 1000];
  return {
    canvas,
    camera: {
      getEye: () => [...eye],
      // Clip space, column by column: the canvas across, from -1 to 1, both ways.
      getViewProjectionMatrix: () => [2 / span, 0, 0, 0, 0, 2 / span, 0, 0, 0, 0, 1, 0, -1, -1, 0, 1],
      getWorldRayDirection: (x: number, y: number) => [x * span - eye[0], y * span - eye[1], -eye[2]],
    },
    layerManager: { layers: [], hasOrigin: true, origin: ORIGIN },
  };
}

/** Where the map draws the line's corners, in its own pixels. */
const DRAWN = LINE["EPSG:3395"].map(([x, y]): XY => [(x - ORIGIN[0]) / UNITS, SIZE - (y - ORIGIN[1]) / UNITS]);

/** What the server says of Illinois East in feet. */
const STATE_PLANE = cases["EPSG:3435"] as unknown as CoordinateSystem;
/** What the server says of each system it is asked for: one it does not list, it does not know. */
let known: Record<string, CoordinateSystem> = {};
/** Whether the server can be reached. */
let up = true;
const server = jest.fn(async (url: string) => {
  if (!up) throw new TypeError("Failed to fetch");
  const system = known[decodeURIComponent(url.split("/api/coordinate-systems/")[1])];
  return system
    ? { ok: true, status: 200, json: async () => system }
    : { ok: false, status: 404, json: async () => ({ error: "no such system" }) };
});
/** The codes the server was asked for, in the order they were. */
const askedFor = () => server.mock.calls.map(([url]) => decodeURIComponent(url.split("/").pop()!));
const originalFetch = global.fetch;

beforeEach(() => {
  known = { "EPSG:3435": STATE_PLANE };
  up = true;
  server.mockClear();
  global.fetch = server as unknown as typeof fetch;
});

afterEach(() => {
  global.fetch = originalFetch;
  document.body.innerHTML = "";
});

const WAITING: LayerPlacing = { coordinates: null, problem: null };

/** What the tools place *layer* by once it is opened, and the server, when it is asked, has answered. */
async function opened(layer: ReturnType<typeof lineIn>): Promise<LayerPlacing> {
  const { result } = renderHook(() => useLayerPlacing(layer, "streets"));
  await waitFor(() => expect(result.current).not.toEqual(WAITING));
  return result.current;
}

describe("a line on the map, whatever system its layer is in", () => {
  test.each(Object.keys(LINE))("in %s it is where the map draws it, to a hundredth of a pixel, and back", async (code) => {
    const { coordinates, problem } = await opened(layerIn(code));
    expect(problem).toBeNull();
    const p = projectionOf(streetMap(), coordinates!)!;
    // A hundredth of a pixel is 5 mm here, and about 5e-8 of a degree.
    const digits = code === "EPSG:4326" ? 7 : 2;
    LINE[code].forEach((corner, i) => {
      const [sx, sy] = p.toScreen(corner);
      expect(Math.hypot(sx - DRAWN[i][0], sy - DRAWN[i][1])).toBeLessThan(0.01);
      const [x, y] = p.toData(DRAWN[i][0], DRAWN[i][1]);
      expect(x).toBeCloseTo(corner[0], digits);
      expect(y).toBeCloseTo(corner[1], digits);
    });
  });

  test("a length on the map is as many pixels whatever the system", async () => {
    for (const code of Object.keys(LINE)) {
      const { coordinates } = await opened(layerIn(code));
      const p = projectionOf(streetMap(), coordinates!)!;
      expect(p.pixels(LINE[code][0], 12)).toBeCloseTo(12 / UNITS, 6);
    }
  });
});

describe("the systems the map and its layers are in most", () => {
  test("longitude and latitude, named or not, go by the Mercator formula", () => {
    const [corner] = LINE["EPSG:4326"];
    const unnamed = { features: layerIn("EPSG:4326").features };
    const crs84 = { ...unnamed, crs: { type: "name", properties: { name: "urn:ogc:def:crs:OGC:1.3:CRS84" } } };
    for (const layer of [layerIn("EPSG:4326"), unnamed, crs84]) {
      const { coordinates } = placingOf(layer);
      expect(coordinates!.toMap(corner)).toEqual(toMercator(corner));
      expect(coordinates!.fromMap(ORIGIN)).toEqual(fromMercator(ORIGIN));
    }
  });

  test("the map's own metres, named or not, are taken as they are", () => {
    const [corner] = LINE["EPSG:3395"];
    const unnamed = { features: layerIn("EPSG:3395").features };
    for (const layer of [layerIn("EPSG:3395"), unnamed]) {
      const { coordinates } = placingOf(layer);
      expect(coordinates!.toMap(corner)).toEqual(corner);
      expect(coordinates!.fromMap(corner)).toEqual(corner);
    }
  });
});

describe("a system that goes through proj4", () => {
  test("layers of one system are placed by one way, and a corner is taken to the map once", () => {
    const { coordinates } = placingOf(layerIn("EPSG:32616"));
    expect(placingOf(layerIn("EPSG:32616")).coordinates).toBe(coordinates);
    const [corner] = LINE["EPSG:32616"];
    expect(coordinates!.toMap(corner)).toBe(coordinates!.toMap(corner));
    // The corner itself is left as its layer holds it.
    expect(corner).toEqual([447741.9167, 4636433.684]);
  });

  test("a height is left out on the way to the map, and a place the system has no coordinates for is not a number", () => {
    const { coordinates } = placingOf({ ...layerIn("EPSG:32616"), features: [] });
    const [x, y] = LINE["EPSG:32616"][0];
    expect(coordinates!.toMap([x, y, 181.5] as unknown as XY)).toEqual(coordinates!.toMap([x, y]));
    expect(coordinates!.toMap([NaN, y])).toEqual([NaN, NaN]);
    // On the equator a quarter of the world from the zone's meridian, 87 W.
    expect(coordinates!.fromMap(toMercator([3, 0]))).toEqual([NaN, NaN]);
  });
});

describe("a system proj4 does not know", () => {
  // Each test names a system of its own: what the page learned of one stays with it.
  const FEET = LINE["EPSG:3435"];
  /** *STATE_PLANE* with its last place *metres* on the ground east of where it is on the map. */
  const lastPlaceOff = (metres: number): CoordinateSystem => ({
    ...STATE_PLANE,
    places: STATE_PLANE.places.map((place, i) => {
      const [x, y, mapX, mapY] = place;
      return i < STATE_PLANE.places.length - 1 ? place : [x, y, mapX + metres * Math.cosh(mapY / 6378137), mapY];
    }),
  });

  test("the tools wait for the server's answer, which it is asked for once, however many layers are in the system", async () => {
    known["EPSG:6454"] = STATE_PLANE;
    const one = renderHook(() => useLayerPlacing(lineIn("EPSG:6454", FEET), "sidewalks"));
    const two = renderHook(() => useLayerPlacing(lineIn("EPSG:6454", FEET), "crosswalks"));
    expect([one.result.current, two.result.current]).toEqual([WAITING, WAITING]);
    await waitFor(() => expect(one.result.current.coordinates).not.toBeNull());
    expect(two.result.current).toBe(one.result.current);
    // A layer opened later has it at once.
    const { result } = renderHook(() => useLayerPlacing(lineIn("EPSG:6454", FEET), "curb ramps"));
    expect(result.current).toBe(one.result.current);
    expect(askedFor()).toEqual(["EPSG:6454"]);
  });

  test("a system proj4 knows is not asked for, nor any where no layer is opened to work on", async () => {
    for (const code of ["EPSG:4326", "EPSG:3395", "EPSG:3857", "EPSG:32616"]) await opened(layerIn(code));
    known["EPSG:2271"] = STATE_PLANE;
    const { result, rerender } = renderHook(({ name }) => useLayerPlacing(lineIn("EPSG:2271", FEET), name), { initialProps: { name: null as string | null } });
    expect(result.current).toEqual(WAITING);
    expect(askedFor()).toEqual([]);
    rerender({ name: "streets" });
    await waitFor(() => expect(result.current.coordinates).not.toBeNull());
    expect(askedFor()).toEqual(["EPSG:2271"]);
  });

  test("one the server does not know either gets no tools, and the words say why and what to do", async () => {
    expect(await opened(lineIn("EPSG:9999", FEET))).toEqual({
      coordinates: null,
      problem: "The map's tools cannot work on this layer: Curio cannot place its coordinate system, EPSG:9999, on the map. Change it to EPSG:4326 upstream.",
    });
  });

  test("one that proj4 and PROJ put more than 10 cm apart, at one place of its area alone, gets no tools", async () => {
    known["EPSG:2272"] = lastPlaceOff(0.09);
    expect(await opened(lineIn("EPSG:2272", FEET))).toEqual({ coordinates: expect.anything(), problem: null });
    known["EPSG:26716"] = lastPlaceOff(0.11);
    expect(await opened(lineIn("EPSG:26716", FEET))).toEqual({
      coordinates: null,
      problem:
        "The map's tools cannot work on this layer: in its coordinate system, NAD83 / Illinois East (ftUS) (EPSG:26716), they could draw beside its features. Change it to EPSG:4326 upstream.",
    });
  });

  test("one whose definition proj4 cannot read, or that comes with no place to check it by, gets no tools", async () => {
    const refused = { coordinates: null, problem: expect.stringContaining("they could draw beside its features") };
    known["EPSG:5880"] = { ...STATE_PLANE, definition: { type: "ProjectedCRS", name: "A site's own grid" } };
    expect(await opened(lineIn("EPSG:5880", FEET))).toEqual(refused);
    known["EPSG:5881"] = { ...STATE_PLANE, places: [] };
    expect(await opened(lineIn("EPSG:5881", FEET))).toEqual(refused);
  });

  test("a request that gets no answer says so, and is made again as a layer is opened again", async () => {
    known["EPSG:2264"] = STATE_PLANE;
    up = false;
    const { result, rerender } = renderHook(({ name }) => useLayerPlacing(lineIn("EPSG:2264", FEET), name), { initialProps: { name: "streets" as string | null } });
    await waitFor(() => expect(result.current).not.toEqual(WAITING));
    expect(result.current).toEqual({
      coordinates: null,
      problem: "The map's tools cannot work on this layer: the server gave no answer about its coordinate system, EPSG:2264. Open the layer again to ask once more.",
    });
    up = true;
    rerender({ name: null });
    rerender({ name: "streets" });
    await waitFor(() => expect(result.current).toEqual({ coordinates: expect.anything(), problem: null }));
    expect(askedFor()).toEqual(["EPSG:2264", "EPSG:2264"]);
  });

  test("a layer whose numbers are degrees goes by the formula where the page cannot place its system", async () => {
    expect((await opened(lineIn("EPSG:4267", LINE["EPSG:4326"]))).coordinates).toBe(DEGREES);
    expect(askedFor()).toEqual(["EPSG:4267"]);
  });
});
