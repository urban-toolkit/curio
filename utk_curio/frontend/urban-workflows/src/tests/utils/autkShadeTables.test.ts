/**
 * The tables of a `shade` pass (utils/autkInput):
 *
 * - it reads what it measures (`receivers`), its buildings (`layers`) and the
 *   steps of the sun, which can be in a workspace of their own (`sun`);
 * - a table read as a sun and in no other way needs no shapes: it goes to
 *   autk-db without them, its rows in the order of time, and a plain table of
 *   the node's input will do;
 * - it writes its receivers' rows, or a table of its own: a raster for cells, a
 *   row for each building for walls and roofs and for who casts the shade, and
 *   one for each value of a column of the sun's;
 * - it is never left out without a word;
 * - in a compute step, an input's name stands for the one named layer the input
 *   brings, in the passes and in the sources that run after them.
 */
jest.mock("../../services/api", () => ({ fetchData: jest.fn(), fetchPreviewData: jest.fn() }));

import {
  autkSourcesFrom, documentTableRefs, drawnLayersUnread, heightUses, namedByItsLayers, passesAtHand, passSource, sunsAlone, tablesToLoad, withInputNames,
  writtenTables,
} from "../../utils/autkInput";
import type { GrammarFrame } from "../../utils/grammarInput";

const CITY = { id: "city", dataRef: "city", type: "buildings", objectIdProperty: "building_id" };
/** A shade pass over the yards, with what *more* says. */
const shade = (more: object = {}): any => ({
  type: "shade", outputTableName: "shade", layers: [CITY], sun: { dataRef: "sun" },
  receivers: { dataRef: "yards", strategy: { type: "inside", spacing: 4 } }, ...more,
});
const on = (dataRef: string, strategy: object, more: object = {}) => ({ receivers: { dataRef, strategy, ...more } });

describe("the tables a shade pass reads", () => {
  test("are what it measures, its buildings and its sun, which is in the pass's workspace or in one of its own", () => {
    expect(documentTableRefs({ compute: [shade()] }).sort()).toEqual(["city", "sun", "yards"]);
    expect(documentTableRefs({ compute: [shade({ workspace: "east" })] }).sort()).toEqual(["east/city", "east/sun", "east/yards"]);
    // `autk` is the default workspace, by its name.
    expect(documentTableRefs({ compute: [shade({ workspace: "east", sun: { dataRef: "sun", workspace: "autk" } })] }).sort()).toEqual(["east/city", "east/yards", "sun"]);
    expect(documentTableRefs({ compute: [shade()] }, { suns: false }).sort()).toEqual(["city", "yards"]);
    expect(passSource(shade())).toBe("yards");
  });

  test("hold their buildings at the default height, and so does one whose walls and roofs it measures", () => {
    expect([...heightUses({ compute: [shade()] }).asBuildings]).toEqual(["city"]);
    const walls = shade(on("block", { type: "surfaces" }, { objectIdProperty: "building_id" }));
    expect([...heightUses({ compute: [walls] }).asBuildings].sort()).toEqual(["block", "city"]);
  });
});

describe("the sun of a shade pass", () => {
  test("is a table nothing else reads, but to drop it", () => {
    const drop = { type: "drop", dataRef: "sun", after: "compute" };
    expect(sunsAlone({ compute: [shade()], data: [drop] })).toEqual(new Set(["sun"]));
    expect(sunsAlone({ compute: [shade()], map: { layerRefs: [{ dataRef: "sun" }] } })).toEqual(new Set());
    expect(sunsAlone({ compute: [shade()], plot: { dataRef: "sun", mark: "line" } })).toEqual(new Set());
    expect(sunsAlone({ compute: [shade(), { dataRef: "sun", wgslFunction: "return 1.0;", outputColumnName: "one" }] })).toEqual(new Set());
    expect(sunsAlone({ compute: [shade()], data: [{ type: "join", dataRef: "yards", joinDataRef: "sun" }] })).toEqual(new Set());
    expect(sunsAlone({ map: { layerRefs: [{ dataRef: "sun" }] } })).toEqual(new Set());
  });

  test("goes to autk-db with no shapes, its rows in the order of time, and the table it came in is left as it was", () => {
    const at = (hour: number) => ({ type: "Feature", geometry: hour === 12 ? null : { type: "Point", coordinates: [hour, 0] }, properties: { hour } });
    const table = (outputTableName: string) => ({ type: "geojson", outputTableName, geojsonObject: { type: "FeatureCollection", features: [at(12), at(11), at(13)] } });
    const [sun, yards] = [table("sun"), table("yards")];
    const loaded = tablesToLoad([sun, yards], { compute: [shade()] });
    expect(loaded.map((source: any) => [source.outputTableName, source.geojsonObject.features.map((row: any) => [row.properties.hour, row.geometry === null])])).toEqual([
      ["sun", [[12, true], [11, true], [13, true]]], ["yards", [[12, true], [11, false], [13, false]]],
    ]);
    expect(sun.geojsonObject.features[1].geometry).not.toBeNull();
    // One a map draws too keeps its shapes.
    const [drawn] = tablesToLoad([sun, yards], { compute: [shade()], map: { layerRefs: [{ dataRef: "sun" }] } });
    expect(drawn).toBe(sun);
  });
});

describe("the table a shade pass writes", () => {
  const written = (more: object = {}) => writtenTables({ compute: [shade(more)] });
  const own = { name: "shade", shaded: true };

  test("holds the rows it measured, by the pass's own type when it names one", () => {
    expect(written()).toEqual([{ ...own, from: "yards", holdsRows: true }]);
    expect(written({ ...on("street", { type: "along", spacing: 5 }), layerType: "roads", workspace: "east" }))
      .toEqual([{ ...own, from: "street", holdsRows: true, layerType: "roads", workspace: "east" }]);
    expect(written({ ...on("eyes", { type: "points", normal: "way" }), measures: ["shade_minutes"] })).toEqual([{ ...own, from: "eyes", holdsRows: true }]);
  });

  test("holds none of them for a raster, a row for each building, or one for each value of a column", () => {
    expect(written(on("yards", { type: "cells", spacing: 4 }))).toEqual([{ ...own, from: "yards", holdsRows: false, layerType: "raster" }]);
    expect(written(on("block", { type: "surfaces" }, { objectIdProperty: "building_id" })))
      .toEqual([{ ...own, from: "block", holdsRows: false, layerType: "buildings" }]);
    expect(written({ by: "month" })).toEqual([{ ...own, from: "yards", holdsRows: false }]);
    // Who casts it is a building of its layers.
    expect(written({ aggregation: { type: "casters" } })).toEqual([{ ...own, from: "city", holdsRows: false, layerType: "buildings" }]);
  });

  test("is none without a name of its own, which autk-grammar refuses", () => {
    expect(written({ outputTableName: undefined })).toEqual([]);
  });
});

describe("a shade pass over the tables at hand", () => {
  const ALL = ["city", "annex", "yards", "sun", "shade"];
  /** The pass as it runs when the tables of *empty* arrived with no rows. */
  const runs = (pass: any, empty: string[], more: object = {}) => {
    const leftOut: string[] = [];
    const [kept] = passesAtHand([pass], new Set(ALL), new Set(ALL.slice(0, 4).filter((name) => !empty.includes(name))), { leftOut, ...more });
    expect(leftOut).toEqual([]);
    return kept;
  };

  test("is as the document writes it when its tables have rows, or are none the node knows", () => {
    for (const pass of [shade(), shade(on("elsewhere", { type: "inside", spacing: 4 })), shade({ sun: { dataRef: "elsewhere" } })]) expect(runs(pass, [])).toBe(pass);
  });

  test("runs without a layer of no rows, where nothing casts shade, and fails, in words, without any", () => {
    const annex = { ...CITY, id: "annex", dataRef: "annex" };
    expect(runs(shade({ layers: [CITY, annex] }), ["annex"]).layers).toEqual([CITY]);
    expect(() => runs(shade({ layers: [CITY, annex] }), ["city", "annex"])).toThrow("shade: none of its layers has a building to cast shade.");
  });

  test("fails, in words, with nothing to measure, with no sun, and over a table that cannot be read", () => {
    expect(() => runs(shade(), ["yards"])).toThrow("shade: yards has no rows.");
    expect(() => runs(shade(), ["sun"])).toThrow("shade: sun has no rows.");
    const unusable = { unusable: new Set(["sun"]), problem: "sun is a list, which is no table." };
    expect(() => runs(shade(), ["sun"], unusable)).toThrow("shade: sun cannot be read. sun is a list, which is no table.");
  });
});

describe("an input's name in a compute step", () => {
  const rows = (...values: number[]) => ({
    type: "FeatureCollection", features: values.map((value) => ({ type: "Feature", geometry: { type: "Point", coordinates: [value, 0] }, properties: { value } })),
  });
  const frame = (circle: number, name: string | null, more: Partial<GrammarFrame> = {}): GrammarFrame => ({
    name, dataType: "geodataframe", payload: rows(circle), schema: null, geometryName: "geometry", crsName: null, fromBundle: true, index: circle, circle, ...more,
  });
  const step = (spec: object, ...frames: GrammarFrame[]) => autkSourcesFrom({ frames }, spec, { alias: false });
  const measure = shade({ layers: [{ ...CITY, dataRef: "input_0" }], sun: { dataRef: "input_1" }, receivers: { dataRef: "input_2", strategy: { type: "inside", spacing: 4 } } });
  const drops = [0, 1, 2].map((circle) => ({ type: "drop", dataRef: `input_${circle}`, after: "compute" }));

  test("stands for the one named layer the input brings, with no second copy of it", () => {
    const spec = { compute: [measure], data: drops };
    const prepared = step(spec, frame(0, "table_osm_buildings"), frame(1, null), frame(2, "area"));
    expect(prepared.sources.map((source) => source.outputTableName)).toEqual(["table_osm_buildings", "input_1", "area"]);
    expect([...prepared.names!]).toEqual([["input_0", "table_osm_buildings"], ["input_2", "area"]]);
    const read = withInputNames(spec, prepared.names);
    expect(read.compute[0]).toEqual({
      ...measure, layers: [{ ...CITY, dataRef: "table_osm_buildings" }], receivers: { dataRef: "area", strategy: { type: "inside", spacing: 4 } },
    });
    expect(read.data.map(({ dataRef }: any) => dataRef)).toEqual(["table_osm_buildings", "input_1", "area"]);
    expect(spec.compute[0].layers[0].dataRef).toBe("input_0");
  });

  test("is a table where an earlier input's layer has the name of this one, and only where a pass reads it", () => {
    const frames = [frame(0, "layer"), frame(1, "steps"), frame(2, "layer")];
    const prepared = step({ compute: [measure] }, ...frames);
    expect(prepared.sources.map((source) => [source.outputTableName, source.geojsonObject.features[0].properties!.value])).toEqual([["layer", 0], ["steps", 1], ["input_2", 2]]);
    expect([...prepared.names!]).toEqual([["input_0", "layer"], ["input_1", "steps"]]);
    expect(step({ compute: [shade()] }, ...frames).sources.map((source) => source.outputTableName)).toEqual(["layer", "steps"]);
  });

  test("names none of the layers of an input of several, and none for a document's own table of that name", () => {
    const several = [frame(0, "roads"), frame(0, "parks", { index: 1 })];
    expect(step({ compute: [measure] }, ...several).names).toBeUndefined();
    const own = { data: [{ type: "csv", csvFileUrl: "a.csv", outputTableName: "input_0" }], compute: [measure] };
    expect(step(own, frame(0, "roads")).names).toBeUndefined();
    // A node that draws reads the layer by both names, each a table: its views need them (`alias`).
    expect(autkSourcesFrom({ frames: [frame(0, "roads")] }, { map: { layerRefs: [{ dataRef: "input_0" }] } }).names).toBeUndefined();
  });

  test("in a drop, stands for every layer of an input of several, but for one an earlier input's stands in for", () => {
    const spec = { compute: [measure], data: drops };
    /** What the three drops drop, over *frames*. */
    const dropped = (...frames: GrammarFrame[]) => {
      const { names, brings } = step(spec, ...frames);
      const read = withInputNames(spec, names, brings);
      expect(read.data.every(({ type, after }: any) => type === "drop" && after === "compute")).toBe(true);
      return read.data.map(({ dataRef }: any) => dataRef);
    };
    const city = (circle: number) => ["buildings", "parks"].map((name, index) => frame(circle, name, { index }));
    expect(dropped(...city(0), frame(1, null), frame(2, "area"))).toEqual(["buildings", "parks", "input_1", "area"]);
    // One node on two circles: its layers are the first's, and the second drop has none left.
    expect(dropped(...city(0), frame(1, null), ...city(2))).toEqual(["buildings", "parks", "input_1"]);
    // A Map Editor's own layer is read by the input's name, and a drop takes the layers drawn beside it too.
    const drawn = frame(2, "area", { mapEditor: { made: true } });
    expect(dropped(frame(0, null), frame(1, null), frame(2, null), drawn)).toEqual(["input_0", "input_1", "input_2", "area"]);
    expect(dropped(frame(0, null), frame(1, null), frame(2, "zones"), drawn)).toEqual(["input_0", "input_1", "zones", "area"]);
    // One of a tuple's tables has that name, and is dropped alone.
    const tuple = [frame(0, null), frame(0, null, { index: 1 }), frame(0, null, { index: 2 })];
    expect(dropped(...tuple)).toEqual(["input_0", "input_1", "input_2"]);
    expect(step(spec, ...tuple).brings).toBeUndefined();
    // By its workspace, and not where a pass writes a table of that name.
    const east = city(0).map((layer) => ({ ...layer, workspace: "east" }));
    const { brings } = step(spec, ...east);
    expect([...brings!]).toEqual([["east/input_0", ["buildings", "parks"]]]);
    const inEast = (more: object) => withInputNames({ compute: [{ ...measure, ...more }], data: [drops[0], { ...drops[0], workspace: "east" }] }, undefined, brings).data;
    expect(inEast({})).toEqual([drops[0], ...["buildings", "parks"].map((dataRef) => ({ ...drops[0], dataRef, workspace: "east" }))]);
    expect(inEast({ outputTableName: "input_0", workspace: "east" })).toEqual([drops[0], { ...drops[0], workspace: "east" }]);
  });

  test("is read in every place a pass or a source names a table, in its workspace, until one of them makes a table of that name", () => {
    const names = new Map([["input_0", "roads"], ["east/input_1", "city"]]);
    const feature = (layer: string) => ({ fromFeature: { layer, path: "x" } });
    expect(namedByItsLayers({ dataRef: "input_0", uniforms: { a: feature("input_0"), b: 2 }, uniformMatrices: { m: feature("input_1") } }, names))
      .toEqual({ dataRef: "roads", uniforms: { a: feature("roads"), b: 2 }, uniformMatrices: { m: feature("input_1") } });
    const impact = { type: "impact", workspace: "east", layers: [{ dataRef: null, afterRef: "input_1" }], viewpoints: { dataRef: "input_0" } };
    expect(namedByItsLayers(impact, names)).toEqual({ ...impact, layers: [{ dataRef: null, afterRef: "city" }] });
    expect(namedByItsLayers({ type: "join", dataRef: "input_0", joinDataRef: "input_1", workspace: "east" }, names)).toMatchObject({ dataRef: "input_0", joinDataRef: "city" });
    // A sun is in the workspace it names.
    expect(namedByItsLayers(shade({ sun: { dataRef: "input_1", workspace: "east" } }), names).sun).toEqual({ dataRef: "city", workspace: "east" });

    const once = { dataRef: "input_0", wgslFunction: "return 1.0;", outputColumnName: "one", outputTableName: "input_0" };
    const again = { ...once, outputTableName: "twice" };
    const drop = { type: "drop", dataRef: "input_0", after: "compute" };
    const read = withInputNames({ compute: [once, again], data: [{ type: "csv", outputTableName: "x" }, drop] }, names);
    expect(read.compute.map(({ dataRef }: any) => dataRef)).toEqual(["roads", "input_0"]);
    expect(read.data).toEqual([{ type: "csv", outputTableName: "x" }, drop]);
    expect(withInputNames({ compute: [again] }, undefined).compute[0]).toBe(again);
  });

  test("is said to stand for the table that came, where layers drawn in a Map Editor came beside it and the document names none of them", () => {
    const drawn = (circle: number, name: string) => frame(circle, name, { mapEditor: { made: true } });
    const tables = [frame(0, "city"), drawn(0, "tower"), frame(1, null), frame(2, "zones")];
    const both = [...tables, drawn(2, "area"), drawn(2, "path")];
    expect(drawnLayersUnread({ compute: [measure], data: drops }, both)).toEqual([
      "On input_2 it took zones, and not area or path, drawn in a Map Editor. "
      + "To take that, put its tag in place of [!! input_2 !!]: [!! input_2:area !!] or [!! input_2:path !!].",
    ]);
    // Not of a circle whose drawn layer is no place to measure, once the document names one, or of a pass that measures no shade.
    expect(drawnLayersUnread({ compute: [measure] }, tables)).toEqual([]);
    expect(drawnLayersUnread({ compute: [{ ...measure, receivers: { ...measure.receivers, dataRef: "path" } }] }, both)).toEqual([]);
    expect(drawnLayersUnread({ compute: [{ type: "clusters", dataRef: "input_2", outputColumnName: "block" }] }, both)).toEqual([]);
  });

  test("reads a plain table as a sun, and refuses it as anything else", () => {
    const suns = { dataType: "dataframe" as const, payload: { azimuth: [180, 190], hour: [11, 12] } };
    const prepared = step({ compute: [measure], data: drops }, frame(0, null), frame(1, null, suns), frame(2, null));
    expect(prepared.unusable).toEqual([]);
    expect(prepared.sources[1]).toMatchObject({ outputTableName: "input_1", geojsonObject: { features: [
      { type: "Feature", geometry: null, properties: { azimuth: 180, hour: 11 } }, { type: "Feature", geometry: null, properties: { azimuth: 190, hour: 12 } },
    ] } });
    const inYards = step({ compute: [measure] }, frame(0, null), frame(1, null), frame(2, null, suns));
    expect(inYards.unusable).toEqual(["input_2"]);
    // A geodataframe none of whose rows has a place is a sun too, in the order it came.
    const placeless = { payload: { type: "FeatureCollection", features: [{ type: "Feature", geometry: null, properties: { hour: 11 } }] } };
    expect(step({ compute: [measure] }, frame(0, null), frame(1, "steps", placeless), frame(2, null)).unusable).toEqual([]);
  });
});
