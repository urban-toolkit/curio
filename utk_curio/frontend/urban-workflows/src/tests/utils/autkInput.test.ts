/**
 * The Autark node's input, read the way the Vega-Lite node reads its own, as
 * the tables an Autark document names.
 */
const mockFetchData = jest.fn();
jest.mock("../../services/api", () => ({
  fetchData: (...args: any[]) => mockFetchData(...args),
  fetchPreviewData: jest.fn(),
}));

import {
  INPUT_ROW,
  autkNeedsInput,
  autkReadsInput,
  autkSourcesFrom,
  byTheirCircles,
  documentTableRefs,
  drawnFeatures,
  drawnRows,
  layersOfInput,
  loadableSource,
  ownTableNames,
  inputRow,
  prepareAutkInput,
  readAutkCircles,
  tablePositions,
  tablesToLoad,
  withInputNames,
  type PreparedAutkInput,
} from "../../utils/autkInput";
import * as autkInput from "../../utils/autkInput";
import { withLayersFound } from "../../contracts/autkGrammar";
import type { GrammarFrame, GrammarInput } from "../../utils/grammarInput";
import { nodeInputFromSlots } from "../../utils/inputSlots";
import { resolveReferences } from "../../utils/references/codeReferences";
import { inputScopeFor } from "../../utils/references/inputScope";
import { LOAD_ORDER, MAP_ORDER, UNIT_ROW, drawnAt, unitsCollection } from "../_support/keyedSelections";

const point = (x: number, y: number) => ({ type: "Point", coordinates: [x, y] });
const fc = (geoms: any[], crs?: string) => ({
  type: "FeatureCollection",
  ...(crs ? { crs: { properties: { name: crs } } } : {}),
  features: geoms.map((geometry, i) => ({ type: "Feature", geometry, properties: { value: i } })),
});

function frame(over: Partial<GrammarFrame>): GrammarFrame {
  return {
    name: null,
    dataType: "geodataframe",
    payload: fc([point(1, 1)]),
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
const MAP_ON = (...refs: string[]) => ({ map: { layerRefs: refs.map((dataRef) => ({ dataRef })) } });

describe("documentTableRefs", () => {
  test("maps, plots and compute blocks, as objects or arrays", () => {
    const spec = {
      map: [{ layerRefs: [{ dataRef: "a" }] }, { layerRefs: [{ dataRef: "b" }] }],
      plot: { dataRef: "c", mapRef: "a" },
      compute: [{
        dataRef: "d",
        uniforms: { k: { fromFeature: { layer: "e", path: "x" } }, n: 1 },
        uniformMatrices: { m: { fromFeature: { layer: "f", path: "y" } } },
      }],
    };
    expect(documentTableRefs(spec).sort()).toEqual(["a", "b", "c", "d", "e", "f"]);
  });
});

describe("autkNeedsInput", () => {
  const osm = { type: "osm", outputTableName: "t", autoLoadLayers: { layers: ["roads"] }, queryArea: {} };

  test("a document drawing what its own data section loads needs nothing", () => {
    expect(autkNeedsInput({ data: [osm], ...MAP_ON("t_roads") })).toBe(false);
    expect(autkNeedsInput({ data: [osm] })).toBe(false);
  });

  test("a document naming a table it does not create reads its input", () => {
    expect(autkNeedsInput(MAP_ON("input_0"))).toBe(true);
    expect(autkNeedsInput({ data: [osm], ...MAP_ON("t_roads", "table_osm_water") })).toBe(true);
  });

  test("a compute-only document works on what arrives", () => {
    expect(autkNeedsInput({ compute: [{ dataRef: "x", wgslFunction: "" }] })).toBe(true);
  });

  test("a heatmap's table is the document's own", () => {
    const heat = { type: "heatmap", outputTableName: "h", joinDataRef: "t_roads", near: {}, grid: {} };
    expect(ownTableNames({ data: [osm, heat] }).sort()).toEqual(["h", "t_roads"]);
    expect(autkNeedsInput({ data: [osm, heat], ...MAP_ON("h") })).toBe(false);
  });
});

test("a document whose map draws an input as map tiles reads it, and one with a tile service's basemap reads none", () => {
  const over = (urlTemplate: string) => ({ map: { basemap: { source: { urlTemplate, attribution: "" } }, layerRefs: [] } });
  expect(autkReadsInput(over("[!! input_0 !!]"))).toBe(true);
  expect(autkReadsInput(over("https://tile.example.org/{z}/{x}/{y}.png"))).toBe(false);
});

describe("autkSourcesFrom", () => {
  test("an empty layer an Autark data node stored comes back with no feature list: a table with no rows", () => {
    // What /get hands back for a layer the load found empty, e.g. a PBF area
    // with no water. The render drops it as it drops any empty table.
    const empty = { type: "FeatureCollection", features: null };
    const prepared = autkSourcesFrom(
      read(
        frame({ name: "table_osm_roads", fromBundle: true, index: 0, payload: fc([point(1, 1), point(2, 2)]) }),
        frame({ name: "table_osm_water", fromBundle: true, index: 1, payload: empty }),
      ),
      MAP_ON("table_osm_roads", "table_osm_water"),
    );
    expect(prepared.tables).toEqual(["table_osm_roads", "table_osm_water"]);
    expect(prepared.rowsIn).toBe(2);
    expect(prepared.inputProblem).toBeUndefined();
    expect(loadableSource(prepared.sources[1]).order).toEqual({ load: null, map: null });
  });

  test("a single frame is the table `input_0`, in the CRS it declares", () => {
    const prepared = autkSourcesFrom(
      read(frame({ payload: fc([point(1, 1)], "urn:ogc:def:crs:EPSG::32632") })),
      MAP_ON("input_0"),
    );
    expect(prepared.sources.map((s) => [s.outputTableName, s.coordinateFormat])).toEqual([
      ["input_0", "EPSG:32632"],
    ]);
    expect(prepared.rowsIn).toBe(1);
  });

  test("a named frame keeps its name; `input_0` is added only when the document reads it", () => {
    const named = read(frame({ name: "census" }));
    expect(autkSourcesFrom(named, MAP_ON("census")).sources.map((s) => s.outputTableName))
      .toEqual(["census"]);
    expect(autkSourcesFrom(named, MAP_ON("input_0")).sources.map((s) => s.outputTableName))
      .toEqual(["input_0", "census"]);
    expect(autkSourcesFrom(named, MAP_ON("input_0"), { alias: false }).sources.map((s) => s.outputTableName))
      .toEqual(["census"]);
  });

  test("several layers keep their own names: `input_0` names none of them (#483)", () => {
    // USAGE: "Several layers keep their own names". The alias used to point
    // `upstream` (now `input_0`) at layer 0 as well, which no doc said.
    const layers = read(
      frame({ name: "parks", fromBundle: true, index: 0 }),
      frame({ fromBundle: true, index: 1 }),
    );
    expect(autkSourcesFrom(layers, MAP_ON("input_0")).tables).toEqual(["parks", "input_1"]);
  });

  test("a bundle's unnamed layers are named by position, and keep their layer type", () => {
    const prepared = autkSourcesFrom(
      read(
        frame({ name: "table_osm_roads", layerType: "roads", fromBundle: true, index: 0 }),
        frame({ fromBundle: true, index: 1 }),
      ),
      MAP_ON("table_osm_roads"),
    );
    expect(prepared.sources.map((s) => [s.outputTableName, s.layerType])).toEqual([
      ["table_osm_roads", "roads"],
      ["input_1", undefined],
    ]);
  });

  describe("several input circles (#662)", () => {
    // What readGrammarInput hands over for a node with several inputs: each
    // frame carries the circle it came through.
    const on = (circle: number, over: Partial<GrammarFrame> = {}) =>
      frame({ fromBundle: true, index: circle, circle, ...over });

    test("each input is the table `input_<k>`; one holding a single named layer is also `input_<k>` when read so", () => {
      const inputs = read(on(0, { name: "census" }), on(1));
      expect(autkSourcesFrom(inputs, MAP_ON("input_0", "input_1")).tables)
        .toEqual(["input_0", "census", "input_1"]);
      expect(autkSourcesFrom(inputs, MAP_ON("census", "input_1")).tables).toEqual(["census", "input_1"]);
    });

    test("an input carrying several layers keeps their names, and `input_<k>` names none of them", () => {
      const inputs = read(
        on(0),
        on(1, { name: "table_osm_roads", layerType: "roads" }),
        on(1, { name: "table_osm_buildings", layerType: "buildings" }),
      );
      const prepared = autkSourcesFrom(inputs, MAP_ON("input_1", "table_osm_roads"));
      expect(prepared.tables).toEqual(["input_0", "table_osm_roads", "table_osm_buildings"]);
      expect(prepared.inputProblem).toBeUndefined();
    });

    test("a layer is still its input's `input_<k>` beside one drawn there in a Map Editor; of two, neither is", () => {
      const tablesOf = (...brought: GrammarFrame[]) => autkSourcesFrom(read(on(0), ...brought), MAP_ON("input_1")).tables;
      const roads = on(1, { name: "roads" });
      const findings = on(1, { name: "findings", mapEditor: { made: true } });
      expect(tablesOf(roads, findings)).toEqual(["input_1", "input_0", "roads", "findings"]);
      expect(tablesOf(roads, on(1, { name: "paths" }), findings)).toEqual(["input_0", "roads", "paths", "findings"]);
      // Drawn layers with nothing beside them read as any others: one alone is its input's.
      expect(tablesOf(findings)).toEqual(["input_1", "input_0", "findings"]);
      expect(tablesOf(findings, on(1, { name: "notes", mapEditor: { made: true } }))).toEqual(["input_0", "findings", "notes"]);
    });

    test("a layer that came called by another circle's number goes by its own circle's, and each number is that circle's table", () => {
      // A node above changed its `input_0` in place, and hands it on under that name.
      const [pieces, near] = [fc([point(1, 1)]), fc([point(2, 2), point(3, 3)])];
      const held = byTheirCircles(read(on(0, { name: "pieces", payload: pieces }), on(1, { name: "input_0", payload: near })), 2);
      const prepared = autkSourcesFrom(held, MAP_ON("input_0", "input_1"));
      expect(Object.fromEntries(prepared.sources.map((s) => [s.outputTableName, s.geojsonObject]))).toEqual({ pieces, input_0: pieces, input_1: near });
      expect(prepared.inputProblem).toBeUndefined();

      // A compute step loads each once, under the name it hands it on by, and its passes read the other names as those.
      const computed = autkSourcesFrom(held, { compute: [{ dataRef: "input_1_input_0" }] }, { alias: false });
      expect(computed.tables).toEqual(["pieces", "input_1"]);
      expect(withInputNames({ compute: ["input_0", "input_1", "input_1_input_0"].map((dataRef) => ({ dataRef })) }, computed.names).compute)
        .toEqual([{ dataRef: "pieces" }, { dataRef: "input_1" }, { dataRef: "input_1" }]);
    });

    test("such a layer keeps the name it came with while no other table has it, and goes by both numbers among several", () => {
      const tablesOf = (...frames: GrammarFrame[]) => (...refs: string[]) => autkSourcesFrom(byTheirCircles(read(...frames), 2), MAP_ON(...refs)).tables;
      const beside = tablesOf(on(0, { name: "roads" }), on(0, { name: "parks" }), on(1, { name: "input_0" }));
      expect(beside("input_0", "input_1_input_0")).toEqual(["roads", "parks", "input_1", "input_1_input_0", "input_0"]);
      const among = tablesOf(on(0), on(1, { name: "input_0" }), on(1, { name: "input_1" }));
      expect(among("input_0", "input_1")).toEqual(["input_0", "input_1_input_0", "input_1"]);
      // On the only circle there is, each keeps its name: a Data Pool's tabs are numbered by the pool.
      const alone = byTheirCircles(read(frame({ fromBundle: true, name: "pieces" }), on(1, { name: "input_0" })), 1);
      expect(alone.frames.map(({ name }) => name)).toEqual(["pieces", "input_0"]);
    });

    test("a layer name two inputs bring is drawn from the first, and the problem names both", () => {
      const prepared = autkSourcesFrom(
        read(on(0, { name: "roads" }), on(1, { name: "roads", payload: fc([point(2, 2), point(3, 3)]) })),
        MAP_ON("roads"),
      );
      expect(prepared.tables).toEqual(["roads"]);
      expect(prepared.rowsIn).toBe(1);
      expect(prepared.inputProblem).toBe(
        "input_0 and input_1 both bring a layer named roads: roads means the one from input_0, "
        + "and input_1 means the one from input_1.",
      );
    });

    test("the second layer of a taken name is left out when it is not its input's `input_<k>`, and the problem says so", () => {
      // An input of several layers has no `input_<k>` for one of them, and a
      // compute step passes layers on under their own names only.
      const left = "input_0 and input_1 both bring a layer named roads: roads means the one from input_0, "
        + "and the one from input_1 is left out. Rename one of them.";
      const several = autkSourcesFrom(
        read(on(0, { name: "roads" }), on(1, { name: "roads" }), on(1, { name: "parks" })),
        MAP_ON("roads", "parks", "input_1"),
      );
      expect(several.tables).toEqual(["roads", "parks"]);
      expect(several.inputProblem).toBe(left);
      const computed = autkSourcesFrom(read(on(0, { name: "roads" }), on(1, { name: "roads" })), MAP_ON("input_1"), { alias: false });
      expect(computed.tables).toEqual(["roads"]);
      expect(computed.inputProblem).toBe(left);
    });

    test("several unnamed layers on one input are told apart by count", () => {
      expect(autkSourcesFrom(read(on(0), on(1), on(1)), MAP_ON("input_1")).tables)
        .toEqual(["input_0", "input_1", "input_1_1"]);
    });

    test("a frame left out is no table, counts no rows and is no problem, and the others keep their names", () => {
      const inputs = read(on(0, { dataType: "dataframe", geometryName: null, payload: { file: ["a.tif"] } }), on(1), on(1));
      const prepared = autkSourcesFrom(inputs, MAP_ON("input_1"), { leaveOut: new Set([inputs.frames[0], inputs.frames[1]]) });
      expect(prepared).toMatchObject({ tables: ["input_1_1"], rowsIn: 1, unusable: [] });
      expect(prepared.inputProblem).toBeUndefined();
    });

    test("two inputs that bring a layer of one name are each still `input_<k>`, with their own rows (#744)", () => {
      // Two scenarios' copies of one node, each handing on its layer `routes`.
      const rain = fc([point(1, 1)]);
      const wind = fc([point(2, 2), point(3, 3)]);
      const prepared = autkSourcesFrom(
        read(on(0), on(1, { name: "routes", payload: rain }), on(2, { name: "routes", payload: wind })),
        MAP_ON("input_0", "input_1", "input_2"),
      );
      const drawn = (name: string) => prepared.sources.find((s) => s.outputTableName === name)?.geojsonObject;
      expect(drawn("input_1")).toBe(rain);
      expect(drawn("input_2")).toBe(wind);
      // The name itself is still the first input's layer, and the problem says so.
      expect(drawn("routes")).toBe(rain);
      expect([...prepared.tables].sort()).toEqual(["input_0", "input_1", "input_2", "routes"]);
      expect(prepared.rowsIn).toBe(4);
      expect(prepared.inputProblem).toBe(
        "input_1 and input_2 both bring a layer named routes: routes means the one from input_1, "
        + "and input_2 means the one from input_2.",
      );
    });

    test("a layer of a taken name that cannot be drawn leaves the other input's own layer drawn (#744)", () => {
      const roads = fc([point(2, 2)]);
      const prepared = autkSourcesFrom(
        read(
          on(0, { name: "roads", dataType: "dataframe", geometryName: null, payload: { lanes: [2] } }),
          on(1, { name: "roads", payload: roads }),
        ),
        MAP_ON("input_0", "input_1"),
      );
      expect(prepared.sources.map((s) => [s.outputTableName, s.geojsonObject])).toEqual([["input_1", roads]]);
      expect(prepared.unusable).toEqual(["roads", "input_0"]);
      expect(prepared.emptyReason).toBeUndefined();
    });
  });

  describe("a table of a Map Editor's run, which says the name its map shows it by", () => {
    const shown = (name: string, over: Partial<GrammarFrame> = {}) => frame({ fromBundle: true, mapEditor: { name }, ...over });

    test("a document reads it by that name too, and one that does not name it so gets the tables it always got", () => {
      const layers = read(shown("roads"), shown("paths", { index: 1 }));
      expect(autkSourcesFrom(layers, MAP_ON("paths")).tables).toEqual(["input_0", "input_1", "paths"]);
      expect(autkSourcesFrom(layers, MAP_ON("input_0", "input_1")).tables).toEqual(["input_0", "input_1"]);
      // A compute step hands each on under its table's own name alone.
      expect(autkSourcesFrom(layers, MAP_ON("paths"), { alias: false }).tables).toEqual(["input_0", "input_1"]);
    });

    test("whatever a document found by that name before goes first, then the first table shown by it", () => {
      const [first, second] = [fc([point(1, 1)]), fc([point(2, 2)])];
      const drawn = (name: string, over: Partial<GrammarFrame>) => autkSourcesFrom(
        read(shown(name, { payload: first }), frame({ fromBundle: true, index: 1, circle: 1, payload: second, ...over })), MAP_ON(name),
      ).sources.find((s) => s.outputTableName === name)?.geojsonObject;
      expect(drawn("roads", { name: "roads" })).toBe(second);
      expect(drawn("input_1", { name: "roads" })).toBe(second);
      expect(drawn("roads", { mapEditor: { name: "roads" } })).toBe(first);
    });

    test("a map loads them in the order the Map Editor's own map does, an OSM load's surface first, which bounds the others", () => {
      const types = ["roads", "surface", "buildings"];
      const refs = ["table_osm_buildings", "table_osm_roads"];
      const loaded = (frames: GrammarFrame[], ...more: string[]) => {
        const spec = MAP_ON(...refs, ...more);
        return tablesToLoad(autkSourcesFrom(read(...frames), spec).sources, spec).map((table) => table.outputTableName);
      };
      const named = types.map((layerType, index) => frame({ fromBundle: true, index, layerType, name: `table_osm_${layerType}` }));
      expect(loaded(named)).toEqual(["table_osm_surface", "table_osm_roads", "table_osm_buildings"]);
      const ran = types.map((layerType, index) => shown(`table_osm_${layerType}`, { index, layerType }));
      expect(loaded(ran)).toEqual(loaded(named));
      // Handed on by an Autark node under their places, the first of which another input's table has.
      const on = ran.map((one, index) => ({ ...one, name: `input_${index}`, circle: 1 }));
      expect(loaded([frame({ fromBundle: true }), ...on], "input_0"))
        .toEqual(["table_osm_surface", "input_0", "table_osm_roads", "table_osm_buildings"]);
      // Handed on under the names they give themselves, which no map shows: each is its input's, and the last input's goes first.
      const own = ["input_0", "input_1"].map((name, index) => shown(name, { index, circle: index, name: `own_${index}` }));
      expect(loaded(own, "input_0", "input_1")).toEqual(["input_1", "input_0"]);
    });

    test("a layer drawn in a Map Editor moves no table beside it, a single one that goes on under a name for it among them", () => {
      const on = (circle: number, over: Partial<GrammarFrame> = {}) => frame({ fromBundle: true, index: circle, circle, ...over });
      const loaded = (...brought: GrammarFrame[]) => {
        const spec = MAP_ON("input_0", "input_1", "findings");
        return tablesToLoad(autkSourcesFrom(read(on(0), ...brought), spec).sources, spec).map((table) => table.outputTableName);
      };
      const findings = on(1, { name: "findings", mapEditor: { made: true } });
      const single = on(1, { name: "roads", mapEditor: { single: true } });
      expect(loaded(on(1))).toEqual(["input_0", "input_1"]);
      expect(loaded(single, findings)).toEqual(["input_0", "input_1", "findings"]);
      // An Autark node's layer has its name with none drawn too, and goes first either way.
      const layer = on(1, { name: "roads" });
      expect(loaded(layer)).toEqual(["input_1", "input_0"]);
      expect(loaded(layer, findings)).toEqual(["input_1", "input_0", "findings"]);
      // So does a single one that a node after the Map Editor hands on alone.
      expect(loaded(single)).toEqual(["input_1", "input_0"]);
    });

    test("the table only a lens starts at goes last, where it cuts none of those the map draws", () => {
      const inputs = [0, 1, 2].map((circle) => frame({ fromBundle: true, index: circle, circle, ...(circle === 0 ? { name: "region" } : {}) }));
      const loaded = (map: object, frames = inputs) => tablesToLoad(autkSourcesFrom(read(...frames), { map }).sources, { map }).map((table) => table.outputTableName);
      const layerRefs = [{ dataRef: "input_1" }, { dataRef: "input_2", isLens: true }];
      for (const dataRef of ["region", "input_0"]) {
        expect(loaded({ lens: { dataRef }, layerRefs })).toEqual(["input_1", "input_2", dataRef]);
        expect(loaded({ lens: { dataRef, isSkip: true }, layerRefs })).toEqual(["input_1", "input_2", dataRef]);
        // Drawn too, it goes where it goes without the lens.
        expect(loaded({ lens: { dataRef }, layerRefs: [{ dataRef }, ...layerRefs] })).toEqual(loaded({ layerRefs: [{ dataRef }, ...layerRefs] }));
      }
      // The area of an OpenStreetMap load goes first for the load's own layers, and not for a lens that starts at it.
      const surface = frame({ fromBundle: true, index: 3, circle: 3, name: "osm_surface", layerType: "surface" });
      const roads = frame({ fromBundle: true, index: 4, circle: 3, name: "osm_roads", layerType: "roads" });
      const lens = { dataRef: "osm_surface" };
      expect(loaded({ lens, layerRefs }, [...inputs, surface, roads])).toEqual(["input_1", "input_2", "osm_surface"]);
      expect(loaded({ lens, layerRefs: [...layerRefs, { dataRef: "osm_roads" }] }, [...inputs, surface, roads]))
        .toEqual(["osm_surface", "input_1", "input_2", "osm_roads"]);
    });
  });

  test("a buildings table gets heights autk-map can read, one feature per row", () => {
    // A GeoDataFrame gives every row every column: a building tagged only with
    // building:levels arrives with height null, and autk-map would cull it. A
    // building with no height keeps none as the node reads it, and the map
    // that draws the table draws it 6 m tall (heightsAtUse).
    const rows = [
      { height: 30, "building:levels": null },
      { height: null, "building:levels": 8 },
      { height: null, "building:levels": null },
    ];
    const payload = {
      type: "FeatureCollection",
      features: rows.map((properties) => ({ type: "Feature", geometry: point(1, 1), properties })),
    };
    const prepared = autkSourcesFrom(read(frame({ layerType: "buildings", payload })), MAP_ON("input_0"));
    expect(prepared.sources.map((s) => [s.outputTableName, s.layerType])).toEqual([["input_0", "buildings"]]);
    const features = prepared.sources[0].geojsonObject.features as any[];
    expect(features.map((f) => f.properties.height)).toEqual([30, 8 * 3.4, null]);
    // The first and the last already read right, so they are the same
    // features; the input is not changed.
    expect(features[0]).toBe(payload.features[0]);
    expect(features[2]).toBe(payload.features[2]);
    expect(payload.features.map((f) => f.properties.height)).toEqual([30, null, null]);
    // The map that draws the table draws each building at its height, the one
    // with none at 6 m. Read off the module, so a checkout without them fails
    // this case on its own.
    const { heightUses, heightsAtUse } = autkInput as any;
    const drawn = heightsAtUse(prepared.sources[0], heightUses(MAP_ON("input_0")));
    expect(drawn.geojsonObject.features.map((f: any) => f.properties.height)).toEqual([30, 8 * 3.4, 6]);
  });

  test("any other table is passed on as it came", () => {
    const payload = {
      type: "FeatureCollection",
      features: [{ type: "Feature", geometry: point(1, 1), properties: { height: null, "building:levels": 8 } }],
    };
    for (const layerType of [undefined, "polygons"]) {
      const prepared = autkSourcesFrom(read(frame({ layerType, payload })), MAP_ON("input_0"));
      expect(prepared.sources[0].geojsonObject).toBe(payload);
    }
  });

  test("a DataFrame with one geometry column becomes a FeatureCollection, every row in place", () => {
    const prepared = autkSourcesFrom(
      read(frame({
        dataType: "dataframe",
        geometryName: null,
        payload: { zone: ["n", "s", "e"], where: [point(0, 0), null, point(2, 2)] },
      })),
      MAP_ON("input_0"),
    );
    const features = prepared.sources[0].geojsonObject.features as any[];
    expect(features.map((f) => f.geometry)).toEqual([point(0, 0), null, point(2, 2)]);
    expect(features.map((f) => f.properties)).toEqual([{ zone: "n" }, { zone: "s" }, { zone: "e" }]);
    expect(prepared.inputProblem).toBeUndefined();
  });

  test("a DataFrame with no geometry column is refused the way Vega refuses a geoshape", () => {
    const prepared = autkSourcesFrom(
      read(frame({ dataType: "dataframe", geometryName: null, payload: { zone: ["n"], pop: [3] } })),
      MAP_ON("input_0"),
    );
    expect(prepared).toMatchObject({
      sources: [],
      unusable: ["input_0"],
      emptyReason: "geometry-unresolved",
      detail: "input_0 has no geometry column, so there is nothing to draw. Return a GeoDataFrame.",
    });
    expect(prepared.inputProblem).toBe(prepared.detail);
  });

  test("a DataFrame with several geometry columns names them", () => {
    const prepared = autkSourcesFrom(
      read(frame({
        dataType: "dataframe",
        geometryName: null,
        payload: { a: [point(0, 0)], b: [point(1, 1)] },
      })),
      MAP_ON("input_0"),
    );
    expect(prepared.emptyReason).toBe("geometry-ambiguous");
    expect(prepared.detail).toContain("(a, b)");
  });

  test("a frame with no geometry in any row cannot be drawn", () => {
    const prepared = autkSourcesFrom(read(frame({ payload: fc([null, null]) })), MAP_ON("input_0"));
    expect(prepared.unusable).toEqual(["input_0"]);
    expect(prepared.detail).toBe("No row of input_0 has a geometry, so there is nothing to draw.");
  });

  test("what draws is drawn; what does not is named", () => {
    const prepared = autkSourcesFrom(
      {
        frames: [
          frame({ name: "roads", fromBundle: true, index: 0 }),
          frame({ name: "stats", dataType: "dataframe", geometryName: null, payload: { n: [1] }, fromBundle: true, index: 1 }),
        ],
        skipped: ["raster at position 2"],
      },
      MAP_ON("roads", "stats"),
    );
    expect(prepared.sources.map((s) => s.outputTableName)).toEqual(["roads"]);
    expect(prepared.unusable).toEqual(["stats"]);
    expect(prepared.emptyReason).toBeUndefined();
    expect(prepared.inputProblem).toBe(
      "stats has no geometry column, so there is nothing to draw. Return a GeoDataFrame. "
      + "Left out: raster at position 2.",
    );
  });

  describe("a table in a system with no code, which Autark cannot place", () => {
    const nameless = () => ({
      ...fc([point(447000, 4636000)]),
      crs: { type: "name", properties: { name: "unknown", projected: true } },
    });
    const said = (table: string) =>
      `${table} is in a CRS with no name or code, so Autark cannot place it. `
      + "Reproject it with to_crs(4326) in the node that makes it.";
    const HEATMAP = { type: "heatmap", outputTableName: "density", joinDataRef: "input_0", near: { distance: 400 }, grid: { rows: 1, columns: 2 } };
    const PASS = { dataRef: "input_0", wgslFunction: "return 1.0;", outputColumnName: "one", outputTableName: "ones" };

    test.each<[string, any]>([
      ["a map draws", MAP_ON("input_0")],
      ["a pass of a map reads", { compute: [PASS], ...MAP_ON("ones") }],
      ["a heatmap of the data section bins", { data: [HEATMAP] }],
    ])("one %s is refused, in words", (_reads, spec) => {
      const prepared = autkSourcesFrom(read(frame({ payload: nameless() })), spec);
      expect(prepared).toMatchObject({
        sources: [], unusable: ["input_0"], emptyReason: "input-type-rejected",
        detail: said("input_0"), inputProblem: said("input_0"),
      });
    });

    test("a named layer the document reads by its input's name is refused by its own", () => {
      const prepared = autkSourcesFrom(read(frame({ name: "roads", payload: nameless() })), MAP_ON("input_0"));
      expect(prepared.sources).toEqual([]);
      expect(prepared.unusable).toEqual(["roads", "input_0"]);
      expect(prepared.inputProblem).toBe(said("roads"));
    });

    test("the layers beside it are kept", () => {
      const prepared = autkSourcesFrom(
        read(
          frame({ name: "roads", payload: nameless(), fromBundle: true, index: 0 }),
          frame({ name: "parks", fromBundle: true, index: 1 }),
        ),
        MAP_ON("roads", "parks"),
      );
      expect(prepared.sources.map((s) => s.outputTableName)).toEqual(["parks"]);
      expect(prepared.unusable).toEqual(["roads"]);
      expect(prepared.emptyReason).toBeUndefined();
      expect(prepared.inputProblem).toBe(said("roads"));
    });

    test.each<[string, any]>([
      ["a plot reads", { plot: { dataRef: "input_0", mark: "bar", axis: ["value", "@transform"] } }],
      ["a compute step reads", { compute: [PASS] }],
      ["the document leaves alone", MAP_ON("parks")],
      ["the Map Editor lists", {}],
    ])("guard: one %s is kept, as nothing there places it", (_reads, spec) => {
      const prepared = autkSourcesFrom(read(frame({ payload: nameless() })), spec, { alias: false, asHeld: true });
      expect(prepared.sources.map((s) => s.outputTableName)).toEqual(["input_0"]);
      expect(prepared.inputProblem).toBeUndefined();
    });
  });

  test("a refused input is the table `input_0`, unusable, with the refusal as its reason", () => {
    const prepared = autkSourcesFrom(
      { frames: [], emptyReason: "input-type-rejected", detail: "raster is not a valid input type for the Autark node." },
      MAP_ON("input_0"),
    );
    expect(prepared).toMatchObject({
      unusable: ["input_0"],
      emptyReason: "input-type-rejected",
      inputProblem: "raster is not a valid input type for the Autark node.",
    });
  });
});

describe("loadableSource", () => {
  const source = (geoms: any[]) => ({
    type: "geojson" as const,
    geojsonObject: fc(geoms) as any,
    outputTableName: "input_0",
    coordinateFormat: "EPSG:4326",
  });

  const EMPTY = { type: "GeometryCollection", geometries: [] };

  test("a first feature without geometry trades places with the first that has one", () => {
    const { source: loaded, order } = loadableSource(source([null, null, point(2, 2), point(3, 3)]));
    const features = loaded.geojsonObject.features as any[];
    expect(features.map((f) => f.properties.value)).toEqual([2, 1, 0, 3]);
    // Rows 1 and 0 have no geometry, so they get the empty one autk-db loads.
    expect(features.map((f) => f.geometry)).toEqual([point(2, 2), EMPTY, EMPTY, point(3, 3)]);
    // The table is handed rows 2, 1, 0, 3; autk-db stores rows 1 and 0, whose
    // geometry is empty, first, and a map draws the table as stored.
    expect(order).toEqual({ load: [2, 1, 0, 3], map: [1, 0, 2, 3] });
  });

  test("a map pick and a highlight name the input's rows, not positions in what was drawn", () => {
    const { source: loaded, order } = loadableSource(source([point(0, 0), null, point(2, 2)]));
    expect((loaded.geojsonObject.features as any[]).map((f) => f.geometry)).toEqual([point(0, 0), EMPTY, point(2, 2)]);
    expect(order).toEqual({ load: null, map: [1, 0, 2] });
    // autk-db stores row 1, whose geometry is empty, first: the map's second
    // feature is input row 0 and its third is input row 2...
    expect(inputRow(1, order.map)).toBe(0);
    expect(inputRow(2, order.map)).toBe(2);
    // ...and a highlight on rows 1 and 2 lights map positions 0 (drawn as nothing) and 2.
    expect(tablePositions([1, 2], order.map)).toEqual([0, 2]);
    // A plot reads the table as handed, so its positions are the rows.
    expect(inputRow(1, order.load)).toBe(1);
    expect(tablePositions([1, 2], order.load)).toEqual([1, 2]);
  });

  test("a table with geometry everywhere is left alone", () => {
    const plain = source([point(0, 0), point(1, 1)]);
    expect(loadableSource(plain)).toEqual({ source: plain, order: { load: null, map: null } });
  });

  test("a source for a map has each feature carry its input row; the source as it came is left alone", () => {
    const came = source([null, null, point(2, 2), point(3, 3)]);
    const { source: loaded } = loadableSource(came, { tagRows: true });
    const features = loaded.geojsonObject.features as any[];
    // Handed as rows 2, 1, 0, 3, each with its row.
    expect(features.map((f) => [f.properties.value, f.properties[INPUT_ROW]])).toEqual([[2, 2], [1, 1], [0, 0], [3, 3]]);
    expect((came.geojsonObject.features as any[]).some((f) => INPUT_ROW in f.properties)).toBe(false);
  });

  test("guard: the keyed-selection fixture's units are drawn and loaded in other orders than they came", () => {
    const { order } = loadableSource({
      type: "geojson",
      geojsonObject: unitsCollection(),
      outputTableName: "input_0",
      coordinateFormat: "EPSG:4326",
    });
    expect(order).toEqual({ load: LOAD_ORDER, map: MAP_ORDER });
    // The input row behind unit 103's drawn square is not the row at that
    // position, and the first two rows a plot holds trade places.
    expect(inputRow(drawnAt(UNIT_ROW[103]), order.map)).toBe(UNIT_ROW[103]);
    expect(drawnAt(UNIT_ROW[103])).not.toBe(UNIT_ROW[103]);
    expect(order.load!.slice(0, 2)).toEqual([1, 0]);
  });
});

// autk-db can leave rows out of a layer and keep the others in an order of its
// own; the rows a map draws are read back from the features it exported.
describe("drawnRows", () => {
  const tagged = (row: number, geometry: any = point(row, row)) => ({
    type: "Feature", geometry, properties: { value: row, [INPUT_ROW]: row },
  });

  test("the rows a map draws, as autk-db exported them: one left out, the others in another order", () => {
    // autk-db left row 1 out and exported rows 3, 0 and 2, with row 4, which
    // has no geometry, among them: autk-grammar hands the map the others.
    const drawn = drawnFeatures({ features: [tagged(3), tagged(4, null), tagged(0), tagged(2)] });
    expect(drawn.map((f) => f.properties.value)).toEqual([3, 0, 2]);
    const order = drawnRows(drawn);
    expect(order).toEqual([3, 0, 2]);
    // A pick at the map's second position is input row 0, and a highlight of
    // rows 2 and 1 lights the third position alone.
    expect(inputRow(1, order)).toBe(0);
    expect(tablePositions([2, 1], order)).toEqual([2]);
  });

  test("a row that a layer draws several marks of has the position of each", () => {
    // Two marks of row 3, as a ring has a part for each column, and one of row 0.
    const order = drawnRows([tagged(3), tagged(3), tagged(0)]);
    expect(tablePositions([0, 3], order)).toEqual([2, 0, 1]);
    expect(tablePositions([1], order)).toEqual([]);
  });

  test("the row Curio tags each feature with is no column in what Autark says of them", () => {
    const { withoutInputRow } = autkInput;
    expect(withoutInputRow(`The first row has: name, loud, ${INPUT_ROW}.`)).toBe("The first row has: name, loud.");
    expect(withoutInputRow(`They have name, ${INPUT_ROW} and value.`)).toBe("They have name and value.");
    expect(withoutInputRow(`They have name and ${INPUT_ROW}.`)).toBe("They have name.");
    expect(withoutInputRow(`They have ${INPUT_ROW}, name and value.`)).toBe("They have name and value.");
  });

  test("a feature the map draws nothing for has no position: each one drawn names its feature", () => {
    // autk-map drew no component for the second feature, a point with no coordinates.
    const drawn = [tagged(5), tagged(6, { type: "Point", coordinates: [] }), tagged(7)];
    expect(drawnRows(drawn, [{ featureIndex: 0 }, { featureIndex: 2 }])).toEqual([5, 7]);
  });

  test("guard: features that carry no row read back nothing, so the order autk-db stores stands", () => {
    expect(drawnRows([{ type: "Feature", geometry: point(0, 0), properties: { value: 0 } }])).toBeNull();
    expect(drawnRows([])).toBeNull();
    expect(drawnRows(drawnFeatures(null))).toBeNull();
  });
});

// autk-db refuses a table in which two features have one id, and names a
// feature that has none by its place.
describe("the feature ids autk-db is handed", () => {
  const labelled = (...ids: any[]): any => {
    const held = fc(ids.map((_, i) => point(i, i)));
    return { ...held, features: held.features.map((feature, i) => (ids[i] == null ? feature : { ...feature, id: ids[i] })) };
  };
  const idsOf = (held: any) => held.features.map((feature: any) => feature.id ?? null);
  const handed = (payload: any) => {
    const spec = MAP_ON("input_0");
    return tablesToLoad(autkSourcesFrom(read(frame({ payload })), spec).sources, spec)[0].geojsonObject;
  };

  test("a table read as JSON whose row labels repeat, as a pd.concat's do, goes with none", () => {
    const held = labelled("0", "1", "0", "1");
    expect(idsOf(handed(held))).toEqual([null, null, null, null]);
    expect(handed(held).features.map((f: any) => f.properties.value)).toEqual([0, 1, 2, 3]);
    // The input is never changed.
    expect(idsOf(held)).toEqual(["0", "1", "0", "1"]);
  });

  test("so does a table of the document's own whose column id repeats", () => {
    const stops = { type: "geojson", outputTableName: "stops", geojsonObject: labelled("r1", "r1", "r2") };
    expect(idsOf(tablesToLoad([stops], MAP_ON("stops"), [stops])[0].geojsonObject)).toEqual([null, null, null]);
  });

  test("guard: ids that are all different stay, the same table", () => {
    const held = labelled("0", 0, "a", null);
    expect(handed(held)).toBe(held);
  });
});

test("prepareAutkInput reads the input through the shared reader", async () => {
  mockFetchData.mockResolvedValue({ dataType: "geodataframe", data: fc([point(1, 1)]) });
  const prepared = await prepareAutkInput({ path: "art", dataType: "geodataframe" }, MAP_ON("input_0"));
  expect(mockFetchData).toHaveBeenCalledWith("art");
  expect(prepared.tables).toEqual(["input_0"]);
});

test("two upstream Autark nodes' layers of one name, as they arrive: each input draws its own (#744)", async () => {
  // An Autark node hands on a single layer under its name
  // (adapters/node/autkLayerMaterialize); here two copies of one node do.
  const rain = fc([point(1, 1)]);
  const wind = fc([point(2, 2), point(3, 3)]);
  mockFetchData.mockImplementation(async (path: string) => ({
    dataType: "geodataframe",
    data: path === "art-rain" ? rain : wind,
    layerName: "routes",
  }));
  const prepared = await prepareAutkInput(
    {
      dataType: "outputs",
      data: [{ path: "art-rain", dataType: "geodataframe" }, { path: "art-wind", dataType: "geodataframe" }],
    },
    MAP_ON("input_0", "input_1"),
  );
  const drawn = (name: string) => prepared.sources.find((s) => s.outputTableName === name)?.geojsonObject;
  expect(drawn("input_0")).toEqual(rain);
  expect(drawn("input_1")).toEqual(wind);
});

test("a Map Editor's run of two layers, as it arrives: a dashboard's map finds each by the name the canvas's map does", async () => {
  // The sandbox answers a list of tables, which a map calls by their places.
  const ran = (name: string, ...places: any[]) => ({
    dataType: "geodataframe",
    data: { ...fc(places), geometry_name: "geometry", metadata: { name, layerType: "roads", curioMapEditor: { name } } },
  });
  mockFetchData.mockResolvedValue({ dataType: "list", data: [ran("roads", point(1, 1)), ran("paths", point(2, 2), point(3, 3))] });
  const rowsBy = async (...refs: string[]) => {
    const { sources } = await prepareAutkInput({ path: "art-edited", dataType: "list" }, MAP_ON(...refs));
    return Object.fromEntries(sources.map((s) => [s.outputTableName, s.geojsonObject.features.length]));
  };
  expect(await rowsBy("roads", "paths")).toEqual({ roads: 1, paths: 2, input_0: 1, input_1: 2 });
  expect(await rowsBy("input_0", "input_1")).toEqual({ input_0: 1, input_1: 2 });
});

describe("a layer chip in the document reads the frame its input carries (#662)", () => {
  // The chips resolve against the scope the node builds (hook/useInputScope):
  // each wired circle with the value it holds, before any column is read.
  const scopeOf = (values: unknown[]) => ({
    widgets: [],
    inputs: inputScopeFor(
      "map",
      values.map((_, slot) => ({
        source: `up-${slot}`, target: "map", sourceHandle: "out", targetHandle: slot === 0 ? "in" : `in_${slot}`,
      })),
      [],
      (slot) => values[slot],
      () => null,
      () => undefined,
    ),
  });
  const resolvedSpec = (text: string, values: unknown[]) => {
    const { code, problems } = resolveReferences(text, scopeOf(values), "json");
    expect(problems).toEqual([]);
    return JSON.parse(code);
  };
  const tables = (prepared: PreparedAutkInput) =>
    Object.fromEntries(prepared.sources.map((s) => [s.outputTableName, s.geojsonObject]));

  test("an input of one GeoDataFrame with no layer name is that layer, whatever the chip names", async () => {
    const grid = fc([point(1, 1), point(2, 2)]);
    mockFetchData.mockResolvedValue({ dataType: "geodataframe", data: grid });
    const input = { path: "art-grid", dataType: "geodataframe" };
    const spec = resolvedSpec('{"map": {"layerRefs": [{"dataRef": [!! input_0:anything !!]}]}}', [input]);
    const loaded = tables(await prepareAutkInput(input, spec));
    expect(Object.keys(loaded)).toContain(spec.map.layerRefs[0].dataRef);
    expect(loaded[spec.map.layerRefs[0].dataRef]).toEqual(grid);
  });

  test("on a node with several inputs, each chip reads the frame of the input it names", async () => {
    const parks = fc([point(1, 1)]);
    const roads = fc([point(2, 2), point(3, 3)]);
    mockFetchData.mockImplementation(async (path: string) => ({
      dataType: "geodataframe",
      data: path === "art-parks" ? parks : roads,
    }));
    const slots = [{ path: "art-parks", dataType: "geodataframe" }, { path: "art-roads", dataType: "geodataframe" }];
    const spec = resolvedSpec(
      '{"map": {"layerRefs": [{"dataRef": [!! input_1:roads !!]}, {"dataRef": [!! input_0:parks !!]}]}}',
      slots,
    );
    const loaded = tables(await prepareAutkInput({ dataType: "outputs", data: slots }, spec));
    const [first, second] = spec.map.layerRefs.map((ref: any) => ref.dataRef);
    expect(Object.keys(loaded)).toEqual(expect.arrayContaining([first, second]));
    expect(loaded[first]).toEqual(roads);
    expect(loaded[second]).toEqual(parks);
  });

  test("layers a Map Editor of two circles hands on by its numbers, beside two other inputs: each chip draws its own", async () => {
    // As the map of example 42: the edited lines and tiles, a photo on circle 1 and a table on circle 2.
    const [lines, tiles, findings, photo, areas] = [1, 2, 3, 4, 5].map((at) => fc([point(at, at)]));
    const layer = (layerName: string, data: any) => ({ dataType: "geodataframe", data, layerName });
    const stored: Record<string, any> = {
      "art-edited": { dataType: "outputs", data: [layer("input_0", lines), layer("input_1", tiles), layer("findings", findings)] },
      "art-photo": { dataType: "geodataframe", data: photo },
      "art-areas": { dataType: "geodataframe", data: areas },
    };
    mockFetchData.mockImplementation(async (path: string) => stored[path]);
    const slots = Object.keys(stored).map((path) => ({ path, dataType: stored[path].dataType }));
    const drawn = { "[!! input_0:input_0 !!]": lines, "[!! input_0:input_1 !!]": tiles, "[!! input_0:findings !!]": findings, "[!! input_1 !!]": photo, "[!! input_2 !!]": areas };
    const spec = resolvedSpec(JSON.stringify(MAP_ON(...Object.keys(drawn))), slots);
    const loaded = tables(await prepareAutkInput(nodeInputFromSlots(slots, [0, 1, 2]), spec));
    expect(spec.map.layerRefs.map(({ dataRef }: any) => loaded[dataRef])).toEqual(Object.values(drawn));
  });

  test("a layer named by another circle's number, asked of a circle that may stay empty, is drawn as the one that came", async () => {
    const [pieces, near] = [fc([point(1, 1)]), fc([point(2, 2)])];
    mockFetchData.mockResolvedValue({ dataType: "geodataframe", data: pieces });
    const slots = [{ path: "art-pieces", dataType: "geodataframe" }, { dataType: "geodataframe", data: near, layerName: "input_0" }];
    const text = JSON.stringify(MAP_ON("[!! input_0 !!]", "[!! input_1:input_0 !!]"));
    const { code, problems } = resolveReferences(text, { ...scopeOf(slots), mayStayEmpty: [1] }, "json");
    expect(problems).toEqual([]);

    const held = await readAutkCircles(nodeInputFromSlots(slots, [0, 1]));
    const { spec, unread } = withLayersFound(JSON.parse(code), (input, workspace) => layersOfInput(held.frames, input, workspace, 2));
    expect(unread).toEqual([]);
    const loaded = tables(autkSourcesFrom(held, spec));
    expect(spec.map.layerRefs.map(({ dataRef }: any) => loaded[dataRef])).toEqual([pieces, near]);
  });

  test("one frame whose value names its layer is read through that name, and another name is refused as in code", async () => {
    // What a Data Pool hands on after a selection: the layer it holds, inline.
    const roads = fc([point(1, 1)]);
    const input = { dataType: "geodataframe", data: roads, layerName: "table_osm_roads" };
    const spec = resolvedSpec('{"map": {"layerRefs": [{"dataRef": [!! input_0:table_osm_roads !!]}]}}', [input]);
    expect(tables(await prepareAutkInput(input, spec))[spec.map.layerRefs[0].dataRef]).toEqual(roads);

    const other = resolveReferences('{"map": {"layerRefs": [{"dataRef": [!! input_0:parks !!]}]}}', scopeOf([input]), "json");
    expect(other.problems.map((p) => p.message)).toEqual([
      "[!! input_0:parks !!]: input_0 has no layer parks. Its layers are table_osm_roads.",
    ]);
  });

  test("an input of several layers is still read by the layer's own name", async () => {
    const roads = fc([point(1, 1)]);
    mockFetchData.mockResolvedValue({
      dataType: "outputs",
      data: [
        { dataType: "geodataframe", data: roads, layerName: "table_osm_roads" },
        { dataType: "geodataframe", data: fc([point(5, 5)]), layerName: "table_osm_parks" },
      ],
    });
    const input = { path: "art-osm", dataType: "outputs" };
    const spec = resolvedSpec('{"map": {"layerRefs": [{"dataRef": [!! input_0:table_osm_roads !!]}]}}', [input]);
    expect(spec.map.layerRefs[0].dataRef).toBe("table_osm_roads");
    expect(tables(await prepareAutkInput(input, spec)).table_osm_roads).toEqual(roads);
  });
});
