/**
 * An Autark node tells its tables apart by key, as autk-grammar 5.0.0 does
 * (`tableKey`): a table's name in the default workspace, `<workspace>/<name>`
 * in another. Two workspaces can hold tables of one name, and a map, a plot or
 * a compute pass reads the tables of its own workspace. A compute step's pass
 * that names none is of the one its tables came in, so the document of a
 * package's node need not know where the node above it keeps them.
 */
jest.mock("../../services/api", () => ({ fetchData: jest.fn(), fetchPreviewData: jest.fn() }));
jest.mock("@urban-toolkit/autk-db", () => ({ DEFAULT_WORKSPACE_NAME: "autk" }), { virtual: true });

import * as dataCompile from "../../adapters/node/autkDataCompile";
import * as autkInput from "../../utils/autkInput";
import { autkStarterText } from "../../utils/autkDefaultSpec";
import { framesFromPayload } from "../../utils/grammarInput";

const { autkSourcesFrom, documentTableRefs, ownTableNames, selectFieldsProblem, tablesToLoad } = autkInput;

const line = (x: number, properties: Record<string, unknown> = {}) => ({
  type: "Feature",
  geometry: { type: "LineString", coordinates: [[x, 41.88], [x + 0.001, 41.881]] },
  properties: { x, ...properties },
});
const lines = (...xs: number[]) => ({ type: "FeatureCollection", features: xs.map((x) => line(x)) });

/** An upstream Autark node's layer array: `lines` in the default workspace and in `east`. */
const BOTH = [
  { name: "lines", type: "polylines", geojson: lines(-87.6) },
  { name: "lines", type: "polylines", geojson: lines(-87.5, -87.49), workspace: "east" },
];

describe("autk-grammar's tableKey, written out", () => {
  test("is the grammar's own rule", () => {
    const { tableKey } = require("@urban-toolkit/autk-grammar/data");
    for (const workspace of [undefined, "autk", "east", "west"]) {
      expect(dataCompile.autkTableKey(workspace, "lines")).toBe(tableKey(workspace, "lines"));
    }
  });

  test("reads a workspace written as a name, and nothing else, as another workspace", () => {
    expect([{ workspace: "east" }, { workspace: "autk" }, { workspace: "" }, { workspace: null }, {}, null]
      .map((entry) => dataCompile.autkWorkspaceOf(entry))).toEqual(["east", undefined, undefined, undefined, undefined, undefined]);
  });

  test("tells a document that keeps tables in another workspace by any source, pass, map or plot", () => {
    const uses = dataCompile.autkUsesWorkspaces;
    expect(uses({ data: [{ type: "csv", outputTableName: "a", workspace: "east" }] })).toBe(true);
    expect(uses({ compute: [{ dataRef: "a" }, { dataRef: "a", workspace: "east" }] })).toBe(true);
    expect(uses({ map: { workspace: "east", layerRefs: [] } })).toBe(true);
    expect(uses({ plot: [{ workspace: "east", dataRef: "a" }] })).toBe(true);
    expect(uses({ data: [{ type: "csv", outputTableName: "a", workspace: "autk" }], map: { layerRefs: [] } })).toBe(false);
    expect(uses({})).toBe(false);
  });
});

describe("the tables a document reads", () => {
  test("are each in the workspace of the map, plot or pass that names it", () => {
    expect(documentTableRefs({
      map: { workspace: "east", layerRefs: [{ dataRef: "lines" }] },
      plot: { dataRef: "lines", mark: "bar", axis: ["x"] },
      compute: [{
        workspace: "west", dataRef: "zones", attributes: {}, wgslFunction: "return 1.0;", outputColumnName: "y",
        uniforms: { near: { fromFeature: { layer: "lines" } } },
      }],
    })).toEqual(["east/lines", "lines", "west/zones", "west/lines"]);
  });

  test("of its own data section are in their sources' workspaces", () => {
    expect(ownTableNames({
      data: [
        { type: "geojson", outputTableName: "lines", geojsonObject: lines(0) },
        { type: "geojson", outputTableName: "lines", geojsonObject: lines(0), workspace: "east" },
        { type: "osm", outputTableName: "area", autoLoadLayers: { layers: ["roads"] }, workspace: "boston" },
      ],
    })).toEqual(["lines", "east/lines", "boston/area_roads"]);
  });
});

describe("an input that brings a table of one name in two workspaces", () => {
  const read = { frames: framesFromPayload(BOTH).frames };

  test("brings both, each in its workspace, and no clash", () => {
    const prepared = autkSourcesFrom(read, { map: { layerRefs: [{ dataRef: "lines" }] } });
    expect(prepared.sources.map((s) => [s.outputTableName, s.workspace, s.geojsonObject.features.length])).toEqual([
      ["lines", undefined, 1],
      ["lines", "east", 2],
    ]);
    expect(prepared.tables).toEqual(["lines", "east/lines"]);
    expect(prepared.inputProblem).toBeUndefined();
  });

  test("loads for a map only the table of the map's workspace", () => {
    const { sources } = autkSourcesFrom(read, {});
    const east = tablesToLoad(sources, { map: { workspace: "east", layerRefs: [{ dataRef: "lines" }] } });
    expect(east.map((s) => [s.outputTableName, s.workspace])).toEqual([["lines", "east"]]);
    const plain = tablesToLoad(sources, { map: { layerRefs: [{ dataRef: "lines" }] } });
    expect(plain.map((s) => [s.outputTableName, s.workspace])).toEqual([["lines", undefined]]);
  });

  test("names its one layer input_0 in that layer's workspace", () => {
    const one = { frames: framesFromPayload([BOTH[1]]).frames };
    const east = autkSourcesFrom(one, { map: { workspace: "east", layerRefs: [{ dataRef: "input_0" }] } });
    expect(east.sources.map((s) => [s.outputTableName, s.workspace])).toEqual([["input_0", "east"], ["lines", "east"]]);
    const plain = autkSourcesFrom(one, { map: { layerRefs: [{ dataRef: "input_0" }] } });
    expect(plain.sources.map((s) => [s.outputTableName, s.workspace])).toEqual([["lines", "east"]]);
  });
});

describe("a pass of a compute step that names no workspace", () => {
  /** A layer that circle *circle* brings, in *workspace* when it is not the default one. */
  const frame = (circle: number, name: string | null, workspace?: string, more: object = {}): any => ({
    name, dataType: "geodataframe", payload: lines(circle), schema: null, geometryName: "geometry", crsName: null, fromBundle: true, index: circle, circle,
    ...(workspace ? { workspace } : {}), ...more,
  });
  const CITY = (workspace: string) => [frame(0, "buildings", workspace), frame(0, "roads", workspace)];
  const SHADE = {
    type: "shade", outputTableName: "shade", layers: [{ id: "city", dataRef: "buildings", type: "buildings" }],
    sun: { dataRef: "input_1", tolerance: 2 }, receivers: { dataRef: "roads", strategy: { type: "along", spacing: 4 } },
  };
  const drop = (dataRef: string, workspace?: string) => ({ type: "drop", dataRef, after: "compute", ...(workspace ? { workspace } : {}) });
  const STEP = { compute: [SHADE], data: [drop("roads"), drop("input_1")] };
  const IN_BOSTON = { ...SHADE, workspace: "boston", sun: { ...SHADE.sun, workspace: "autk" } };
  const placed = (spec: any, ...frames: any[]) => autkInput.inItsTablesWorkspace(spec, { frames });

  test("is of the one its tables came in, and so is a drop, with the sun where that came", () => {
    expect(placed(STEP, ...CITY("boston"), frame(1, null))).toEqual({ compute: [IN_BOSTON], data: [drop("roads", "boston"), drop("input_1")] });
    // A sun that came with the city is read there, and one that came from a third workspace is read in that.
    expect(placed(STEP, ...CITY("boston"), frame(1, "steps", "boston")).compute).toEqual([{ ...SHADE, workspace: "boston" }]);
    expect(placed(STEP, ...CITY("boston"), frame(1, "steps", "skies")).compute[0].sun.workspace).toBe("skies");
  });

  test("finds them by their circles' names, and for a drop all that one brings", () => {
    const byCircle = { ...SHADE, layers: [{ ...SHADE.layers[0], dataRef: "input_0" }], receivers: { ...SHADE.receivers, dataRef: "input_2" } };
    const spec = { compute: [byCircle], data: [0, 1, 2].map((circle) => drop(`input_${circle}`)) };
    const read = placed(spec, frame(0, "buildings", "boston"), frame(1, null), frame(2, "roads", "boston"));
    expect([read.compute[0].workspace, read.compute[0].sun.workspace]).toEqual(["boston", "autk"]);
    expect(read.data).toEqual([drop("input_0", "boston"), drop("input_1"), drop("input_2", "boston")]);
    expect(placed({ ...STEP, data: [drop("input_0")] }, ...CITY("boston"), frame(1, null)).data).toEqual([drop("input_0", "boston")]);
  });

  test("finds what a pass and a source before it made there", () => {
    const twice = { dataRef: "shade", attributes: { sun: "sun_minutes" }, wgslFunction: "return 2.0 * sun;", outputColumnName: "twice", outputTableName: "doubled" };
    const near = { type: "heatmap", outputTableName: "near", joinDataRef: "doubled", after: "compute" };
    const read = placed({ compute: [SHADE, twice], data: [near, drop("near")] }, ...CITY("boston"), frame(1, null));
    expect(read.compute).toEqual([IN_BOSTON, { ...twice, workspace: "boston" }]);
    expect(read.data).toEqual([{ ...near, workspace: "boston" }, drop("near", "boston")]);
  });

  test("is as the document writes it where nothing says which, or the document does", () => {
    // The default workspace holds one of its tables, by the input or by the document's own data.
    const mixed = [frame(0, "buildings", "boston"), frame(1, null), frame(2, "roads")];
    expect(placed(STEP, ...mixed)).toEqual(STEP);
    const own = { ...STEP, data: [{ type: "csv", csvFileUrl: "roads.csv", outputTableName: "roads" }, drop("input_1")] };
    expect(placed(own, ...CITY("boston"), frame(1, null))).toEqual(own);
    // Two others hold them all, and one that holds a raster of their name holds none.
    expect(placed(STEP, ...CITY("boston"), frame(1, null), ...CITY("chicago"))).toEqual(STEP);
    expect(placed(STEP, frame(0, "buildings", "boston"), frame(0, "roads", "boston", { dataType: "raster" }), frame(1, null))).toEqual(STEP);
    // It names one, the default one among them.
    for (const workspace of ["chicago", "autk"]) {
      const named = { compute: [{ ...SHADE, workspace }], data: [drop("roads", workspace)] };
      expect(placed(named, ...CITY("boston"), frame(1, null))).toEqual(named);
    }
    // Nothing came from another workspace.
    const plain = { ...STEP };
    expect(placed(plain, frame(0, "buildings"), frame(0, "roads"), frame(1, null))).toBe(plain);
  });
});

describe("a frame a Python node hands on", () => {
  test("is in the workspace its own metadata names", () => {
    const envelope = {
      dataType: "geodataframe",
      data: { ...lines(-87.6), metadata: { name: "lines", layerType: "roads", workspace: "east" } },
    };
    const [frame] = framesFromPayload(envelope).frames;
    expect([frame.layerType, frame.workspace]).toEqual(["roads", "east"]);
    const { sources } = autkSourcesFrom({ frames: [frame] }, {}, { alias: false });
    expect(sources.map((s) => autkInput.tableKeyOf(s))).toEqual(["east/input_0"]);
  });
});

describe("an OpenStreetMap load in each of two workspaces", () => {
  const source = (name: string, layerType: string, workspace: string) => ({
    type: "geojson", outputTableName: name, layerType, workspace, geojsonObject: lines(0),
  });
  const tables = [
    source("area_surface", "surface", "boston"),
    source("area_roads", "roads", "boston"),
    source("area_surface", "surface", "chicago"),
    source("area_roads", "roads", "chicago"),
  ];

  test("brings to a map the surface of its own workspace's load, first", () => {
    const loaded = tablesToLoad(tables, { map: { workspace: "chicago", layerRefs: [{ dataRef: "area_roads" }] } });
    expect(loaded.map((s) => `${s.workspace}/${s.outputTableName}`)).toEqual(["chicago/area_surface", "chicago/area_roads"]);
  });
});

describe("selectFields", () => {
  test("are read from the input's table of the view's workspace", () => {
    const { sources } = autkSourcesFrom({ frames: framesFromPayload([
      { name: "lines", type: "polylines", geojson: { type: "FeatureCollection", features: [line(0, { id: 1 })] } },
      { name: "lines", type: "polylines", geojson: lines(1), workspace: "east" },
    ]).frames }, {});
    const pick = (workspace?: string) => ({
      map: { ...(workspace ? { workspace } : {}), layerRefs: [{ dataRef: "lines", isPick: true, selectFields: ["id"] }] },
    });
    expect(selectFieldsProblem(pick(), sources)).toBeNull();
    expect(selectFieldsProblem(pick("east"), sources)).toBe("selectFields names id, which no feature of east/lines has.");
  });
});

describe("a starter document", () => {
  const drawn = (text: string | null) => {
    const { map } = JSON.parse(text!);
    return { workspace: map.workspace, tables: map.layerRefs.map((ref: any) => ref.dataRef) };
  };

  test("draws what arrives from a workspace in that workspace", () => {
    expect(drawn(autkStarterText({ frames: framesFromPayload([BOTH[1]]).frames })))
      .toEqual({ workspace: "east", tables: ["lines"] });
  });

  test("draws the layers of the first layer's workspace", () => {
    expect(drawn(autkStarterText({ frames: framesFromPayload(BOTH).frames })))
      .toEqual({ workspace: undefined, tables: ["lines"] });
  });
});
