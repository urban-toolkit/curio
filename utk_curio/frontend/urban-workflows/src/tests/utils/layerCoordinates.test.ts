/**
 * How the Map Editor node's tools place a layer on the map, by the coordinate
 * system its shapes are stored in (utils/editFeatures/layerCoordinates,
 * `placingOf`), and the projection they work through
 * (utils/editFeatures/mapEditGeometry, `projectionOf`): a line written in any
 * system is where the map draws it, and a place on the screen is stored where
 * it was clicked. The map draws every layer in World Mercator (EPSG:3395),
 * unless its document sets another system, which its node registers with it
 * (`registerEditMap`): a layer in that one goes by its own numbers, whatever
 * the page knows of it, and any other goes on to it from World Mercator.
 *
 * The line's coordinates in each system are pyproj's, PROJ's own numbers, as
 * a layer of that system holds them.
 *
 * A system proj4 does not know, the layer's or the map's, is asked of the
 * server, once for the page (`useLayerPlacings`), and the tools wait for its
 * answer, which they work by only where it puts its own places on the map as
 * PROJ does. What the server answers for EPSG:3435 is
 * `layerCoordinates.cases.json`'s, which pytest compares with the route's
 * (tests/test_coordinate_systems.py).
 */
import { act, renderHook, waitFor } from "@testing-library/react";
import proj4 from "proj4";
import type { CoordinateSystem } from "../../api/coordinateSystemsApi";
import cases from "../../utils/editFeatures/layerCoordinates.cases.json";
import { DEGREES, placingOf, proj4Has, useLayerPlacings, usePlacedEdits, type LayerPlacing } from "../../utils/editFeatures/layerCoordinates";
import type { FeatureEdit } from "../../utils/editFeatures/editFeatures";
import { fromMercator, registerEditMap, toMercator } from "../../utils/editFeatures/mapEditBus";
import { projectionOf } from "../../utils/editFeatures/mapEditGeometry";
import { holdNextReply } from "../_support/heldReply";

type XY = [number, number];

/** A crosswalk in Chicago and the sidewalk after it: the same four corners in each system, x before y. */
const LINE: Record<string, XY[]> = {
  "EPSG:4326": [[-87.6298, 41.8781], [-87.6286, 41.8781], [-87.6286, 41.879], [-87.627, 41.8794]],
  "EPSG:3395": [[-9754904.7143, 5114205.7292], [-9754771.1309, 5114205.7292], [-9754771.1309, 5114339.7875], [-9754593.0197, 5114399.3695]],
  "EPSG:3857": [[-9754904.7143, 5142736.8692], [-9754771.1309, 5142736.8692], [-9754771.1309, 5142871.4283], [-9754593.0197, 5142931.233]],
  "EPSG:32616": [[447741.9167, 4636433.684], [447841.488, 4636432.954], [447842.2198, 4636532.8785], [447975.3041, 4636576.3183]],
  // Illinois East, in feet, which proj4 does not know, by EPSG's code and by ESRI's.
  "EPSG:3435": [[1175844.3966, 1898954.8763], [1176171.1964, 1898957.5574], [1176168.5034, 1899285.5166], [1176603.0308, 1899434.8583]],
  "ESRI:102671": [[1175844.3966, 1898954.8763], [1176171.1964, 1898957.5574], [1176168.5034, 1899285.5166], [1176603.0308, 1899434.8583]],
};

/** A layer of one line, its system named by its code as the sandbox names it. */
const lineIn = (code: string, coordinates: XY[]) => ({
  type: "FeatureCollection",
  crs: { type: "name", properties: { name: `urn:ogc:def:crs:${code.replace(":", "::")}` } },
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

/** What the server says of Illinois East in feet, by either code (test_coordinate_systems.py). */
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

/** The maps the tools work on: one in most tests. */
const MAPS = ["map", "second map"];
const ONE_MAP = MAPS.slice(0, 1);
/** *mapId* drawn, its document setting *system* as it writes it, or none. */
const drawIn = (system?: string, mapId = "map") => act(() => registerEditMap(mapId, {}, undefined, undefined, system));

beforeEach(() => {
  known = { "EPSG:3435": STATE_PLANE, "ESRI:102671": STATE_PLANE };
  up = true;
  server.mockClear();
  global.fetch = server as unknown as typeof fetch;
});

afterEach(() => {
  global.fetch = originalFetch;
  document.body.innerHTML = "";
  act(() => MAPS.forEach((mapId) => registerEditMap(mapId, null)));
});

const WAITING: LayerPlacing = { coordinates: null, problem: null };

/** What the tools place *layer* by on the one map, *name* the layer opened, or null for none. */
const useLayerPlacing = (layer: ReturnType<typeof lineIn>, name: string | null): LayerPlacing => useLayerPlacings(layer, name, ONE_MAP)[0];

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
    // A code written with its version, or as a uri, is that system.
    for (const name of ["urn:ogc:def:crs:EPSG:9.9.1:32616", "http://www.opengis.net/def/crs/EPSG/0/32616"]) {
      expect(placingOf({ ...layerIn("EPSG:32616"), crs: { type: "name", properties: { name } } }).coordinates).toBe(coordinates);
    }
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

describe("a map whose document sets another system", () => {
  test.each([
    ["EPSG:3857", " epsg:3857 "],
    ["EPSG:4326", "EPSG:4326"],
    // One the page does not know, and the server neither.
    ["EPSG:9001", "EPSG:9001"],
  ])("a layer in %s on a map set to '%s' goes by its own numbers, and nothing is asked", async (code, written) => {
    drawIn(written);
    const corners = LINE[code] ?? LINE["EPSG:3435"];
    const { result } = renderHook(() => useLayerPlacing(lineIn(code, corners), "streets"));
    const { coordinates, problem } = result.current;
    expect(problem).toBeNull();
    for (const corner of corners) {
      expect(coordinates!.toMap(corner)).toEqual(corner);
      expect(coordinates!.fromMap(corner)).toEqual(corner);
    }
    await act(async () => undefined);
    expect(askedFor()).toEqual([]);
  });

  test.each(Object.keys(LINE))("a layer in %s is where a map set to EPSG:3857 draws it, to 5 mm, and back, each corner taken there once", async (code) => {
    drawIn("EPSG:3857");
    const { coordinates, problem } = await opened(layerIn(code));
    expect(problem).toBeNull();
    const digits = code === "EPSG:4326" ? 7 : 2;
    LINE[code].forEach((corner, i) => {
      const drawn = LINE["EPSG:3857"][i];
      expect(coordinates!.toMap(corner)).toEqual(drawn.map((v) => expect.closeTo(v, 2)));
      expect(coordinates!.fromMap(drawn)).toEqual(corner.map((v) => expect.closeTo(v, digits)));
      expect(coordinates!.toMap(corner)).toBe(coordinates!.toMap(corner));
    });
    // Another layer in that system goes by the same way.
    expect((await opened(layerIn(code))).coordinates).toBe(coordinates);
  });

  test("on two maps a layer goes by each one's system, in one list that stays the same until a map draws in another", () => {
    drawIn();
    drawIn("EPSG:3857", "second map");
    const layer = layerIn("EPSG:4326");
    const [corner] = LINE["EPSG:4326"];
    const { result, rerender } = renderHook(() => useLayerPlacings(layer, "streets", MAPS));
    const first = result.current;
    expect(first.map((placing) => placing.coordinates!.toMap(corner))).toEqual(
      ["EPSG:3395", "EPSG:3857"].map((code) => LINE[code][0].map((v) => expect.closeTo(v, 2))),
    );
    rerender();
    expect(result.current).toBe(first);
    drawIn("EPSG:3857");
    expect(result.current).toEqual([first[1], first[1]]);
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

  test("one of another authority than EPSG is asked for by that authority's code", async () => {
    known["ESRI:102672"] = STATE_PLANE;
    expect(await opened(lineIn("ESRI:102672", FEET))).toEqual({ coordinates: expect.anything(), problem: null });
    expect(askedFor()).toEqual(["ESRI:102672"]);
  });

  test.each([
    ["in metres", "unknown", LINE["EPSG:32616"]],
    ["whose numbers pass for degrees", "City grid", LINE["EPSG:4326"]],
  ])("a projected one with no code, %s, gets no tools, and nothing is asked", async (_numbers, name, corners) => {
    const layer = { ...lineIn("", corners), crs: { type: "name", properties: { name, projected: true } } };
    expect(await opened(layer)).toEqual({
      coordinates: null,
      problem: `The map's tools cannot work on this layer: Curio cannot place its coordinate system, ${name}, on the map. Change it to EPSG:4326 upstream.`,
    });
    expect(askedFor()).toEqual([]);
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

  test("one that is right goes into proj4's own list, by which autk-core moves a shade pass's tables, and no other does", async () => {
    known["EPSG:6455"] = STATE_PLANE;
    expect(proj4.defs("EPSG:6455")).toBeUndefined();
    expect(await Promise.all([proj4Has("EPSG:6455"), proj4Has("EPSG:6455")])).toEqual([true, true]);
    expect(FEET.map((corner) => proj4("EPSG:6455", "EPSG:32616", corner))).toEqual(LINE["EPSG:32616"].map((corner) => corner.map((v) => expect.closeTo(v, 2))));
    known["EPSG:26717"] = lastPlaceOff(0.11);
    expect(await proj4Has("EPSG:26717")).toBe(false);
    expect(proj4.defs("EPSG:26717")).toBeUndefined();
    // One proj4 has, one the server does not know, and a text that is no code.
    expect(await Promise.all(["EPSG:32616", "EPSG:9997", "City grid"].map(proj4Has))).toEqual([true, false, false]);
    expect(askedFor()).toEqual(["EPSG:6455", "EPSG:26717", "EPSG:9997"]);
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

  test("a request the server leaves open for 15 seconds counts as one that got no answer", async () => {
    known["EPSG:2275"] = STATE_PLANE;
    holdNextReply(server, STATE_PLANE);
    jest.useFakeTimers();
    try {
      const { result, rerender } = renderHook(({ name }) => useLayerPlacing(lineIn("EPSG:2275", FEET), name), { initialProps: { name: "streets" as string | null } });
      await act(() => jest.advanceTimersByTimeAsync(14_999));
      expect(result.current).toEqual(WAITING);
      await act(() => jest.advanceTimersByTimeAsync(1));
      expect(result.current).toEqual({
        coordinates: null,
        problem: "The map's tools cannot work on this layer: the server gave no answer about its coordinate system, EPSG:2275. Open the layer again to ask once more.",
      });
      rerender({ name: null });
      rerender({ name: "streets" });
      await act(() => jest.advanceTimersByTimeAsync(0));
      expect(result.current).toEqual({ coordinates: expect.anything(), problem: null });
      expect(askedFor()).toEqual(["EPSG:2275", "EPSG:2275"]);
      // An answer in time ends the wait.
      expect(jest.getTimerCount()).toBe(0);
    } finally {
      jest.useRealTimers();
    }
  });

  test("a layer whose numbers are degrees goes by the formula where the page cannot place its system", async () => {
    expect((await opened(lineIn("EPSG:4267", LINE["EPSG:4326"]))).coordinates).toBe(DEGREES);
    expect(askedFor()).toEqual(["EPSG:4267"]);
  });

  test("where it is the map's, a layer in another waits for the server's answer, and goes by it", async () => {
    known["EPSG:3436"] = STATE_PLANE;
    drawIn("EPSG:3436");
    const layer = layerIn("EPSG:4326");
    const { result } = renderHook(() => useLayerPlacing(layer, "streets"));
    expect(result.current).toEqual(WAITING);
    await waitFor(() => expect(result.current.coordinates).not.toBeNull());
    expect(LINE["EPSG:4326"].map((corner) => result.current.coordinates!.toMap(corner))).toEqual(FEET.map((corner) => corner.map((v) => expect.closeTo(v, 2))));
    expect(askedFor()).toEqual(["EPSG:3436"]);
  });

  test("where the map's is a text that is no code, a layer in another gets no tools, and nothing is asked", async () => {
    drawIn("+proj=utm +zone=16");
    expect(await opened(layerIn("EPSG:4326"))).toEqual({
      coordinates: null,
      problem: "The map's tools cannot work on this layer: Curio cannot place the map's coordinate system, +PROJ=UTM +ZONE=16. Set coordinateFormat to EPSG:3395 in the map's document.",
    });
    expect(askedFor()).toEqual([]);
  });

  test.each<[string, string, () => void, string]>([
    [
      "the server does not know it", "EPSG:9998", () => {},
      "Curio cannot place the map's coordinate system, EPSG:9998. Set coordinateFormat to EPSG:3395 in the map's document.",
    ],
    [
      "proj4 and PROJ put it more than 10 cm apart", "EPSG:2273", () => { known["EPSG:2273"] = lastPlaceOff(0.11); },
      "in the map's coordinate system, NAD83 / Illinois East (ftUS) (EPSG:2273), they could draw beside its features. Set coordinateFormat to EPSG:3395 in the map's document.",
    ],
    [
      "no answer comes", "EPSG:2274", () => { up = false; },
      "the server gave no answer about the map's coordinate system, EPSG:2274. Open the layer again to ask once more.",
    ],
  ])("where it is the map's and %s, a layer in another gets no tools, and the words name the map's system and what to do", async (_name, code, make, why) => {
    make();
    drawIn(code);
    expect(await opened(layerIn("EPSG:4326"))).toEqual({ coordinates: null, problem: `The map's tools cannot work on this layer: ${why}` });
    expect(askedFor()).toEqual([code]);
  });
});

describe("the shapes of a layer's edits, for the tools (usePlacedEdits)", () => {
  const edit = (id: number, code: string): FeatureEdit => ({ op: "add", id, crs: code, geometry: { type: "LineString", coordinates: LINE[code] ?? LINE["EPSG:3435"] } });
  const streets = layerIn("EPSG:4326");

  test("one stored in a system that proj4 does not know is there once the server has answered, and the others at once", async () => {
    known["EPSG:6458"] = STATE_PLANE;
    const edits = [edit(2, "EPSG:6458"), edit(3, "EPSG:32616"), edit(4, "EPSG:4326")];
    const { result } = renderHook(() => usePlacedEdits(edits, streets));
    expect(result.current.map(({ id }) => id)).toEqual([3, 4]);
    await waitFor(() => expect(result.current.map(({ id }) => id)).toEqual([2, 3, 4]));
    for (const { geometry } of result.current) {
      expect(geometry!.coordinates).toEqual(LINE["EPSG:4326"].map((corner) => corner.map((v) => expect.closeTo(v, 7))));
    }
    // One in its layer's own system is the log's own, its numbers as they are.
    expect(result.current[2]).toBe(edits[2]);
    expect(askedFor()).toEqual(["EPSG:6458"]);
  });

  test("the list stays the same while no shape moves, and nothing is asked", async () => {
    const edits: FeatureEdit[] = [edit(2, "EPSG:4326"), { op: "remove", ids: [1] }];
    const { result, rerender } = renderHook(() => usePlacedEdits(edits, streets));
    expect(result.current).toBe(edits);
    rerender();
    await act(async () => undefined);
    expect(result.current).toBe(edits);
    expect(askedFor()).toEqual([]);
  });
});
