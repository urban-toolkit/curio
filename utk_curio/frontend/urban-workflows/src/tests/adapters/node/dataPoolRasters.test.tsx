/**
 * A raster through a Data Pool reaches the node after it as it does without
 * the pool, and the pool shows it as a raster.
 *
 * One table of what a node upstream of a pool makes (`hook/dataPoolHandOn.cases.json`,
 * whose other half `test_execution/test_data_pool_hand_on.py` runs in the
 * backend and the sandbox), each fed to the next node directly and through the
 * pool, read by each node's own code:
 * - an Autark node loads the same rasters either way: their names, grids,
 *   bands, cells and GeoTIFF bytes, asked of the sandbox by the same artifact
 *   and part (`prepareAutkInput`, then `resolveRasterInputs`);
 * - a Python or JavaScript node sends the backend the input the case names
 *   (`executionInputRef`), which the backend's half reads as the same rasters.
 * Through two pools in a row, and after a selection reaches the pool, the same.
 *
 * Of a pool of several inputs, a chart gets a tab for each table and raster,
 * as ever, and a Python or JavaScript node the list of the inputs, whichever of
 * its circles the pool feeds.
 */
import React from "react";
import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import type { NodeBehaviorData, UseNodeStateReturn } from "../../../registry/types";
import { VisInteractionType } from "../../../constants";

let mockEdges: any[] = [];
jest.mock("reactflow", () => ({ useEdges: () => mockEdges }));
jest.mock("../../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ nodeExecStatus: {}, workflowNameRef: { current: "wf" }, updateDataNode: jest.fn(), edges: mockEdges }),
}));
jest.mock("../../../providers/ProvenanceProvider", () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
const mockFetchData = jest.fn();
const mockFetchPreviewData = jest.fn();
const mockFetchRaster = jest.fn();
jest.mock("../../../services/api", () => ({
  fetchData: (...a: any[]) => mockFetchData(...a),
  fetchPreviewData: (...a: any[]) => mockFetchPreviewData(...a),
  fetchRaster: (...a: any[]) => mockFetchRaster(...a),
}));
const mockReport = jest.fn();
jest.mock("../../../services/nodeRuntimeReport", () => ({
  reportNodeRuntime: (...a: any[]) => mockReport(...a),
}));

import { useDataPoolBehavior } from "../../../adapters/node/dataPoolBehavior";
import { resolveRasterInputs } from "../../../adapters/node/autkRasters";
import { prepareAutkInput, readAutkInput } from "../../../utils/autkInput";
import { executionInputRef, normalizeFlowInput } from "../../../utils/flowOutputRef";
import { mapTiledOutputs } from "../../../utils/mapTiledInputs";
import table from "../../../hook/dataPoolHandOn.cases.json";
import wire from "../../../utils/raster/rasterWire.cases.json";

const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
const base64Of = (buffer: ArrayBuffer) => Buffer.from(new Uint8Array(buffer)).toString("base64");

// ---------------------------------------------------------------------------
// What each artifact of the table holds, as the sandbox answers for it.
// ---------------------------------------------------------------------------

const square = (x: number, y: number) => ({
  type: "Polygon",
  coordinates: [[[x, y], [x + 0.001, y], [x + 0.001, y + 0.001], [x, y + 0.001], [x, y]]],
});
const PARKS = {
  type: "FeatureCollection",
  features: [
    { type: "Feature", geometry: square(-87.62, 41.88), properties: { name: "Grant Park" } },
    { type: "Feature", geometry: square(-87.61, 41.87), properties: { name: "Maggie Daley Park" } },
  ],
};
const STATIONS = {
  type: "FeatureCollection",
  features: [{ type: "Feature", geometry: { type: "Point", coordinates: [-87.62, 41.88] }, properties: { name: "Loop" } }],
};
/** A heatmap an Autark node made, in the envelope it hands a raster on in. */
const HEAT = { ...wire.cases[0].envelope, layerName: "heat" };
/** The raster of `art-tuple` as an Autark node hands it on: by the artifact and the place it has there. */
const DEPTH = {
  dataType: "raster", data: ".curio/data/artifacts/depth.tif", artifact: "art-tuple", part: 1, layerName: "input_1",
};
/** `art-raster`, an output that is one raster, as an Autark node hands it on: by the artifact alone. */
const WHOLE = { dataType: "raster", artifact: "art-raster", layerName: "input_1" };

/** What `/get` answers for each artifact (sandbox/util/parsers.py `parseOutput`). */
const READ: Record<string, any> = {
  "art-raster": { dataType: "raster", data: ".curio/data/artifacts/heat.tif" },
  "art-tuple": {
    dataType: "outputs",
    data: [{ dataType: "geodataframe", data: STATIONS }, { dataType: "raster", data: ".curio/data/artifacts/depth.tif" }],
  },
  "art-rasters": {
    dataType: "list",
    data: [{ dataType: "raster", data: ".curio/data/artifacts/day.tif" }, { dataType: "raster", data: ".curio/data/artifacts/night.tif" }],
  },
  "art-tables": {
    dataType: "list",
    data: [{ dataType: "dict", data: { name: "parks", type: "polygons", geojson: PARKS } }, { dataType: "dict", data: HEAT }],
  },
  "art-heatmap": { dataType: "list", data: [{ dataType: "dict", data: HEAT }] },
  "art-envelope": { dataType: "dict", data: HEAT },
  "art-text": { dataType: "str", data: "a note" },
  // Two tables, one with no rows, a dict of rasters, and one of a raster and a table.
  "art-north": { dataType: "dataframe", data: { station: { 0: "Howard", 1: "Loyola" } } },
  "art-south": { dataType: "dataframe", data: { station: { 0: "Garfield", 1: "Pullman" } } },
  "art-empty": { dataType: "dataframe", data: { station: {} } },
  "art-dry": {
    dataType: "dict",
    data: {
      rain: { dataType: "raster", data: ".curio/data/artifacts/dry-rain.tif" },
      wind: { dataType: "raster", data: ".curio/data/artifacts/dry-wind.tif" },
    },
  },
  "art-wet": {
    dataType: "dict",
    data: {
      rain: { dataType: "raster", data: ".curio/data/artifacts/wet-rain.tif" },
      stations: { dataType: "dataframe", data: { station: { 0: "Howard", 1: "Pullman" } } },
    },
  },
  // The tuple through an Autark node, which hands on its table, one of its
  // own, then its raster.
  "art-handed": {
    dataType: "dict",
    data: {
      dataType: "outputs",
      data: [
        { dataType: "geodataframe", data: STATIONS, layerName: "input_0" },
        { dataType: "geodataframe", data: PARKS, layerName: "parks" },
        DEPTH,
      ],
    },
  },
  // That raster alone.
  "art-handed-alone": { dataType: "dict", data: DEPTH },
  // An output that is one raster through an Autark node, which never reads it:
  // beside a table, and alone.
  "art-handed-whole": {
    dataType: "dict",
    data: { dataType: "outputs", data: [{ dataType: "geodataframe", data: STATIONS, layerName: "input_0" }, WHOLE] },
  },
  "art-handed-whole-alone": { dataType: "dict", data: WHOLE },
};

/** What `/raster` answers for a Python raster, by artifact and part: the
 * GeoTIFF and its description. Anything else is no raster, as the sandbox says. */
function served(at: number) {
  const { grid, bands } = wire.cases[at];
  return {
    ok: true,
    bytes: Uint8Array.from(Buffer.from(wire.cases[at].geotiff_base64, "base64")).buffer,
    meta: {
      width: grid.width,
      height: grid.height,
      count: Object.keys(bands).length,
      crs: grid.crs,
      crsWkt: null,
      transform: [grid.resX, 0, grid.originX, 0, grid.resY, grid.originY],
      nodata: null,
      dtype: "float32",
    },
  };
}
const RASTERS: Record<string, () => any> = {
  "art-raster#": () => served(0),
  "art-tuple#1": () => served(1),
  "art-rasters#0": () => served(0),
  "art-rasters#1": () => served(1),
};

beforeEach(() => {
  mockEdges = [];
  mockReport.mockReset();
  mockFetchData.mockReset();
  mockFetchData.mockImplementation(async (id: string) => {
    if (!(id in READ)) throw new Error(`no artifact ${id}`);
    return { ...clone(READ[id]), filename: id };
  });
  mockFetchPreviewData.mockReset();
  mockFetchPreviewData.mockRejectedValue(new Error("no preview in these tests"));
  mockFetchRaster.mockReset();
  mockFetchRaster.mockImplementation(async (artifact: string, opts: { part?: number }) => {
    const answer = RASTERS[`${artifact}#${opts?.part ?? ""}`];
    return answer ? answer() : { ok: false, status: 422, message: `artifact ${artifact} is not a raster` };
  });
});

// ---------------------------------------------------------------------------
// The pool, and the nodes after it.
// ---------------------------------------------------------------------------

function nodeState(): UseNodeStateReturn {
  return {
    output: { code: "", content: "", outputType: "" },
    setOutput: jest.fn(),
    code: "",
    setCode: jest.fn(),
    templateData: {},
    setSendCodeCallback: jest.fn(),
  } as unknown as UseNodeStateReturn;
}

function poolData(input: unknown, outputCallback: jest.Mock, interactions?: unknown): NodeBehaviorData {
  return {
    nodeId: "pool",
    nodeType: "curio.builtin/data-pool@1",
    projectId: "flow-1",
    input,
    interactions,
    outputCallback,
    propagationCallback: jest.fn(),
    interactionsCallback: jest.fn(),
  } as unknown as NodeBehaviorData;
}

/** What a pool fed *input* hands on, as the node it feeds receives it. */
async function throughPool(input: unknown): Promise<any> {
  const outputCallback = jest.fn();
  const { result } = renderHook(() => useDataPoolBehavior(poolData(input, outputCallback), nodeState()));
  await waitFor(() => expect(result.current.outputOverride).toMatchObject({ code: "success" }));
  expect(outputCallback).toHaveBeenCalled();
  const calls = outputCallback.mock.calls;
  return normalizeFlowInput(calls[calls.length - 1][1]);
}

/** What an Autark node loads of *input*: its rasters, as autk-db is handed
 * them, and what it asked the sandbox for. */
async function autarkLoads(input: unknown) {
  mockFetchRaster.mockClear();
  const prepared = await prepareAutkInput(clone(input), {});
  const resolved = await resolveRasterInputs(prepared.rasters);
  return {
    rasters: resolved.sources.map((source) => ({
      name: source.outputTableName,
      workspace: source.workspace ?? null,
      grid: source.grid,
      cells: source.cells,
      bands: source.bands ?? null,
      load: source.load,
      geotiff: base64Of(source.geotiffArrayBuffer),
    })),
    refused: resolved.problems,
    asked: mockFetchRaster.mock.calls.map(([artifact, opts]) => [artifact, opts?.part ?? null]),
  };
}

type Case = (typeof table.cases)[number];
const CASES: Array<[string, Case]> = table.cases.map((c) => [c.name, c]);

describe("a node fed through a Data Pool receives what it receives fed directly", () => {
  test.each(CASES)("%s", async (_name, c) => {
    const direct = normalizeFlowInput(c.handedOn);
    const pooled = await throughPool(direct);

    const loads = await autarkLoads(direct);
    expect(loads.rasters).toHaveLength(c.rasters);
    expect(await autarkLoads(pooled)).toEqual(loads);

    expect(executionInputRef(direct)).toEqual(c.sent.direct);
    expect(executionInputRef(pooled)).toEqual(c.sent.pool);
  });

  test.each(CASES)("%s, through two pools in a row", async (_name, c) => {
    const direct = normalizeFlowInput(c.handedOn);
    const twice = await throughPool(await throughPool(direct));

    expect(await autarkLoads(twice)).toEqual(await autarkLoads(direct));
    expect(executionInputRef(twice)).toEqual(c.sent.pool);
  });

  test("a selection that reaches the pool flags the layer's rows and hands the heatmap on as it was", async () => {
    const direct = normalizeFlowInput(table.cases.find((c) => c.artifact === "tables")!.handedOn);
    const outputCallback = jest.fn();
    const { result, rerender } = renderHook(
      ({ d }: { d: NodeBehaviorData }) => useDataPoolBehavior(d, nodeState()),
      { initialProps: { d: poolData(direct, outputCallback) } },
    );
    await waitFor(() => expect(result.current.outputOverride).toMatchObject({ code: "success" }));
    expect(outputCallback).toHaveBeenCalledTimes(1);

    const picked = [{ nodeId: "chart", details: { highlight: { type: VisInteractionType.POINT, data: [1], priority: 1 } }, priority: 1 }];
    await act(async () => {
      rerender({ d: poolData(direct, outputCallback, picked) });
    });
    await waitFor(() => expect(outputCallback).toHaveBeenCalledTimes(2));

    const echo = normalizeFlowInput(outputCallback.mock.calls[1][1]);
    const [parks, heat] = (echo as any).data;
    expect(parks.data.features.map((f: any) => f.properties.interacted)).toEqual(["0", "1"]);
    expect(heat).toEqual((normalizeFlowInput(outputCallback.mock.calls[0][1]) as any).data[1]);
    expect(await autarkLoads(echo)).toEqual(await autarkLoads(direct));
  });
});

type Several = (typeof table.several)[number];
const SEVERAL: Array<[string, Several]> = table.several.map((c) => [c.name, c]);
/** The input of a node of two circles, the first fed by *input*, the second with no pool between. */
const onOneOfTwo = (input: unknown) => ({ dataType: "outputs", data: [input, { path: "art-text", dataType: "str" }] });
/** The tabs a pool of several inputs hands on: one goes on alone, a raster's or a text's by its reference. */
const tabsIn = (pooled: any): any[] => (pooled.dataType === "outputs" ? pooled.data : [pooled]);

describe("a node fed through a Data Pool of several inputs receives each of them whole", () => {
  test.each(SEVERAL)("%s: a chart gets their tabs, a code node the list of them", async (_name, c) => {
    const pooled = await throughPool(normalizeFlowInput(c.handedOn));

    expect(tabsIn(pooled).map((tab) => tab.dataType)).toEqual(c.tabs);
    for (const tab of tabsIn(pooled).filter((one) => one.dataType === "dataframe")) {
      expect(Object.values(tab.data.interacted)).toEqual(["0", "0"]);
    }
    expect(executionInputRef(pooled)).toEqual(c.sent.pool);
    expect(executionInputRef(onOneOfTwo(pooled))).toEqual(onOneOfTwo(c.sent.pool));
  });

  test.each(SEVERAL)("%s, through two pools in a row", async (_name, c) => {
    const twice = await throughPool(await throughPool(normalizeFlowInput(c.handedOn)));

    expect(tabsIn(twice).map((tab) => tab.dataType)).toEqual(c.tabs);
    expect(executionInputRef(twice)).toEqual(c.sent.pool);
  });

  test.each(SEVERAL)("%s, through a pool on one circle of another pool: a list in a list", async (_name, c) => {
    const pooled = await throughPool(normalizeFlowInput(c.handedOn));

    expect(executionInputRef(await throughPool(onOneOfTwo(pooled)))).toEqual(onOneOfTwo(c.sent.pool));
  });

  test("a selection that reaches the pool flags a chart's rows, and a code node is sent the same inputs", async () => {
    const [tables] = table.several;
    const direct = normalizeFlowInput(tables.handedOn);
    const outputCallback = jest.fn();
    const { result, rerender } = renderHook(
      ({ d }: { d: NodeBehaviorData }) => useDataPoolBehavior(d, nodeState()),
      { initialProps: { d: poolData(direct, outputCallback) } },
    );
    await waitFor(() => expect(result.current.outputOverride).toMatchObject({ code: "success" }));

    const picked = [{ nodeId: "chart", details: { highlight: { type: VisInteractionType.POINT, data: [1], priority: 1 } }, priority: 1 }];
    await act(async () => {
      rerender({ d: poolData(direct, outputCallback, picked) });
    });
    await waitFor(() => expect(outputCallback).toHaveBeenCalledTimes(2));

    const echo: any = normalizeFlowInput(outputCallback.mock.calls[1][1]);
    expect(Object.values(echo.data[0].data.interacted)).toEqual(["0", "1"]);
    expect(executionInputRef(echo)).toEqual(tables.sent.pool);
  });

  test("the flags a selection set go through a second pool, one circle of which the first feeds, or a view of it and a table", async () => {
    const [north, south] = ["art-north", "art-south"].map((path) => ({ path, dataType: "dataframe" }));
    const both = await throughPool({ dataType: "outputs", data: [north, south] });
    const alone = await throughPool(north);
    for (const tab of [both.data[0], alone]) tab.data.interacted[1] = "1";

    for (const held of [both, { dataType: "outputs", data: [alone, south] }]) {
      const [first] = (await throughPool(onOneOfTwo(held))).data;
      expect(Object.values(first.data.interacted)).toEqual(["0", "1"]);
    }
  });
});

describe("a Python node's raster an Autark node hands on, through a Data Pool", () => {
  test("is loaded as it is with no pool between: the pool leaves it the artifact and the place it names", async () => {
    const direct = normalizeFlowInput({ path: "art-handed", dataType: "dict" });
    const loads = await autarkLoads(direct);
    expect(loads.rasters.map((raster) => raster.name)).toEqual(["input_1"]);
    expect(loads.asked).toEqual([["art-tuple", 1]]);

    expect(await autarkLoads(await throughPool(direct))).toEqual(loads);
    expect(await autarkLoads(await throughPool(await throughPool(direct)))).toEqual(loads);
  });

  /** The rasters a node fed *input* asks for: each one's artifact, its part there, and the output that named it. */
  const asked = async (input: unknown) => {
    await autarkLoads(input);
    return mockFetchRaster.mock.calls.map(([artifact, opts]) => [artifact, opts.part, opts.namedBy]);
  };

  test.each(["art-handed", "art-handed-alone"])("%s is asked for by the output that named it too", async (stored) => {
    const direct = normalizeFlowInput({ path: stored, dataType: "dict" });
    const pooled = await throughPool(direct);

    expect(await asked(direct)).toEqual([["art-tuple", 1, stored]]);
    expect(await asked(pooled)).toEqual([["art-tuple", 1, stored]]);
    expect(await asked(await throughPool(pooled))).toEqual([["art-tuple", 1, stored]]);
  });

  test("through a pool of several inputs, each raster is asked for by the input that named it", async () => {
    const pooled = await throughPool(normalizeFlowInput({
      dataType: "outputs",
      data: [{ path: "art-raster", dataType: "raster" }, { path: "art-handed", dataType: "dict" }],
    }));

    const each = [["art-raster", undefined, undefined], ["art-tuple", 1, "art-handed"]];
    expect(await asked(pooled)).toEqual(each);
    expect(await asked(await throughPool(pooled))).toEqual(each);
  });

  test.each<[string, string, object[], string]>([
    ["beside a layer", "art-handed-whole", [], "input_1"],
    ["alone, to a pool of several inputs", "art-handed-whole-alone", [{ path: "art-tables", dataType: "list" }], "input_0"],
  ])("a whole output that is one, handed on by its name %s, is drawn as map tiles", async (_how, stored, beside, name) => {
    const handed = { path: stored, dataType: "dict" };
    const pooled = await throughPool(normalizeFlowInput(beside.length === 0 ? handed : { dataType: "outputs", data: [handed, ...beside] }));
    const map = { basemap: { source: { urlTemplate: name, attribution: "" } }, layerRefs: [] };

    expect(await mapTiledOutputs(pooled, { map }, readAutkInput)).toEqual({
      outputs: new Map([[name, { fileName: "art-raster", part: null, namedBy: stored }]]), problem: null,
    });
  });

  test("guard: one its own output brings is asked for by that alone", async () => {
    for (const input of [{ path: "art-tuple", dataType: "outputs" }, { path: "art-raster", dataType: "raster" }]) {
      const direct = normalizeFlowInput(input);
      for (const fed of [direct, await throughPool(direct)]) {
        await autarkLoads(fed);
        expect(mockFetchRaster).toHaveBeenCalledTimes(1);
        expect(mockFetchRaster.mock.calls[0][1]).not.toHaveProperty("namedBy");
      }
    }
  });
});

// ---------------------------------------------------------------------------
// What the pool shows.
// ---------------------------------------------------------------------------

function Pool({ input }: { input: unknown }) {
  const behavior = useDataPoolBehavior(poolData(input, jest.fn()), nodeState());
  return <>{behavior.contentComponent}</>;
}

const tabTitles = () => Array.from(screen.getByTestId("data-pool-tabs").querySelectorAll(".nav-link")).map((tab) => tab.textContent);

describe("a raster in a Data Pool", () => {
  test("is a tab of its own beside the layers, named after its table, that says it is a raster", async () => {
    render(<Pool input={normalizeFlowInput({ path: "art-tables", dataType: "list" })} />);
    await waitFor(() => expect(tabTitles()).toEqual(["parks", "heat"]));

    fireEvent.click(screen.getByText("heat"));

    expect(await screen.findByText("A raster")).toBeInTheDocument();
    expect(screen.queryByText("No rows to preview")).toBeNull();
  });

  test("a Python node's raster is a tab that says it is a raster, and is not read for rows", async () => {
    render(<Pool input={normalizeFlowInput({ path: "art-raster", dataType: "raster" })} />);

    expect(await screen.findByText("A raster")).toBeInTheDocument();
    expect(tabTitles()).toEqual(["Tab 1"]);
    expect(mockFetchData).not.toHaveBeenCalled();
    expect(mockFetchPreviewData).not.toHaveBeenCalled();
  });

  test.each([
    ["two tables", ["Tab 1", "Tab 2"]],
    ["a table with no rows and a raster", ["Tab 2"]],
    ["a table with no rows and a text", ["Tab 2"]],
  ])("of %s, a table with no rows is no tab, and the others keep their numbers", async (name, titles) => {
    const [, { handedOn }] = SEVERAL.find(([title]) => title === name)!;
    render(<Pool input={normalizeFlowInput(handedOn)} />);

    await waitFor(() => expect(tabTitles()).toEqual(titles));
  });

  test("an input that holds no table nor raster is a tab that says it is not tabular", async () => {
    render(<Pool input={normalizeFlowInput({ path: "art-text", dataType: "str" })} />);

    expect(await screen.findByText("Nothing to display")).toBeInTheDocument();
    expect(screen.getByText("This input is not tabular data.")).toBeInTheDocument();
    expect(tabTitles()).toEqual(["Tab 1"]);
  });

  test("the pool's run is told to the node's journal as ok for a raster, and as an input it cannot show for a text", async () => {
    mockEdges = [{ id: "e", source: "up", target: "pool", sourceHandle: "out", targetHandle: "in" }];
    const outputCallback = jest.fn();
    const rasterInput = normalizeFlowInput({ path: "art-raster", dataType: "raster" });
    const raster = renderHook(() => useDataPoolBehavior(poolData(rasterInput, outputCallback), nodeState()));
    await waitFor(() => expect(raster.result.current.outputOverride).toMatchObject({ code: "success" }));
    await waitFor(() => expect(mockReport).toHaveBeenLastCalledWith(expect.objectContaining({ nodeId: "pool", status: "ok" })));
    expect(mockReport).not.toHaveBeenCalledWith(expect.objectContaining({ status: "error" }));
    raster.unmount();

    mockReport.mockClear();
    const textInput = normalizeFlowInput({ path: "art-text", dataType: "str" });
    const text = renderHook(() => useDataPoolBehavior(poolData(textInput, jest.fn()), nodeState()));
    await waitFor(() => expect(text.result.current.outputOverride).toMatchObject({ code: "success" }));
    await waitFor(() => expect(mockReport).toHaveBeenLastCalledWith(
      expect.objectContaining({ nodeId: "pool", status: "error", kind: "bad-input:not-tabular" }),
    ));
  });
});
