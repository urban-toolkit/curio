/**
 * What a node's input references can name (#662): its wired circles, named
 * after the nodes that feed them, with what each holds.
 */
const mockFetchPreviewData = jest.fn();
jest.mock("../../services/api", () => ({
  fetchData: jest.fn(),
  fetchPreviewData: (...args: any[]) => mockFetchPreviewData(...args),
}));

import { tableFromArrays, tableFromIPC, tableToIPC } from "apache-arrow";

import { tableToEnvelope } from "../../services/arrowEnvelope";
import {
  editorInputs,
  inputScopeFor,
  inputValueKey,
  readInputColumns,
  type InputColumns,
  type InputPreviewState,
} from "../../utils/references/inputScope";
import type { InputScope } from "../../utils/references/codeReferences";

const edges = [
  { source: "roads", target: "t", sourceHandle: "out", targetHandle: "in" },
  { source: "parcels", target: "t", sourceHandle: "out", targetHandle: "in_1" },
  { source: "chart", target: "t", sourceHandle: "in/out", targetHandle: "in/out" },
  { source: "roads", target: "other", sourceHandle: "out", targetHandle: "in" },
];
const nodes = [
  { id: "roads", data: { label: "Roads" } },
  { id: "parcels", data: { label: "Parcels" } },
];
const labelOf = (data: any) => data.label ?? null;

describe("inputScopeFor", () => {
  test("one entry per wired circle, named after its node, with its data type", () => {
    const values: Record<number, unknown> = { 0: { path: "a", dataType: "geodataframe" }, 1: "" };
    const scope = inputScopeFor("t", edges, nodes, (slot) => values[slot], labelOf, () => undefined);
    expect(scope).toEqual([
      { slot: 0, label: "Roads", dataType: "geodataframe" },
      // Nothing has arrived on circle 1, so there are no columns to read.
      { slot: 1, label: "Parcels", columns: null },
    ]);
  });

  test("columns already read ride along", () => {
    const read = { columns: ["length"], dtypes: { length: "float64" } };
    const scope = inputScopeFor(
      "t", edges, nodes, () => ({ path: "a" }), labelOf, (value: any) => (value?.path === "a" ? read : undefined),
    );
    expect(scope[0].columns).toEqual(["length"]);
    expect(scope[0].dtypes).toEqual({ length: "float64" });
  });

  test("a node with no edge has no inputs", () => {
    expect(inputScopeFor("lonely", edges, nodes, () => undefined, labelOf, () => undefined)).toEqual([]);
  });

  test("a value that names the table it is read as brings that layer name, before anything is read", () => {
    const fc = { type: "FeatureCollection", features: [] };
    const values: Record<number, unknown> = {
      0: { dataType: "geodataframe", data: fc, layerName: "table_osm_roads" },
      1: { path: "b", dataType: "geodataframe" },
    };
    const scope = inputScopeFor("t", edges, nodes, (slot) => values[slot], labelOf, () => undefined);
    expect(scope.map((input) => input.layerName)).toEqual(["table_osm_roads", undefined]);
  });

  test("the layers an input carries ride along", () => {
    const read = { columns: [], dtypes: {}, layers: [{ name: "roads", columns: ["highway"], dtypes: {} }] };
    const scope = inputScopeFor("t", edges, nodes, () => ({ path: "a" }), labelOf, () => read);
    expect(scope[0].layers).toEqual([{ name: "roads", columns: ["highway"], dtypes: {} }]);
  });

  test("each input carries the id of the edge that feeds it, which a renumber of the circles keeps", () => {
    const withIds = edges.map((edge, i) => ({ ...edge, id: `edge-${i}` }));
    expect(inputScopeFor("t", withIds, nodes, () => undefined, labelOf, () => undefined)).toMatchObject([
      { slot: 0, edge: "edge-0", label: "Roads" },
      { slot: 1, edge: "edge-1", label: "Parcels" },
    ]);
  });

  test("a tuple's count of values rides along", () => {
    const read = { columns: [], dtypes: {}, layers: [], tuple: 2 } as InputColumns;
    const scope = inputScopeFor("t", edges, nodes, () => ({ path: "a", dataType: "outputs" }), labelOf, () => read);
    expect(scope[0]).toMatchObject({ slot: 0, label: "Roads", dataType: "outputs", tuple: 2 });
  });

  test("the index levels read ride along", () => {
    const read = { columns: ["borough", "n"], dtypes: {}, indexColumns: ["borough"] };
    const scope = inputScopeFor("t", edges, nodes, () => ({ path: "a" }), labelOf, () => read);
    expect(scope[0]).toMatchObject({ slot: 0, columns: ["borough", "n"], indexColumns: ["borough"] });
  });

  test("which index levels reset_index makes columns of ride along", () => {
    const read = { columns: ["borough", "n"], dtypes: {}, indexColumns: ["borough"], resettableIndexColumns: ["borough"] };
    const scope = inputScopeFor("t", edges, nodes, () => ({ path: "a" }), labelOf, () => read);
    expect(scope[0]).toMatchObject({ indexColumns: ["borough"], resettableIndexColumns: ["borough"] });
  });
});

describe("readInputColumns (#662)", () => {
  const fc = (properties: Record<string, unknown>) => ({
    type: "FeatureCollection",
    features: [{ type: "Feature", geometry: { type: "Point", coordinates: [0, 0] }, properties }],
  });

  beforeEach(() => mockFetchPreviewData.mockReset());

  test("a table's columns come from its preview's schema, with their dtypes", async () => {
    mockFetchPreviewData.mockResolvedValue({
      dataType: "dataframe", data: { zip: ["a"], pop: [1] }, schema: { zip: "str", pop: "int64" },
    });
    expect(await readInputColumns({ path: "art", dataType: "dataframe" }))
      .toEqual({ columns: ["zip", "pop"], dtypes: { zip: "str", pop: "int64" } });
    expect(mockFetchPreviewData).toHaveBeenCalledWith("art");
  });

  test("an input carrying several named layers lists each with its own columns", async () => {
    mockFetchPreviewData.mockResolvedValue({
      dataType: "list",
      data: [
        { dataType: "dict", data: { name: "table_osm_roads", type: "roads", geojson: fc({ highway: "primary" }) } },
        { dataType: "dict", data: { name: "table_osm_buildings", type: "buildings", geojson: fc({ height: 9 }) } },
      ],
    });
    expect(await readInputColumns({ path: "art", dataType: "list" })).toEqual({
      columns: [],
      dtypes: {},
      layers: [
        { name: "table_osm_roads", columns: ["highway"], dtypes: {} },
        { name: "table_osm_buildings", columns: ["height"], dtypes: {} },
      ],
    });
  });

  test("a tuple of tables, as a node's `return means, peaks` gives, says how many values it holds", async () => {
    mockFetchPreviewData.mockResolvedValue({
      dataType: "outputs",
      data: [
        { dataType: "dataframe", data: { sensor: ["a"], pm25_mean: [9.5] }, schema: { sensor: "str", pm25_mean: "float64" } },
        { dataType: "dataframe", data: { sensor: ["a"], pm25_peak: [14] }, schema: { sensor: "str", pm25_peak: "int64" } },
      ],
    });
    // Its tables have no names, so they are no layers: the input holds 2 values.
    expect(await readInputColumns({ path: "art", dataType: "outputs" })).toMatchObject({ columns: [], tuple: 2 });
  });

  test("a tuple holding a table and a number, as `return means, 3` gives, holds 2 values too", async () => {
    mockFetchPreviewData.mockResolvedValue({
      dataType: "outputs",
      data: [
        { dataType: "dataframe", data: { sensor: ["a"], pm25_mean: [9.5] }, schema: { sensor: "str", pm25_mean: "float64" } },
        { dataType: "int", data: 3 },
      ],
    });
    // Not the table's columns: the input is the tuple, not its first value.
    expect(await readInputColumns({ path: "art", dataType: "outputs" })).toMatchObject({ columns: [], tuple: 2 });
  });

  test("a DataFrame's index levels are named among its columns, as its envelope names them", async () => {
    // trips.groupby(['borough', 'mode'])[['n']].sum(), as /get-preview sends it.
    mockFetchPreviewData.mockResolvedValue({
      dataType: "dataframe",
      data: { borough: ["Bronx"], mode: ["bike"], n: [1] },
      schema: { borough: "str", mode: "str", n: "int64" },
      columns: ["borough", "mode", "n"],
      indexColumns: ["borough", "mode"],
    });
    expect(await readInputColumns({ path: "art", dataType: "dataframe" })).toEqual({
      columns: ["borough", "mode", "n"],
      dtypes: { borough: "str", mode: "str", n: "int64" },
      indexColumns: ["borough", "mode"],
    });
  });

  test("row numbers, and a GeoDataFrame, name no index level", async () => {
    mockFetchPreviewData.mockResolvedValue({
      dataType: "dataframe", data: { zip: ["a"] }, schema: { zip: "str" }, columns: ["zip"], indexColumns: [],
    });
    expect(await readInputColumns({ path: "rows", dataType: "dataframe" })).toEqual({ columns: ["zip"], dtypes: { zip: "str" } });
    mockFetchPreviewData.mockResolvedValue({
      dataType: "geodataframe", data: fc({ zip: "a" }), schema: { zip: "str" }, indexColumns: ["zip"],
    });
    expect(await readInputColumns({ path: "geo", dataType: "geodataframe" })).toEqual({ columns: ["zip"], dtypes: { zip: "str" } });
  });

  test("which index levels reset_index makes columns of, as the envelope names them", async () => {
    mockFetchPreviewData.mockResolvedValue({
      dataType: "dataframe",
      data: { borough: ["Bronx"], mode: ["bike"], n: [1] },
      schema: { borough: "str", mode: "str", n: "int64" },
      columns: ["borough", "mode", "n"],
      indexColumns: ["borough", "mode"],
      resettableIndexColumns: ["borough", "mode"],
    });
    expect(await readInputColumns({ path: "art", dataType: "dataframe" })).toEqual({
      columns: ["borough", "mode", "n"],
      dtypes: { borough: "str", mode: "str", n: "int64" },
      indexColumns: ["borough", "mode"],
      resettableIndexColumns: ["borough", "mode"],
    });
  });

  test("the index levels keep the envelope's order, a level no chip can name among them", async () => {
    // trips.set_index([' m', 'borough']) beside a column borough: the first
    // level's name cannot ride a chip, so it is no column of the list, and
    // the second shows as level_1. A level's place in the index is its place
    // in this list.
    mockFetchPreviewData.mockResolvedValue({
      dataType: "dataframe",
      data: { " m": ["bike"], level_1: ["Bronx"], borough: ["x"], n: [1] },
      schema: { " m": "str", level_1: "str", borough: "str", n: "int64" },
      columns: [" m", "level_1", "borough", "n"],
      indexColumns: [" m", "level_1"],
      resettableIndexColumns: [],
    });
    expect(await readInputColumns({ path: "art", dataType: "dataframe" })).toEqual({
      columns: ["level_1", "borough", "n"],
      dtypes: { level_1: "str", borough: "str", n: "int64" },
      indexColumns: [" m", "level_1"],
    });
  });

  test("each layer of a dict of tables names its own index levels", async () => {
    // A Python node's `return {"trips": by_borough, "stops": stops}`.
    mockFetchPreviewData.mockResolvedValue({
      dataType: "dict",
      data: {
        trips: {
          dataType: "dataframe",
          data: { borough: ["Bronx"], n: [4] },
          schema: { borough: "str", n: "int64" },
          columns: ["borough", "n"],
          indexColumns: ["borough"],
          resettableIndexColumns: ["borough"],
        },
        stops: {
          dataType: "dataframe",
          data: { stop: ["a"] },
          schema: { stop: "str" },
          columns: ["stop"],
          indexColumns: [],
          resettableIndexColumns: [],
        },
      },
    });
    expect(await readInputColumns({ path: "art", dataType: "dict" })).toEqual({
      columns: [],
      dtypes: {},
      layers: [
        {
          name: "trips",
          columns: ["borough", "n"],
          dtypes: { borough: "str", n: "int64" },
          indexColumns: ["borough"],
          resettableIndexColumns: ["borough"],
        },
        { name: "stops", columns: ["stop"], dtypes: { stop: "str" } },
      ],
    });
  });

  test("a Data Pool's rows, read over Arrow, name the index levels the sandbox's headers name", async () => {
    // The pool reads its rows over Arrow and hands them on inline, its
    // artifact named beside them: a chip reads them as they are.
    const table = tableFromIPC(tableToIPC(tableFromArrays({ borough: ["Bronx", "Kings"], n: Int32Array.from([4, 4]) })));
    const envelope = tableToEnvelope(table, {
      "X-Curio-Kind": "dataframe",
      "X-Curio-Filename": "1790201370084_b973a38f",
      "X-Curio-Schema": '{"borough": "str", "n": "int64"}',
      "X-Curio-Index-Columns": '["borough"]',
      "X-Curio-Resettable-Index-Columns": '["borough"]',
    });

    expect(await readInputColumns({ ...envelope, filename: "1790201370084_b973a38f" })).toEqual({
      columns: ["borough", "n"],
      dtypes: { borough: "str", n: "int64" },
      indexColumns: ["borough"],
      resettableIndexColumns: ["borough"],
    });
    expect(mockFetchPreviewData).not.toHaveBeenCalled();
  });

  test("a tuple of numbers, as `return 3, 4` gives, holds 2 values", async () => {
    mockFetchPreviewData.mockResolvedValue({
      dataType: "outputs",
      data: [{ dataType: "int", data: 3 }, { dataType: "int", data: 4 }],
    });
    expect(await readInputColumns({ path: "art", dataType: "outputs" })).toMatchObject({ columns: [], tuple: 2 });
  });
});

describe("editorInputs", () => {
  // trips.groupby('borough')[['n']].sum() on input_0, and a dict of tables
  // on input_1, its trips a groupby too, as useInputScope reads them.
  const levels = { indexColumns: ["borough"], resettableIndexColumns: ["borough"] };
  const table = (columns: string[]) => ({
    frameType: "dataframe" as const,
    columns,
    dtypes: {},
    rows: [],
    totalRows: 1,
    readRows: 1,
    summaries: {},
  });
  const inputs: InputScope[] = [
    { slot: 0, label: "Trips", columns: ["borough", "n"], dtypes: {}, ...levels },
    {
      slot: 1,
      label: "Tables",
      columns: [],
      dtypes: {},
      layers: [
        { name: "trips", columns: ["borough", "n"], dtypes: {}, ...levels },
        { name: "stops", columns: ["stop"], dtypes: {} },
      ],
    },
  ];
  const source = { title: "Trips", status: "done" as const };
  const previews: Record<number, InputPreviewState> = {
    0: { source, preview: { kind: "frame", table: { ...table(["borough", "n"]), ...levels } } },
    1: {
      source,
      preview: {
        kind: "layers",
        layers: [
          { name: "trips", table: { ...table(["borough", "n"]), ...levels } },
          { name: "stops", table: table(["stop"]) },
        ],
      },
    },
  };

  test("a Python editor shows an input's index levels as they were read", () => {
    const shown = editorInputs("python", inputs, previews);
    expect(shown.inputs).toBe(inputs);
    expect(shown.previews).toBe(previews);
  });

  test.each(["javascript", "json"] as const)(
    "a %s editor shows none: a JavaScript node gets them as fields, and a spec reads them as fields",
    (language) => {
      const shown = editorInputs(language, inputs, previews);
      expect(JSON.stringify(shown)).not.toMatch(/ndexColumns/);
      // The rest of what was read is as it was.
      expect(shown.inputs).toEqual([
        { slot: 0, label: "Trips", columns: ["borough", "n"], dtypes: {} },
        {
          slot: 1,
          label: "Tables",
          columns: [],
          dtypes: {},
          layers: [
            { name: "trips", columns: ["borough", "n"], dtypes: {} },
            { name: "stops", columns: ["stop"], dtypes: {} },
          ],
        },
      ]);
      expect(shown.previews[0]).toEqual({ source, preview: { kind: "frame", table: table(["borough", "n"]) } });
      expect(shown.previews[1].preview).toEqual({
        kind: "layers",
        layers: [
          { name: "trips", table: table(["borough", "n"]) },
          { name: "stops", table: table(["stop"]) },
        ],
      });
      // What was read is left as it was, for the next editor that shows it.
      expect(inputs[0].indexColumns).toEqual(["borough"]);
    },
  );
});

describe("inputValueKey", () => {
  test("an artifact is known by its path, an inline value by nothing", () => {
    expect(inputValueKey({ path: "abc", dataType: "dataframe" })).toBe("path:abc");
    expect(inputValueKey({ filename: "f.parquet" })).toBe("filename:f.parquet");
    expect(inputValueKey({ data: { a: [1] }, dataType: "dataframe" })).toBeNull();
    expect(inputValueKey("")).toBeNull();
  });
});
