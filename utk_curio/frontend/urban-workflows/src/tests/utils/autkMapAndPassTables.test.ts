/**
 * The tables an Autark node reads and writes for autk-grammar 5.3.0's and
 * 5.7.4's map keys and 5.4.0's compute passes (utils/autkInput):
 *
 * - a map's `terrain` names the raster table its ground rises to, and its
 *   `flowData` the table of trips it draws, which the node reads from its
 *   input like any table a map draws, but by its columns alone, so it needs no
 *   geometry, and hands autk-db as a JSON table of its own; its `lens` can name
 *   the table it starts at;
 * - a `windows` pass writes a table of points, one a window, and a `clusters`
 *   pass a row each, in place or under its own name; a node runs neither over
 *   a table with no rows, nor a pass over what one of them would write.
 */
jest.mock("../../services/api", () => ({ fetchData: jest.fn(), fetchPreviewData: jest.fn() }));

import { autkSourcesFrom, documentTableRefs, passesAtHand, tripsForMaps, writtenTables } from "../../utils/autkInput";
import type { GrammarFrame, GrammarInput } from "../../utils/grammarInput";

function frame(over: Partial<GrammarFrame>): GrammarFrame {
  return {
    name: null,
    dataType: "geodataframe",
    payload: { type: "FeatureCollection", features: [] },
    schema: null,
    geometryName: "geometry",
    crsName: null,
    fromBundle: false,
    index: 0,
    circle: 0,
    ...over,
  };
}
const read = (...frames: GrammarFrame[]): GrammarInput => ({ frames });

describe("a map's terrain", () => {
  test("names a table the document reads: the raster its ground rises to, in its map's workspace", () => {
    expect(documentTableRefs({ map: { terrain: { dataRef: "heights", band: "band_1" }, layerRefs: [{ dataRef: "zones" }] } }).sort())
      .toEqual(["heights", "zones"]);
    expect(documentTableRefs({ map: { workspace: "east", terrain: { dataRef: "heights" }, layerRefs: [{ dataRef: "zones" }] } }).sort())
      .toEqual(["east/heights", "east/zones"]);
  });

  test("reads an input's raster that only the terrain names, by the input's name", () => {
    const spec = { map: { terrain: { dataRef: "input_0" }, layerRefs: [{ dataRef: "zones" }] } };
    const prepared = autkSourcesFrom(read(frame({ name: "dem", dataType: "raster" as any, payload: "the raster" })), spec);
    expect(prepared.rasters.map((raster) => raster.outputTableName)).toContain("input_0");
  });
});

test("a map's lens names a table the document reads: the one it starts at, though no layer draws it, in its map's workspace", () => {
  const lens = { dataRef: "region" };
  expect(documentTableRefs({ map: { lens, layerRefs: [{ dataRef: "zones" }] } }).sort()).toEqual(["region", "zones"]);
  expect(documentTableRefs({ map: { workspace: "east", lens, layerRefs: [{ dataRef: "zones" }] } }).sort()).toEqual(["east/region", "east/zones"]);
  // A box in degrees, and the lens of another map, name none.
  expect(documentTableRefs({ map: [{ id: "a", lens: { bbox: [0, 0, 1, 1] }, layerRefs: [] }, { lens: "a", layerRefs: [] }] })).toEqual([]);
});

describe("a map's flowData", () => {
  test("names a table the document reads: the trips it draws, though no layer draws it, in its map's workspace", () => {
    const flowData = { dataRef: "trips", origin: ["x", "y"], destination: ["u", "v"] };
    expect(documentTableRefs({ map: { flowData, layerRefs: [{ dataRef: "zones" }] } }).sort())
      .toEqual(["trips", "zones"]);
    expect(documentTableRefs({ map: { workspace: "east", flowData, layerRefs: [{ dataRef: "zones" }] } }).sort())
      .toEqual(["east/trips", "east/zones"]);
  });

  // autk-grammar reads the columns a flowData names from autk-db, which keeps
  // a table handed as GeoJSON with all of its columns in one.
  describe("reads its trips from a JSON table made for its map", () => {
    const flowData = { dataRef: "trips", origin: ["ox", "oy"], destination: ["dx", "dy"], limit: 5 };
    const TRIPS = [
      { ox: -87.63, oy: 41.88, dx: -87.62, dy: 41.89, fare: 9 },
      { ox: "-87.64", oy: " ", dx: null, dy: "unknown", fare: 8 },
    ];
    const mapOf = (over: object = {}) => ({ flowData, layerRefs: [{ dataRef: "zones" }], ...over });
    const holding = (tables: Record<string, any[]>) => (table: string) => tables[table];

    test("with the columns it names alone, as numbers, under a name no other table has", () => {
      const written = { map: mapOf() };
      const { spec, sources } = tripsForMaps(written, holding({ trips: TRIPS }), ["zones", "trips", "TRIPS_trips"]);
      expect(sources).toEqual([{
        type: "json",
        jsonObject: [
          { ox: -87.63, oy: 41.88, dx: -87.62, dy: 41.89 },
          { ox: -87.64, oy: null, dx: null, dy: null },
        ],
        outputTableName: "trips_trips_1",
      }]);
      expect(spec).toEqual({ map: mapOf({ flowData: { ...flowData, dataRef: "trips_trips_1" } }) });
      expect(written).toEqual({ map: mapOf() });
    });

    test("one for each map, in the map's workspace", () => {
      const maps = [mapOf(), { layerRefs: [{ dataRef: "zones" }] }, mapOf({ workspace: "east" }), mapOf()];
      const { spec, sources } = tripsForMaps(
        { map: maps }, holding({ trips: TRIPS, "east/trips": TRIPS.slice(0, 1) }), ["zones", "trips", "east/zones", "east/trips"],
      );
      expect(sources.map(({ outputTableName, workspace, jsonObject }) => [outputTableName, workspace, jsonObject.length]))
        .toEqual([["trips_trips", undefined, 2], ["trips_trips", "east", 1], ["trips_trips_1", undefined, 2]]);
      expect(spec.map.map((map: any) => map.flowData?.dataRef)).toEqual(["trips_trips", undefined, "trips_trips", "trips_trips_1"]);
      expect(spec.map[1]).toBe(maps[1]);
    });

    test("and none for a table with no rows, whose flowData is left out", () => {
      expect(tripsForMaps({ map: mapOf() }, holding({ trips: [] }), ["zones", "trips"]))
        .toEqual({ spec: { map: { layerRefs: [{ dataRef: "zones" }] } }, sources: [] });
    });

    test("a table whose rows are not at hand, or an end of one column, is left to the run", () => {
      const unknown = { map: mapOf() };
      expect(tripsForMaps(unknown, holding({}), ["zones"])).toEqual({ spec: unknown, sources: [] });
      const oneColumn = { map: mapOf({ flowData: { ...flowData, origin: ["ox"] } }) };
      expect(tripsForMaps(oneColumn, holding({ trips: TRIPS }), ["zones", "trips"])).toEqual({ spec: oneColumn, sources: [] });
    });

    test("a column no row of the table has is named", () => {
      const misnamed = { map: mapOf({ flowData: { ...flowData, destination: ["dx", "dlat"] } }) };
      expect(() => tripsForMaps(misnamed, holding({ trips: TRIPS }), ["zones", "trips"]))
        .toThrow("flowData names dlat, which no row of trips has.");
    });
  });

  // A Python node's DataFrame of trips has no geometry, which a layer needs and a flowData does not.
  describe("over a table of the input with no geometry", () => {
    const zones = frame({
      payload: { type: "FeatureCollection", features: [{ type: "Feature", geometry: { type: "Point", coordinates: [0, 0] }, properties: {} }] },
      fromBundle: true,
    });
    const rides = (name: string | null) => frame({
      name, dataType: "dataframe", geometryName: null,
      payload: { ox: [-87.63], oy: [41.88], dx: [-87.62], dy: [41.89] }, fromBundle: true, index: 1, circle: 1,
    });
    const onTrips = (dataRef: string, layer = "input_0") => ({
      map: { flowData: { dataRef, origin: ["ox", "oy"], destination: ["dx", "dy"] }, layerRefs: [{ dataRef: layer }] },
    });

    test("the node keeps its rows, by its own name or its input's, and it is no problem of the input", () => {
      for (const [name, dataRef] of [[null, "input_1"], ["rides", "rides"], ["rides", "input_1"]] as const) {
        const prepared = autkSourcesFrom(read(zones, rides(name)), onTrips(dataRef));
        expect([...prepared.trips!.keys()]).toEqual([dataRef]);
        expect(prepared.trips!.get(dataRef)!.slice()).toEqual([{ ox: -87.63, oy: 41.88, dx: -87.62, dy: 41.89 }]);
        expect(prepared.sources.map((source) => source.outputTableName)).toEqual(["input_0"]);
        expect(prepared.unusable).toEqual([]);
        expect(prepared.inputProblem).toBeUndefined();
      }
    });

    test("a layer that draws it too still says it has no geometry", () => {
      const prepared = autkSourcesFrom(read(zones, rides(null)), onTrips("input_1", "input_1"));
      expect([...prepared.trips!.keys()]).toEqual(["input_1"]);
      expect(prepared.unusable).toEqual(["input_1"]);
      expect(prepared.inputProblem).toContain("input_1 has no geometry column");
    });

    test("no rows are kept for a map with no flowData", () => {
      const prepared = autkSourcesFrom(read(zones, rides(null)), { map: { layerRefs: [{ dataRef: "input_0" }] } });
      expect(prepared.trips).toBeUndefined();
      expect(prepared.unusable).toEqual(["input_1"]);
    });
  });
});

describe("the tables windows and clusters passes write", () => {
  test("a windows pass writes a table of points under its own name, one a window, not a row each", () => {
    expect(writtenTables({ compute: [{ type: "windows", dataRef: "towers", floors: 3, outputTableName: "windows" }] }))
      .toEqual([{ name: "windows", from: "towers", holdsRows: false, layerType: "points" }]);
    expect(writtenTables({ compute: [{
      type: "windows", workspace: "east", dataRef: "towers", floors: 3, outputTableName: "windows", layerType: "polygons",
    }] })).toEqual([{ name: "windows", from: "towers", holdsRows: false, layerType: "polygons", workspace: "east" }]);
  });

  test("a clusters pass writes a row each, in place or under its own name", () => {
    expect(writtenTables({ compute: [{ type: "clusters", dataRef: "towers", outputColumnName: "block" }] }))
      .toEqual([{ name: "towers", from: "towers", holdsRows: true }]);
    expect(writtenTables({ compute: [{
      type: "clusters", dataRef: "towers", outputColumnName: "block", outputTableName: "blocks", layerType: "polygons",
    }] })).toEqual([{ name: "blocks", from: "towers", holdsRows: true, layerType: "polygons" }]);
  });

  test("a node runs neither over a table with no rows, nor a pass over the table one of them would write", () => {
    const passes = [
      { type: "windows", dataRef: "towers", floors: 3, outputTableName: "windows" },
      { type: "clusters", dataRef: "windows", outputColumnName: "group" },
      { type: "clusters", dataRef: "lines", outputColumnName: "network" },
    ];
    const known = new Set(["towers", "lines", "windows"]);
    expect(passesAtHand(passes, known, new Set(["lines"]))).toEqual([passes[2]]);
    expect(passesAtHand(passes, known, new Set(["towers", "lines"]))).toEqual(passes);
  });
});
