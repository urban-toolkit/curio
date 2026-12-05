/**
 * What a node's input references can name (#662): its wired circles, named
 * after the nodes that feed them, with what each holds.
 */
const mockFetchPreviewData = jest.fn();
jest.mock("../../services/api", () => ({
  fetchData: jest.fn(),
  fetchPreviewData: (...args: any[]) => mockFetchPreviewData(...args),
}));

import { inputScopeFor, inputValueKey, readInputColumns, type InputColumns } from "../../utils/references/inputScope";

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

  test("a tuple of numbers, as `return 3, 4` gives, holds 2 values", async () => {
    mockFetchPreviewData.mockResolvedValue({
      dataType: "outputs",
      data: [{ dataType: "int", data: 3 }, { dataType: "int", data: 4 }],
    });
    expect(await readInputColumns({ path: "art", dataType: "outputs" })).toMatchObject({ columns: [], tuple: 2 });
  });
});

describe("inputValueKey", () => {
  test("an artifact is known by its path, an inline value by nothing", () => {
    expect(inputValueKey({ path: "abc", dataType: "dataframe" })).toBe("path:abc");
    expect(inputValueKey({ filename: "f.parquet" })).toBe("filename:f.parquet");
    expect(inputValueKey({ data: { a: [1] }, dataType: "dataframe" })).toBeNull();
    expect(inputValueKey("")).toBeNull();
  });
});
