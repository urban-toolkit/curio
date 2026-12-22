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
 */
import { placingOf } from "../../utils/editFeatures/layerCoordinates";
import { fromMercator, toMercator } from "../../utils/editFeatures/mapEditBus";
import { projectionOf } from "../../utils/editFeatures/mapEditGeometry";

type XY = [number, number];

/** A crosswalk in Chicago and the sidewalk after it: the same four corners in each system, x before y. */
const LINE: Record<string, XY[]> = {
  "EPSG:4326": [[-87.6298, 41.8781], [-87.6286, 41.8781], [-87.6286, 41.879], [-87.627, 41.8794]],
  "EPSG:3395": [[-9754904.7143, 5114205.7292], [-9754771.1309, 5114205.7292], [-9754771.1309, 5114339.7875], [-9754593.0197, 5114399.3695]],
  "EPSG:3857": [[-9754904.7143, 5142736.8692], [-9754771.1309, 5142736.8692], [-9754771.1309, 5142871.4283], [-9754593.0197, 5142931.233]],
  "EPSG:32616": [[447741.9167, 4636433.684], [447841.488, 4636432.954], [447842.2198, 4636532.8785], [447975.3041, 4636576.3183]],
};

/** A layer of that line, its system named as geopandas names it. */
const layerIn = (code: string) => ({
  type: "FeatureCollection",
  crs: { type: "name", properties: { name: code.replace("EPSG:", "urn:ogc:def:crs:EPSG::") } },
  features: [{ type: "Feature", properties: { id: 1 }, geometry: { type: "LineString", coordinates: LINE[code] } }],
});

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

afterEach(() => {
  document.body.innerHTML = "";
});

describe("a line on the map, whatever system its layer is in", () => {
  test.each(Object.keys(LINE))("in %s it is where the map draws it, to a hundredth of a pixel, and back", (code) => {
    const { coordinates, problem } = placingOf(layerIn(code));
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

  test("a length on the map is as many pixels whatever the system", () => {
    for (const code of Object.keys(LINE)) {
      const p = projectionOf(streetMap(), placingOf(layerIn(code)).coordinates!)!;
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
