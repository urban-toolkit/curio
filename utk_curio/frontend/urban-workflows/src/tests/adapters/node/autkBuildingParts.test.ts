/**
 * An Autark data node hands buildings on as one row per part (#536). autk-db
 * 5.0.0 keeps a building as ONE feature, a GeometryCollection, with each
 * part's tags in `properties.parts` naming its geometry by `geometryIndex`.
 * Both loaders split it the same way: the sandbox's (compileDataSpecToAutkDbJs)
 * and the in-browser fallback (loadSpecLayers).
 *
 * autk-db 5's getLayer types a feature's geometry as possibly null. A building
 * with none has no footprint, so it gives no row, and the others are split as
 * before.
 *
 * Two test dataflows, which hold the WGSL passes of examples 06 and 07, pack each
 * part's `geometry.coordinates.0` into a batched pass, which reads a Polygon's
 * outer ring: a part handed on as
 * a GeometryCollection would pack a box of zero area.
 *
 * A part with no height is handed on with none: the data carries no height
 * where OpenStreetMap has none, and a node that uses one takes the default
 * where it uses it (utils/buildingHeight `withDefaultHeight`).
 */
import * as fs from "fs";
import * as path from "path";

import { compileDataSpecToAutkDbJs } from "../../../adapters/node/autkDataCompile";
import { explodeBuildingParts, loadSpecLayers } from "../../../adapters/node/autkLayerMaterialize";

jest.mock("../../../services/api", () => ({ fetchData: jest.fn() }));
// Virtual, as the other suites mock Autark: keyed by the package's name, so the
// loader's import of it gets this whatever its `exports` resolve to under Jest.
jest.mock("@urban-toolkit/autk-db", () => ({
  DEFAULT_WORKSPACE_CRS: "EPSG:3395",
  DEFAULT_WORKSPACE_NAME: "autk",
  AutkDb: jest.fn().mockImplementation(() => new mockAutkDb()),
}), { virtual: true });

/** autk-grammar's data adapter, which both loaders load every source with. */
const { createDataAdapter } = jest.requireActual("@urban-toolkit/autk-grammar/data");

const EXAMPLES_DIR = path.join(__dirname, "..", "..", "..", "..", "..", "..", "..", "docs", "examples");

// Back Bay, in EPSG:3395 metres, as autk-db's workspace holds it.
const X = -7910000;
const Y = 5180000;
const square = (x: number, y: number, size: number) => ({
  type: "Polygon",
  coordinates: [[[X + x, Y + y], [X + x + size, Y + y], [X + x + size, Y + y + size], [X + x, Y + y + size], [X + x, Y + y]]],
});
const TOWER = square(0, 0, 40);
const PODIUM = square(40, 0, 20);
const HOUSE = square(100, 0, 10);
const WINGS = {
  type: "MultiPolygon",
  coordinates: [square(200, 0, 10).coordinates, square(220, 0, 10).coordinates],
};
const GARAGE = square(300, 0, 6);
const SHED = square(320, 0, 4);

/** Three buildings as autk-db 5.0.0's getLayer exports them. */
function mockBuildings() {
  return {
    type: "FeatureCollection",
    features: [
      {
        type: "Feature",
        id: 29623484,
        geometry: { type: "GeometryCollection", geometries: [TOWER, PODIUM] },
        properties: {
          building_id: 29623484,
          parts: [
            // Listed against the order of the geometries: each part names its own.
            { geometryIndex: 1, id: 236608503, building: "yes", height: "30" },
            { geometryIndex: 0, id: 29623484, building: "yes", name: "200 Clarendon", height: "240.8" },
          ],
        },
      },
      {
        type: "Feature",
        id: 11,
        geometry: { type: "GeometryCollection", geometries: [HOUSE, WINGS] },
        properties: {
          building: "house",
          building_id: 11,
          parts: [
            { geometryIndex: 0, id: 11, building: "house", "building:height": "9" },
            { geometryIndex: 1, id: 12, building: "house", "building:levels": "2" },
          ],
        },
      },
      {
        // OpenStreetMap gives neither part a height: one has no key of it, the
        // other a height key with none in it.
        type: "Feature",
        id: 21,
        geometry: { type: "GeometryCollection", geometries: [GARAGE, SHED] },
        properties: {
          building: "garage",
          building_id: 21,
          parts: [
            { geometryIndex: 0, id: 21, building: "garage" },
            { geometryIndex: 1, id: 22, building: "shed", height: null },
          ],
        },
      },
    ],
  };
}

/** The rows each loader must hand on, in the order of the geometries. */
const EXPECTED = [
  { geometry: TOWER, properties: { building: "yes", name: "200 Clarendon", height: "240.8", building_id: 29623484 } },
  { geometry: PODIUM, properties: { building: "yes", height: "30", building_id: 29623484 } },
  { geometry: HOUSE, properties: { building: "house", "building:height": "9", building_id: 11 } },
  { geometry: WINGS, properties: { building: "house", "building:levels": "2", building_id: 11 } },
  // No height: handed on with none, the empty key as it came.
  { geometry: GARAGE, properties: { building: "garage", building_id: 21 } },
  { geometry: SHED, properties: { building: "shed", height: null, building_id: 21 } },
];

/**
 * A building whose geometry autk-db gives as null, with a part of its own
 * whose tags would make a row if it had a footprint.
 */
const NO_GEOMETRY = {
  type: "Feature",
  id: 31,
  geometry: null,
  properties: {
    building: "yes",
    building_id: 31,
    parts: [{ geometryIndex: 0, id: 31, building: "yes", height: "12" }],
  },
};

/**
 * A tower and its podium, with columns on the building itself: what a join
 * counted there, what a pass wrote, and tags of its own, a height among them,
 * as autk-db puts those of an OpenStreetMap relation there. The podium has no
 * height.
 */
const WITH_ITS_OWN = {
  type: "Feature",
  id: 41,
  geometry: { type: "GeometryCollection", geometries: [TOWER, PODIUM] },
  properties: {
    building_id: 41, name: "The Block", height: "99", min_height: "3", design_block: 2,
    sjoin: { count: { trees: 7 } }, compute: { shown: "loss" },
    parts: [{ geometryIndex: 0, id: 41, name: "The Tower", height: "80" }, { geometryIndex: 1, id: 42, building: "yes" }],
  },
};

/** The buildings getLayer gives for the test running: mockBuildings, or a test's own. */
let mockGiven: () => any = mockBuildings;
/** Where autk-db says their table came from: `osm`, or a layer it was handed. */
let mockSource: string | undefined;

class mockAutkDb {
  init() { return Promise.resolve(); }
  // The default workspace, which the grammar's data adapter enters.
  getCurrentWorkspace() { return "autk"; }
  setWorkspace() { return Promise.resolve(); }
  loadOsm() { return Promise.resolve(); }
  getLayersMetadata() { return [{ name: "table_osm_buildings", type: "buildings", ...(mockSource ? { source: mockSource } : {}) }]; }
  getLayer() { return Promise.resolve(mockGiven()); }
}

beforeEach(() => { mockGiven = mockBuildings; mockSource = undefined; });

const SOURCES = [{
  type: "osm",
  outputTableName: "table_osm",
  queryArea: { geocodeArea: "Boston", areas: ["Back Bay"] },
  autoLoadLayers: { layers: ["buildings"] },
  pbfFileUrl: "docs/examples/data/back_bay.osm.pbf",
}];

/** The buildings the sandbox's code hands on, run as the sandbox runs it. */
async function sandboxParts(): Promise<any[]> {
  const code = compileDataSpecToAutkDbJs(SOURCES);
  // Its imports dropped, theirs handed in: autk-db's and the grammar's data entry's.
  const body = code.replace(/^import [^\n]*\n/gm, "");
  // The engine's own AsyncFunction: babel compiles an `async function` written
  // in this file to a generator, whose constructor is plain Function.
  const AsyncFunction = new Function("return (async () => {}).constructor")();
  const run = new AsyncFunction("AutkDb", "DEFAULT_WORKSPACE_CRS", "createDataAdapter", body);
  const layers = await run(mockAutkDb, "EPSG:3395", createDataAdapter);
  return layers.find((layer: any) => layer.name === "table_osm_buildings").geojson.features;
}

/** The same, from the in-browser loader. */
async function browserParts(): Promise<any[]> {
  const layers = await loadSpecLayers({ data: SOURCES });
  const buildings = layers.find((layer) => layer.name === "table_osm_buildings") as any;
  return buildings.geojson.features;
}

describe.each([
  ["the sandbox's loader", sandboxParts],
  ["the in-browser loader", browserParts],
])("%s", (_name, partsOf) => {
  test("hands on one row per part, with the tags of the part its geometryIndex names", async () => {
    const parts = await partsOf();
    expect(parts.map((part: any) => ({ geometry: part.geometry, properties: part.properties }))).toEqual(EXPECTED);
  });

  test("never hands on a GeometryCollection: a Polygon part packs its outer ring", async () => {
    for (const part of await partsOf()) {
      expect(["Polygon", "MultiPolygon"]).toContain(part.geometry.type);
      if (part.geometry.type !== "Polygon") continue;
      const ring = part.geometry.coordinates[0];
      const xs = ring.map((point: number[]) => point[0]);
      const ys = ring.map((point: number[]) => point[1]);
      expect(ring.length).toBeGreaterThanOrEqual(4);
      expect(Math.max(...xs)).toBeGreaterThan(Math.min(...xs));
      expect(Math.max(...ys)).toBeGreaterThan(Math.min(...ys));
    }
  });

  test("a building with no geometry gives no row, and the others are handed on as before", async () => {
    mockGiven = () => {
      const given = mockBuildings();
      // Between two buildings, so a row it gave would show out of place.
      given.features.splice(1, 0, JSON.parse(JSON.stringify(NO_GEOMETRY)));
      return given;
    };
    const parts = await partsOf();
    expect(parts.map((part: any) => ({ geometry: part.geometry, properties: part.properties }))).toEqual(EXPECTED);
  });

  test("each part of an OpenStreetMap building keeps what a join and a pass wrote on the building, and none of its own tags", async () => {
    mockSource = "osm";
    mockGiven = () => ({ type: "FeatureCollection", features: [JSON.parse(JSON.stringify(WITH_ITS_OWN))] });
    const written = { sjoin: { count: { trees: 7 } }, compute: { shown: "loss" }, building_id: 41 };
    const parts = await partsOf();
    // autk-db names the element each part is, so its id is a column of the row too.
    expect(parts.map(({ properties: { osm_id: _id, ...tags } }: any) => tags)).toEqual([
      { name: "The Tower", height: 80, ...written },
      { building: "yes", ...written },
    ]);
  });

  test("each part of any other building keeps the building's columns under its own, but not its height or its base", async () => {
    mockSource = "geojson";
    mockGiven = () => ({ type: "FeatureCollection", features: [JSON.parse(JSON.stringify(WITH_ITS_OWN))] });
    const kept = { building_id: 41, design_block: 2, sjoin: { count: { trees: 7 } }, compute: { shown: "loss" } };
    expect((await partsOf()).map((part: any) => part.properties)).toEqual([
      { ...kept, name: "The Tower", height: "80" },
      // The podium has no height of its own, and the building's is not its.
      { ...kept, name: "The Block", building: "yes" },
    ]);
  });
});

test("explodeBuildingParts gives no row for a building with no geometry, and splits the others", () => {
  const { features } = mockBuildings();
  const given = [features[0], JSON.parse(JSON.stringify(NO_GEOMETRY)), ...features.slice(1)];
  expect(explodeBuildingParts([JSON.parse(JSON.stringify(NO_GEOMETRY))])).toEqual([]);
  expect(explodeBuildingParts(given).map((part: any) => ({ geometry: part.geometry, properties: part.properties })))
    .toEqual(EXPECTED);
});

test("the WGSL passes that ship pack each part's outer ring, the path these rows answer", () => {
  for (const file of ["autark-grammar-wgsl-widget.json", "autark-grammar-wgsl-pass.json"]) {
    const text = fs.readFileSync(path.join(EXAMPLES_DIR, "dataflows", file), "utf8");
    expect(text).toContain('\\"path\\": \\"geometry.coordinates.0\\"');
  }
});
