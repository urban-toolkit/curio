/**
 * Simple View shows its inputs as a Data Pool shows them (komar41's #1329,
 * case 7), from the same read of them (utils/inputTabs): the same tabs, named
 * the same, for two inputs wired into each, a tuple, a list, a dict of frames
 * and an Autark node's tables, a layer with no rows left out; and each tab's
 * body as the pool's: a table's rows in the same table, a raster's words. A
 * value, which a pool says is not tabular, is its text in the view. A view
 * with one tab shows no strip.
 */
import React from "react";
import { act, fireEvent, render, waitFor, within } from "@testing-library/react";
import type { NodeBehaviorData, UseNodeStateReturn } from "../../../registry/types";

const mockUpdateDataNode = jest.fn();
jest.mock("reactflow", () => ({
  useEdges: () => [
    { id: "e-pool", source: "up", target: "pool" },
    { id: "e-view", source: "up", target: "view" },
  ],
}));
jest.mock("../../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ nodeExecStatus: {}, workflowNameRef: { current: "wf" }, updateDataNode: mockUpdateDataNode, edges: [] }),
}));
jest.mock("../../../providers/ProvenanceProvider", () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
jest.mock("../../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));
const mockFetchData = jest.fn();
const mockFetchPreviewData = jest.fn();
jest.mock("../../../services/api", () => ({
  fetchData: (...a: any[]) => mockFetchData(...a),
  fetchPreviewData: (...a: any[]) => mockFetchPreviewData(...a),
  fetchRaster: jest.fn(),
}));
jest.mock("../../../services/nodeRuntimeReport", () => ({ reportNodeRuntime: jest.fn() }));

import { useDataPoolBehavior } from "../../../adapters/node/dataPoolBehavior";
import { useSimpleVisBehavior } from "../../../adapters/node/simpleVisBehavior";
import { normalizeFlowInput } from "../../../utils/flowOutputRef";

const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));

/** A frame, column by column, in the envelope the sandbox hands one over in. */
function frame(rows: Record<string, unknown>[]) {
  const columns = [...new Set(rows.flatMap((row) => Object.keys(row)))];
  return {
    dataType: "dataframe",
    data: Object.fromEntries(columns.map((c) => [c, Object.fromEntries(rows.map((row, i) => [i, row[c] ?? null]))])),
  };
}

const TREES = frame([{ species: "oak", height: 12 }, { species: "elm", height: 9 }]);
const STATIONS = frame([{ station: "Clark/Lake", lines: 6 }]);

const layer = (name: string, features: unknown[]) => ({
  dataType: "dict",
  data: { name, type: name, geojson: { type: "FeatureCollection", features } },
});
const PARKS = [{ type: "Feature", geometry: { type: "Point", coordinates: [-87.62, 41.88] }, properties: { name: "Grant Park" } }];
const ROADS = [{ type: "Feature", geometry: { type: "Point", coordinates: [-87.61, 41.89] }, properties: { name: "Lake Shore Dr" } }];

/** What `/get` answers for each artifact (sandbox/util/parsers.py `parseOutput`). */
const READ: Record<string, any> = {
  "art-trees": TREES,
  "art-stations": STATIONS,
  // A Python node's `return trees, stations`.
  "art-tuple": { dataType: "outputs", data: [TREES, STATIONS] },
  // A Python node's `return [trees, stations]`.
  "art-list": { dataType: "list", data: [TREES, STATIONS] },
  // A Python node's `return {"trees": trees, "stations": stations}`.
  "art-dict": { dataType: "dict", data: { trees: TREES, stations: STATIONS } },
  // An Autark data node's tables, its lakes with no features.
  "art-tables": { dataType: "list", data: [layer("parks", PARKS), layer("lakes", []), layer("roads", ROADS)] },
  // A JSON dict, and a text.
  "art-settings": { dataType: "dict", data: { city: "Chicago", blocks: 3 } },
  "art-note": { dataType: "str", data: "Three blocks are shaded." },
};

beforeEach(() => {
  mockFetchData.mockReset();
  mockFetchData.mockImplementation(async (id: string) => {
    if (!(id in READ)) throw new Error(`no artifact ${id}`);
    return { ...clone(READ[id]), filename: id };
  });
  mockFetchPreviewData.mockReset();
  mockFetchPreviewData.mockRejectedValue(new Error("no preview in these tests"));
});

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

function nodeData(nodeId: string, nodeType: string, input: unknown): NodeBehaviorData {
  return {
    nodeId,
    nodeType,
    projectId: "flow-1",
    input,
    outputCallback: jest.fn(),
    propagationCallback: jest.fn(),
    interactionsCallback: jest.fn(),
  } as unknown as NodeBehaviorData;
}

function Pool({ input }: { input: unknown }) {
  const [state] = React.useState(nodeState);
  const [data] = React.useState(() => nodeData("pool", "curio.builtin/data-pool@1", input));
  return <>{useDataPoolBehavior(data, state).contentComponent}</>;
}

function View({ input }: { input: unknown }) {
  const [state] = React.useState(nodeState);
  const [data] = React.useState(() => nodeData("view", "curio.builtin/vis-simple@1", input));
  return <>{useSimpleVisBehavior(data, state).contentComponent}</>;
}

/** A pool and a view, each handed *input* as the flow hands it. */
async function both(input: unknown) {
  const handed = normalizeFlowInput(input);
  const pool = render(<Pool input={handed} />).container;
  const view = render(<View input={handed} />).container;
  await act(async () => {});
  return { pool, view };
}

const titles = (container: HTMLElement, testId: string) =>
  Array.from(container.querySelectorAll(`[data-testid="${testId}"] .nav-link`)).map((tab) => tab.textContent);
const poolTitles = (pool: HTMLElement) => titles(pool, "data-pool-tabs");
const viewTitles = (view: HTMLElement) => titles(view, "simple-view-tabs");

/** The open tab's table, each row by its columns, but the flags a pool sets on its rows. */
function tableIn(container: HTMLElement) {
  const table = container.querySelector('table[aria-label="tabular preview"]');
  if (!table) return null;
  const columns = Array.from(table.querySelectorAll("thead th")).map((th) => th.textContent ?? "");
  return Array.from(table.querySelectorAll("tbody tr")).map((tr) => {
    const cells = Array.from(tr.querySelectorAll("td")).map((td) => td.textContent);
    return Object.fromEntries(columns.map((column, i) => [column, cells[i]]).filter(([column]) => column !== "interacted"));
  });
}

/** Opens the tab named *title* in the pool and in the view. */
async function openBoth({ pool, view }: { pool: HTMLElement; view: HTMLElement }, title: string) {
  await act(async () => {
    fireEvent.click(within(pool.querySelector('[data-testid="data-pool-tabs"]') as HTMLElement).getByText(title));
    fireEvent.click(within(view.querySelector('[data-testid="simple-view-tabs"]') as HTMLElement).getByText(title));
  });
}

/** Every tab of *input*, in the pool and in the view: the same titles, and in each the same table. */
async function sameTabs(input: unknown, expected: string[], firstRows: Record<string, string>[]) {
  const shown = await both(input);
  await waitFor(() => expect(poolTitles(shown.pool)).toEqual(expected));
  await waitFor(() => expect(viewTitles(shown.view)).toEqual(expected));
  expect(tableIn(shown.view)).toEqual(firstRows);
  expect(tableIn(shown.pool)).toEqual(firstRows);
  for (const title of expected.slice(1)) {
    await openBoth(shown, title);
    expect(tableIn(shown.view)).toEqual(tableIn(shown.pool));
    expect(tableIn(shown.view)?.length).toBeGreaterThan(0);
  }
  return shown;
}

const TREE_ROWS = [{ species: "oak", height: "12" }, { species: "elm", height: "9" }];

describe("Simple View shows its inputs as a Data Pool does", () => {
  test("two inputs, one per circle: a tab each, each previewed from its own artifact", async () => {
    const bundle = { dataType: "outputs", data: [{ path: "art-trees", dataType: "dataframe" }, { path: "art-stations", dataType: "dataframe" }] };
    const { view } = await sameTabs(bundle, ["Tab 1", "Tab 2"], TREE_ROWS);
    expect(tableIn(view)).toEqual([{ station: "Clark/Lake", lines: "6" }]);
    expect(mockFetchPreviewData).toHaveBeenCalledWith("art-trees");
    expect(mockFetchPreviewData).toHaveBeenCalledWith("art-stations");
  });

  test("two inputs a view gathered on one circle, beside a third: a tab each", async () => {
    const gathered = { dataType: "outputs", data: [{ path: "art-trees", dataType: "dataframe" }, { path: "art-stations", dataType: "dataframe" }] };
    const { view } = await sameTabs(
      { dataType: "outputs", data: [gathered, { path: "art-dict", dataType: "dict" }] },
      ["Tab 1", "Tab 2", "trees", "stations"], TREE_ROWS,
    );
    expect(tableIn(view)).toEqual([{ station: "Clark/Lake", lines: "6" }]);
  });

  test("two pools a view gathered on one circle, beside a third: a tab for each of theirs, by its number", async () => {
    const refs = [{ path: "art-trees", dataType: "dataframe" }, { path: "art-stations", dataType: "dataframe" }];
    const two = { dataType: "outputs", data: [{ ...TREES, filename: "art-trees" }, { ...STATIONS, filename: "art-stations" }], gathered: refs };
    // The one with rows of a pool whose first table has none.
    const second = { ...STATIONS, filename: "art-stations", gathered: refs, noRows: [{ at: 0, tab: { dataType: "dataframe", data: { species: [] } } }] };
    await sameTabs(
      { dataType: "outputs", data: [{ dataType: "outputs", data: [two, second] }, refs[0]] },
      ["Tab 1", "Tab 2", "Tab 4", "Tab 5"], TREE_ROWS,
    );
  });

  test("a tuple of frames", async () => {
    await sameTabs({ path: "art-tuple", dataType: "outputs" }, ["Tab 1", "Tab 2"], TREE_ROWS);
  });

  test("a list of frames", async () => {
    await sameTabs({ path: "art-list", dataType: "list" }, ["Tab 1", "Tab 2"], TREE_ROWS);
  });

  test("a dict of frames, a tab per key", async () => {
    await sameTabs({ path: "art-dict", dataType: "dict" }, ["trees", "stations"], TREE_ROWS);
  });

  test("an Autark node's tables, a tab per table, the one with no rows left out", async () => {
    const { view } = await sameTabs({ path: "art-tables", dataType: "list" }, ["parks", "roads"], [{ name: "Grant Park" }]);
    expect(tableIn(view)).toEqual([{ name: "Lake Shore Dr" }]);
  });

  test("a raster held by its reference: a raster, read by neither", async () => {
    const { pool, view } = await both({ path: "art-raster", dataType: "raster" });
    await waitFor(() => expect(within(pool).getByText("A raster")).toBeInTheDocument());
    expect(poolTitles(pool)).toEqual(["Tab 1"]);
    expect(within(view).getByText("A raster")).toBeInTheDocument();
    expect(view.querySelector('[data-testid="simple-view-tabs"]')).toBeNull();
    expect(mockFetchData).not.toHaveBeenCalled();
  });

  test("a JSON dict: the pool says it is not tabular, the view shows its text", async () => {
    const { pool, view } = await both({ path: "art-settings", dataType: "dict" });
    await waitFor(() => expect(within(pool).getByText("This input is not tabular data.")).toBeInTheDocument());
    expect(poolTitles(pool)).toEqual(["Tab 1"]);
    await waitFor(() => expect(view.querySelector("[data-curio-node-text]")?.textContent).toContain('"city": "Chicago"'));
    expect(view.querySelector('[data-testid="simple-view-tabs"]')).toBeNull();
    expect(within(view).getByRole("button", { name: "Copy text" })).toBeInTheDocument();
  });

  test("a text: the pool says it is not tabular, the view shows it", async () => {
    const { pool, view } = await both({ path: "art-note", dataType: "str" });
    await waitFor(() => expect(within(pool).getByText("This input is not tabular data.")).toBeInTheDocument());
    await waitFor(() => expect(view.querySelector("[data-curio-node-text]")?.textContent).toContain("Three blocks are shaded."));
    expect(view.querySelector('[data-testid="simple-view-tabs"]')).toBeNull();
  });

  test("a text and a frame, wired in together: a tab each, the text's shown as its text", async () => {
    const bundle = { dataType: "outputs", data: [{ path: "art-note", dataType: "str" }, { path: "art-trees", dataType: "dataframe" }] };
    const shown = await both(bundle);
    await waitFor(() => expect(poolTitles(shown.pool)).toEqual(["Tab 1", "Tab 2"]));
    await waitFor(() => expect(viewTitles(shown.view)).toEqual(["Tab 1", "Tab 2"]));
    expect(shown.view.querySelector("[data-curio-node-text]")?.textContent).toContain("Three blocks are shaded.");
    await openBoth(shown, "Tab 2");
    expect(tableIn(shown.view)).toEqual(TREE_ROWS);
    expect(tableIn(shown.pool)).toEqual(TREE_ROWS);
  });
});
